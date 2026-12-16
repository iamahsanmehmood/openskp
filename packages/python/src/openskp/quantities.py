"""Quantity takeoff for SketchUp (``.skp``) models (``openskp quantities``).

Computes world-space face areas, solid volumes for closed (manifold) groups
and components, instance counts, and edge lengths grouped by ``tag``,
``component``, or ``material``, with CSV, JSON, and plain-text output.

Key guarantees:

* **No double-counting & DAG scaling**: caches each definition's local totals
  once and propagates placement multiplicities and metric tensors over the
  definition DAG (merging equal transforms), so deeply nested repeating
  assemblies scale with definition count rather than placement path count.
  Solid volumes scale by ``|det|`` for any transform, uniform scales (with any
  rotation, mirror, or translation) scale area by ``s²`` and length by ``s``,
  and non-uniform scales are evaluated once per distinct transform shape.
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

_IDENTITY_3X3: Tuple[float, ...] = (
    1.0, 0.0, 0.0,
    0.0, 1.0, 0.0,
    0.0, 0.0, 1.0,
)

# Relative tolerance on the trace-normalized metric tensor G / (tr(G)/3) to
# classify a 3x3 linear transform as uniform scale (including rotation/mirror).
_UNIFORM_METRIC_TOL: float = 1e-12

_SymMat3 = Tuple[float, float, float, float, float, float]
_ShapeKey = Optional[_SymMat3]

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


def _linear3x3(raw: Sequence[float]) -> Tuple[float, ...]:
    """Extract the row-major 3x3 linear part of an instance matrix (dropping translation)."""
    if not raw:
        return _IDENTITY_3X3
    if len(raw) == 16:
        m = [float(v) for v in raw]
        return tuple(
            _clean_float(v)
            for v in (
                m[0], m[4], m[8],
                m[1], m[5], m[9],
                m[2], m[6], m[10],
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
    return tuple(_clean_float(v) for v in (a, b, c, d, e, f, g, h, i))


def _det3x3_linear(lin: Tuple[float, ...]) -> float:
    return (
        lin[0] * (lin[4] * lin[8] - lin[5] * lin[7])
        - lin[1] * (lin[3] * lin[8] - lin[5] * lin[6])
        + lin[2] * (lin[3] * lin[7] - lin[4] * lin[6])
    )


def _sym_cofactor(g: _SymMat3) -> _SymMat3:
    """Cofactor matrix of a symmetric 3x3 matrix (also symmetric).

    For any 3x3 linear transform L with metric tensor G = L^T L,
    cof(L)^T cof(L) = cof(G) identically (including singular L), so the world
    area of any planar loop with local oriented area vector ``v`` is
    ``sqrt(v^T cof(G) v)``.
    """
    g00, g01, g02, g11, g12, g22 = g
    return (
        g11 * g22 - g12 * g12,
        g12 * g02 - g01 * g22,
        g01 * g12 - g11 * g02,
        g00 * g22 - g02 * g02,
        g01 * g02 - g00 * g12,
        g00 * g11 - g01 * g01,
    )


def _sym_quad(m: _SymMat3, v: Tuple[float, float, float]) -> float:
    """Evaluate quadratic form ``v^T M v`` for symmetric 3x3 matrix ``m``."""
    m00, m01, m02, m11, m12, m22 = m
    x, y, z = v
    return (
        m00 * x * x
        + m11 * y * y
        + m22 * z * z
        + 2.0 * (m01 * x * y + m02 * x * z + m12 * y * z)
    )


def _compose_metric(
    parent_shape_key: _ShapeKey,
    parent_hat_g: Optional[_SymMat3],
    lin: Tuple[float, ...],
) -> Tuple[float, _ShapeKey, Optional[_SymMat3]]:
    """Pull back a normalized metric tensor across child linear transform ``lin``.

    Given parent metric ``G_p = sigma_p^2 * parent_hat_g`` (where ``None`` denotes
    the identity ``I`` for any uniform scale, rotation, or reflection), computes
    ``G' = lin^T parent_hat_g lin`` and factors it as ``sigma^2 * hat_g'`` with
    ``trace(hat_g') == 3``.

    Returns ``(sigma, shape_key, exact_hat_g)`` where ``shape_key`` and
    ``exact_hat_g`` are ``None`` whenever ``G'`` is isotropic (uniform scale,
    including rotations, reflections, and zero-scale transforms).
    """
    if lin == _IDENTITY_3X3:
        return 1.0, parent_shape_key, parent_hat_g

    a, b, c, d, e, f, g, h, i = lin
    if parent_hat_g is None:
        g00 = a * a + d * d + g * g
        g01 = a * b + d * e + g * h
        g02 = a * c + d * f + g * i
        g11 = b * b + e * e + h * h
        g12 = b * c + e * f + h * i
        g22 = c * c + f * f + i * i
    else:
        p00, p01, p02, p11, p12, p22 = parent_hat_g
        m00 = p00 * a + p01 * d + p02 * g
        m10 = p01 * a + p11 * d + p12 * g
        m20 = p02 * a + p12 * d + p22 * g

        m01 = p00 * b + p01 * e + p02 * h
        m11 = p01 * b + p11 * e + p12 * h
        m21 = p02 * b + p12 * e + p22 * h

        m02 = p00 * c + p01 * f + p02 * i
        m12 = p01 * c + p11 * f + p12 * i
        m22 = p02 * c + p12 * f + p22 * i

        g00 = a * m00 + d * m10 + g * m20
        g01 = a * m01 + d * m11 + g * m21
        g02 = a * m02 + d * m12 + g * m22
        g11 = b * m01 + e * m11 + h * m21
        g12 = b * m02 + e * m12 + h * m22
        g22 = c * m02 + f * m12 + i * m22

    trace = g00 + g11 + g22
    if not math.isfinite(trace) or trace <= 0.0:
        return 0.0, None, None

    sigma_sq = trace / 3.0
    sigma = math.sqrt(sigma_sq)
    inv = 1.0 / sigma_sq
    h00 = g00 * inv
    h01 = g01 * inv
    h02 = g02 * inv
    h11 = g11 * inv
    h12 = g12 * inv
    h22 = g22 * inv

    if (
        abs(h00 - 1.0) <= _UNIFORM_METRIC_TOL
        and abs(h11 - 1.0) <= _UNIFORM_METRIC_TOL
        and abs(h22 - 1.0) <= _UNIFORM_METRIC_TOL
        and abs(h01) <= _UNIFORM_METRIC_TOL
        and abs(h02) <= _UNIFORM_METRIC_TOL
        and abs(h12) <= _UNIFORM_METRIC_TOL
    ):
        return _clean_float(sigma), None, None

    hat_g: _SymMat3 = (
        _clean_float(h00),
        _clean_float(h01),
        _clean_float(h02),
        _clean_float(h11),
        _clean_float(h12),
        _clean_float(h22),
    )
    shape_key: _SymMat3 = (
        _clean_float(round(hat_g[0], 12)),
        _clean_float(round(hat_g[1], 12)),
        _clean_float(round(hat_g[2], 12)),
        _clean_float(round(hat_g[3], 12)),
        _clean_float(round(hat_g[4], 12)),
        _clean_float(round(hat_g[5], 12)),
    )
    return _clean_float(sigma), shape_key, hat_g


def _loop_points(
    loop: Sequence[Tuple[int, int]],
    defn: Definition,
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
) -> Tuple[float, Tuple[float, float, float], Optional[Tuple[float, float, float]]]:
    """Return ``(area, oriented_area_vector, anchor_point)`` for a face with holes."""
    if not face.loops:
        return 0.0, (0.0, 0.0, 0.0), None
    outer_pts = _loop_points(face.loops[0], defn)
    if len(outer_pts) < 3:
        return 0.0, (0.0, 0.0, 0.0), None
    outer_vec = _loop_area_vector(outer_pts)
    outer_area = _vec_norm(outer_vec)
    if outer_area == 0.0:
        return 0.0, (0.0, 0.0, 0.0), outer_pts[0]

    hole_area = 0.0
    for hole_loop in face.loops[1:]:
        h_pts = _loop_points(hole_loop, defn)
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


@dataclass
class _SolidMaterialSummary:
    """Cached face-material distribution for a solid definition."""

    own_mats: frozenset[str]
    has_inherited_face: bool

    def resolve(self, inherited_material: Optional[str]) -> str:
        if not self.own_mats and not self.has_inherited_face:
            return inherited_material or "(unpainted)"
        if not self.has_inherited_face:
            if len(self.own_mats) == 1:
                return next(iter(self.own_mats))
            return "(mixed)"
        eff = inherited_material or "(unpainted)"
        if not self.own_mats:
            return eff
        if len(self.own_mats) == 1 and eff in self.own_mats:
            return eff
        return "(mixed)"


def _summarize_solid_materials(
    defn: Definition,
    model: SkpModel,
    *,
    include_hidden: bool,
) -> _SolidMaterialSummary:
    own_mats: set[str] = set()
    has_inherited = False
    for face in defn.faces.values():
        if not include_hidden and face.hidden:
            continue
        own = _material_name(model, face.material_id)
        if own is None:
            has_inherited = True
        else:
            own_mats.add(own)
    return _SolidMaterialSummary(own_mats=frozenset(own_mats), has_inherited_face=has_inherited)


@dataclass
class _NonUniformVectors:
    """Per-bucket local face area vectors and edge delta vectors (built lazily)."""

    face_groups: Tuple[
        Tuple[
            Optional[str],
            int,
            Tuple[Tuple[Tuple[float, float, float], Tuple[Tuple[float, float, float], ...]], ...],
        ],
        ...,
    ]
    edge_groups: Tuple[Tuple[Optional[str], int, Tuple[Tuple[float, float, float], ...]], ...]


@dataclass
class _DefLocalGeometry:
    """Cached local-space face and edge totals for a single definition."""

    defn: Definition
    has_active_geometry: bool
    uniform_face_groups: Tuple[Tuple[Optional[str], int, float], ...]
    uniform_edge_groups: Tuple[Tuple[Optional[str], int, float], ...]
    _nu_vectors: Optional[_NonUniformVectors] = None
    _nu_cache: Dict[
        _SymMat3,
        Tuple[
            Tuple[Tuple[Optional[str], int, float], ...],
            Tuple[Tuple[Optional[str], int, float], ...],
        ],
    ] = field(default_factory=dict)


def _compute_def_local_geometry(
    defn: Definition,
    model: SkpModel,
    *,
    by: str,
    include_hidden: bool,
) -> _DefLocalGeometry:
    """Compute a definition's local face/edge counts and totals once."""
    face_counts: Dict[Optional[str], int] = defaultdict(int)
    face_areas: Dict[Optional[str], float] = defaultdict(float)
    edge_counts: Dict[Optional[str], int] = defaultdict(int)
    edge_lengths: Dict[Optional[str], float] = defaultdict(float)
    has_active = False

    for face in defn.faces.values():
        if not include_hidden and face.hidden:
            continue
        has_active = True
        area, _, _ = _face_area_and_vector(face, defn)
        if by == "component":
            local_key: Optional[str] = None
        elif by == "tag":
            local_key = face.layer_name if face.layer_name else None
        else:
            local_key = _material_name(model, face.material_id)
        face_counts[local_key] += 1
        face_areas[local_key] += area

    verts = defn.vertices
    for edge in defn.edges.values():
        if not include_hidden and edge.hidden:
            continue
        v1 = verts.get(edge.v1_id)
        v2 = verts.get(edge.v2_id)
        if v1 is None or v2 is None:
            continue
        has_active = True
        dx = float(v2.x) - float(v1.x)
        dy = float(v2.y) - float(v1.y)
        dz = float(v2.z) - float(v1.z)
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if by == "component":
            local_key = None
        elif by == "tag":
            local_key = edge.layer_name if edge.layer_name else None
        else:
            local_key = None
        edge_counts[local_key] += 1
        edge_lengths[local_key] += length

    uniform_faces = tuple((k, face_counts[k], face_areas[k]) for k in face_counts)
    uniform_edges = tuple((k, edge_counts[k], edge_lengths[k]) for k in edge_counts)
    return _DefLocalGeometry(
        defn=defn,
        has_active_geometry=has_active,
        uniform_face_groups=uniform_faces,
        uniform_edge_groups=uniform_edges,
    )


def _get_non_uniform_vectors(
    local_geom: _DefLocalGeometry,
    model: SkpModel,
    *,
    by: str,
    include_hidden: bool,
) -> _NonUniformVectors:
    """Build local area-vector and edge-delta lists once for a non-uniformly scaled def."""
    if local_geom._nu_vectors is not None:
        return local_geom._nu_vectors

    defn = local_geom.defn
    face_counts: Dict[Optional[str], int] = defaultdict(int)
    face_vecs: Dict[
        Optional[str],
        List[Tuple[Tuple[float, float, float], Tuple[Tuple[float, float, float], ...]]],
    ] = defaultdict(list)

    for face in defn.faces.values():
        if not include_hidden and face.hidden:
            continue
        if by == "component":
            local_key: Optional[str] = None
        elif by == "tag":
            local_key = face.layer_name if face.layer_name else None
        else:
            local_key = _material_name(model, face.material_id)
        face_counts[local_key] += 1
        if not face.loops:
            continue
        outer_pts = _loop_points(face.loops[0], defn)
        if len(outer_pts) < 3:
            continue
        outer_vec = _loop_area_vector(outer_pts)
        if _vec_norm(outer_vec) == 0.0:
            continue
        holes: List[Tuple[float, float, float]] = []
        for hole_loop in face.loops[1:]:
            h_pts = _loop_points(hole_loop, defn)
            if len(h_pts) >= 3:
                hv = _loop_area_vector(h_pts)
                if _vec_norm(hv) > 0.0:
                    holes.append(hv)
        face_vecs[local_key].append((outer_vec, tuple(holes)))

    edge_counts: Dict[Optional[str], int] = defaultdict(int)
    edge_vecs: Dict[Optional[str], List[Tuple[float, float, float]]] = defaultdict(list)
    verts = defn.vertices
    for edge in defn.edges.values():
        if not include_hidden and edge.hidden:
            continue
        v1 = verts.get(edge.v1_id)
        v2 = verts.get(edge.v2_id)
        if v1 is None or v2 is None:
            continue
        if by == "component":
            local_key = None
        elif by == "tag":
            local_key = edge.layer_name if edge.layer_name else None
        else:
            local_key = None
        edge_counts[local_key] += 1
        dx = float(v2.x) - float(v1.x)
        dy = float(v2.y) - float(v1.y)
        dz = float(v2.z) - float(v1.z)
        if dx != 0.0 or dy != 0.0 or dz != 0.0:
            edge_vecs[local_key].append((dx, dy, dz))

    vecs = _NonUniformVectors(
        face_groups=tuple((k, face_counts[k], tuple(face_vecs[k])) for k in face_counts),
        edge_groups=tuple((k, edge_counts[k], tuple(edge_vecs[k])) for k in edge_counts),
    )
    local_geom._nu_vectors = vecs
    return vecs


def _eval_non_uniform_geometry(
    local_geom: _DefLocalGeometry,
    shape_key: _SymMat3,
    hat_g: _SymMat3,
    model: SkpModel,
    *,
    by: str,
    include_hidden: bool,
) -> Tuple[
    Tuple[Tuple[Optional[str], int, float], ...],
    Tuple[Tuple[Optional[str], int, float], ...],
]:
    """Evaluate unit-scale face areas and edge lengths for one distinct non-uniform shape."""
    cached = local_geom._nu_cache.get(shape_key)
    if cached is not None:
        return cached

    vecs = _get_non_uniform_vectors(local_geom, model, by=by, include_hidden=include_hidden)
    cof = _sym_cofactor(hat_g)

    out_faces: List[Tuple[Optional[str], int, float]] = []
    for local_key, cnt, f_entries in vecs.face_groups:
        area_sum = 0.0
        for outer_vec, hole_vecs in f_entries:
            outer_q = _sym_quad(cof, outer_vec)
            if outer_q <= 0.0:
                continue
            outer_a = math.sqrt(outer_q)
            if hole_vecs:
                hole_a = 0.0
                for hv in hole_vecs:
                    hq = _sym_quad(cof, hv)
                    if hq > 0.0:
                        hole_a += math.sqrt(hq)
                area_sum += max(0.0, outer_a - hole_a)
            else:
                area_sum += outer_a
        out_faces.append((local_key, cnt, area_sum))

    out_edges: List[Tuple[Optional[str], int, float]] = []
    for local_key, cnt, e_entries in vecs.edge_groups:
        len_sum = 0.0
        for dv in e_entries:
            eq = _sym_quad(hat_g, dv)
            if eq > 0.0:
                len_sum += math.sqrt(eq)
        out_edges.append((local_key, cnt, len_sum))

    res = (tuple(out_faces), tuple(out_edges))
    local_geom._nu_cache[shape_key] = res
    return res


@dataclass
class _StateWeights:
    """Merged placement multiplicities and scale moments for one (tag, mat, shape) state."""

    count: int
    len_weight: float
    area_weight: float
    vol_weight: float
    hat_g: Optional[_SymMat3]


_StateKey = Tuple[str, Optional[str], _ShapeKey]
_ChildEdge = Tuple[int, str, Optional[str], Tuple[float, ...], float, int]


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

    def _def_label(defn: Definition, did: int) -> str:
        if defn.name:
            return defn.name
        return f"(group #{did})" if defn.is_group else f"(component #{did})"

    # 1. Discover the reachable definition subgraph from ROOT and group identical
    #    child placements (same ref_idx, relevant tag/material override, and 3x3 linear part).
    root_node: Optional[int] = None
    grouped_edges: Dict[Optional[int], List[_ChildEdge]] = {}
    reachable: set[Optional[int]] = {root_node}
    bfs: deque[Optional[int]] = deque([root_node])
    while bfs:
        u = bfs.popleft()
        defn = model.root if u is None else model.definitions[u]
        edge_mults: Dict[Tuple[int, str, Optional[str], Tuple[float, ...]], int] = defaultdict(int)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions:
                continue
            inst_tag = inst.layer if (by == "tag" and inst.layer) else ""
            inst_mat = _material_name(model, inst.material_id) if by == "material" else None
            lin = _linear3x3(inst.matrix)
            edge_mults[(ref, inst_tag, inst_mat, lin)] += 1
            if ref not in reachable:
                reachable.add(ref)
                bfs.append(ref)
        grouped_edges[u] = [
            (ref, inst_tag, inst_mat, lin, abs(_det3x3_linear(lin)), mult)
            for (ref, inst_tag, inst_mat, lin), mult in edge_mults.items()
        ]

    # 2. Cache per-definition solid analysis, material summary, and local geometry once.
    solid_cache: Dict[int, _SolidAnalysis] = {}
    solid_mat_cache: Dict[int, _SolidMaterialSummary] = {}
    local_geom_cache: Dict[Optional[int], _DefLocalGeometry] = {}
    def_labels: Dict[Optional[int], str] = {root_node: "ROOT"}

    for node in reachable:
        defn = model.root if node is None else model.definitions[node]
        local_geom_cache[node] = _compute_def_local_geometry(
            defn, model, by=by, include_hidden=include_hidden
        )
        if node is not None:
            def_labels[node] = _def_label(defn, node)
            solid_info = _analyze_solid_definition(defn, include_hidden=include_hidden)
            solid_cache[node] = solid_info
            if by == "material" and solid_info.is_solid:
                solid_mat_cache[node] = _summarize_solid_materials(
                    defn, model, include_hidden=include_hidden
                )

    buckets: Dict[str, _Bucket] = defaultdict(_Bucket)
    skipped_counts_by_def: Dict[int, int] = defaultdict(int)
    root_has_loose = False

    def _resolve_geom_key(
        local_key: Optional[str],
        comp_label: str,
        ctx_tag: str,
        ctx_mat: Optional[str],
    ) -> str:
        if by == "component":
            return comp_label
        if by == "tag":
            return local_key if local_key is not None else ctx_tag
        return local_key if local_key is not None else (ctx_mat or "(unpainted)")

    def _accumulate_node_geometry(
        node: Optional[int],
        node_states: Dict[_StateKey, _StateWeights],
    ) -> None:
        nonlocal root_has_loose
        local_geom = local_geom_cache[node]
        if not local_geom.has_active_geometry:
            return
        if node is None:
            root_has_loose = True
        comp_label = def_labels[node]

        for (ctx_tag, ctx_mat, shape_key), sw in node_states.items():
            if sw.count == 0:
                continue
            if shape_key is None or sw.hat_g is None:
                f_groups = local_geom.uniform_face_groups
                e_groups = local_geom.uniform_edge_groups
            else:
                f_groups, e_groups = _eval_non_uniform_geometry(
                    local_geom,
                    shape_key,
                    sw.hat_g,
                    model,
                    by=by,
                    include_hidden=include_hidden,
                )

            w0 = sw.count
            w1 = sw.len_weight
            w2 = sw.area_weight
            for local_key, f_cnt, f_area in f_groups:
                bkt = buckets[_resolve_geom_key(local_key, comp_label, ctx_tag, ctx_mat)]
                bkt.face_count += f_cnt * w0
                bkt.face_area_sq_in += f_area * w2
            for local_key, e_cnt, e_len in e_groups:
                bkt = buckets[_resolve_geom_key(local_key, comp_label, ctx_tag, ctx_mat)]
                bkt.edge_count += e_cnt * w0
                bkt.edge_length_in += e_len * w1

    def _propagate_edge(
        node_states: Dict[_StateKey, _StateWeights],
        edge: _ChildEdge,
        dest_states: Dict[_StateKey, _StateWeights],
    ) -> None:
        ref, inst_tag, inst_mat, lin, abs_det, mult = edge
        child_label = def_labels[ref]
        solid_info = solid_cache[ref]
        reason_tag = (
            "" if solid_info.is_solid else f"{child_label}: {', '.join(solid_info.reasons)}"
        )

        for (ctx_tag, ctx_mat, shape_key), sw in node_states.items():
            if sw.count == 0:
                continue
            child_tag = (inst_tag if inst_tag else ctx_tag) if by == "tag" else ""
            child_mat = (inst_mat if inst_mat is not None else ctx_mat) if by == "material" else None
            sigma_c, child_shape_key, child_hat_g = _compose_metric(shape_key, sw.hat_g, lin)

            c_w0 = sw.count * mult
            c_w1 = sw.len_weight * sigma_c * mult
            c_w2 = sw.area_weight * (sigma_c * sigma_c) * mult
            c_w_vol = sw.vol_weight * abs_det * mult

            if by == "component":
                inst_key = child_label
            elif by == "tag":
                inst_key = child_tag
            elif solid_info.is_solid:
                inst_key = solid_mat_cache[ref].resolve(child_mat)
            else:
                inst_key = child_mat or "(unpainted)"

            bkt = buckets[inst_key]
            bkt.instance_count += c_w0
            if solid_info.is_solid:
                bkt.solid_instance_count += c_w0
                bkt.solid_volume_cu_in += solid_info.local_volume_cu_in * c_w_vol
            else:
                bkt.skipped_non_solid_count += c_w0
                skipped_counts_by_def[ref] += c_w0
                bkt.skipped_reasons.add(reason_tag)

            child_state_key: _StateKey = (child_tag, child_mat, child_shape_key)
            existing = dest_states.get(child_state_key)
            if existing is None:
                dest_states[child_state_key] = _StateWeights(
                    count=c_w0,
                    len_weight=c_w1,
                    area_weight=c_w2,
                    vol_weight=c_w_vol,
                    hat_g=child_hat_g,
                )
            else:
                existing.count += c_w0
                existing.len_weight += c_w1
                existing.area_weight += c_w2
                existing.vol_weight += c_w_vol

    # 3. Walk definitions in topological order (Kahn's algorithm) so every incoming
    #    placement state into a definition merges before propagating to its children.
    in_degree: Dict[Optional[int], int] = {node: 0 for node in reachable}
    distinct_children: Dict[Optional[int], set[int]] = {}
    for u in reachable:
        children = {edge[0] for edge in grouped_edges[u]}
        distinct_children[u] = children
        for v in children:
            in_degree[v] += 1

    states: Dict[Optional[int], Dict[_StateKey, _StateWeights]] = defaultdict(dict)
    root_tag = "Layer0" if by == "tag" else ""
    states[root_node][(root_tag, None, None)] = _StateWeights(
        count=1,
        len_weight=1.0,
        area_weight=1.0,
        vol_weight=1.0,
        hat_g=None,
    )

    ready: deque[Optional[int]] = deque(node for node, deg in in_degree.items() if deg == 0)
    visited_dag: set[Optional[int]] = set()
    while ready:
        u = ready.popleft()
        visited_dag.add(u)
        u_states = states.pop(u, None)
        if u_states:
            _accumulate_node_geometry(u, u_states)
            for edge in grouped_edges[u]:
                _propagate_edge(u_states, edge, states[edge[0]])
        for v in distinct_children[u]:
            in_degree[v] -= 1
            if in_degree[v] == 0:
                ready.append(v)

    # 4. Cycle-safe fallback for malformed files containing definition reference cycles.
    # For each cyclic entry node, run Kahn's topological propagation on its reachable
    # subgraph with edges back to `ancestors` removed; this merges diamond DAG paths
    # inside a cycle in O(|defs| + |insts|) instead of enumerating 2^depth paths.
    if len(visited_dag) < len(reachable):
        max_cyclic_steps = 200_000
        cyclic_steps = 0

        def _propagate_cyclic_region(
            start_node: int,
            init_states: Dict[_StateKey, _StateWeights],
            ancestors: set[int],
        ) -> None:
            nonlocal cyclic_steps
            sub_reach: set[int] = {start_node}
            sub_q: deque[int] = deque([start_node])
            sub_in: Dict[int, int] = {start_node: 0}
            while sub_q:
                u = sub_q.popleft()
                seen_ch: set[int] = set()
                for edge in grouped_edges[u]:
                    ref = edge[0]
                    if ref in ancestors:
                        continue
                    if ref not in sub_reach:
                        sub_reach.add(ref)
                        sub_in[ref] = 0
                        sub_q.append(ref)
                    if ref not in seen_ch:
                        seen_ch.add(ref)
                        sub_in[ref] = sub_in.get(ref, 0) + 1

            local_states: Dict[int, Dict[_StateKey, _StateWeights]] = defaultdict(dict)
            local_states[start_node] = dict(init_states)
            sub_ready: deque[int] = deque(n for n, deg in sub_in.items() if deg == 0)
            sub_visited: set[int] = set()
            while sub_ready:
                u = sub_ready.popleft()
                sub_visited.add(u)
                u_st = local_states.pop(u, None)
                if u_st:
                    _accumulate_node_geometry(u, u_st)
                    for edge in grouped_edges[u]:
                        ref = edge[0]
                        if ref in ancestors:
                            continue
                        _propagate_edge(u_st, edge, local_states[ref])
                seen_ch = set()
                for edge in grouped_edges[u]:
                    ref = edge[0]
                    if ref in ancestors or ref in seen_ch:
                        continue
                    seen_ch.add(ref)
                    sub_in[ref] -= 1
                    if sub_in[ref] == 0:
                        sub_ready.append(ref)

            if len(sub_visited) < len(sub_reach):
                nested = [
                    (n, dict(st))
                    for n, st in local_states.items()
                    if n not in sub_visited and st
                ]
                for n, n_st in nested:
                    cyclic_steps += 1
                    if cyclic_steps > max_cyclic_steps:
                        return
                    ancestors.add(n)
                    _propagate_cyclic_region(n, n_st, ancestors)
                    ancestors.discard(n)

        entry_cyclic = {
            node: dict(node_states)
            for node, node_states in states.items()
            if node is not None and node not in visited_dag and node_states
        }
        for node, init_states in entry_cyclic.items():
            _propagate_cyclic_region(node, init_states, {node})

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
