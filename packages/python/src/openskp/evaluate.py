"""Evaluation kit for generated SketchUp (``.skp``) models (#731).

Given a candidate ``.skp`` file (or parsed :class:`SkpModel`) and an optional
reference model, :func:`evaluate_model` reports:

* **Openability**: whether the candidate opens and parses cleanly without
  raising (corrupt, truncated, or unreadable files return ``opens=False`` with
  the error message instead of aborting batch evaluations).
* **Solid / closed counts**: closed manifold solid instances, non-solid
  instances (with explicit reasons), solid fraction, face/edge counts, world
  surface area, solid volume (sum of closed solid instance volumes, matching
  :func:`openskp.quantities`, not the boolean union volume), and world-space
  bounding box.
* **Component reuse**: distinct placed definitions vs. total placed instances,
  how many definitions and instances are reused (placed 2+ times), deduplication
  ratio, top reused definitions, and loose root face count.
* **Reference closeness** (when *reference* is given): 3-D bounding-box IoU,
  center distance, size delta, max corner error, surface-area and solid-volume
  absolute/relative errors, and seeded point-cloud distances (symmetric L1 and
  L2 Chamfer, Hausdorff, and F-score via :func:`openskp.sample_point_cloud`).
"""

from __future__ import annotations

import math
import pathlib
import struct
import unicodedata
import zipfile
import zlib
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from .errors import SkpParseError
from .face_graph import (
    INCHES_TO_M,
    UNIT_CHOICES,
    _IDENTITY_4X4,
    _clean_float,
    _def_label,
    _iter_valid_faces,
    _normalize_matrix_4x4,
    _unit_scale,
)
from .model import Definition, SkpFile, SkpModel
from .point_cloud import sample_point_cloud
from .quantities import quantities

SkpInput = Union[str, pathlib.Path, SkpFile, SkpModel]

_EXACT_BOUNDS_INSTANCE_LIMIT: int = 50_000
_TOP_REUSED_LIMIT: int = 10


# ── Formatting & numeric helpers ──────────────────────────────────────────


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


def _opt_clean_float(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    f = float(val)
    if not math.isfinite(f):
        return None
    return 0.0 if f == 0.0 else f


def _rel_error(cand: float, ref: float) -> Optional[float]:
    if abs(ref) > 1e-18:
        return _clean_float(abs(cand - ref) / abs(ref))
    if abs(cand) <= 1e-18:
        return 0.0
    return None


# ── DAG helpers (bounds & component reuse) ────────────────────────────────


def _load_input(src: SkpInput) -> Tuple[SkpModel, Optional[str], str]:
    """Return ``(model, display_path, version_str)`` for a path, SkpFile, or SkpModel."""
    if isinstance(src, SkpModel):
        return src, None, src.version
    if isinstance(src, SkpFile):
        model = src.parse()
        return model, str(src.path), model.version
    path = pathlib.Path(src)
    skp = SkpFile.open(path)
    model = skp.parse()
    return model, str(path), model.version


def _local_active_vertices(defn: Definition, *, include_hidden: bool) -> np.ndarray:
    """Return ``(V, 3)`` float64 unique local vertex coordinates (inches) of active geometry."""
    vids: set[int] = set()
    for _fid, face, _outer_pts in _iter_valid_faces(defn, include_hidden):
        for loop in face.loops:
            for eid, _orient in loop:
                edge = defn.edges.get(eid)
                if edge is not None:
                    vids.add(edge.v1_id)
                    vids.add(edge.v2_id)
    for edge in defn.edges.values():
        if not include_hidden and edge.hidden:
            continue
        vids.add(edge.v1_id)
        vids.add(edge.v2_id)
    pts = [
        (float(v.x), float(v.y), float(v.z))
        for vid in vids
        if (v := defn.vertices.get(vid)) is not None
    ]
    if not pts:
        return np.zeros((0, 3), dtype=np.float64)
    return np.asarray(pts, dtype=np.float64)


def _count_placed_instances_and_reuse(
    model: SkpModel,
    *,
    include_hidden: bool,
) -> Tuple[int, ComponentReuseSummary]:
    """Count exact placement multiplicities per definition in ``O(|defs| + |insts|)``."""
    # Compute direct instance counts along reachable acyclic paths via DAG propagation.
    # First check reachability and detect any cycle edges so standard DAGs run in O(|D| + |I|).
    adj: Dict[Any, List[int]] = {}

    def _get_defn(dkey: Any) -> Definition:
        return model.root if dkey == "ROOT" else model.definitions[dkey]

    visiting: set[Any] = set()
    visited: set[Any] = set()
    has_cycle = False
    topo_post: List[Any] = []

    def _dfs_dag(dkey: Any) -> None:
        nonlocal has_cycle
        visiting.add(dkey)
        defn = _get_defn(dkey)
        children: List[int] = []
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            if inst.ref_idx is None or inst.ref_idx not in model.definitions:
                continue
            if inst.ref_idx in visiting:
                has_cycle = True
                continue
            children.append(inst.ref_idx)
            if inst.ref_idx not in visited:
                _dfs_dag(inst.ref_idx)
        adj[dkey] = children
        visiting.discard(dkey)
        visited.add(dkey)
        topo_post.append(dkey)

    _dfs_dag("ROOT")

    def_counts: Dict[int, int] = defaultdict(int)
    if not has_cycle:
        # Pure DAG: exact top-down multiplicity propagation in O(|D| + |I|)
        node_mult: Dict[Any, int] = defaultdict(int)
        node_mult["ROOT"] = 1
        for dkey in reversed(topo_post):
            mult = node_mult.get(dkey, 0)
            if mult <= 0:
                continue
            for child_did in adj.get(dkey, ()):
                def_counts[child_did] += mult
                node_mult[child_did] += mult
    else:
        # Rare cyclic reference: walk simple paths guarding ancestors
        def _walk_cyclic(defn: Definition, ancestors: set[int]) -> None:
            for inst in defn.instances:
                if not include_hidden and inst.hidden:
                    continue
                if inst.ref_idx is None or inst.ref_idx in ancestors:
                    continue
                child_def = model.definitions.get(inst.ref_idx)
                if child_def is None:
                    continue
                def_counts[inst.ref_idx] += 1
                ancestors.add(inst.ref_idx)
                _walk_cyclic(child_def, ancestors)
                ancestors.discard(inst.ref_idx)

        _walk_cyclic(model.root, set())

    total_instances = sum(def_counts.values())
    total_defs_used = len(def_counts)
    reused_items: List[Tuple[str, int]] = []
    reused_def_count = 0
    reused_inst_count = 0
    for did, count in def_counts.items():
        if count >= 2:
            reused_def_count += 1
            reused_inst_count += count
            label = _def_label(model, model.definitions[did], did)
            reused_items.append((label, count))

    reused_items.sort(key=lambda pair: (-pair[1], pair[0]))
    reused_share = (reused_inst_count / total_instances) if total_instances > 0 else 0.0
    dedup_savings = (
        (total_instances - total_defs_used) / total_instances
        if total_instances > 0
        else 0.0
    )
    loose_root_faces = sum(1 for _ in _iter_valid_faces(model.root, include_hidden))

    summary = ComponentReuseSummary(
        total_definitions_used=total_defs_used,
        total_instances=total_instances,
        reused_definition_count=reused_def_count,
        reused_instance_count=reused_inst_count,
        reused_instance_share=_clean_float(reused_share),
        dedup_savings_ratio=_clean_float(dedup_savings),
        has_component_reuse=reused_def_count > 0,
        loose_root_face_count=loose_root_faces,
        top_reused_definitions=tuple(reused_items[:_TOP_REUSED_LIMIT]),
    )
    return total_instances, summary


def _aabb_corners(bmin: np.ndarray, bmax: np.ndarray) -> np.ndarray:
    """Return ``(8, 3)`` corner coordinates of an axis-aligned box."""
    x0, y0, z0 = float(bmin[0]), float(bmin[1]), float(bmin[2])
    x1, y1, z1 = float(bmax[0]), float(bmax[1]), float(bmax[2])
    return np.array(
        [
            [x0, y0, z0],
            [x1, y0, z0],
            [x0, y1, z0],
            [x1, y1, z0],
            [x0, y0, z1],
            [x1, y0, z1],
            [x0, y1, z1],
            [x1, y1, z1],
        ],
        dtype=np.float64,
    )


def _compute_world_bounds(
    model: SkpModel,
    *,
    include_hidden: bool,
    scale: float,
    total_instances: int,
) -> Tuple[Optional[Tuple[float, float, float]], Optional[Tuple[float, float, float]]]:
    """Compute world-space Z-up AABB ``(bounds_min, bounds_max)`` in ``units``.

    For normal models (``total_instances <= 50_000``), transforms each
    definition's cached active vertex set for exact bounds under arbitrary
    rotations/shears. For exponential instancing hierarchies above that
    threshold, propagates 8-corner AABBs bottom-up over the definition DAG in
    ``O(|defs| + |insts|)``.
    """
    local_verts_cache: Dict[Any, np.ndarray] = {}

    def _get_verts(dkey: Any, defn: Definition) -> np.ndarray:
        arr = local_verts_cache.get(dkey)
        if arr is None:
            arr = _local_active_vertices(defn, include_hidden=include_hidden)
            local_verts_cache[dkey] = arr
        return arr

    if total_instances <= _EXACT_BOUNDS_INSTANCE_LIMIT:
        g_min: Optional[np.ndarray] = None
        g_max: Optional[np.ndarray] = None

        def _walk_exact(dkey: Any, defn: Definition, world_m: np.ndarray, ancestors: set[int]) -> None:
            nonlocal g_min, g_max
            verts = _get_verts(dkey, defn)
            if verts.shape[0] > 0:
                w = verts @ world_m[:3, :3].T + world_m[:3, 3]
                mn = np.min(w, axis=0)
                mx = np.max(w, axis=0)
                if g_min is None:
                    g_min = mn
                    g_max = mx
                else:
                    g_min = np.minimum(g_min, mn)
                    g_max = np.maximum(g_max, mx)
            for inst in defn.instances:
                if not include_hidden and inst.hidden:
                    continue
                if inst.ref_idx is None or inst.ref_idx in ancestors:
                    continue
                child_def = model.definitions.get(inst.ref_idx)
                if child_def is None:
                    continue
                child_m = world_m @ _normalize_matrix_4x4(inst.matrix)
                ancestors.add(inst.ref_idx)
                _walk_exact(inst.ref_idx, child_def, child_m, ancestors)
                ancestors.discard(inst.ref_idx)

        _walk_exact("ROOT", model.root, _IDENTITY_4X4, set())
        if g_min is None or g_max is None:
            return None, None
        return (
            tuple(_clean_float(v * scale) for v in g_min),  # type: ignore[return-value]
            tuple(_clean_float(v * scale) for v in g_max),  # type: ignore[return-value]
        )

    # Large DAG fallback: bottom-up 8-corner AABB propagation in O(|D| + |I|)
    dag_bounds_memo: Dict[Any, Tuple[Optional[np.ndarray], Optional[np.ndarray]]] = {}

    def _subtree_bounds(
        dkey: Any, defn: Definition, ancestors: set[int]
    ) -> Tuple[Optional[np.ndarray], Optional[np.ndarray], bool]:
        cached = dag_bounds_memo.get(dkey)
        if cached is not None:
            return cached[0], cached[1], False
        verts = _get_verts(dkey, defn)
        bmin: Optional[np.ndarray] = np.min(verts, axis=0) if verts.shape[0] > 0 else None
        bmax: Optional[np.ndarray] = np.max(verts, axis=0) if verts.shape[0] > 0 else None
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
            cmin, cmax, sub_cycle = _subtree_bounds(inst.ref_idx, child_def, ancestors)
            ancestors.discard(inst.ref_idx)
            if sub_cycle:
                hit_cycle = True
            if cmin is not None and cmax is not None:
                m4 = _normalize_matrix_4x4(inst.matrix)
                corners = _aabb_corners(cmin, cmax) @ m4[:3, :3].T + m4[:3, 3]
                tmn = np.min(corners, axis=0)
                tmx = np.max(corners, axis=0)
                if bmin is None:
                    bmin = tmn
                    bmax = tmx
                else:
                    bmin = np.minimum(bmin, tmn)
                    bmax = np.maximum(bmax, tmx)
        if not hit_cycle:
            dag_bounds_memo[dkey] = (bmin, bmax)
        return bmin, bmax, hit_cycle

    rmin, rmax, _ = _subtree_bounds("ROOT", model.root, set())
    if rmin is None or rmax is None:
        return None, None
    return (
        tuple(_clean_float(v * scale) for v in rmin),  # type: ignore[return-value]
        tuple(_clean_float(v * scale) for v in rmax),  # type: ignore[return-value]
    )


# ── Geometry comparison helpers ───────────────────────────────────────────


def _bbox_iou(
    min_a: Tuple[float, float, float],
    max_a: Tuple[float, float, float],
    min_b: Tuple[float, float, float],
    max_b: Tuple[float, float, float],
) -> float:
    """Compute exact 3-D AABB IoU in ``[0, 1]`` (gracefully handling flat/planar boxes)."""
    size_a = [max(0.0, max_a[k] - min_a[k]) for k in range(3)]
    size_b = [max(0.0, max_b[k] - min_b[k]) for k in range(3)]
    inter = [max(0.0, min(max_a[k], max_b[k]) - max(min_a[k], min_b[k])) for k in range(3)]

    vol_a = size_a[0] * size_a[1] * size_a[2]
    vol_b = size_b[0] * size_b[1] * size_b[2]
    inter_vol = inter[0] * inter[1] * inter[2]
    union_vol = vol_a + vol_b - inter_vol
    if union_vol > 1e-18:
        return _clean_float(max(0.0, min(1.0, inter_vol / union_vol)))

    # Degenerate planar/linear/point case: if separated along any axis, IoU is 0
    for k in range(3):
        if max_a[k] < min_b[k] - 1e-12 or max_b[k] < min_a[k] - 1e-12:
            return 0.0
    active_axes = [
        k for k in range(3) if max(max_a[k], max_b[k]) - min(min_a[k], min_b[k]) > 1e-12
    ]
    if not active_axes:
        return 1.0
    m_a = 1.0
    m_b = 1.0
    m_i = 1.0
    for k in active_axes:
        m_a *= size_a[k]
        m_b *= size_b[k]
        m_i *= inter[k]
    m_u = m_a + m_b - m_i
    if m_u <= 1e-18:
        return 0.0
    return _clean_float(max(0.0, min(1.0, m_i / m_u)))


def _min_euclidean_distances(
    src: np.ndarray,
    dst: np.ndarray,
    *,
    chunk: int = 256,
) -> np.ndarray:
    """Compute exact nearest-neighbor Euclidean distances from each row of *src* to *dst*."""
    a = np.asarray(src, dtype=np.float64)
    b = np.asarray(dst, dtype=np.float64)
    if a.shape == b.shape and np.array_equal(a, b):
        return np.zeros((a.shape[0],), dtype=np.float64)
    # Shift by shared center to avoid floating-point cancellation far from origin,
    # find nearest neighbor via fast BLAS dot product, then compute exact Euclidean
    # distance from the coordinate difference so near/identical pairs keep full precision.
    center = 0.5 * (np.mean(a, axis=0) + np.mean(b, axis=0))
    a_s = a - center
    b_s = b - center
    b_sq = np.sum(b_s * b_s, axis=1)[None, :]
    out = np.empty((a.shape[0],), dtype=np.float64)
    for start in range(0, a.shape[0], chunk):
        end = min(start + chunk, a.shape[0])
        ac = a_s[start:end]
        a_sq = np.sum(ac * ac, axis=1, keepdims=True)
        d2 = a_sq + b_sq - 2.0 * (ac @ b_s.T)
        nn = np.argmin(d2, axis=1)
        out[start:end] = np.linalg.norm(a[start:end] - b[nn], axis=1)
    return out


# ── Public dataclasses ────────────────────────────────────────────────────


@dataclass(frozen=True)
class ComponentReuseSummary:
    """Component and group instancing reuse metrics for a model."""

    total_definitions_used: int
    total_instances: int
    reused_definition_count: int
    reused_instance_count: int
    reused_instance_share: float
    dedup_savings_ratio: float
    has_component_reuse: bool
    loose_root_face_count: int
    top_reused_definitions: Tuple[Tuple[str, int], ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_definitions_used": self.total_definitions_used,
            "total_instances": self.total_instances,
            "reused_definition_count": self.reused_definition_count,
            "reused_instance_count": self.reused_instance_count,
            "reused_instance_share": _clean_float(self.reused_instance_share),
            "dedup_savings_ratio": _clean_float(self.dedup_savings_ratio),
            "has_component_reuse": self.has_component_reuse,
            "loose_root_face_count": self.loose_root_face_count,
            "top_reused_definitions": [
                {"definition": name, "instance_count": count}
                for name, count in self.top_reused_definitions
            ],
        }


@dataclass(frozen=True)
class ModelMetrics:
    """Intrinsic geometric, solidity, and component-reuse metrics for one model."""

    version: str
    units: str
    face_count: int
    edge_count: int
    total_surface_area: float
    solid_instance_count: int
    non_solid_instance_count: int
    solid_fraction: float
    solid_volume: float
    skipped_non_solid_reasons: Tuple[str, ...]
    bounds_min: Optional[Tuple[float, float, float]]
    bounds_max: Optional[Tuple[float, float, float]]
    bounds_size: Optional[Tuple[float, float, float]]
    component_reuse: ComponentReuseSummary

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "units": self.units,
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "total_surface_area": _clean_float(self.total_surface_area),
            "solid_instance_count": self.solid_instance_count,
            "non_solid_instance_count": self.non_solid_instance_count,
            "solid_fraction": _clean_float(self.solid_fraction),
            "solid_volume": _clean_float(self.solid_volume),
            "skipped_non_solid_reasons": list(self.skipped_non_solid_reasons),
            "bounds_min": list(self.bounds_min) if self.bounds_min is not None else None,
            "bounds_max": list(self.bounds_max) if self.bounds_max is not None else None,
            "bounds_size": list(self.bounds_size) if self.bounds_size is not None else None,
            "component_reuse": self.component_reuse.to_dict(),
        }


@dataclass(frozen=True)
class ReferenceComparison:
    """Closeness metrics comparing a generated candidate against a reference model."""

    units: str
    bbox_iou: Optional[float]
    bbox_center_distance: Optional[float]
    bbox_size_delta: Optional[Tuple[float, float, float]]
    bbox_max_corner_error: Optional[float]
    area_abs_error: float
    area_rel_error: Optional[float]
    volume_abs_error: float
    volume_rel_error: Optional[float]
    chamfer_l1: Optional[float]
    chamfer_l2: Optional[float]
    hausdorff: Optional[float]
    f_score_threshold: float
    precision: Optional[float]
    recall: Optional[float]
    f_score: Optional[float]
    num_points: int
    seed: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "bbox_iou": _opt_clean_float(self.bbox_iou),
            "bbox_center_distance": _opt_clean_float(self.bbox_center_distance),
            "bbox_size_delta": (
                [_clean_float(v) for v in self.bbox_size_delta]
                if self.bbox_size_delta is not None
                else None
            ),
            "bbox_max_corner_error": _opt_clean_float(self.bbox_max_corner_error),
            "area_abs_error": _clean_float(self.area_abs_error),
            "area_rel_error": _opt_clean_float(self.area_rel_error),
            "volume_abs_error": _clean_float(self.volume_abs_error),
            "volume_rel_error": _opt_clean_float(self.volume_rel_error),
            "chamfer_l1": _opt_clean_float(self.chamfer_l1),
            "chamfer_l2": _opt_clean_float(self.chamfer_l2),
            "hausdorff": _opt_clean_float(self.hausdorff),
            "f_score_threshold": _clean_float(self.f_score_threshold),
            "precision": _opt_clean_float(self.precision),
            "recall": _opt_clean_float(self.recall),
            "f_score": _opt_clean_float(self.f_score),
            "num_points": self.num_points,
            "seed": self.seed,
        }


@dataclass(frozen=True)
class EvaluationReport:
    """Complete evaluation report for a generated SketchUp model."""

    candidate_path: Optional[str]
    reference_path: Optional[str]
    units: str
    include_hidden: bool
    opens: bool
    error: Optional[str] = None
    metrics: Optional[ModelMetrics] = None
    reference_metrics: Optional[ModelMetrics] = None
    comparison: Optional[ReferenceComparison] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_path": self.candidate_path,
            "reference_path": self.reference_path,
            "units": self.units,
            "include_hidden": self.include_hidden,
            "opens": self.opens,
            "error": self.error,
            "metrics": self.metrics.to_dict() if self.metrics is not None else None,
            "reference_metrics": (
                self.reference_metrics.to_dict()
                if self.reference_metrics is not None
                else None
            ),
            "comparison": (
                self.comparison.to_dict() if self.comparison is not None else None
            ),
        }

    def format_text(self) -> str:
        area_u = "m^2" if self.units == "m" else "sq in"
        vol_u = "m^3" if self.units == "m" else "cu in"
        len_u = self.units
        lines: List[str] = []
        if self.candidate_path:
            lines.append(f"Candidate: {_escape_control_chars(self.candidate_path)}")
        if self.reference_path:
            lines.append(f"Reference: {_escape_control_chars(self.reference_path)}")
        if not self.opens:
            err = _escape_control_chars(self.error or "unknown parse error")
            lines.append(f"Opens:     no ({err})")
            return "\n".join(lines)

        assert self.metrics is not None
        m = self.metrics
        ver_part = f" ({_escape_control_chars(m.version)})" if m.version else ""
        lines.append(f"Opens:     yes{ver_part}")
        total_inst = m.solid_instance_count + m.non_solid_instance_count
        lines.append(
            f"Solids:    {m.solid_instance_count}/{total_inst} solid "
            f"({100.0 * m.solid_fraction:.1f}%), {m.non_solid_instance_count} non-solid"
        )
        if m.skipped_non_solid_reasons:
            reasons_txt = "; ".join(_escape_control_chars(r) for r in m.skipped_non_solid_reasons)
            lines.append(f"Non-solid: {reasons_txt}")
        lines.append(
            f"Geometry:  {m.face_count} faces, {m.edge_count} edges, "
            f"area={m.total_surface_area:.4f} {area_u}, "
            f"solid_volume={m.solid_volume:.6f} {vol_u}"
        )
        if m.bounds_min is not None and m.bounds_max is not None and m.bounds_size is not None:
            lines.append(
                f"Bounds:    ({m.bounds_min[0]:.4f}, {m.bounds_min[1]:.4f}, {m.bounds_min[2]:.4f}).."
                f"({m.bounds_max[0]:.4f}, {m.bounds_max[1]:.4f}, {m.bounds_max[2]:.4f}) {len_u} "
                f"[size {m.bounds_size[0]:.4f} x {m.bounds_size[1]:.4f} x {m.bounds_size[2]:.4f}]"
            )
        else:
            lines.append("Bounds:    (empty)")

        cr = m.component_reuse
        reuse_flag = "yes" if cr.has_component_reuse else "no"
        lines.append(
            f"Reuse:     {reuse_flag} ({cr.reused_definition_count}/{cr.total_definitions_used} "
            f"definitions reused, {cr.reused_instance_count}/{cr.total_instances} instances reused "
            f"[{100.0 * cr.reused_instance_share:.1f}%], "
            f"dedup={100.0 * cr.dedup_savings_ratio:.1f}%, "
            f"loose_root_faces={cr.loose_root_face_count})"
        )
        if cr.top_reused_definitions:
            top_str = ", ".join(
                f"{_escape_control_chars(name)} x{cnt}"
                for name, cnt in cr.top_reused_definitions[:5]
            )
            lines.append(f"Top reuse: {top_str}")

        if self.comparison is not None:
            c = self.comparison
            lines.append("Reference comparison:")
            if c.bbox_iou is not None and c.bbox_center_distance is not None:
                lines.append(
                    f"  BBox:    IoU={c.bbox_iou:.4f}, "
                    f"center_dist={c.bbox_center_distance:.4f} {len_u}, "
                    f"max_corner_err={c.bbox_max_corner_error:.4f} {len_u}"
                )
            else:
                lines.append("  BBox:    (unavailable — empty geometry)")
            a_rel = f"{100.0 * c.area_rel_error:.2f}%" if c.area_rel_error is not None else "n/a"
            v_rel = f"{100.0 * c.volume_rel_error:.2f}%" if c.volume_rel_error is not None else "n/a"
            lines.append(
                f"  Area:    abs_err={c.area_abs_error:.4f} {area_u} ({a_rel})"
            )
            lines.append(
                f"  Volume:  abs_err={c.volume_abs_error:.6f} {vol_u} ({v_rel})"
            )
            if c.chamfer_l1 is not None and c.hausdorff is not None and c.f_score is not None:
                lines.append(
                    f"  Cloud:   chamfer_l1={c.chamfer_l1:.4f} {len_u}, "
                    f"chamfer_l2={c.chamfer_l2:.6f} {area_u}, "
                    f"hausdorff={c.hausdorff:.4f} {len_u}, "
                    f"F1@{c.f_score_threshold:.4f}{len_u}={c.f_score:.4f} "
                    f"(P={c.precision:.4f}, R={c.recall:.4f}, n={c.num_points})"
                )
            elif c.num_points == 0:
                lines.append("  Cloud:   (skipped — num_points=0)")
            else:
                lines.append("  Cloud:   (unavailable — zero surface area)")
        return "\n".join(lines)


# ── Internal evaluators ───────────────────────────────────────────────────


def _compute_model_metrics(
    model: SkpModel,
    version: str,
    *,
    include_hidden: bool,
    units: str,
    scale: float,
) -> ModelMetrics:
    qty = quantities(model, by="component", include_hidden=include_hidden)
    total_inst, reuse = _count_placed_instances_and_reuse(
        model, include_hidden=include_hidden
    )
    bmin, bmax = _compute_world_bounds(
        model,
        include_hidden=include_hidden,
        scale=scale,
        total_instances=total_inst,
    )
    bsize: Optional[Tuple[float, float, float]] = None
    if bmin is not None and bmax is not None:
        bsize = (
            _clean_float(bmax[0] - bmin[0]),
            _clean_float(bmax[1] - bmin[1]),
            _clean_float(bmax[2] - bmin[2]),
        )

    area = qty.total_face_area_sq_m if units == "m" else qty.total_face_area_sq_in
    vol = qty.total_solid_volume_cu_m if units == "m" else qty.total_solid_volume_cu_in
    solid_n = qty.total_solid_instance_count
    non_solid_n = qty.total_skipped_non_solid_count
    inst_denom = solid_n + non_solid_n
    solid_frac = (solid_n / inst_denom) if inst_denom > 0 else 0.0

    reasons: List[str] = []
    seen_reasons: set[str] = set()
    for skipped in qty.skipped_non_solids:
        entry = f"{skipped.definition_name}: {', '.join(skipped.reasons)}"
        if entry not in seen_reasons:
            seen_reasons.add(entry)
            reasons.append(entry)

    return ModelMetrics(
        version=version,
        units=units,
        face_count=qty.total_face_count,
        edge_count=qty.total_edge_count,
        total_surface_area=_clean_float(area),
        solid_instance_count=solid_n,
        non_solid_instance_count=non_solid_n,
        solid_fraction=_clean_float(solid_frac),
        solid_volume=_clean_float(vol),
        skipped_non_solid_reasons=tuple(reasons),
        bounds_min=bmin,
        bounds_max=bmax,
        bounds_size=bsize,
        component_reuse=reuse,
    )


def _compare_to_reference(
    cand_model: SkpModel,
    cand_metrics: ModelMetrics,
    ref_model: SkpModel,
    ref_metrics: ModelMetrics,
    *,
    num_points: int,
    seed: int,
    include_hidden: bool,
    units: str,
    f_score_threshold: Optional[float],
) -> ReferenceComparison:
    bbox_iou: Optional[float] = None
    bbox_center_dist: Optional[float] = None
    bbox_size_delta: Optional[Tuple[float, float, float]] = None
    bbox_max_corner_err: Optional[float] = None
    ref_diag = 0.0

    if (
        cand_metrics.bounds_min is not None
        and cand_metrics.bounds_max is not None
        and cand_metrics.bounds_size is not None
        and ref_metrics.bounds_min is not None
        and ref_metrics.bounds_max is not None
        and ref_metrics.bounds_size is not None
    ):
        bbox_iou = _bbox_iou(
            cand_metrics.bounds_min,
            cand_metrics.bounds_max,
            ref_metrics.bounds_min,
            ref_metrics.bounds_max,
        )
        c_ctr = [0.5 * (cand_metrics.bounds_min[k] + cand_metrics.bounds_max[k]) for k in range(3)]
        r_ctr = [0.5 * (ref_metrics.bounds_min[k] + ref_metrics.bounds_max[k]) for k in range(3)]
        bbox_center_dist = _clean_float(
            math.sqrt(sum((c_ctr[k] - r_ctr[k]) ** 2 for k in range(3)))
        )
        bbox_size_delta = (
            _clean_float(cand_metrics.bounds_size[0] - ref_metrics.bounds_size[0]),
            _clean_float(cand_metrics.bounds_size[1] - ref_metrics.bounds_size[1]),
            _clean_float(cand_metrics.bounds_size[2] - ref_metrics.bounds_size[2]),
        )
        bbox_max_corner_err = _clean_float(
            max(
                max(abs(cand_metrics.bounds_min[k] - ref_metrics.bounds_min[k]) for k in range(3)),
                max(abs(cand_metrics.bounds_max[k] - ref_metrics.bounds_max[k]) for k in range(3)),
            )
        )
        ref_diag = math.sqrt(sum(v * v for v in ref_metrics.bounds_size))
    elif ref_metrics.bounds_size is not None:
        ref_diag = math.sqrt(sum(v * v for v in ref_metrics.bounds_size))

    area_abs = _clean_float(abs(cand_metrics.total_surface_area - ref_metrics.total_surface_area))
    area_rel = _rel_error(cand_metrics.total_surface_area, ref_metrics.total_surface_area)
    vol_abs = _clean_float(abs(cand_metrics.solid_volume - ref_metrics.solid_volume))
    vol_rel = _rel_error(cand_metrics.solid_volume, ref_metrics.solid_volume)

    if f_score_threshold is not None:
        thresh = float(f_score_threshold)
    elif ref_diag > 1e-9:
        thresh = 0.02 * ref_diag
    else:
        thresh = 0.05 if units == "m" else (0.05 / INCHES_TO_M)

    chamfer_l1: Optional[float] = None
    chamfer_l2: Optional[float] = None
    hausdorff: Optional[float] = None
    precision: Optional[float] = None
    recall: Optional[float] = None
    f_score: Optional[float] = None

    if num_points > 0:
        cand_cloud = sample_point_cloud(
            cand_model,
            num_points=num_points,
            seed=seed,
            include_hidden=include_hidden,
            units=units,
        )
        ref_cloud = sample_point_cloud(
            ref_model,
            num_points=num_points,
            seed=seed,
            include_hidden=include_hidden,
            units=units,
        )
        if cand_cloud.num_points > 0 and ref_cloud.num_points > 0:
            d_c2r = _min_euclidean_distances(cand_cloud.points, ref_cloud.points)
            d_r2c = _min_euclidean_distances(ref_cloud.points, cand_cloud.points)
            chamfer_l1 = _clean_float(0.5 * (float(np.mean(d_c2r)) + float(np.mean(d_r2c))))
            chamfer_l2 = _clean_float(
                float(np.mean(d_c2r * d_c2r)) + float(np.mean(d_r2c * d_r2c))
            )
            hausdorff = _clean_float(max(float(np.max(d_c2r)), float(np.max(d_r2c))))
            precision = _clean_float(float(np.mean(d_c2r <= thresh)))
            recall = _clean_float(float(np.mean(d_r2c <= thresh)))
            denom = precision + recall
            f_score = _clean_float((2.0 * precision * recall / denom) if denom > 0.0 else 0.0)
        elif cand_cloud.num_points == 0 and ref_cloud.num_points == 0:
            precision = 1.0
            recall = 1.0
            f_score = 1.0
        else:
            precision = 0.0
            recall = 0.0
            f_score = 0.0

    return ReferenceComparison(
        units=units,
        bbox_iou=bbox_iou,
        bbox_center_distance=bbox_center_dist,
        bbox_size_delta=bbox_size_delta,
        bbox_max_corner_error=bbox_max_corner_err,
        area_abs_error=area_abs,
        area_rel_error=area_rel,
        volume_abs_error=vol_abs,
        volume_rel_error=vol_rel,
        chamfer_l1=chamfer_l1,
        chamfer_l2=chamfer_l2,
        hausdorff=hausdorff,
        f_score_threshold=_clean_float(thresh),
        precision=precision,
        recall=recall,
        f_score=f_score,
        num_points=num_points,
        seed=int(seed),
    )


# ── Public entry point ────────────────────────────────────────────────────


def evaluate_model(
    candidate: SkpInput,
    reference: Optional[SkpInput] = None,
    *,
    num_points: int = 2048,
    seed: int = 0,
    include_hidden: bool = False,
    units: str = "m",
    f_score_threshold: Optional[float] = None,
) -> EvaluationReport:
    """Evaluate a generated SketchUp model, optionally comparing against *reference*.

    Args:
        candidate: Generated ``.skp`` path, :class:`SkpFile`, or :class:`SkpModel`.
            If *candidate* cannot be opened or parsed, returns an
            :class:`EvaluationReport` with ``opens=False`` and ``error`` set
            instead of raising.
        reference: Optional reference ``.skp`` path, :class:`SkpFile`, or
            :class:`SkpModel` to compare against. Errors opening *reference*
            are raised directly.
        num_points: Number of points sampled per model for point-cloud distance
            metrics when *reference* is provided (default ``2048``; ``0`` skips
            point-cloud sampling).
        seed: Deterministic random seed for :func:`openskp.sample_point_cloud`
            (default ``0``).
        include_hidden: When ``True``, include hidden faces and placements
            (default ``False``).
        units: Output length unit — ``"m"`` (metres, default) or ``"in"``
            (SketchUp native inches).
        f_score_threshold: Distance threshold in *units* for point-cloud
            precision/recall/F-score. Defaults to ``2%`` of the reference
            bounding-box diagonal (or ``0.05 m`` if degenerate).

    Returns:
        A deterministic :class:`EvaluationReport`.
    """
    if units not in UNIT_CHOICES:
        raise ValueError(
            f"unsupported units {units!r}; expected one of {', '.join(UNIT_CHOICES)}"
        )
    if num_points < 0:
        raise ValueError(f"num_points must be non-negative, got {num_points!r}")
    if f_score_threshold is not None and (
        not math.isfinite(f_score_threshold) or f_score_threshold < 0.0
    ):
        raise ValueError(
            "f_score_threshold must be a finite non-negative number or None, "
            f"got {f_score_threshold!r}"
        )

    scale = _unit_scale(units)
    cand_path_str: Optional[str] = (
        str(candidate.path)
        if isinstance(candidate, SkpFile)
        else (None if isinstance(candidate, SkpModel) else str(pathlib.Path(candidate)))
    )

    ref_model: Optional[SkpModel] = None
    ref_path_str: Optional[str] = None
    ref_metrics: Optional[ModelMetrics] = None
    if reference is not None:
        ref_model, ref_path_str, ref_ver = _load_input(reference)
        ref_metrics = _compute_model_metrics(
            ref_model,
            ref_ver,
            include_hidden=include_hidden,
            units=units,
            scale=scale,
        )

    try:
        cand_model, loaded_cand_path, cand_ver = _load_input(candidate)
    except (
        FileNotFoundError,
        IsADirectoryError,
        PermissionError,
        OSError,
        EOFError,
        SkpParseError,
        ValueError,
        struct.error,
        zipfile.BadZipFile,
        zlib.error,
    ) as exc:
        return EvaluationReport(
            candidate_path=cand_path_str,
            reference_path=ref_path_str,
            units=units,
            include_hidden=include_hidden,
            opens=False,
            error=str(exc),
            metrics=None,
            reference_metrics=ref_metrics,
            comparison=None,
        )

    cand_metrics = _compute_model_metrics(
        cand_model,
        cand_ver,
        include_hidden=include_hidden,
        units=units,
        scale=scale,
    )

    comparison: Optional[ReferenceComparison] = None
    if ref_model is not None and ref_metrics is not None:
        comparison = _compare_to_reference(
            cand_model,
            cand_metrics,
            ref_model,
            ref_metrics,
            num_points=num_points,
            seed=seed,
            include_hidden=include_hidden,
            units=units,
            f_score_threshold=f_score_threshold,
        )

    return EvaluationReport(
        candidate_path=loaded_cand_path,
        reference_path=ref_path_str,
        units=units,
        include_hidden=include_hidden,
        opens=True,
        error=None,
        metrics=cand_metrics,
        reference_metrics=ref_metrics,
        comparison=comparison,
    )
