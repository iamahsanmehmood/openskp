"""Quantity takeoff for SketchUp (``.skp``) models (``openskp quantities``).

Computes world-space face areas, solid volumes for closed (manifold) groups
and components, instance counts, and edge lengths grouped by ``tag``,
``component``, or ``material``, with CSV, JSON, and plain-text output.

Key guarantees:

* **No double-counting**: traverses placed instances from ``ROOT`` with
  accumulated 4×4 world transforms, counting each placed face, edge, and solid
  instance once at its true world-space size (including uniform, non-uniform,
  and mirrored scaling).
* **Cross-grouping invariant**: summing ``face_count``, ``face_area_sq_in``,
  ``edge_count``, ``edge_length_in``, ``instance_count``,
  ``solid_instance_count``, ``skipped_non_solid_count``, and
  ``solid_volume_cu_in`` across all rows yields the exact same whole-model
  totals for ``--by component``, ``--by tag``, and ``--by material``.
* **Explicit non-solid reporting**: every placed group or component that is not
  a closed manifold solid is skipped for volume (never guessed) and recorded
  with the exact reason(s) in :attr:`QuantitiesReport.skipped_non_solids` and
  the CSV ``skipped_non_solid_reasons`` column.
"""

from __future__ import annotations

import csv
import io
import math
import pathlib
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import _core
from .model import Definition, Face, SkpFile, SkpModel

SkpInput = Union[str, pathlib.Path, SkpFile, SkpModel]

GROUP_BY_CHOICES: Tuple[str, ...] = ("tag", "component", "material")

INCHES_TO_M: float = 0.0254
SQ_IN_TO_SQ_M: float = INCHES_TO_M * INCHES_TO_M
CU_IN_TO_CU_M: float = INCHES_TO_M * INCHES_TO_M * INCHES_TO_M

_IDENTITY_4X4: Tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

CSV_COLUMNS: Tuple[str, ...] = (
    "group_by",
    "group",
    "instance_count",
    "solid_instance_count",
    "skipped_non_solid_count",
    "face_count",
    "face_area_sq_in",
    "face_area_sq_m",
    "edge_count",
    "edge_length_in",
    "edge_length_m",
    "solid_volume_cu_in",
    "solid_volume_cu_m",
    "skipped_non_solid_reasons",
)


# ── Linear algebra helpers (SketchUp inches, Z-up) ────────────────────────


def _clean_float(val: float) -> float:
    f = float(val)
    if not math.isfinite(f):
        return 0.0
    return 0.0 if f == 0.0 else f


def _escape_control_chars(text: str) -> str:
    """Escape control and line-breaking characters as ``repr`` does, without quotes."""
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or unicodedata.category(ch) in ("Cc", "Zl", "Zp"):
            out.append(repr(ch)[1:-1])
        else:
            out.append(ch)
    return "".join(out)


def _fmt_name(name: str) -> str:
    """Format an entity name for single-line text output with visible edge spaces."""
    escaped = _escape_control_chars(name)
    if escaped and (escaped[0].isspace() or escaped[-1].isspace()):
        return repr(name)
    return escaped


def _normalize_matrix(raw: Sequence[float]) -> Tuple[float, ...]:
    if not raw:
        return _IDENTITY_4X4
    if len(raw) == 16:
        m = [float(v) for v in raw]
        return tuple(
            _clean_float(v)
            for v in (
                m[0], m[4], m[8], m[12],
                m[1], m[5], m[9], m[13],
                m[2], m[6], m[10], m[14],
                0.0, 0.0, 0.0, 1.0,
            )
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
    return tuple(
        _clean_float(v)
        for v in (
            a, b, c, tx,
            d, e, f, ty,
            g, h, i, tz,
            0.0, 0.0, 0.0, 1.0,
        )
    )


def _mul4x4(a: Tuple[float, ...], b: Tuple[float, ...]) -> Tuple[float, ...]:
    out = [0.0] * 16
    for r in range(4):
        r4 = r * 4
        a0, a1, a2, a3 = a[r4], a[r4 + 1], a[r4 + 2], a[r4 + 3]
        for c in range(4):
            out[r4 + c] = a0 * b[c] + a1 * b[4 + c] + a2 * b[8 + c] + a3 * b[12 + c]
    return tuple(out)


def _apply4x4(
    m: Tuple[float, ...], pt: Tuple[float, float, float]
) -> Tuple[float, float, float]:
    x, y, z = pt
    return (
        m[0] * x + m[1] * y + m[2] * z + m[3],
        m[4] * x + m[5] * y + m[6] * z + m[7],
        m[8] * x + m[9] * y + m[10] * z + m[11],
    )


def _det3x3(m: Tuple[float, ...]) -> float:
    return (
        m[0] * (m[5] * m[10] - m[6] * m[9])
        - m[1] * (m[4] * m[10] - m[6] * m[8])
        + m[2] * (m[4] * m[9] - m[5] * m[8])
    )


def _loop_points(
    loop: Sequence[Tuple[int, int]],
    defn: Definition,
    matrix: Optional[Tuple[float, ...]] = None,
) -> List[Tuple[float, float, float]]:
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
        p = (float(v.x), float(v.y), float(v.z))
        if matrix is not None:
            p = _apply4x4(matrix, p)
        if not pts or pts[-1] != p:
            pts.append(p)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def _loop_area_vector(pts: Sequence[Tuple[float, float, float]]) -> Tuple[float, float, float]:
    """Exact oriented 3-D area vector for any simple planar polygon (convex or concave)."""
    n = len(pts)
    if n < 3:
        return (0.0, 0.0, 0.0)
    x0, y0, z0 = pts[0]
    ax = ay = az = 0.0
    for i in range(1, n - 1):
        ux = pts[i][0] - x0
        uy = pts[i][1] - y0
        uz = pts[i][2] - z0
        vx = pts[i + 1][0] - x0
        vy = pts[i + 1][1] - y0
        vz = pts[i + 1][2] - z0
        ax += uy * vz - uz * vy
        ay += uz * vx - ux * vz
        az += ux * vy - uy * vx
    return (0.5 * ax, 0.5 * ay, 0.5 * az)


def _vec_norm(v: Tuple[float, float, float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _face_area_and_vector(
    face: Face,
    defn: Definition,
    matrix: Optional[Tuple[float, ...]] = None,
) -> Tuple[float, Tuple[float, float, float], Optional[Tuple[float, float, float]]]:
    """Return ``(area, oriented_area_vector, anchor_point)`` for a face with holes."""
    if not face.loops:
        return 0.0, (0.0, 0.0, 0.0), None
    outer_pts = _loop_points(face.loops[0], defn, matrix)
    if len(outer_pts) < 3:
        return 0.0, (0.0, 0.0, 0.0), None
    outer_vec = _loop_area_vector(outer_pts)
    outer_area = _vec_norm(outer_vec)
    if outer_area == 0.0:
        return 0.0, (0.0, 0.0, 0.0), outer_pts[0]

    hole_area = 0.0
    for hole_loop in face.loops[1:]:
        h_pts = _loop_points(hole_loop, defn, matrix)
        if len(h_pts) >= 3:
            hole_area += _vec_norm(_loop_area_vector(h_pts))

    net_area = max(0.0, outer_area - hole_area)
    scale = net_area / outer_area
    return (
        net_area,
        (outer_vec[0] * scale, outer_vec[1] * scale, outer_vec[2] * scale),
        outer_pts[0],
    )


# ── Solid classification & exact divergence-theorem volume ────────────────


@dataclass(frozen=True)
class _SolidAnalysis:
    is_solid: bool
    local_volume_cu_in: float
    reasons: Tuple[str, ...]
    face_count: int
    edge_count: int
    open_edge_count: int
    stray_edge_count: int
    non_manifold_edge_count: int
    child_instance_count: int


def _analyze_solid_definition(
    defn: Definition,
    *,
    include_hidden: bool = False,
) -> _SolidAnalysis:
    """Determine if *defn* is a closed manifold solid and compute its local volume.

    Matches SketchUp's solid definition: at least one face, zero nested child
    instances, and every edge referenced by exactly two face loops, forming an
    orientable closed surface.
    """
    active_faces = {
        fid: f
        for fid, f in defn.faces.items()
        if include_hidden or not f.hidden
    }
    active_edges = {
        eid: e
        for eid, e in defn.edges.items()
        if include_hidden or not e.hidden
    }
    active_children = [
        inst
        for inst in defn.instances
        if include_hidden or not inst.hidden
    ]

    face_count = len(active_faces)
    edge_count = len(active_edges)
    child_count = len(active_children)

    # Map edge_id -> list of (face_id, edge_direction_in_loop)
    # where edge_direction is +1 for v1->v2 and -1 for v2->v1.
    edge_uses: Dict[int, List[Tuple[int, int]]] = {eid: [] for eid in active_edges}
    for fid, face in active_faces.items():
        for loop in face.loops:
            for eid, orient in loop:
                if eid in edge_uses:
                    direction = 1 if orient == 1 else -1
                    edge_uses[eid].append((fid, direction))

    open_count = 0
    stray_count = 0
    non_manifold_count = 0
    for uses in edge_uses.values():
        n = len(uses)
        if n == 1:
            open_count += 1
        elif n == 0:
            stray_count += 1
        elif n > 2:
            non_manifold_count += 1

    reasons: List[str] = []
    if face_count == 0:
        reasons.append("no faces")
    if child_count > 0:
        reasons.append(f"contains nested instances ({child_count})")
    if open_count > 0:
        reasons.append(f"open edges ({open_count})")
    if stray_count > 0:
        reasons.append(f"stray edges ({stray_count})")
    if non_manifold_count > 0:
        reasons.append(f"non-manifold edges ({non_manifold_count})")

    if reasons:
        return _SolidAnalysis(
            is_solid=False,
            local_volume_cu_in=0.0,
            reasons=tuple(reasons),
            face_count=face_count,
            edge_count=edge_count,
            open_edge_count=open_count,
            stray_edge_count=stray_count,
            non_manifold_edge_count=non_manifold_count,
            child_instance_count=child_count,
        )

    # Build adjacency across manifold edges and check stored consistency + orientability
    adj: Dict[int, List[Tuple[int, int]]] = {fid: [] for fid in active_faces}
    stored_consistent = True
    for uses in edge_uses.values():
        (f1, d1), (f2, d2) = uses
        if f1 == f2:
            # Self-touching slit edge on the same face
            return _SolidAnalysis(
                is_solid=False,
                local_volume_cu_in=0.0,
                reasons=("self-adjacent face edge",),
                face_count=face_count,
                edge_count=edge_count,
                open_edge_count=open_count,
                stray_edge_count=stray_count,
                non_manifold_edge_count=non_manifold_count,
                child_instance_count=child_count,
            )
        # Adjacent faces sharing an edge are consistently oriented iff d1 == -d2.
        # relative_flip = +1 if they already agree, -1 if one must flip relative to the other.
        rel = 1 if d1 == -d2 else -1
        if rel == -1:
            stored_consistent = False
        adj[f1].append((f2, rel))
        adj[f2].append((f1, rel))

    # BFS orientability check and shell decomposition
    shell_signs: Dict[int, int] = {}
    shells: List[List[int]] = []
    for fid in sorted(active_faces):
        if fid in shell_signs:
            continue
        shell_signs[fid] = 1
        shell_faces = [fid]
        queue: deque[int] = deque([fid])
        while queue:
            cur = queue.popleft()
            cur_sign = shell_signs[cur]
            for nxt, rel in adj[cur]:
                expected = cur_sign * rel
                if nxt not in shell_signs:
                    shell_signs[nxt] = expected
                    shell_faces.append(nxt)
                    queue.append(nxt)
                elif shell_signs[nxt] != expected:
                    return _SolidAnalysis(
                        is_solid=False,
                        local_volume_cu_in=0.0,
                        reasons=("non-orientable surface",),
                        face_count=face_count,
                        edge_count=edge_count,
                        open_edge_count=open_count,
                        stray_edge_count=stray_count,
                        non_manifold_edge_count=non_manifold_count,
                        child_instance_count=child_count,
                    )
        shells.append(shell_faces)

    # Shift coordinates by first vertex for floating-point stability
    first_v = next(iter(defn.vertices.values()), None)
    ox = float(first_v.x) if first_v is not None else 0.0
    oy = float(first_v.y) if first_v is not None else 0.0
    oz = float(first_v.z) if first_v is not None else 0.0

    # Compute exact volume via Divergence Theorem: V = (1/3) * sum((p - o) . A_face)
    if stored_consistent:
        # Preserve SketchUp's stored shell signs so hollow cavities subtract cleanly
        signed_vol = 0.0
        for fid, face in active_faces.items():
            _, avec, anchor = _face_area_and_vector(face, defn)
            if anchor is None:
                continue
            signed_vol += (
                (anchor[0] - ox) * avec[0]
                + (anchor[1] - oy) * avec[1]
                + (anchor[2] - oz) * avec[2]
            ) / 3.0
        total_vol = abs(signed_vol)
    else:
        total_vol = 0.0
        for shell_faces in shells:
            shell_signed = 0.0
            for fid in shell_faces:
                _, avec, anchor = _face_area_and_vector(active_faces[fid], defn)
                if anchor is None:
                    continue
                s = shell_signs[fid]
                shell_signed += s * (
                    (anchor[0] - ox) * avec[0]
                    + (anchor[1] - oy) * avec[1]
                    + (anchor[2] - oz) * avec[2]
                ) / 3.0
            total_vol += abs(shell_signed)

    return _SolidAnalysis(
        is_solid=True,
        local_volume_cu_in=_clean_float(total_vol),
        reasons=(),
        face_count=face_count,
        edge_count=edge_count,
        open_edge_count=0,
        stray_edge_count=0,
        non_manifold_edge_count=0,
        child_instance_count=0,
    )


# ── Public dataclasses ────────────────────────────────────────────────────


@dataclass(frozen=True)
class QuantityRow:
    """Aggregated takeoff quantities for one group (tag, component, or material)."""

    group: str
    instance_count: int
    solid_instance_count: int
    skipped_non_solid_count: int
    face_count: int
    face_area_sq_in: float
    edge_count: int
    edge_length_in: float
    solid_volume_cu_in: float
    skipped_non_solid_reasons: Tuple[str, ...] = ()

    @property
    def face_area_sq_m(self) -> float:
        return _clean_float(self.face_area_sq_in * SQ_IN_TO_SQ_M)

    @property
    def edge_length_m(self) -> float:
        return _clean_float(self.edge_length_in * INCHES_TO_M)

    @property
    def solid_volume_cu_m(self) -> float:
        return _clean_float(self.solid_volume_cu_in * CU_IN_TO_CU_M)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group": self.group,
            "instance_count": self.instance_count,
            "solid_instance_count": self.solid_instance_count,
            "skipped_non_solid_count": self.skipped_non_solid_count,
            "face_count": self.face_count,
            "face_area_sq_in": _clean_float(self.face_area_sq_in),
            "face_area_sq_m": self.face_area_sq_m,
            "edge_count": self.edge_count,
            "edge_length_in": _clean_float(self.edge_length_in),
            "edge_length_m": self.edge_length_m,
            "solid_volume_cu_in": _clean_float(self.solid_volume_cu_in),
            "solid_volume_cu_m": self.solid_volume_cu_m,
            "skipped_non_solid_reasons": list(self.skipped_non_solid_reasons),
        }


@dataclass(frozen=True)
class SkippedNonSolid:
    """Placed group or component whose solid volume was skipped because it is not a closed solid."""

    definition_name: str
    is_group: bool
    instance_count: int
    reasons: Tuple[str, ...]
    face_count: int
    edge_count: int
    open_edge_count: int
    stray_edge_count: int
    non_manifold_edge_count: int
    child_instance_count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "definition_name": self.definition_name,
            "is_group": self.is_group,
            "instance_count": self.instance_count,
            "reasons": list(self.reasons),
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "open_edge_count": self.open_edge_count,
            "stray_edge_count": self.stray_edge_count,
            "non_manifold_edge_count": self.non_manifold_edge_count,
            "child_instance_count": self.child_instance_count,
        }


@dataclass
class QuantitiesReport:
    """Quantity takeoff report grouped by ``tag``, ``component``, or ``material``."""

    input_path: Optional[str]
    version: str
    by: str
    include_hidden: bool
    rows: List[QuantityRow] = field(default_factory=list)
    skipped_non_solids: List[SkippedNonSolid] = field(default_factory=list)
    root_has_loose_geometry: bool = False
    total_instance_count: int = 0
    total_solid_instance_count: int = 0
    total_skipped_non_solid_count: int = 0
    total_face_count: int = 0
    total_face_area_sq_in: float = 0.0
    total_edge_count: int = 0
    total_edge_length_in: float = 0.0
    total_solid_volume_cu_in: float = 0.0

    @property
    def total_face_area_sq_m(self) -> float:
        return _clean_float(self.total_face_area_sq_in * SQ_IN_TO_SQ_M)

    @property
    def total_edge_length_m(self) -> float:
        return _clean_float(self.total_edge_length_in * INCHES_TO_M)

    @property
    def total_solid_volume_cu_m(self) -> float:
        return _clean_float(self.total_solid_volume_cu_in * CU_IN_TO_CU_M)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_path": self.input_path,
            "version": self.version,
            "by": self.by,
            "include_hidden": self.include_hidden,
            "totals": {
                "instance_count": self.total_instance_count,
                "solid_instance_count": self.total_solid_instance_count,
                "skipped_non_solid_count": self.total_skipped_non_solid_count,
                "face_count": self.total_face_count,
                "face_area_sq_in": _clean_float(self.total_face_area_sq_in),
                "face_area_sq_m": self.total_face_area_sq_m,
                "edge_count": self.total_edge_count,
                "edge_length_in": _clean_float(self.total_edge_length_in),
                "edge_length_m": self.total_edge_length_m,
                "solid_volume_cu_in": _clean_float(self.total_solid_volume_cu_in),
                "solid_volume_cu_m": self.total_solid_volume_cu_m,
            },
            "rows": [r.to_dict() for r in self.rows],
            "skipped_non_solids": [s.to_dict() for s in self.skipped_non_solids],
            "root_has_loose_geometry": self.root_has_loose_geometry,
        }

    def to_csv(self) -> str:
        """Render the quantity rows as RFC-4180 CSV with explicit unit columns."""
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for r in self.rows:
            writer.writerow(
                [
                    self.by,
                    r.group,
                    r.instance_count,
                    r.solid_instance_count,
                    r.skipped_non_solid_count,
                    r.face_count,
                    f"{r.face_area_sq_in:.6f}",
                    f"{r.face_area_sq_m:.6f}",
                    r.edge_count,
                    f"{r.edge_length_in:.6f}",
                    f"{r.edge_length_m:.6f}",
                    f"{r.solid_volume_cu_in:.6f}",
                    f"{r.solid_volume_cu_m:.6f}",
                    "; ".join(r.skipped_non_solid_reasons),
                ]
            )
        return buf.getvalue()

    def format_text(self) -> str:
        lines: List[str] = []
        if self.input_path:
            lines.append(f"File: {_escape_control_chars(self.input_path)}")
        lines.append(f"Grouped by: {self.by}")
        lines.append(
            f"Totals: instances={self.total_instance_count} "
            f"(solid={self.total_solid_instance_count}, skipped={self.total_skipped_non_solid_count}), "
            f"faces={self.total_face_count} (area={self.total_face_area_sq_in:.4f} sq in / "
            f"{self.total_face_area_sq_m:.4f} sq m), "
            f"edges={self.total_edge_count} (length={self.total_edge_length_in:.4f} in / "
            f"{self.total_edge_length_m:.4f} m), "
            f"solid_volume={self.total_solid_volume_cu_in:.4f} cu in / "
            f"{self.total_solid_volume_cu_m:.6f} cu m"
        )
        for r in self.rows:
            lines.append(
                f"  {_fmt_name(r.group)}: instances={r.instance_count} (solid={r.solid_instance_count}), "
                f"faces={r.face_count}, area={r.face_area_sq_in:.4f} sq in, "
                f"edges={r.edge_count}, length={r.edge_length_in:.4f} in, "
                f"volume={r.solid_volume_cu_in:.4f} cu in"
            )
        if self.skipped_non_solids:
            lines.append("Skipped non-solid placements (volume excluded):")
            for s in self.skipped_non_solids:
                kind = "group" if s.is_group else "component"
                lines.append(
                    f"  - {_fmt_name(s.definition_name)} ({kind}, x{s.instance_count}): "
                    f"{', '.join(s.reasons)}"
                )
        if self.root_has_loose_geometry:
            lines.append(
                "Note: root loose geometry is included in face area and edge length "
                "but excluded from solid volume (only closed groups and components have solid volume)."
            )
        return "\n".join(lines)


# ── Mutable accumulator ───────────────────────────────────────────────────


@dataclass
class _Bucket:
    instance_count: int = 0
    solid_instance_count: int = 0
    skipped_non_solid_count: int = 0
    face_count: int = 0
    face_area_sq_in: float = 0.0
    edge_count: int = 0
    edge_length_in: float = 0.0
    solid_volume_cu_in: float = 0.0
    skipped_reasons: set[str] = field(default_factory=set)


def _load_model(src: SkpInput) -> Tuple[SkpModel, Optional[str]]:
    if isinstance(src, SkpModel):
        return src, None
    if isinstance(src, SkpFile):
        return src.parse(), str(src.path)
    p = pathlib.Path(src)
    return SkpFile.open(p).parse(), str(p)


def _material_name(model: SkpModel, mat_id: Optional[int]) -> Optional[str]:
    if mat_id is None:
        return None
    mat = model.materials_by_id.get(mat_id)
    return mat.name if mat is not None else None


def _solid_material_group(
    defn: Definition,
    model: SkpModel,
    inherited_material: Optional[str],
    *,
    include_hidden: bool,
) -> str:
    """Resolve the material bucket for a solid instance's volume."""
    mats: set[str] = set()
    for face in defn.faces.values():
        if not include_hidden and face.hidden:
            continue
        own = _material_name(model, face.material_id)
        eff = own if own is not None else (inherited_material or "(unpainted)")
        mats.add(eff)
    if not mats:
        return inherited_material or "(unpainted)"
    if len(mats) == 1:
        return next(iter(mats))
    return "(mixed)"


# ── Public entry point ────────────────────────────────────────────────────


def quantities(
    src: SkpInput,
    *,
    by: str = "component",
    include_hidden: bool = False,
) -> QuantitiesReport:
    """Compute world-space face areas, solid volumes, instance counts, and edge lengths.

    Args:
        src: Input ``.skp`` file path, :class:`SkpFile`, or :class:`SkpModel`.
        by: Grouping key — ``"tag"``, ``"component"``, or ``"material"``.
        include_hidden: When ``True``, include hidden faces, edges, and
            placements (default ``False``, matching SketchUp's visible view).

    Returns:
        A :class:`QuantitiesReport` with :meth:`~QuantitiesReport.to_csv`,
        :meth:`~QuantitiesReport.to_dict`, and :meth:`~QuantitiesReport.format_text`.
    """
    if by not in GROUP_BY_CHOICES:
        raise ValueError(
            f"unsupported grouping {by!r}; expected one of {', '.join(GROUP_BY_CHOICES)}"
        )

    model, input_path = _load_model(src)

    # Pre-analyze each definition once for solid status & local volume
    solid_cache: Dict[int, _SolidAnalysis] = {}
    for did, defn in model.definitions.items():
        solid_cache[did] = _analyze_solid_definition(defn, include_hidden=include_hidden)

    buckets: Dict[str, _Bucket] = defaultdict(_Bucket)
    skipped_counts_by_def: Dict[int, int] = defaultdict(int)
    root_has_loose = False

    def _def_label(defn: Definition, did: int) -> str:
        if defn.name:
            return defn.name
        return f"(group #{did})" if defn.is_group else f"(component #{did})"

    def _accumulate_direct_geometry(
        defn: Definition,
        comp_label: str,
        world_m: Tuple[float, ...],
        inherited_tag: str,
        inherited_mat: Optional[str],
    ) -> None:
        nonlocal root_has_loose
        is_root = defn is model.root

        for face in defn.faces.values():
            if not include_hidden and face.hidden:
                continue
            area, _, _ = _face_area_and_vector(face, defn, world_m)
            if is_root:
                root_has_loose = True
            if by == "component":
                key = comp_label
            elif by == "tag":
                key = face.layer_name if face.layer_name else inherited_tag
            else:
                own_mat = _material_name(model, face.material_id)
                key = own_mat if own_mat is not None else (inherited_mat or "(unpainted)")
            bkt = buckets[key]
            bkt.face_count += 1
            bkt.face_area_sq_in += area

        verts = defn.vertices
        for edge in defn.edges.values():
            if not include_hidden and edge.hidden:
                continue
            v1 = verts.get(edge.v1_id)
            v2 = verts.get(edge.v2_id)
            if v1 is None or v2 is None:
                continue
            p1 = _apply4x4(world_m, (float(v1.x), float(v1.y), float(v1.z)))
            p2 = _apply4x4(world_m, (float(v2.x), float(v2.y), float(v2.z)))
            dx = p2[0] - p1[0]
            dy = p2[1] - p1[1]
            dz = p2[2] - p1[2]
            length = math.sqrt(dx * dx + dy * dy + dz * dz)
            if is_root:
                root_has_loose = True
            if by == "component":
                key = comp_label
            elif by == "tag":
                key = edge.layer_name if edge.layer_name else inherited_tag
            else:
                key = inherited_mat or "(unpainted)"
            bkt = buckets[key]
            bkt.edge_count += 1
            bkt.edge_length_in += length

    def _walk(
        defn: Definition,
        comp_label: str,
        world_m: Tuple[float, ...],
        inherited_tag: str,
        inherited_mat: Optional[str],
        ancestors: set[int],
    ) -> None:
        _accumulate_direct_geometry(defn, comp_label, world_m, inherited_tag, inherited_mat)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None or inst.ref_idx in ancestors:
                continue
            child_def = model.definitions.get(inst.ref_idx)
            if child_def is None:
                continue

            child_m = _mul4x4(world_m, _normalize_matrix(inst.matrix))
            child_tag = inst.layer if inst.layer else inherited_tag
            own_mat = _material_name(model, inst.material_id)
            child_mat = own_mat if own_mat is not None else inherited_mat
            child_label = _def_label(child_def, inst.ref_idx)

            solid_info = solid_cache[inst.ref_idx]
            if by == "component":
                inst_key = child_label
            elif by == "tag":
                inst_key = child_tag
            else:
                if solid_info.is_solid:
                    inst_key = _solid_material_group(
                        child_def, model, child_mat, include_hidden=include_hidden
                    )
                else:
                    inst_key = child_mat or "(unpainted)"

            bkt = buckets[inst_key]
            bkt.instance_count += 1
            if solid_info.is_solid:
                scale_vol = abs(_det3x3(child_m))
                bkt.solid_instance_count += 1
                bkt.solid_volume_cu_in += solid_info.local_volume_cu_in * scale_vol
            else:
                bkt.skipped_non_solid_count += 1
                skipped_counts_by_def[inst.ref_idx] += 1
                reason_tag = f"{child_label}: {', '.join(solid_info.reasons)}"
                bkt.skipped_reasons.add(reason_tag)

            ancestors.add(inst.ref_idx)
            _walk(child_def, child_label, child_m, child_tag, child_mat, ancestors)
            ancestors.discard(inst.ref_idx)

    _walk(model.root, "ROOT", _IDENTITY_4X4, "Layer0", None, set())

    rows: List[QuantityRow] = []
    for key in sorted(buckets):
        bkt = buckets[key]
        rows.append(
            QuantityRow(
                group=key,
                instance_count=bkt.instance_count,
                solid_instance_count=bkt.solid_instance_count,
                skipped_non_solid_count=bkt.skipped_non_solid_count,
                face_count=bkt.face_count,
                face_area_sq_in=_clean_float(bkt.face_area_sq_in),
                edge_count=bkt.edge_count,
                edge_length_in=_clean_float(bkt.edge_length_in),
                solid_volume_cu_in=_clean_float(bkt.solid_volume_cu_in),
                skipped_non_solid_reasons=tuple(sorted(bkt.skipped_reasons)),
            )
        )

    skipped_list: List[SkippedNonSolid] = []
    for did, count in sorted(
        skipped_counts_by_def.items(),
        key=lambda kv: (_def_label(model.definitions[kv[0]], kv[0]), kv[0]),
    ):
        defn = model.definitions[did]
        info = solid_cache[did]
        skipped_list.append(
            SkippedNonSolid(
                definition_name=_def_label(defn, did),
                is_group=bool(defn.is_group),
                instance_count=count,
                reasons=info.reasons,
                face_count=info.face_count,
                edge_count=info.edge_count,
                open_edge_count=info.open_edge_count,
                stray_edge_count=info.stray_edge_count,
                non_manifold_edge_count=info.non_manifold_edge_count,
                child_instance_count=info.child_instance_count,
            )
        )

    return QuantitiesReport(
        input_path=input_path,
        version=model.version.strip("{}"),
        by=by,
        include_hidden=include_hidden,
        rows=rows,
        skipped_non_solids=skipped_list,
        root_has_loose_geometry=root_has_loose,
        total_instance_count=sum(r.instance_count for r in rows),
        total_solid_instance_count=sum(r.solid_instance_count for r in rows),
        total_skipped_non_solid_count=sum(r.skipped_non_solid_count for r in rows),
        total_face_count=sum(r.face_count for r in rows),
        total_face_area_sq_in=_clean_float(sum(r.face_area_sq_in for r in rows)),
        total_edge_count=sum(r.edge_count for r in rows),
        total_edge_length_in=_clean_float(sum(r.edge_length_in for r in rows)),
        total_solid_volume_cu_in=_clean_float(sum(r.solid_volume_cu_in for r in rows)),
    )
