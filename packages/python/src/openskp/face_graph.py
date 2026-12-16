"""Face adjacency graph extraction for SketchUp (``.skp``) models (#731).

Builds a deterministic graph where each placed face in the scene is a node
(with world-space centroid, unit normal, area, and definition/material/tag
labels) and each shared edge between adjacent faces is a link carrying the
dihedral angle (radians and degrees), edge length, and SketchUp's ``soft``,
``smooth``, and ``hidden`` flags.
"""

from __future__ import annotations

import math
import pathlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

import numpy as np

from . import _core
from .errors import SkpParseError
from .model import Definition, Face, SkpFile, SkpModel

SkpInput = Union[str, pathlib.Path, SkpFile, SkpModel]

INCHES_TO_M: float = 0.0254
UNIT_CHOICES: Tuple[str, ...] = ("m", "in")
DEFAULT_MAX_FACES: int = 500_000

_IDENTITY_4X4: np.ndarray = np.eye(4, dtype=np.float64)


# ── Shared world-space scene helpers ──────────────────────────────────────


def _clean_float(val: float) -> float:
    f = float(val)
    if not math.isfinite(f) or f == 0.0:
        return 0.0
    return f


def _normalize_matrix_4x4(raw: Sequence[float]) -> np.ndarray:
    """Convert SketchUp's 13-element (or 16-element) matrix to a 4×4 row-major float64 array (inches)."""
    if not raw:
        return _IDENTITY_4X4.copy()
    if len(raw) == 16:
        m = [float(v) for v in raw]
        return np.array(
            [
                [m[0], m[4], m[8], m[12]],
                [m[1], m[5], m[9], m[13]],
                [m[2], m[6], m[10], m[14]],
                [0.0, 0.0, 0.0, 1.0],
            ],
            dtype=np.float64,
        )
    folded = _core._fold_scale(list(raw))
    a = folded[0] if len(folded) > 0 else 1.0
    b = folded[1] if len(folded) > 1 else 0.0
    c = folded[2] if len(folded) > 2 else 0.0
    d = folded[3] if len(folded) > 3 else 0.0
    e = folded[4] if len(folded) > 4 else 1.0
    f = folded[5] if len(folded) > 5 else 0.0
    g = folded[6] if len(folded) > 6 else 0.0
    h = folded[7] if len(folded) > 7 else 0.0
    i = folded[8] if len(folded) > 8 else 1.0
    tx = folded[9] if len(folded) > 9 else 0.0
    ty = folded[10] if len(folded) > 10 else 0.0
    tz = folded[11] if len(folded) > 11 else 0.0
    return np.array(
        [
            [a, b, c, tx],
            [d, e, f, ty],
            [g, h, i, tz],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _load_model(src: SkpInput) -> SkpModel:
    if isinstance(src, SkpModel):
        return src
    if isinstance(src, SkpFile):
        return src.parse()
    return SkpFile.open(pathlib.Path(src)).parse()


def _material_name(model: SkpModel, mat_id: Optional[int]) -> Optional[str]:
    if mat_id is None:
        return None
    mat = model.materials_by_id.get(mat_id)
    return mat.name if mat is not None else None


def _def_label(model: SkpModel, defn: Definition, did: Any) -> str:
    if defn is model.root:
        return "ROOT"
    if defn.name:
        return defn.name
    return f"(group #{did})" if defn.is_group else f"(component #{did})"


def _explicit_tag(layer_name: str) -> str:
    """Return an explicit non-default tag name, or ``""`` for untagged / Layer0."""
    if not layer_name or layer_name == "Layer0":
        return ""
    return layer_name


def _unit_scale(units: str) -> float:
    if units not in UNIT_CHOICES:
        raise ValueError(f"unsupported units {units!r}; expected one of {', '.join(UNIT_CHOICES)}")
    return INCHES_TO_M if units == "m" else 1.0


def _loop_points_local(
    loop: Sequence[Tuple[int, int]],
    defn: Definition,
) -> List[Tuple[float, float, float]]:
    """Return deduplicated local-space 3-D vertex coordinates (inches) along a face loop."""
    pts: List[Tuple[float, float, float]] = []
    edges = defn.edges
    verts = defn.vertices
    for eid, orient in loop:
        edge = edges.get(eid)
        if edge is None:
            continue
        vid = edge.v1_id if orient == 1 else edge.v2_id
        v = verts.get(vid)
        if v is None:
            continue
        pt = (float(v.x), float(v.y), float(v.z))
        if not pts or pts[-1] != pt:
            pts.append(pt)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def _iter_valid_faces(
    defn: Definition,
    include_hidden: bool,
) -> Iterator[Tuple[int, Face, List[Tuple[float, float, float]]]]:
    """Yield ``(face_id, face, local_outer_pts)`` in deterministic sorted order.

    Shared by :func:`build_face_graph`, :func:`openskp.sample_point_cloud`, and
    the preflight placed-face counter so face indices align 1-to-1 everywhere.
    """
    for fid in sorted(defn.faces):
        face = defn.faces[fid]
        if not include_hidden and face.hidden:
            continue
        if not face.loops:
            continue
        outer_pts = _loop_points_local(face.loops[0], defn)
        if len(outer_pts) < 3:
            continue
        yield fid, face, outer_pts


def _count_placed_faces(model: SkpModel, *, include_hidden: bool) -> int:
    """Count total expanded placed faces in ``O(|defs| + |insts|)`` over the definition DAG."""
    own_counts: Dict[Any, int] = {}
    subtree_memo: Dict[Any, int] = {}

    def _own_count(def_key: Any, defn: Definition) -> int:
        c = own_counts.get(def_key)
        if c is None:
            c = sum(1 for _ in _iter_valid_faces(defn, include_hidden))
            own_counts[def_key] = c
        return c

    def _subtree(def_key: Any, defn: Definition, ancestors: set[int]) -> Tuple[int, bool]:
        cached = subtree_memo.get(def_key)
        if cached is not None:
            return cached, False
        total = _own_count(def_key, defn)
        hit_cycle = False
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None:
                continue
            if inst.ref_idx in ancestors:
                hit_cycle = True
                continue
            child_def = model.definitions.get(inst.ref_idx)
            if child_def is None:
                continue
            ancestors.add(inst.ref_idx)
            sub_c, sub_cycle = _subtree(inst.ref_idx, child_def, ancestors)
            ancestors.discard(inst.ref_idx)
            total += sub_c
            if sub_cycle:
                hit_cycle = True
        if not hit_cycle:
            subtree_memo[def_key] = total
        return total, hit_cycle

    total_faces, _ = _subtree("ROOT", model.root, set())
    return total_faces


def _polygon_area_vec_and_centroid(
    pts: Sequence[Tuple[float, float, float]],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """Return ``(area_vec, centroid)`` for a 3-D planar polygon."""
    n = len(pts)
    if n < 3:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    x0, y0, z0 = pts[0]
    ax = ay = az = 0.0
    for i in range(1, n - 1):
        ux, uy, uz = pts[i][0] - x0, pts[i][1] - y0, pts[i][2] - z0
        vx, vy, vz = pts[i + 1][0] - x0, pts[i + 1][1] - y0, pts[i + 1][2] - z0
        ax += uy * vz - uz * vy
        ay += uz * vx - ux * vz
        az += ux * vy - uy * vx
    area_vec = (0.5 * ax, 0.5 * ay, 0.5 * az)
    area_len = math.sqrt(area_vec[0] ** 2 + area_vec[1] ** 2 + area_vec[2] ** 2)
    if area_len <= 1e-18:
        cx = sum(p[0] for p in pts) / n
        cy = sum(p[1] for p in pts) / n
        cz = sum(p[2] for p in pts) / n
        return area_vec, (_clean_float(cx), _clean_float(cy), _clean_float(cz))
    nx, ny, nz = area_vec[0] / area_len, area_vec[1] / area_len, area_vec[2] / area_len
    w_sum = 0.0
    cx = cy = cz = 0.0
    for i in range(1, n - 1):
        ux, uy, uz = pts[i][0] - x0, pts[i][1] - y0, pts[i][2] - z0
        vx, vy, vz = pts[i + 1][0] - x0, pts[i + 1][1] - y0, pts[i + 1][2] - z0
        tx = uy * vz - uz * vy
        ty = uz * vx - ux * vz
        tz = ux * vy - uy * vx
        signed_a = 0.5 * (tx * nx + ty * ny + tz * nz)
        w_sum += signed_a
        cx += signed_a * (x0 + pts[i][0] + pts[i + 1][0]) / 3.0
        cy += signed_a * (y0 + pts[i][1] + pts[i + 1][1]) / 3.0
        cz += signed_a * (z0 + pts[i][2] + pts[i + 1][2]) / 3.0
    if abs(w_sum) <= 1e-18:
        return area_vec, (
            _clean_float(sum(p[0] for p in pts) / n),
            _clean_float(sum(p[1] for p in pts) / n),
            _clean_float(sum(p[2] for p in pts) / n),
        )
    return area_vec, (_clean_float(cx / w_sum), _clean_float(cy / w_sum), _clean_float(cz / w_sum))


def _cofactor_3x3(lin: np.ndarray) -> np.ndarray:
    """Return the exact 3×3 cofactor matrix of linear transform ``lin``."""
    a, b, c = float(lin[0, 0]), float(lin[0, 1]), float(lin[0, 2])
    d, e, f = float(lin[1, 0]), float(lin[1, 1]), float(lin[1, 2])
    g, h, i = float(lin[2, 0]), float(lin[2, 1]), float(lin[2, 2])
    return np.array(
        [
            [e * i - f * h, f * g - d * i, d * h - e * g],
            [c * h - b * i, a * i - c * g, b * g - a * h],
            [b * f - c * e, c * d - a * f, a * e - b * d],
        ],
        dtype=np.float64,
    )


def _normal_transform(world_m: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Return ``(normal_matrix, cofactor_matrix)`` for ``world_m[:3, :3]``.

    ``normal_matrix`` is ``(L^{-1})^T`` whenever ``L`` is invertible, which
    preserves outward front-face orientation under both proper transforms and
    reflections (``det(L) < 0``) as well as non-uniform scales and shear.
    ``cofactor_matrix`` maps local planar area vectors to exact world area
    vectors for any linear transform (including singular projections).
    """
    lin = world_m[:3, :3]
    cof = _cofactor_3x3(lin)
    det = (
        float(lin[0, 0]) * float(cof[0, 0])
        + float(lin[0, 1]) * float(cof[0, 1])
        + float(lin[0, 2]) * float(cof[0, 2])
    )
    if abs(det) > 1e-15:
        return cof / det, cof
    return cof, cof


def _local_unit_normal(
    face: Face,
    outer_area_vec: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    """Return a face's local-space unit normal (falling back to outer-loop winding)."""
    if face.normal is not None:
        nx, ny, nz = float(face.normal[0]), float(face.normal[1]), float(face.normal[2])
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nlen > 1e-12:
            return (nx / nlen, ny / nlen, nz / nlen)
    alen = math.sqrt(
        outer_area_vec[0] ** 2 + outer_area_vec[1] ** 2 + outer_area_vec[2] ** 2
    )
    if alen > 1e-18:
        return (outer_area_vec[0] / alen, outer_area_vec[1] / alen, outer_area_vec[2] / alen)
    return (0.0, 0.0, 1.0)


def _transform_local_normal(
    local_normal: Tuple[float, float, float],
    normal_matrix: np.ndarray,
) -> Tuple[float, float, float]:
    """Transform a local unit normal to a world-space unit normal via ``(L^{-1})^T``."""
    nx, ny, nz = local_normal
    wx = float(normal_matrix[0, 0]) * nx + float(normal_matrix[0, 1]) * ny + float(normal_matrix[0, 2]) * nz
    wy = float(normal_matrix[1, 0]) * nx + float(normal_matrix[1, 1]) * ny + float(normal_matrix[1, 2]) * nz
    wz = float(normal_matrix[2, 0]) * nx + float(normal_matrix[2, 1]) * ny + float(normal_matrix[2, 2]) * nz
    wlen = math.sqrt(wx * wx + wy * wy + wz * wz)
    if wlen > 1e-12:
        return (_clean_float(wx / wlen), _clean_float(wy / wlen), _clean_float(wz / wlen))
    return (0.0, 0.0, 1.0)


# ── Cached per-definition local graph geometry ────────────────────────────


@dataclass(frozen=True)
class _LocalFaceRecord:
    face_id: int
    centroid: Tuple[float, float, float]
    net_area_vec: Tuple[float, float, float]
    local_normal: Tuple[float, float, float]
    vertex_count: int
    hole_count: int
    own_mat: Optional[str]
    own_bmat: Optional[str]
    own_tag: str


@dataclass(frozen=True)
class _LocalEdgeLink:
    u: int
    v: int
    edge_id: int
    soft: bool
    smooth: bool
    hidden: bool
    delta: Tuple[float, float, float]


@dataclass(frozen=True)
class _LocalDefGraph:
    faces: Tuple[_LocalFaceRecord, ...]
    links: Tuple[_LocalEdgeLink, ...]


def _build_local_def_graph(
    defn: Definition,
    model: SkpModel,
    *,
    include_hidden: bool,
) -> _LocalDefGraph:
    """Precompute local face geometry and shared-edge topology once per definition."""
    faces_out: List[_LocalFaceRecord] = []
    edge_to_local: Dict[int, List[int]] = {}

    for fid, face, outer_pts in _iter_valid_faces(defn, include_hidden):
        outer_vec, outer_centroid = _polygon_area_vec_and_centroid(outer_pts)
        outer_area = math.sqrt(outer_vec[0] ** 2 + outer_vec[1] ** 2 + outer_vec[2] ** 2)

        hole_area = 0.0
        h_cx = h_cy = h_cz = 0.0
        for hl in face.loops[1:]:
            h_pts = _loop_points_local(hl, defn)
            if len(h_pts) >= 3:
                hv, hc = _polygon_area_vec_and_centroid(h_pts)
                ha = math.sqrt(hv[0] ** 2 + hv[1] ** 2 + hv[2] ** 2)
                hole_area += ha
                h_cx += ha * hc[0]
                h_cy += ha * hc[1]
                h_cz += ha * hc[2]

        net_area = max(0.0, outer_area - hole_area)
        if outer_area > 1e-18 and net_area > 0.0:
            ratio = net_area / outer_area
            net_area_vec = (outer_vec[0] * ratio, outer_vec[1] * ratio, outer_vec[2] * ratio)
        else:
            net_area_vec = (0.0, 0.0, 0.0)

        if net_area > 1e-18 and hole_area > 0.0:
            centroid = (
                (outer_area * outer_centroid[0] - h_cx) / net_area,
                (outer_area * outer_centroid[1] - h_cy) / net_area,
                (outer_area * outer_centroid[2] - h_cz) / net_area,
            )
        else:
            centroid = outer_centroid

        local_idx = len(faces_out)
        faces_out.append(
            _LocalFaceRecord(
                face_id=fid,
                centroid=centroid,
                net_area_vec=net_area_vec,
                local_normal=_local_unit_normal(face, outer_vec),
                vertex_count=len(outer_pts),
                hole_count=max(0, len(face.loops) - 1),
                own_mat=_material_name(model, face.material_id),
                own_bmat=_material_name(model, face.back_material_id),
                own_tag=_explicit_tag(face.layer_name),
            )
        )

        seen_eids: set[int] = set()
        for loop in face.loops:
            for eid, _orient in loop:
                if eid in defn.edges and eid not in seen_eids:
                    seen_eids.add(eid)
                    edge_to_local.setdefault(eid, []).append(local_idx)

    links_out: List[_LocalEdgeLink] = []
    verts = defn.vertices
    for eid in sorted(edge_to_local):
        adj = edge_to_local[eid]
        if len(adj) < 2:
            continue
        edge = defn.edges[eid]
        v1 = verts.get(edge.v1_id)
        v2 = verts.get(edge.v2_id)
        if v1 is not None and v2 is not None:
            delta = (float(v2.x) - float(v1.x), float(v2.y) - float(v1.y), float(v2.z) - float(v1.z))
        else:
            delta = (0.0, 0.0, 0.0)
        soft = bool(edge.soft)
        smooth = bool(edge.smooth)
        hidden = bool(edge.hidden)
        for i in range(len(adj)):
            u = adj[i]
            for j in range(i + 1, len(adj)):
                links_out.append(
                    _LocalEdgeLink(
                        u=u,
                        v=adj[j],
                        edge_id=eid,
                        soft=soft,
                        smooth=smooth,
                        hidden=hidden,
                        delta=delta,
                    )
                )

    return _LocalDefGraph(faces=tuple(faces_out), links=tuple(links_out))


# ── Public dataclasses ────────────────────────────────────────────────────


@dataclass(frozen=True)
class FaceNode:
    """One placed face node in a :class:`FaceGraph`."""

    index: int
    face_id: int
    definition: str
    instance_path: str
    material: str
    back_material: str
    tag: str
    centroid: Tuple[float, float, float]
    normal: Tuple[float, float, float]
    area: float
    vertex_count: int
    hole_count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "face_id": self.face_id,
            "definition": self.definition,
            "instance_path": self.instance_path,
            "material": self.material,
            "back_material": self.back_material,
            "tag": self.tag,
            "centroid": [_clean_float(v) for v in self.centroid],
            "normal": [_clean_float(v) for v in self.normal],
            "area": _clean_float(self.area),
            "vertex_count": self.vertex_count,
            "hole_count": self.hole_count,
        }


@dataclass(frozen=True)
class FaceEdge:
    """One adjacency link between two placed faces sharing an edge."""

    source: int
    target: int
    edge_id: int
    angle_rad: float
    angle_deg: float
    soft: bool
    smooth: bool
    hidden: bool
    length: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "edge_id": self.edge_id,
            "angle_rad": _clean_float(self.angle_rad),
            "angle_deg": _clean_float(self.angle_deg),
            "soft": self.soft,
            "smooth": self.smooth,
            "hidden": self.hidden,
            "length": _clean_float(self.length),
        }


@dataclass
class FaceGraph:
    """Face-adjacency graph of a SketchUp model (faces as nodes, shared edges as links)."""

    units: str
    include_hidden: bool
    nodes: List[FaceNode] = field(default_factory=list)
    edges: List[FaceEdge] = field(default_factory=list)

    @property
    def num_nodes(self) -> int:
        return len(self.nodes)

    @property
    def num_edges(self) -> int:
        return len(self.edges)

    def edge_index(self, *, undirected: bool = True) -> np.ndarray:
        """Return a ``(2, E)`` (or ``(2, 2*E)`` if *undirected*) ``int64`` edge index array."""
        if not self.edges:
            return np.zeros((2, 0), dtype=np.int64)
        src = [e.source for e in self.edges]
        dst = [e.target for e in self.edges]
        if undirected:
            return np.array([src + dst, dst + src], dtype=np.int64)
        return np.array([src, dst], dtype=np.int64)

    def node_features(self) -> np.ndarray:
        """Return ``(N, 7)`` ``float32`` node features: ``[cx, cy, cz, nx, ny, nz, area]``."""
        if not self.nodes:
            return np.zeros((0, 7), dtype=np.float32)
        return np.array(
            [
                [
                    n.centroid[0],
                    n.centroid[1],
                    n.centroid[2],
                    n.normal[0],
                    n.normal[1],
                    n.normal[2],
                    n.area,
                ]
                for n in self.nodes
            ],
            dtype=np.float32,
        )

    def edge_features(self, *, undirected: bool = True) -> np.ndarray:
        """Return ``float32`` edge features ``[angle_rad, soft, smooth, length]``.

        Matches :meth:`edge_index` row count (``2*E`` when *undirected*, ``E`` otherwise).
        """
        if not self.edges:
            return np.zeros((0, 4), dtype=np.float32)
        rows = [
            [e.angle_rad, 1.0 if e.soft else 0.0, 1.0 if e.smooth else 0.0, e.length]
            for e in self.edges
        ]
        if undirected:
            rows = rows + rows
        return np.array(rows, dtype=np.float32)

    def to_arrays(self, *, undirected: bool = False) -> Dict[str, np.ndarray]:
        """Return pickle-free NumPy arrays ready for GNN loaders or ``np.savez``."""
        defs = sorted({n.definition for n in self.nodes})
        mats = sorted({n.material for n in self.nodes if n.material})
        tags = sorted({n.tag for n in self.nodes})
        def_idx = {d: i for i, d in enumerate(defs)}
        mat_idx = {m: i for i, m in enumerate(mats)}
        tag_idx = {t: i for i, t in enumerate(tags)}

        if self.nodes:
            centroids = np.array([n.centroid for n in self.nodes], dtype=np.float32)
            normals = np.array([n.normal for n in self.nodes], dtype=np.float32)
            areas = np.array([n.area for n in self.nodes], dtype=np.float32)
            def_ids = np.array([def_idx[n.definition] for n in self.nodes], dtype=np.int32)
            mat_ids = np.array(
                [mat_idx[n.material] if n.material else -1 for n in self.nodes], dtype=np.int32
            )
            tag_ids = np.array([tag_idx[n.tag] for n in self.nodes], dtype=np.int32)
        else:
            centroids = np.zeros((0, 3), dtype=np.float32)
            normals = np.zeros((0, 3), dtype=np.float32)
            areas = np.zeros((0,), dtype=np.float32)
            def_ids = np.zeros((0,), dtype=np.int32)
            mat_ids = np.zeros((0,), dtype=np.int32)
            tag_ids = np.zeros((0,), dtype=np.int32)

        eidx = self.edge_index(undirected=undirected)
        if self.edges:
            angles = [e.angle_rad for e in self.edges]
            softs = [e.soft for e in self.edges]
            smooths = [e.smooth for e in self.edges]
            lengths = [e.length for e in self.edges]
            if undirected:
                angles = angles + angles
                softs = softs + softs
                smooths = smooths + smooths
                lengths = lengths + lengths
            e_angles = np.array(angles, dtype=np.float32)
            e_soft = np.array(softs, dtype=np.bool_)
            e_smooth = np.array(smooths, dtype=np.bool_)
            e_lengths = np.array(lengths, dtype=np.float32)
        else:
            e_angles = np.zeros((0,), dtype=np.float32)
            e_soft = np.zeros((0,), dtype=np.bool_)
            e_smooth = np.zeros((0,), dtype=np.bool_)
            e_lengths = np.zeros((0,), dtype=np.float32)

        return {
            "node_centroids": centroids,
            "node_normals": normals,
            "node_areas": areas,
            "node_definition_ids": def_ids,
            "node_material_ids": mat_ids,
            "node_tag_ids": tag_ids,
            "edge_index": eidx,
            "edge_angles_rad": e_angles,
            "edge_soft": e_soft,
            "edge_smooth": e_smooth,
            "edge_lengths": e_lengths,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "include_hidden": self.include_hidden,
            "num_nodes": self.num_nodes,
            "num_edges": self.num_edges,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
        }


# ── Public builder ────────────────────────────────────────────────────────


def build_face_graph(
    src: SkpInput,
    *,
    include_hidden: bool = False,
    units: str = "m",
    max_faces: Optional[int] = DEFAULT_MAX_FACES,
) -> FaceGraph:
    """Build a deterministic face-adjacency graph from a SketchUp model.

    Nodes are placed faces in world space (Z-up, in metres by default or inches
    with ``units="in"``); links connect faces that share an edge within the
    same placement scope, carrying the dihedral angle between their world-space
    normals and the shared edge's ``soft``, ``smooth``, and ``hidden`` flags.

    Args:
        src: Input ``.skp`` file path, :class:`SkpFile`, or :class:`SkpModel`.
        include_hidden: When ``True``, include hidden faces and placements
            (default ``False``).
        units: Output length unit — ``"m"`` (metres, default) or ``"in"``
            (SketchUp native inches).
        max_faces: Preflight ceiling on total expanded placed faces (default
            ``500_000``). Checked in ``O(|defs| + |insts|)`` before expanding
            nested instances so exponential doubling hierarchies fail fast with
            :class:`SkpParseError`. Pass ``None`` to disable the limit.

    Returns:
        A deterministic :class:`FaceGraph`.

    Raises:
        ValueError: If *units* is unsupported or *max_faces* is negative.
        SkpParseError: If the expanded model exceeds *max_faces*.
    """
    scale = _unit_scale(units)
    if max_faces is not None and max_faces < 0:
        raise ValueError(f"max_faces must be non-negative or None, got {max_faces!r}")
    model = _load_model(src)

    if max_faces is not None:
        placed_faces = _count_placed_faces(model, include_hidden=include_hidden)
        if placed_faces > max_faces:
            raise SkpParseError(
                f"Model expands to {placed_faces:,} placed faces, exceeding "
                f"max_faces={max_faces:,}; pass a larger max_faces or max_faces=None to override",
                stage="build_face_graph",
            )

    scale_sq = scale * scale
    local_cache: Dict[Any, _LocalDefGraph] = {}
    nodes: List[FaceNode] = []
    edges_out: List[FaceEdge] = []

    def _get_local(def_key: Any, defn: Definition) -> _LocalDefGraph:
        cached = local_cache.get(def_key)
        if cached is None:
            cached = _build_local_def_graph(defn, model, include_hidden=include_hidden)
            local_cache[def_key] = cached
        return cached

    def _walk(
        def_key: Any,
        defn: Definition,
        def_label: str,
        inst_path: str,
        world_m: np.ndarray,
        inherited_tag: str,
        inherited_mat: Optional[str],
        ancestors: set[int],
    ) -> None:
        local = _get_local(def_key, defn)
        if local.faces:
            normal_mat, cof = _normal_transform(world_m)
            m00, m01, m02, tx = float(world_m[0, 0]), float(world_m[0, 1]), float(world_m[0, 2]), float(world_m[0, 3])
            m10, m11, m12, ty = float(world_m[1, 0]), float(world_m[1, 1]), float(world_m[1, 2]), float(world_m[1, 3])
            m20, m21, m22, tz = float(world_m[2, 0]), float(world_m[2, 1]), float(world_m[2, 2]), float(world_m[2, 3])
            c00, c01, c02 = float(cof[0, 0]), float(cof[0, 1]), float(cof[0, 2])
            c10, c11, c12 = float(cof[1, 0]), float(cof[1, 1]), float(cof[1, 2])
            c20, c21, c22 = float(cof[2, 0]), float(cof[2, 1]), float(cof[2, 2])

            node_offset = len(nodes)
            fallback_mat = inherited_mat or ""

            for rec in local.faces:
                cx, cy, cz = rec.centroid
                w_centroid = (
                    _clean_float((m00 * cx + m01 * cy + m02 * cz + tx) * scale),
                    _clean_float((m10 * cx + m11 * cy + m12 * cz + ty) * scale),
                    _clean_float((m20 * cx + m21 * cy + m22 * cz + tz) * scale),
                )
                ax, ay, az = rec.net_area_vec
                wax = c00 * ax + c01 * ay + c02 * az
                way = c10 * ax + c11 * ay + c12 * az
                waz = c20 * ax + c21 * ay + c22 * az
                w_area = math.sqrt(wax * wax + way * way + waz * waz) * scale_sq

                unit_n = _transform_local_normal(rec.local_normal, normal_mat)
                eff_mat = rec.own_mat if rec.own_mat is not None else fallback_mat
                eff_bmat = rec.own_bmat if rec.own_bmat is not None else fallback_mat
                eff_tag = rec.own_tag if rec.own_tag else inherited_tag

                nodes.append(
                    FaceNode(
                        index=len(nodes),
                        face_id=rec.face_id,
                        definition=def_label,
                        instance_path=inst_path,
                        material=eff_mat,
                        back_material=eff_bmat,
                        tag=eff_tag,
                        centroid=w_centroid,
                        normal=unit_n,
                        area=_clean_float(w_area),
                        vertex_count=rec.vertex_count,
                        hole_count=rec.hole_count,
                    )
                )

            for lnk in local.links:
                dx, dy, dz = lnk.delta
                ex = (m00 * dx + m01 * dy + m02 * dz) * scale
                ey = (m10 * dx + m11 * dy + m12 * dz) * scale
                ez = (m20 * dx + m21 * dy + m22 * dz) * scale
                edge_len = math.sqrt(ex * ex + ey * ey + ez * ez)
                u = node_offset + lnk.u
                v = node_offset + lnk.v
                nu = nodes[u].normal
                nv = nodes[v].normal
                dot = max(-1.0, min(1.0, nu[0] * nv[0] + nu[1] * nv[1] + nu[2] * nv[2]))
                ang_rad = math.acos(dot)
                edges_out.append(
                    FaceEdge(
                        source=u,
                        target=v,
                        edge_id=lnk.edge_id,
                        angle_rad=_clean_float(ang_rad),
                        angle_deg=_clean_float(math.degrees(ang_rad)),
                        soft=lnk.soft,
                        smooth=lnk.smooth,
                        hidden=lnk.hidden,
                        length=_clean_float(edge_len),
                    )
                )

        # Recurse into child instances deterministically
        for idx, inst in enumerate(defn.instances):
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None or inst.ref_idx in ancestors:
                continue
            child_def = model.definitions.get(inst.ref_idx)
            if child_def is None:
                continue
            child_label = _def_label(model, child_def, inst.ref_idx)
            seg = inst.name if inst.name else f"{child_label}#{idx}"
            child_path = seg if inst_path == "ROOT" else f"{inst_path}/{seg}"
            child_m = world_m @ _normalize_matrix_4x4(inst.matrix)
            inst_tag = _explicit_tag(inst.layer)
            child_tag = inst_tag if inst_tag else inherited_tag
            own_mat = _material_name(model, inst.material_id)
            child_mat = own_mat if own_mat is not None else inherited_mat

            ancestors.add(inst.ref_idx)
            _walk(inst.ref_idx, child_def, child_label, child_path, child_m, child_tag, child_mat, ancestors)
            ancestors.discard(inst.ref_idx)

    _walk("ROOT", model.root, "ROOT", "ROOT", _IDENTITY_4X4, "Layer0", None, set())
    return FaceGraph(units=units, include_hidden=include_hidden, nodes=nodes, edges=edges_out)
