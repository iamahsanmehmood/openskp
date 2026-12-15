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
  absolute/relative errors, and point-to-surface distances (sampled via
  :func:`openskp.sample_point_cloud` and measured to the other model's
  triangulated surface for symmetric L1/L2 Chamfer, Hausdorff, and F-score,
  falling back to a dense target point cloud with reported noise floor above
  200,000 triangles).
"""

from __future__ import annotations

import math
import pathlib
import struct
import unicodedata
import zipfile
import zlib
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple, Union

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
from .point_cloud import (
    _LocalDefTris,
    _sample_point_cloud_impl,
    _triangulate_definition_local,
)
from .quantities import quantities

SkpInput = Union[str, pathlib.Path, SkpFile, SkpModel]

_EXACT_BOUNDS_INSTANCE_LIMIT: int = 50_000
_TOP_REUSED_LIMIT: int = 10
_SURFACE_TRIANGLE_LIMIT: int = 200_000
_DENSE_FALLBACK_MIN_POINTS: int = 8_192
_DENSE_FALLBACK_MULTIPLIER: int = 8
_DENSE_FALLBACK_MAX_POINTS: int = 32_768
_DENSE_SEED_OFFSET: int = 1_000_003
_MAX_CYCLE_VISITS: int = 200_000
_EMPTY_FROZEN: FrozenSet[int] = frozenset()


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


def _reachable_nonempty_defs(
    model: SkpModel,
    *,
    include_hidden: bool,
    is_nonempty: Callable[[Any, Definition], bool],
) -> set[Any]:
    """Return the exact set of reachable definitions whose subgraph has any non-empty node.

    Runs in ``O(|defs| + |insts|)`` via forward reachability + reverse-graph BFS,
    valid for both acyclic DAGs and arbitrary cyclic definition graphs.
    """
    parents: Dict[Any, List[Any]] = defaultdict(list)
    reachable: set[Any] = {"ROOT"}
    queue: deque[Any] = deque(["ROOT"])
    while queue:
        dkey = queue.popleft()
        defn = model.root if dkey == "ROOT" else model.definitions[dkey]
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions:
                continue
            parents[ref].append(dkey)
            if ref not in reachable:
                reachable.add(ref)
                queue.append(ref)

    nonempty: set[Any] = set()
    back_q: deque[Any] = deque()
    for dkey in reachable:
        defn = model.root if dkey == "ROOT" else model.definitions[dkey]
        if is_nonempty(dkey, defn):
            nonempty.add(dkey)
            back_q.append(dkey)

    while back_q:
        child = back_q.popleft()
        for parent in parents.get(child, ()):
            if parent not in nonempty:
                nonempty.add(parent)
                back_q.append(parent)
    return nonempty


def _count_placed_instances_and_reuse(
    model: SkpModel,
    *,
    include_hidden: bool,
) -> Tuple[int, ComponentReuseSummary]:
    """Count placement multiplicities per definition in ``O(|defs| + |insts|)`` on DAGs."""
    # Discover reachable subgraph and group parallel child placements per definition.
    reachable: set[Any] = {"ROOT"}
    grouped: Dict[Any, List[Tuple[int, int]]] = {}
    in_degree: Dict[Any, int] = {"ROOT": 0}
    bfs: deque[Any] = deque(["ROOT"])
    while bfs:
        u = bfs.popleft()
        defn = model.root if u == "ROOT" else model.definitions[u]
        edge_mults: Dict[int, int] = defaultdict(int)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in model.definitions:
                continue
            edge_mults[ref] += 1
            if ref not in reachable:
                reachable.add(ref)
                in_degree[ref] = 0
                bfs.append(ref)
        grouped[u] = list(edge_mults.items())
        for ref in edge_mults:
            in_degree[ref] = in_degree.get(ref, 0) + 1

    # Propagate multiplicities over the acyclic portion in topological order (Kahn's).
    def_counts: Dict[int, int] = defaultdict(int)
    node_mult: Dict[Any, int] = defaultdict(int)
    node_mult["ROOT"] = 1
    ready: deque[Any] = deque(u for u, deg in in_degree.items() if deg == 0)
    visited_dag: set[Any] = set()
    while ready:
        u = ready.popleft()
        visited_dag.add(u)
        mult_u = node_mult.get(u, 0)
        for child_did, edge_m in grouped.get(u, ()):
            if mult_u > 0:
                inc = mult_u * edge_m
                def_counts[child_did] += inc
                node_mult[child_did] += inc
            in_degree[child_did] -= 1
            if in_degree[child_did] == 0:
                ready.append(child_did)

    # Cycle-safe fallback for malformed files containing definition reference cycles:
    # walk grouped edges with (blocked, visited) memoisation and a work budget so
    # cycles inside or below a doubling chain never blow up exponentially.
    if len(visited_dag) < len(reachable):
        acyclic_sub: Dict[int, Dict[int, int]] = {}
        cyclic_sub: Dict[int, List[Tuple[Dict[int, int], FrozenSet[int], FrozenSet[int]]]] = {}
        cycle_visits = 0

        def _subtree_counts(
            u: int, ancestors: set[int]
        ) -> Tuple[Dict[int, int], FrozenSet[int], FrozenSet[int], bool]:
            nonlocal cycle_visits
            cached_ac = acyclic_sub.get(u)
            if cached_ac is not None:
                return cached_ac, _EMPTY_FROZEN, _EMPTY_FROZEN, False
            for c_counts, c_blocked, c_visited in cyclic_sub.get(u, ()):
                if c_blocked <= ancestors and c_visited.isdisjoint(ancestors):
                    return c_counts, c_blocked, c_visited, True
            cycle_visits += 1
            if cycle_visits > _MAX_CYCLE_VISITS:
                return {}, frozenset(ancestors), _EMPTY_FROZEN, True

            local_counts: Dict[int, int] = defaultdict(int)
            blocked: set[int] = set()
            desc_visited: set[int] = set()
            any_blocked = False
            for child_did, edge_m in grouped.get(u, ()):
                if child_did in ancestors:
                    blocked.add(child_did)
                    any_blocked = True
                    continue
                local_counts[child_did] += edge_m
                ancestors.add(child_did)
                sub_c, sub_b, sub_v, sub_any = _subtree_counts(child_did, ancestors)
                ancestors.discard(child_did)
                for k, v in sub_c.items():
                    local_counts[k] += v * edge_m
                blocked.update(sub_b)
                desc_visited.add(child_did)
                desc_visited.update(sub_v)
                if sub_any:
                    any_blocked = True
            blocked.discard(u)
            res_dict = dict(local_counts)
            if not any_blocked:
                acyclic_sub[u] = res_dict
                return res_dict, _EMPTY_FROZEN, _EMPTY_FROZEN, False
            res_blocked = frozenset(blocked)
            res_desc = frozenset(desc_visited)
            bucket = cyclic_sub.setdefault(u, [])
            if len(bucket) < 4:
                bucket.append((res_dict, res_blocked, res_desc))
            return res_dict, res_blocked, res_desc, True

        entry_nodes = [
            (u, mult_u)
            for u, mult_u in node_mult.items()
            if u != "ROOT" and u not in visited_dag and mult_u > 0
        ]
        for u, mult_u in entry_nodes:
            sub_c, _, _, _ = _subtree_counts(u, {u})
            for k, v in sub_c.items():
                def_counts[k] += v * mult_u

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

    has_verts = _reachable_nonempty_defs(
        model,
        include_hidden=include_hidden,
        is_nonempty=lambda k, d: _get_verts(k, d).shape[0] > 0,
    )
    if "ROOT" not in has_verts:
        return None, None

    # Count expanded placements restricted to non-empty subgraphs (in O(|D| + |I|))
    # so models with huge empty/hidden doubling chains still get exact bounds for
    # their visible geometry without walking any empty subtrees.
    active_instances = 0
    active_has_cycle = False
    act_in_deg: Dict[Any, int] = {k: 0 for k in has_verts}
    act_edges: Dict[Any, List[Tuple[int, int]]] = {}
    for u in has_verts:
        defn = model.root if u == "ROOT" else model.definitions[u]
        em: Dict[int, int] = defaultdict(int)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in has_verts:
                continue
            em[ref] += 1
        act_edges[u] = list(em.items())
        for ref in em:
            act_in_deg[ref] += 1
    act_mult: Dict[Any, int] = defaultdict(int)
    act_mult["ROOT"] = 1
    act_ready: deque[Any] = deque(u for u, deg in act_in_deg.items() if deg == 0)
    act_visited = 0
    while act_ready:
        u = act_ready.popleft()
        act_visited += 1
        mu = act_mult.get(u, 0)
        for ref, m_cnt in act_edges.get(u, ()):
            if mu > 0:
                inc = mu * m_cnt
                active_instances += inc
                act_mult[ref] += inc
            act_in_deg[ref] -= 1
            if act_in_deg[ref] == 0:
                act_ready.append(ref)
    if act_visited < len(has_verts):
        active_has_cycle = True

    if total_instances <= _EXACT_BOUNDS_INSTANCE_LIMIT or (
        not active_has_cycle and active_instances <= _EXACT_BOUNDS_INSTANCE_LIMIT
    ):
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
                if inst.ref_idx is None or inst.ref_idx not in has_verts or inst.ref_idx in ancestors:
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

    # Large DAG / cyclic fallback: bottom-up 8-corner AABB propagation with
    # empty-subtree pruning and (blocked, visited) cycle-safe memoisation.
    dag_bounds_memo: Dict[Any, Tuple[Optional[np.ndarray], Optional[np.ndarray]]] = {}
    cyc_bounds_memo: Dict[
        Any,
        List[Tuple[Optional[np.ndarray], Optional[np.ndarray], FrozenSet[int], FrozenSet[int]]],
    ] = {}
    bounds_visits = 0

    def _subtree_bounds(
        dkey: Any, defn: Definition, ancestors: set[int]
    ) -> Tuple[Optional[np.ndarray], Optional[np.ndarray], FrozenSet[int], FrozenSet[int], bool]:
        nonlocal bounds_visits
        cached = dag_bounds_memo.get(dkey)
        if cached is not None:
            return cached[0], cached[1], _EMPTY_FROZEN, _EMPTY_FROZEN, False
        for cmin_c, cmax_c, c_blocked, c_visited in cyc_bounds_memo.get(dkey, ()):
            if c_blocked <= ancestors and c_visited.isdisjoint(ancestors):
                return cmin_c, cmax_c, c_blocked, c_visited, True
        bounds_visits += 1
        verts = _get_verts(dkey, defn)
        bmin: Optional[np.ndarray] = np.min(verts, axis=0) if verts.shape[0] > 0 else None
        bmax: Optional[np.ndarray] = np.max(verts, axis=0) if verts.shape[0] > 0 else None
        if bounds_visits > _MAX_CYCLE_VISITS:
            return bmin, bmax, frozenset(ancestors), _EMPTY_FROZEN, True

        blocked: set[int] = set()
        desc_visited: set[int] = set()
        any_blocked = False
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in has_verts:
                continue
            if ref in ancestors:
                blocked.add(ref)
                any_blocked = True
                continue
            child_def = model.definitions.get(ref)
            if child_def is None:
                continue
            ancestors.add(ref)
            cmin, cmax, sub_b, sub_v, sub_any = _subtree_bounds(ref, child_def, ancestors)
            ancestors.discard(ref)
            blocked.update(sub_b)
            desc_visited.add(ref)
            desc_visited.update(sub_v)
            if sub_any:
                any_blocked = True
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
        if isinstance(dkey, int):
            blocked.discard(dkey)
        if not any_blocked:
            dag_bounds_memo[dkey] = (bmin, bmax)
            return bmin, bmax, _EMPTY_FROZEN, _EMPTY_FROZEN, False
        res_blocked = frozenset(blocked)
        res_desc = frozenset(desc_visited)
        bucket = cyc_bounds_memo.setdefault(dkey, [])
        if len(bucket) < 4:
            bucket.append((bmin, bmax, res_blocked, res_desc))
        return bmin, bmax, res_blocked, res_desc, True

    rmin, rmax, _, _, _ = _subtree_bounds("ROOT", model.root, set())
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


# ── Exact point-to-surface (point-to-triangle) distance engine ──────────────


def _extract_world_triangles(
    model: SkpModel,
    *,
    include_hidden: bool,
    scale: float,
    max_triangles: int = _SURFACE_TRIANGLE_LIMIT,
) -> Tuple[int, Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]]]:
    """Count world triangles in ``O(|defs| + |insts|)`` and extract them if within limit.

    Returns ``(total_tris, (v0, v1, v2))`` where each array has shape
    ``(total_tris, 3)`` in ``units`` (float64), or ``(total_tris, None)`` when
    ``total_tris == 0`` or ``total_tris > max_triangles``.
    """
    local_cache: Dict[Any, _LocalDefTris] = {}

    def _get_local(dkey: Any, defn: Definition) -> _LocalDefTris:
        cached = local_cache.get(dkey)
        if cached is None:
            cached = _triangulate_definition_local(defn, model, include_hidden=include_hidden)
            local_cache[dkey] = cached
        return cached

    has_tris = _reachable_nonempty_defs(
        model,
        include_hidden=include_hidden,
        is_nonempty=lambda k, d: _get_local(k, d).v0.shape[0] > 0,
    )
    if "ROOT" not in has_tris:
        return 0, None

    limit_cap = max_triangles + 1
    count_memo: Dict[Any, int] = {}
    cyc_count_memo: Dict[Any, List[Tuple[int, FrozenSet[int], FrozenSet[int]]]] = {}
    count_visits = 0

    def _count_subtree(
        dkey: Any, defn: Definition, ancestors: set[int]
    ) -> Tuple[int, FrozenSet[int], FrozenSet[int], bool]:
        nonlocal count_visits
        cached = count_memo.get(dkey)
        if cached is not None:
            return cached, _EMPTY_FROZEN, _EMPTY_FROZEN, False
        for c_total, c_blocked, c_visited in cyc_count_memo.get(dkey, ()):
            if c_blocked <= ancestors and c_visited.isdisjoint(ancestors):
                return c_total, c_blocked, c_visited, True
        count_visits += 1
        if count_visits > _MAX_CYCLE_VISITS:
            return limit_cap, frozenset(ancestors), _EMPTY_FROZEN, True

        total = int(_get_local(dkey, defn).v0.shape[0])
        # Group parallel edges to the same non-empty child so a cyclic doubling
        # chain (2 instances per level) evaluates each level once, not 2^depth times.
        child_mults: Dict[int, int] = defaultdict(int)
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in has_tris:
                continue
            child_mults[ref] += 1

        blocked: set[int] = set()
        desc_visited: set[int] = set()
        any_blocked = False
        for ref, mult in child_mults.items():
            if ref in ancestors:
                blocked.add(ref)
                any_blocked = True
                continue
            child_def = model.definitions.get(ref)
            if child_def is None:
                continue
            ancestors.add(ref)
            sub_n, sub_b, sub_v, sub_any = _count_subtree(ref, child_def, ancestors)
            ancestors.discard(ref)
            blocked.update(sub_b)
            desc_visited.add(ref)
            desc_visited.update(sub_v)
            if sub_any:
                any_blocked = True
            total += sub_n * mult
            if total >= limit_cap:
                total = limit_cap
                any_blocked = True
                break
        if isinstance(dkey, int):
            blocked.discard(dkey)
        if not any_blocked:
            count_memo[dkey] = total
            return total, _EMPTY_FROZEN, _EMPTY_FROZEN, False
        res_blocked = frozenset(blocked)
        res_desc = frozenset(desc_visited)
        bucket = cyc_count_memo.setdefault(dkey, [])
        if len(bucket) < 4:
            bucket.append((total, res_blocked, res_desc))
        return total, res_blocked, res_desc, True

    total_tris, _, _, _ = _count_subtree("ROOT", model.root, set())
    if total_tris == 0 or total_tris > max_triangles:
        return total_tris, None

    out_v0 = np.empty((total_tris, 3), dtype=np.float64)
    out_v1 = np.empty((total_tris, 3), dtype=np.float64)
    out_v2 = np.empty((total_tris, 3), dtype=np.float64)
    cursor = 0

    def _emit_subtree(dkey: Any, defn: Definition, world_m: np.ndarray, ancestors: set[int]) -> None:
        nonlocal cursor
        local = _get_local(dkey, defn)
        k = int(local.v0.shape[0])
        if k > 0:
            rot_t = world_m[:3, :3].T * scale
            trans = world_m[:3, 3] * scale
            out_v0[cursor : cursor + k] = local.v0 @ rot_t + trans
            out_v1[cursor : cursor + k] = local.v1 @ rot_t + trans
            out_v2[cursor : cursor + k] = local.v2 @ rot_t + trans
            cursor += k
        for inst in defn.instances:
            if not include_hidden and inst.hidden:
                continue
            ref = inst.ref_idx
            if ref is None or ref not in has_tris or ref in ancestors:
                continue
            if count_memo.get(ref) == 0:
                continue
            child_def = model.definitions.get(ref)
            if child_def is None:
                continue
            child_m = world_m @ _normalize_matrix_4x4(inst.matrix)
            ancestors.add(ref)
            _emit_subtree(ref, child_def, child_m, ancestors)
            ancestors.discard(ref)

    _emit_subtree("ROOT", model.root, _IDENTITY_4X4, set())
    if cursor < total_tris:
        out_v0 = out_v0[:cursor]
        out_v1 = out_v1[:cursor]
        out_v2 = out_v2[:cursor]
    return cursor, (out_v0, out_v1, out_v2)


def _points_to_triangles_d2(
    pts: np.ndarray,
    v0: np.ndarray,
    ab: np.ndarray,
    ac: np.ndarray,
    aa: np.ndarray,
    ab_dot_ac: np.ndarray,
    cc: np.ndarray,
) -> np.ndarray:
    """Exact squared Euclidean distance from each point in ``pts`` (M, 3) to triangles (K, 3).

    Implements Ericson's 7-Voronoi-region closest-point-on-triangle algorithm
    (Real-Time Collision Detection §5.1.5) in vectorized float64 NumPy.
    """
    ap_x = pts[:, None, 0] - v0[None, :, 0]
    ap_y = pts[:, None, 1] - v0[None, :, 1]
    ap_z = pts[:, None, 2] - v0[None, :, 2]

    ab_x = ab[None, :, 0]
    ab_y = ab[None, :, 1]
    ab_z = ab[None, :, 2]
    ac_x = ac[None, :, 0]
    ac_y = ac[None, :, 1]
    ac_z = ac[None, :, 2]

    d1 = ap_x * ab_x + ap_y * ab_y + ap_z * ab_z
    d2 = ap_x * ac_x + ap_y * ac_y + ap_z * ac_z
    d3 = d1 - aa[None, :]
    d4 = d2 - ab_dot_ac[None, :]
    d5 = d1 - ab_dot_ac[None, :]
    d6 = d2 - cc[None, :]

    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2

    # Region 7: interior of triangle ABC
    denom = va + vb + vc
    good_interior = denom > 1e-30
    safe_denom = np.where(good_interior, denom, 1.0)
    s = np.where(good_interior, vb / safe_denom, 0.0)
    t = np.where(good_interior, vc / safe_denom, 0.0)

    # Region 6: edge BC
    d4_m_d3 = d4 - d3
    d5_m_d6 = d5 - d6
    m6 = (va <= 0.0) & (d4_m_d3 >= 0.0) & (d5_m_d6 >= 0.0)
    denom6 = d4_m_d3 + d5_m_d6
    w6 = np.where(denom6 > 0.0, d4_m_d3 / np.where(denom6 > 0.0, denom6, 1.0), 0.0)
    s = np.where(m6, 1.0 - w6, s)
    t = np.where(m6, w6, t)

    # Region 5: edge AC
    m5 = (vb <= 0.0) & (d2 >= 0.0) & (d6 <= 0.0)
    denom5 = d2 - d6
    w5 = np.where(denom5 > 0.0, d2 / np.where(denom5 > 0.0, denom5, 1.0), 0.0)
    s = np.where(m5, 0.0, s)
    t = np.where(m5, w5, t)

    # Region 4: vertex C
    m4 = (d6 >= 0.0) & (d5 <= d6)
    s = np.where(m4, 0.0, s)
    t = np.where(m4, 1.0, t)

    # Region 3: edge AB
    m3 = (vc <= 0.0) & (d1 >= 0.0) & (d3 <= 0.0)
    denom3 = d1 - d3
    v3 = np.where(denom3 > 0.0, d1 / np.where(denom3 > 0.0, denom3, 1.0), 0.0)
    s = np.where(m3, v3, s)
    t = np.where(m3, 0.0, t)

    # Region 2: vertex B
    m2 = (d3 >= 0.0) & (d4 <= d3)
    s = np.where(m2, 1.0, s)
    t = np.where(m2, 0.0, t)

    # Region 1: vertex A
    m1 = (d1 <= 0.0) & (d2 <= 0.0)
    s = np.where(m1, 0.0, s)
    t = np.where(m1, 0.0, t)

    rx = ap_x - s * ab_x - t * ac_x
    ry = ap_y - s * ab_y - t * ac_y
    rz = ap_z - s * ab_z - t * ac_z
    d2_mat = rx * rx + ry * ry + rz * rz
    return np.min(d2_mat, axis=1)


class _TriangleSurfaceIndex:
    """AABB-pruned spatial leaf index for exact batched point-to-surface queries."""

    def __init__(self, v0: np.ndarray, v1: np.ndarray, v2: np.ndarray) -> None:
        n_tris = int(v0.shape[0])
        tri_min = np.minimum(np.minimum(v0, v1), v2)
        tri_max = np.maximum(np.maximum(v0, v1), v2)

        if n_tris <= 128:
            perm = np.arange(n_tris, dtype=np.intp)
            leaf_starts = np.array([0], dtype=np.intp)
            leaf_ends = np.array([n_tris], dtype=np.intp)
            leaf_bmin = np.min(tri_min, axis=0, keepdims=True)
            leaf_bmax = np.max(tri_max, axis=0, keepdims=True)
        else:
            centroids = (v0 + v1 + v2) * (1.0 / 3.0)
            leaf_size = max(48, min(96, n_tris // 1024))
            order = np.arange(n_tris, dtype=np.intp)
            starts_list: List[int] = []
            ends_list: List[int] = []
            bmin_list: List[np.ndarray] = []
            bmax_list: List[np.ndarray] = []

            stack: List[Tuple[int, int]] = [(0, n_tris)]
            while stack:
                lo, hi = stack.pop()
                count = hi - lo
                if count <= leaf_size:
                    sl = order[lo:hi]
                    starts_list.append(lo)
                    ends_list.append(hi)
                    bmin_list.append(np.min(tri_min[sl], axis=0))
                    bmax_list.append(np.max(tri_max[sl], axis=0))
                    continue
                sl = order[lo:hi]
                c_sl = centroids[sl]
                span = np.max(c_sl, axis=0) - np.min(c_sl, axis=0)
                axis = int(np.argmax(span))
                mid_rel = count // 2
                part = np.argpartition(c_sl[:, axis], mid_rel)
                order[lo:hi] = sl[part]
                mid = lo + mid_rel
                stack.append((mid, hi))
                stack.append((lo, mid))

            perm = order
            leaf_starts = np.asarray(starts_list, dtype=np.intp)
            leaf_ends = np.asarray(ends_list, dtype=np.intp)
            leaf_bmin = np.asarray(bmin_list, dtype=np.float64)
            leaf_bmax = np.asarray(bmax_list, dtype=np.float64)

        self._v0 = np.ascontiguousarray(v0[perm])
        self._ab = np.ascontiguousarray(v1[perm] - self._v0)
        self._ac = np.ascontiguousarray(v2[perm] - self._v0)
        self._aa = np.sum(self._ab * self._ab, axis=1)
        self._ab_dot_ac = np.sum(self._ab * self._ac, axis=1)
        self._cc = np.sum(self._ac * self._ac, axis=1)
        self._leaf_starts = leaf_starts
        self._leaf_ends = leaf_ends
        self._leaf_bmin = leaf_bmin
        self._leaf_bmax = leaf_bmax
        self._num_leaves = int(leaf_starts.shape[0])

    def _eval_leaf(self, pts: np.ndarray, leaf_idx: int) -> np.ndarray:
        lo = int(self._leaf_starts[leaf_idx])
        hi = int(self._leaf_ends[leaf_idx])
        return _points_to_triangles_d2(
            pts,
            self._v0[lo:hi],
            self._ab[lo:hi],
            self._ac[lo:hi],
            self._aa[lo:hi],
            self._ab_dot_ac[lo:hi],
            self._cc[lo:hi],
        )

    def min_distances(self, points: np.ndarray, *, chunk: int = 256) -> np.ndarray:
        """Return exact Euclidean distance from each row of ``points`` to the surface."""
        pts_all = np.asarray(points, dtype=np.float64)
        n_pts = int(pts_all.shape[0])
        if n_pts == 0:
            return np.zeros((0,), dtype=np.float64)

        out = np.empty((n_pts,), dtype=np.float64)
        if self._num_leaves == 1:
            for start in range(0, n_pts, chunk):
                end = min(start + chunk, n_pts)
                d2 = self._eval_leaf(pts_all[start:end], 0)
                out[start:end] = np.sqrt(np.maximum(0.0, d2))
            return out

        bmin = self._leaf_bmin
        bmax = self._leaf_bmax
        for start in range(0, n_pts, chunk):
            end = min(start + chunk, n_pts)
            p = pts_all[start:end]
            m = end - start

            # Vectorized point-to-leaf-AABB squared distances, shape (m, L)
            dx = np.maximum(
                0.0, np.maximum(bmin[None, :, 0] - p[:, None, 0], p[:, None, 0] - bmax[None, :, 0])
            )
            dy = np.maximum(
                0.0, np.maximum(bmin[None, :, 1] - p[:, None, 1], p[:, None, 1] - bmax[None, :, 1])
            )
            dz = np.maximum(
                0.0, np.maximum(bmin[None, :, 2] - p[:, None, 2], p[:, None, 2] - bmax[None, :, 2])
            )
            box_d2 = dx * dx + dy * dy + dz * dz

            # Pass 1: evaluate each point's closest AABB leaf for a tight initial upper bound
            best_d2 = np.full((m,), np.inf, dtype=np.float64)
            nearest = np.argmin(box_d2, axis=1)
            for leaf_idx in np.unique(nearest):
                l_int = int(leaf_idx)
                mask = nearest == leaf_idx
                p_idx = np.flatnonzero(mask)
                best_d2[p_idx] = self._eval_leaf(p[p_idx], l_int)
                box_d2[p_idx, l_int] = np.inf

            # Pass 2: exact AABB-pruned refinement on any leaf closer than best_d2
            active_mask = box_d2 < best_d2[:, None]
            cand_leaves = np.flatnonzero(np.any(active_mask, axis=0))
            if cand_leaves.size > 0:
                min_box = np.min(box_d2[:, cand_leaves], axis=0)
                leaf_order = cand_leaves[np.argsort(min_box, kind="mergesort")]
                for leaf_idx in leaf_order:
                    l_int = int(leaf_idx)
                    p_idx = np.flatnonzero(box_d2[:, l_int] < best_d2)
                    if p_idx.size == 0:
                        continue
                    d2 = self._eval_leaf(p[p_idx], l_int)
                    best_d2[p_idx] = np.minimum(best_d2[p_idx], d2)

            out[start:end] = np.sqrt(np.maximum(0.0, best_d2))
        return out


def _distances_to_model_surface(
    src_points: np.ndarray,
    dst_model: SkpModel,
    dst_surface_area: float,
    *,
    num_points: int,
    seed: int,
    include_hidden: bool,
    units: str,
    scale: float,
    max_surface_triangles: int = _SURFACE_TRIANGLE_LIMIT,
) -> Tuple[np.ndarray, str, float]:
    """Measure distance from ``src_points`` to ``dst_model``'s surface (or dense cloud fallback).

    Returns ``(distances, method, noise_floor)`` where ``method`` is ``"surface"``
    (exact point-to-triangle distance, ``noise_floor == 0.0``) or
    ``"dense_point_cloud"`` (when ``dst_model`` exceeds ``max_surface_triangles``,
    with ``noise_floor`` equal to the expected 2-D Poisson sampling spacing).
    """
    _, tris = _extract_world_triangles(
        dst_model,
        include_hidden=include_hidden,
        scale=scale,
        max_triangles=max_surface_triangles,
    )
    if tris is not None:
        index = _TriangleSurfaceIndex(*tris)
        return index.min_distances(src_points), "surface", 0.0

    dense_n = min(
        _DENSE_FALLBACK_MAX_POINTS,
        max(_DENSE_FALLBACK_MIN_POINTS, int(num_points) * _DENSE_FALLBACK_MULTIPLIER),
    )
    dense_seed = (int(seed) + _DENSE_SEED_OFFSET) & 0xFFFFFFFF
    dense_cloud = _sample_point_cloud_impl(
        dst_model,
        num_points=dense_n,
        seed=dense_seed,
        include_hidden=include_hidden,
        units=units,
        points_dtype=np.float64,
        points_only=True,
    )
    dists = _min_euclidean_distances(src_points, dense_cloud.points)
    noise_floor = 0.5 * math.sqrt(max(0.0, float(dst_surface_area)) / float(dense_n))
    return dists, "dense_point_cloud", noise_floor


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
    unread_root_entities: int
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
            "unread_root_entities": self.unread_root_entities,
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
    distance_method: str = "surface"
    distance_noise_floor: Optional[float] = 0.0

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
            "distance_method": self.distance_method,
            "distance_noise_floor": _opt_clean_float(self.distance_noise_floor),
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
            if self.reference_metrics is not None:
                ref_unread = self.reference_metrics.unread_root_entities
                ref_warn = " [PARTIAL READ]" if ref_unread > 0 else ""
                lines.append(f"Unread:    reference={ref_unread} root entities{ref_warn}")
            return "\n".join(lines)

        assert self.metrics is not None
        m = self.metrics
        ver_part = f" ({_escape_control_chars(m.version)})" if m.version else ""
        partial_part = (
            f" [PARTIAL READ: {m.unread_root_entities} unread root entities]"
            if m.unread_root_entities > 0
            else ""
        )
        lines.append(f"Opens:     yes{ver_part}{partial_part}")
        if self.reference_metrics is not None:
            ref_unread = self.reference_metrics.unread_root_entities
            ref_warn = " [PARTIAL READ]" if ref_unread > 0 else ""
            lines.append(
                f"Unread:    candidate={m.unread_root_entities}, "
                f"reference={ref_unread} root entities{ref_warn}"
            )
        else:
            lines.append(f"Unread:    {m.unread_root_entities} root entities")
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
                if c.distance_method == "dense_point_cloud" and c.distance_noise_floor is not None:
                    method_note = (
                        f"method={c.distance_method}, "
                        f"noise_floor~{c.distance_noise_floor:.4f} {len_u}"
                    )
                else:
                    nf_val = c.distance_noise_floor if c.distance_noise_floor is not None else 0.0
                    method_note = f"method={c.distance_method}, noise_floor={nf_val:.4f} {len_u}"
                lines.append(
                    f"  Cloud:   chamfer_l1={c.chamfer_l1:.4f} {len_u}, "
                    f"chamfer_l2={c.chamfer_l2:.6f} {area_u}, "
                    f"hausdorff={c.hausdorff:.4f} {len_u}, "
                    f"F1@{c.f_score_threshold:.4f}{len_u}={c.f_score:.4f} "
                    f"(P={c.precision:.4f}, R={c.recall:.4f}, n={c.num_points}, {method_note})"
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
        unread_root_entities=int(getattr(model, "unread_root_entities", 0) or 0),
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
    distance_method: str = "skipped"
    distance_noise_floor: Optional[float] = None

    if num_points > 0:
        scale = _unit_scale(units)
        cand_cloud = _sample_point_cloud_impl(
            cand_model,
            num_points=num_points,
            seed=seed,
            include_hidden=include_hidden,
            units=units,
            points_dtype=np.float64,
            points_only=True,
        )
        ref_cloud = _sample_point_cloud_impl(
            ref_model,
            num_points=num_points,
            seed=seed,
            include_hidden=include_hidden,
            units=units,
            points_dtype=np.float64,
            points_only=True,
        )
        if cand_cloud.num_points > 0 and ref_cloud.num_points > 0:
            d_c2r, meth_c2r, nf_c2r = _distances_to_model_surface(
                cand_cloud.points,
                ref_model,
                ref_cloud.total_surface_area,
                num_points=num_points,
                seed=seed,
                include_hidden=include_hidden,
                units=units,
                scale=scale,
            )
            d_r2c, meth_r2c, nf_r2c = _distances_to_model_surface(
                ref_cloud.points,
                cand_model,
                cand_cloud.total_surface_area,
                num_points=num_points,
                seed=seed,
                include_hidden=include_hidden,
                units=units,
                scale=scale,
            )
            distance_method = (
                "surface"
                if (meth_c2r == "surface" and meth_r2c == "surface")
                else "dense_point_cloud"
            )
            distance_noise_floor = _clean_float(0.5 * (nf_c2r + nf_r2c))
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
        distance_method=distance_method,
        distance_noise_floor=distance_noise_floor,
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
