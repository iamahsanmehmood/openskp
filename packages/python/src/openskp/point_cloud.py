"""Seeded, area-weighted labelled point cloud sampling for SketchUp models (#731).

Samples points uniformly by world-space surface area across all placed faces
(supporting concave polygons, faces with holes, overlapping holes, nested
non-uniform/mirrored/sheared components, and deeply instanced DAGs), carrying
each point's 3-D position, unit surface normal, owning face index (aligned
1-to-1 with :func:`openskp.build_face_graph`), and semantic labels (definition,
material, and tag).

Sampling is 100% deterministic for a given ``seed`` and scales with the
definition DAG rather than expanded placement count.
"""

from __future__ import annotations

import io
import math
import pathlib
import zipfile
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

import numpy as np

from . import _core
from ._face_groups import reconstruct_loop_vertices
from .errors import SkpParseError
from .face_graph import (
    _IDENTITY_4X4,
    SkpInput,
    _clean_float,
    _def_label,
    _explicit_tag,
    _iter_valid_faces,
    _load_model,
    _local_unit_normal,
    _material_name,
    _normal_transform,
    _normalize_matrix_4x4,
    _polygon_area_vec_and_centroid,
    _unit_scale,
)
from .model import Definition, SkpModel
from .quantities import (
    _ShapeKey,
    _SymMat3,
    _compose_metric,
    _linear3x3,
    _sym_cofactor,
)

_FIXED_ZIP_DATETIME: Tuple[int, int, int, int, int, int] = (2020, 1, 1, 0, 0, 0)
_MAX_DAG_STATES: int = 500_000
_INT32_MAX: int = (1 << 31) - 1
_EMPTY_FROZEN: FrozenSet[int] = frozenset()


@dataclass(frozen=True)
class LabelledPointCloud:
    """Deterministic area-weighted point cloud with per-point semantic face labels.

    Attributes:
        points: ``(N, 3)`` ``float32`` world-space point coordinates (Z-up).
        normals: ``(N, 3)`` ``float32`` unit surface normals at each point.
        face_indices: ``(N,)`` ``int32`` (or ``int64`` if a model exceeds
            ``2**31 - 1`` placed faces) owning face index matching
            :func:`openskp.build_face_graph` node indices.
        definition_ids: ``(N,)`` ``int32`` index into :attr:`definitions`.
        material_ids: ``(N,)`` ``int32`` index into :attr:`materials`, or
            ``-1`` when the face is unpainted.
        tag_ids: ``(N,)`` ``int32`` index into :attr:`tags`.
        definitions: Sorted tuple of distinct definition labels.
        materials: Sorted tuple of distinct material labels.
        tags: Sorted tuple of distinct tag labels.
        units: Coordinate unit (``"m"`` or ``"in"``).
        seed: Random seed used for sampling.
        total_surface_area: Total world-space triangulated surface area sampled.
    """

    points: np.ndarray
    normals: np.ndarray
    face_indices: np.ndarray
    definition_ids: np.ndarray
    material_ids: np.ndarray
    tag_ids: np.ndarray
    definitions: Tuple[str, ...]
    materials: Tuple[str, ...]
    tags: Tuple[str, ...]
    units: str
    seed: int
    total_surface_area: float

    @property
    def num_points(self) -> int:
        return int(self.points.shape[0])

    @property
    def definition_labels(self) -> List[str]:
        return [self.definitions[int(i)] for i in self.definition_ids]

    @property
    def material_labels(self) -> List[str]:
        return [self.materials[int(i)] if int(i) >= 0 else "" for i in self.material_ids]

    @property
    def tag_labels(self) -> List[str]:
        return [self.tags[int(i)] for i in self.tag_ids]

    def to_arrays(self) -> Dict[str, np.ndarray]:
        """Return pickle-free NumPy arrays ready for ML loaders or ``np.savez``."""
        return {
            "points": self.points,
            "normals": self.normals,
            "face_indices": self.face_indices,
            "definition_ids": self.definition_ids,
            "material_ids": self.material_ids,
            "tag_ids": self.tag_ids,
        }

    def save_npz(self, path: str | pathlib.Path) -> pathlib.Path:
        """Write a deterministic, pickle-free ``.npz`` archive with fixed ZIP headers."""
        out = pathlib.Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        arrays = self.to_arrays()
        with zipfile.ZipFile(out, mode="w") as zf:
            for key in sorted(arrays):
                buf = io.BytesIO()
                np.lib.format.write_array(buf, arrays[key], version=(1, 0), allow_pickle=False)
                zinfo = zipfile.ZipInfo(filename=f"{key}.npy", date_time=_FIXED_ZIP_DATETIME)
                zinfo.compress_type = zipfile.ZIP_DEFLATED
                zinfo.external_attr = 0o600 << 16
                zf.writestr(zinfo, buf.getvalue(), compress_type=zipfile.ZIP_DEFLATED)
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "seed": self.seed,
            "num_points": self.num_points,
            "total_surface_area": _clean_float(self.total_surface_area),
            "definitions": list(self.definitions),
            "materials": list(self.materials),
            "tags": list(self.tags),
            "points": self.points.tolist(),
            "normals": self.normals.tolist(),
            "face_indices": self.face_indices.tolist(),
            "definition_ids": self.definition_ids.tolist(),
            "material_ids": self.material_ids.tolist(),
            "tag_ids": self.tag_ids.tolist(),
        }


def _empty_cloud(
    units: str,
    seed: int,
    total_area: float = 0.0,
    *,
    points_dtype: Any = np.float32,
) -> LabelledPointCloud:
    return LabelledPointCloud(
        points=np.zeros((0, 3), dtype=points_dtype),
        normals=np.zeros((0, 3), dtype=np.float32),
        face_indices=np.zeros((0,), dtype=np.int32),
        definition_ids=np.zeros((0,), dtype=np.int32),
        material_ids=np.zeros((0,), dtype=np.int32),
        tag_ids=np.zeros((0,), dtype=np.int32),
        definitions=(),
        materials=(),
        tags=(),
        units=units,
        seed=seed,
        total_surface_area=_clean_float(total_area),
    )


# ── Cached local triangulation & DAG sampling helpers ─────────────────────


@dataclass
class _LocalDefTris:
    """Cached local-space triangulation (inches) and per-face metadata for one definition."""

    face_count: int
    v0: np.ndarray
    v1: np.ndarray
    v2: np.ndarray
    tri_area_vec: np.ndarray
    tri_cdf_uniform: np.ndarray
    tri_face_idx: np.ndarray
    face_normals: np.ndarray
    face_own_mat: Tuple[Optional[str], ...]
    face_own_tag: Tuple[str, ...]
    own_area_uniform: float
    face_own_mat_ids: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.int32))
    face_own_tag_ids: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.int32))
    _nu_cache: Dict[_ShapeKey, Tuple[float, np.ndarray, np.ndarray]] = field(default_factory=dict)

    def own_area_and_cdf(
        self,
        shape_key: _ShapeKey,
        hat_g: Optional[_SymMat3],
    ) -> Tuple[float, Optional[np.ndarray], np.ndarray]:
        """Return ``(area_sq_in, pos_tri_map_or_None, strictly_increasing_cdf)``."""
        if shape_key is None or hat_g is None:
            return self.own_area_uniform, None, self.tri_cdf_uniform
        cached = self._nu_cache.get(shape_key)
        if cached is not None:
            return cached
        if self.tri_area_vec.shape[0] == 0:
            empty_idx = np.zeros((0,), dtype=np.intp)
            empty_cdf = np.zeros((0,), dtype=np.float64)
            res = (0.0, empty_idx, empty_cdf)
            self._nu_cache[shape_key] = res
            return res

        c00, c01, c02, c11, c12, c22 = _sym_cofactor(hat_g)
        vx = self.tri_area_vec[:, 0]
        vy = self.tri_area_vec[:, 1]
        vz = self.tri_area_vec[:, 2]
        quad = (
            c00 * vx * vx
            + c11 * vy * vy
            + c22 * vz * vz
            + 2.0 * (c01 * vx * vy + c02 * vx * vz + c12 * vy * vz)
        )
        areas = np.sqrt(np.maximum(0.0, quad))
        pos_mask = np.isfinite(areas) & (areas > 1e-18)
        pos_idx = np.flatnonzero(pos_mask)
        if pos_idx.size == 0:
            res = (0.0, pos_idx, np.zeros((0,), dtype=np.float64))
        else:
            cdf = np.cumsum(areas[pos_idx])
            res = (float(cdf[-1]), pos_idx, cdf)
        self._nu_cache[shape_key] = res
        return res


def _triangulate_definition_local(
    defn: Definition,
    model: SkpModel,
    *,
    include_hidden: bool,
) -> _LocalDefTris:
    """Triangulate every active face of *defn* once in local space (inches)."""
    verts_map = {vid: (float(v.x), float(v.y), float(v.z)) for vid, v in defn.vertices.items()}
    edges_map = {eid: (e.v1_id, e.v2_id) for eid, e in defn.edges.items()}

    face_normals: List[Tuple[float, float, float]] = []
    face_own_mat: List[Optional[str]] = []
    face_own_tag: List[str] = []

    tri_v0: List[Tuple[float, float, float]] = []
    tri_v1: List[Tuple[float, float, float]] = []
    tri_v2: List[Tuple[float, float, float]] = []
    tri_area_vec: List[Tuple[float, float, float]] = []
    tri_areas: List[float] = []
    tri_face_idx: List[int] = []

    for _fid, face, outer_pts in _iter_valid_faces(defn, include_hidden):
        outer_vec, _ = _polygon_area_vec_and_centroid(outer_pts)
        local_n = _local_unit_normal(face, outer_vec)

        local_face_idx = len(face_normals)
        face_normals.append(local_n)
        face_own_mat.append(_material_name(model, face.material_id))
        face_own_tag.append(_explicit_tag(face.layer_name))

        loops_vids: List[List[int]] = []
        for loop in face.loops:
            lv = reconstruct_loop_vertices(loop, edges_map)
            if lv:
                loops_vids.append(lv)
        if not loops_vids:
            continue

        # Faces with 2+ holes may invoke _merge_overlapping_hole_loops, which
        # inserts synthetic negative vertex IDs into the passed dict. Isolate a
        # shallow copy per multi-hole face so synthetic vertices are preserved
        # and never collide across faces.
        face_verts = dict(verts_map) if len(loops_vids) > 2 else verts_map
        fn = face.normal if face.normal is not None else local_n
        raw_tris = _core.triangulate_face_3d(face_verts, loops_vids, fn)
        for tri in raw_tris:
            if len(tri) < 3:
                continue
            p0 = face_verts.get(tri[0])
            p1 = face_verts.get(tri[1])
            p2 = face_verts.get(tri[2])
            if p0 is None or p1 is None or p2 is None:
                continue
            ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
            cx = 0.5 * (uy * vz - uz * vy)
            cy = 0.5 * (uz * vx - ux * vz)
            cz = 0.5 * (ux * vy - uy * vx)
            area = math.sqrt(cx * cx + cy * cy + cz * cz)
            if area <= 1e-18 or not math.isfinite(area):
                continue
            tri_v0.append(p0)
            tri_v1.append(p1)
            tri_v2.append(p2)
            tri_area_vec.append((cx, cy, cz))
            tri_areas.append(area)
            tri_face_idx.append(local_face_idx)

    if tri_areas:
        v0_arr = np.asarray(tri_v0, dtype=np.float64)
        v1_arr = np.asarray(tri_v1, dtype=np.float64)
        v2_arr = np.asarray(tri_v2, dtype=np.float64)
        avec_arr = np.asarray(tri_area_vec, dtype=np.float64)
        cdf_arr = np.cumsum(np.asarray(tri_areas, dtype=np.float64))
        tfi_arr = np.asarray(tri_face_idx, dtype=np.int32)
        own_area = float(cdf_arr[-1])
    else:
        v0_arr = np.zeros((0, 3), dtype=np.float64)
        v1_arr = np.zeros((0, 3), dtype=np.float64)
        v2_arr = np.zeros((0, 3), dtype=np.float64)
        avec_arr = np.zeros((0, 3), dtype=np.float64)
        cdf_arr = np.zeros((0,), dtype=np.float64)
        tfi_arr = np.zeros((0,), dtype=np.int32)
        own_area = 0.0

    fnorm_arr = (
        np.asarray(face_normals, dtype=np.float64)
        if face_normals
        else np.zeros((0, 3), dtype=np.float64)
    )

    return _LocalDefTris(
        face_count=len(face_normals),
        v0=v0_arr,
        v1=v1_arr,
        v2=v2_arr,
        tri_area_vec=avec_arr,
        tri_cdf_uniform=cdf_arr,
        tri_face_idx=tfi_arr,
        face_normals=fnorm_arr,
        face_own_mat=tuple(face_own_mat),
        face_own_tag=tuple(face_own_tag),
        own_area_uniform=own_area,
    )


@dataclass(frozen=True)
class _DagBranch:
    """One strictly positive-area sampling branch (own faces or one child placement)."""

    start: float
    area: float
    face_offset: int
    is_own: bool
    child_ref: Optional[int] = None
    child_shape: _ShapeKey = None
    child_hat_g: Optional[_SymMat3] = None
    child_node: Optional[_DagNode] = None
    inst_m: Optional[np.ndarray] = None
    inst_tag: str = ""
    inst_mat: Optional[str] = None


@dataclass(frozen=True)
class _DagNode:
    """Memoized subtree area, face count, and positive-area branches for ``(def_key, shape_key)``."""

    total_area: float
    total_faces: int
    branches: Tuple[_DagBranch, ...]
    branch_cum: np.ndarray


def _collect_reachable_vocabularies(
    model: SkpModel,
    local_cache: Dict[Any, _LocalDefTris],
    *,
    include_hidden: bool,
) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
    """Compute exact sorted ``(definitions, materials, tags)`` across reachable placed faces."""
    defs_set: set[str] = set()
    mats_set: set[str] = set()
    tags_set: set[str] = set()

    def _get_defn(def_key: Any) -> Definition:
        return model.root if def_key == "ROOT" else model.definitions[def_key]

    # Propagate reachable inherited materials per definition (deduplicated -> O(|I| * |M|))
    seen_mat: set[Tuple[Any, Optional[str]]] = {("ROOT", None)}
    q_mat: deque[Tuple[Any, Optional[str]]] = deque([("ROOT", None)])
    while q_mat:
        dkey, inh_mat = q_mat.popleft()
        defn = _get_defn(dkey)
        local = local_cache.get(dkey)
        if local is not None and local.face_count > 0:
            defs_set.add(_def_label(model, defn, dkey))
            for own_m in local.face_own_mat:
                eff_m = own_m if own_m is not None else (inh_mat or "")
                if eff_m:
                    mats_set.add(eff_m)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None or inst.ref_idx not in model.definitions:
                continue
            own_im = _material_name(model, inst.material_id)
            child_m = own_im if own_im is not None else inh_mat
            st = (inst.ref_idx, child_m)
            if st not in seen_mat:
                seen_mat.add(st)
                q_mat.append(st)

    # Propagate reachable inherited tags per definition (deduplicated -> O(|I| * |T|))
    seen_tag: set[Tuple[Any, str]] = {("ROOT", "Layer0")}
    q_tag: deque[Tuple[Any, str]] = deque([("ROOT", "Layer0")])
    while q_tag:
        dkey, inh_tag = q_tag.popleft()
        defn = _get_defn(dkey)
        local = local_cache.get(dkey)
        if local is not None and local.face_count > 0:
            for own_t in local.face_own_tag:
                tags_set.add(own_t if own_t else inh_tag)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None or inst.ref_idx not in model.definitions:
                continue
            inst_t = _explicit_tag(inst.layer)
            child_t = inst_t if inst_t else inh_tag
            st_t = (inst.ref_idx, child_t)
            if st_t not in seen_tag:
                seen_tag.add(st_t)
                q_tag.append(st_t)

    return tuple(sorted(defs_set)), tuple(sorted(mats_set)), tuple(sorted(tags_set))


def sample_point_cloud(
    src: SkpInput,
    num_points: int = 1024,
    *,
    seed: int = 0,
    include_hidden: bool = False,
    units: str = "m",
) -> LabelledPointCloud:
    """Sample a seeded, area-weighted labelled point cloud from a SketchUp model.

    Each placed face is triangulated (preserving holes, overlapping holes, and
    concave outlines), transformed to world space (Z-up), and sampled with
    probability strictly proportional to world-space surface area using Osada's
    uniform barycentric parameterization. Every sampled point carries its
    owning face's definition, material, and tag labels, plus the face index
    aligned 1-to-1 with :func:`openskp.build_face_graph`.

    Sampling runs directly over the component definition DAG (triangulating
    each definition once and splitting batches top-down by subtree surface
    area), so deeply nested repeating assemblies stay fast without expanding
    every placement path.

    Args:
        src: Input ``.skp`` file path, :class:`SkpFile`, or :class:`SkpModel`.
        num_points: Number of surface points to sample (``>= 0``).
        seed: Integer random seed for deterministic sampling (default ``0``).
        include_hidden: When ``True``, include hidden faces and placements
            (default ``False``).
        units: Output length unit — ``"m"`` (metres, default) or ``"in"``
            (SketchUp native inches).

    Returns:
        A deterministic :class:`LabelledPointCloud`.
    """
    return _sample_point_cloud_impl(
        src,
        num_points=num_points,
        seed=seed,
        include_hidden=include_hidden,
        units=units,
        points_dtype=np.float32,
    )


def _sample_point_cloud_impl(
    src: SkpInput,
    num_points: int = 1024,
    *,
    seed: int = 0,
    include_hidden: bool = False,
    units: str = "m",
    points_dtype: Any = np.float32,
    points_only: bool = False,
) -> LabelledPointCloud:
    if num_points < 0:
        raise ValueError(f"num_points must be non-negative, got {num_points!r}")
    scale = _unit_scale(units)
    model = _load_model(src)

    if num_points == 0:
        return _empty_cloud(units, int(seed), points_dtype=points_dtype)

    local_cache: Dict[Any, _LocalDefTris] = {}
    dp_cache: Dict[Tuple[Any, _ShapeKey], _DagNode] = {}
    cyc_dp_cache: Dict[
        Tuple[Any, _ShapeKey], List[Tuple[_DagNode, FrozenSet[int], FrozenSet[int]]]
    ] = {}
    inst_mats_cache: Dict[int, Tuple[Tuple[float, ...], np.ndarray]] = {}

    def _get_local(def_key: Any, defn: Definition) -> _LocalDefTris:
        cached = local_cache.get(def_key)
        if cached is None:
            cached = _triangulate_definition_local(defn, model, include_hidden=include_hidden)
            local_cache[def_key] = cached
        return cached

    # Prune empty/hidden-only subtrees in O(|defs| + |insts|) before building the DP
    # so neither acyclic nor cyclic empty doubling chains are walked.
    parents_map: Dict[Any, List[Any]] = defaultdict(list)
    reachable_defs: set[Any] = {"ROOT"}
    fwd_q: deque[Any] = deque(["ROOT"])
    while fwd_q:
        u = fwd_q.popleft()
        defn_u = model.root if u == "ROOT" else model.definitions[u]
        for inst in defn_u.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions:
                continue
            parents_map[ref].append(u)
            if ref not in reachable_defs:
                reachable_defs.add(ref)
                fwd_q.append(ref)

    has_faces: set[Any] = set()
    back_q: deque[Any] = deque()
    for u in reachable_defs:
        defn_u = model.root if u == "ROOT" else model.definitions[u]
        if _get_local(u, defn_u).face_count > 0:
            has_faces.add(u)
            back_q.append(u)
    while back_q:
        child_u = back_q.popleft()
        for parent_u in parents_map.get(child_u, ()):
            if parent_u not in has_faces:
                has_faces.add(parent_u)
                back_q.append(parent_u)

    if "ROOT" not in has_faces:
        return _empty_cloud(units, int(seed), points_dtype=points_dtype)

    def _get_inst_matrices(inst_obj_id: int, raw: Any) -> Tuple[Tuple[float, ...], np.ndarray]:
        cached = inst_mats_cache.get(inst_obj_id)
        if cached is None:
            cached = (_linear3x3(raw), _normalize_matrix_4x4(raw))
            inst_mats_cache[inst_obj_id] = cached
        return cached

    dp_visits = 0

    def _build_dp(
        def_key: Any,
        defn: Definition,
        shape_key: _ShapeKey,
        hat_g: Optional[_SymMat3],
        ancestors: set[int],
    ) -> Tuple[_DagNode, FrozenSet[int], FrozenSet[int], bool]:
        nonlocal dp_visits
        cache_key = (def_key, shape_key)
        cached = dp_cache.get(cache_key)
        if cached is not None:
            return cached, _EMPTY_FROZEN, _EMPTY_FROZEN, False
        for c_node, c_blocked, c_visited in cyc_dp_cache.get(cache_key, ()):
            if c_blocked <= ancestors and c_visited.isdisjoint(ancestors):
                return c_node, c_blocked, c_visited, True
        dp_visits += 1
        if len(dp_cache) >= _MAX_DAG_STATES or dp_visits > _MAX_DAG_STATES:
            raise SkpParseError(
                f"Point-cloud DAG transform state count exceeds {_MAX_DAG_STATES:,}",
                stage="sample_point_cloud",
            )

        local = _get_local(def_key, defn)
        own_area, _, _ = local.own_area_and_cdf(shape_key, hat_g)

        branches: List[_DagBranch] = []
        cum_list: List[float] = []
        running_area = 0.0
        if own_area > 0.0 and math.isfinite(own_area):
            branches.append(
                _DagBranch(
                    start=0.0,
                    area=own_area,
                    face_offset=0,
                    is_own=True,
                )
            )
            running_area += own_area
            cum_list.append(running_area)

        running_faces = local.face_count
        blocked: set[int] = set()
        desc_visited: set[int] = set()
        any_blocked = False

        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in has_faces:
                continue
            if ref in ancestors:
                blocked.add(ref)
                any_blocked = True
                continue
            child_def = model.definitions.get(ref)
            if child_def is None:
                continue

            lin, mat4 = _get_inst_matrices(id(inst), inst.matrix)
            sigma, child_shape, child_hat_g = _compose_metric(shape_key, hat_g, lin)

            ancestors.add(ref)
            child_node, child_b, child_v, child_any = _build_dp(
                ref, child_def, child_shape, child_hat_g, ancestors
            )
            ancestors.discard(ref)
            blocked.update(child_b)
            desc_visited.add(ref)
            desc_visited.update(child_v)
            if child_any:
                any_blocked = True

            child_area = (sigma * sigma) * child_node.total_area
            if child_area > 0.0 and math.isfinite(child_area):
                branches.append(
                    _DagBranch(
                        start=running_area,
                        area=child_area,
                        face_offset=running_faces,
                        is_own=False,
                        child_ref=ref,
                        child_shape=child_shape,
                        child_hat_g=child_hat_g,
                        child_node=child_node,
                        inst_m=mat4,
                        inst_tag=_explicit_tag(inst.layer),
                        inst_mat=_material_name(model, inst.material_id),
                    )
                )
                running_area += child_area
                cum_list.append(running_area)

            running_faces += child_node.total_faces

        node = _DagNode(
            total_area=running_area,
            total_faces=running_faces,
            branches=tuple(branches),
            branch_cum=np.asarray(cum_list, dtype=np.float64),
        )
        if isinstance(def_key, int):
            blocked.discard(def_key)
        if not any_blocked:
            dp_cache[cache_key] = node
            return node, _EMPTY_FROZEN, _EMPTY_FROZEN, False
        res_blocked = frozenset(blocked)
        res_desc = frozenset(desc_visited)
        bucket = cyc_dp_cache.setdefault(cache_key, [])
        if len(bucket) < 4:
            bucket.append((node, res_blocked, res_desc))
        return node, res_blocked, res_desc, True

    root_node, _, _, _ = _build_dp("ROOT", model.root, None, None, set())
    total_area_sq_in = root_node.total_area
    total_area_world = total_area_sq_in * (scale * scale)
    if total_area_sq_in <= 0.0 or not math.isfinite(total_area_world):
        return _empty_cloud(units, int(seed), points_dtype=points_dtype)

    if points_only:
        defs_vocab: Tuple[str, ...] = ()
        mats_vocab: Tuple[str, ...] = ()
        tags_vocab: Tuple[str, ...] = ()
        def_to_i: Dict[str, int] = {}
        mat_to_i: Dict[str, int] = {}
        tag_to_i: Dict[str, int] = {}
    else:
        defs_vocab, mats_vocab, tags_vocab = _collect_reachable_vocabularies(
            model, local_cache, include_hidden=include_hidden
        )
        def_to_i = {d: i for i, d in enumerate(defs_vocab)}
        mat_to_i = {m: i for i, m in enumerate(mats_vocab)}
        tag_to_i = {t: i for i, t in enumerate(tags_vocab)}

        for local in local_cache.values():
            if local.face_count > 0:
                local.face_own_mat_ids = np.array(
                    [mat_to_i[m] if m is not None else -2 for m in local.face_own_mat],
                    dtype=np.int32,
                )
                local.face_own_tag_ids = np.array(
                    [tag_to_i[t] if t else -1 for t in local.face_own_tag],
                    dtype=np.int32,
                )

    rng = np.random.default_rng(int(seed))
    u_global = rng.random(num_points) * total_area_sq_in
    r1 = np.sqrt(rng.random(num_points))
    r2 = rng.random(num_points)

    order = np.argsort(u_global, kind="mergesort")
    u_sorted = u_global[order]

    face_idx_dtype = np.int32 if root_node.total_faces <= _INT32_MAX else np.int64
    out_points = np.zeros((num_points, 3), dtype=points_dtype)
    if points_only:
        out_normals = np.zeros((0, 3), dtype=np.float32)
        out_face_indices = np.zeros((0,), dtype=face_idx_dtype)
        out_def_ids = np.zeros((0,), dtype=np.int32)
        out_mat_ids = np.zeros((0,), dtype=np.int32)
        out_tag_ids = np.zeros((0,), dtype=np.int32)
    else:
        out_normals = np.zeros((num_points, 3), dtype=np.float32)
        out_face_indices = np.zeros((num_points,), dtype=face_idx_dtype)
        out_def_ids = np.zeros((num_points,), dtype=np.int32)
        out_mat_ids = np.zeros((num_points,), dtype=np.int32)
        out_tag_ids = np.zeros((num_points,), dtype=np.int32)

    def _sample_subtree(
        def_key: Any,
        defn: Definition,
        shape_key: _ShapeKey,
        hat_g: Optional[_SymMat3],
        dp_node: _DagNode,
        world_m: np.ndarray,
        face_offset: int,
        inherited_tag: str,
        inherited_mat: Optional[str],
        orig_indices: np.ndarray,
        u_vals: np.ndarray,
    ) -> None:
        branches = dp_node.branches
        n_branches = len(branches)
        if n_branches == 0 or orig_indices.size == 0:
            return
        splits = (
            np.searchsorted(u_vals, dp_node.branch_cum[:-1], side="left")
            if n_branches > 1
            else None
        )

        for b_idx, branch in enumerate(branches):
            lo = 0 if b_idx == 0 else int(splits[b_idx - 1])  # type: ignore[index]
            hi = int(orig_indices.size) if b_idx == n_branches - 1 else int(splits[b_idx])  # type: ignore[index]
            if lo >= hi:
                continue

            sub_orig = orig_indices[lo:hi]
            sub_u = u_vals[lo:hi]

            if branch.is_own:
                local = local_cache[def_key]
                _, pos_map, tri_cdf = local.own_area_and_cdf(shape_key, hat_g)
                raw_idx = np.searchsorted(tri_cdf, sub_u, side="right")
                np.clip(raw_idx, 0, tri_cdf.size - 1, out=raw_idx)
                tri_idx = pos_map[raw_idx] if pos_map is not None else raw_idx

                s_r1 = r1[sub_orig]
                s_r2 = r2[sub_orig]
                w0 = (1.0 - s_r1)[:, None]
                w1 = (s_r1 * (1.0 - s_r2))[:, None]
                w2 = (s_r1 * s_r2)[:, None]

                p_loc = w0 * local.v0[tri_idx] + w1 * local.v1[tri_idx] + w2 * local.v2[tri_idx]
                p_world = (p_loc @ world_m[:3, :3].T + world_m[:3, 3]) * scale
                out_points[sub_orig] = p_world.astype(points_dtype, copy=False)

                if not points_only:
                    local_f = local.tri_face_idx[tri_idx]
                    normal_mat, _ = _normal_transform(world_m)
                    n_w = local.face_normals[local_f] @ normal_mat.T
                    n_len = np.linalg.norm(n_w, axis=1, keepdims=True)
                    safe = n_len > 1e-12
                    n_w = np.where(
                        safe, n_w / np.where(safe, n_len, 1.0), np.array([0.0, 0.0, 1.0])
                    )
                    out_normals[sub_orig] = n_w.astype(np.float32)

                    out_face_indices[sub_orig] = face_offset + local_f.astype(face_idx_dtype)
                    out_def_ids[sub_orig] = def_to_i[_def_label(model, defn, def_key)]

                    inh_mat_id = mat_to_i[inherited_mat] if inherited_mat else -1
                    raw_m = local.face_own_mat_ids[local_f]
                    out_mat_ids[sub_orig] = np.where(raw_m == -2, inh_mat_id, raw_m)

                    inh_tag_id = tag_to_i.get(inherited_tag, -1)
                    raw_t = local.face_own_tag_ids[local_f]
                    out_tag_ids[sub_orig] = np.where(raw_t == -1, inh_tag_id, raw_t)
            else:
                assert branch.child_ref is not None
                assert branch.child_node is not None
                assert branch.inst_m is not None
                child_total = branch.child_node.total_area
                u_child = (sub_u - branch.start) * (child_total / branch.area)
                np.clip(u_child, 0.0, np.nextafter(child_total, 0.0), out=u_child)
                child_def = model.definitions[branch.child_ref]
                child_m = world_m @ branch.inst_m
                child_tag = branch.inst_tag if branch.inst_tag else inherited_tag
                child_mat = branch.inst_mat if branch.inst_mat is not None else inherited_mat
                _sample_subtree(
                    branch.child_ref,
                    child_def,
                    branch.child_shape,
                    branch.child_hat_g,
                    branch.child_node,
                    child_m,
                    face_offset + branch.face_offset,
                    child_tag,
                    child_mat,
                    sub_orig,
                    u_child,
                )

    _sample_subtree(
        "ROOT",
        model.root,
        None,
        None,
        root_node,
        _IDENTITY_4X4,
        0,
        "Layer0",
        None,
        order,
        u_sorted,
    )

    out_points[out_points == 0.0] = points_dtype(0.0)
    out_normals[out_normals == 0.0] = np.float32(0.0)

    return LabelledPointCloud(
        points=out_points,
        normals=out_normals,
        face_indices=out_face_indices,
        definition_ids=out_def_ids,
        material_ids=out_mat_ids,
        tag_ids=out_tag_ids,
        definitions=defs_vocab,
        materials=mats_vocab,
        tags=tags_vocab,
        units=units,
        seed=int(seed),
        total_surface_area=_clean_float(total_area_world),
    )
