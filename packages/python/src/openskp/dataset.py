"""Deterministic, parallel dataset builder for SketchUp ``.skp`` corpora (#731).

Turns a folder of ``.skp`` models (2021+ VFF and classic SketchUp 3–2020 MFC)
into machine-learning-ready records using OpenSKP's existing reader
(:class:`~openskp.model.SkpFile`, :class:`~openskp.model.SkpModel`, and scene
triangulation/transform helpers):

- ``models.jsonl`` — one deterministic JSON object per successfully read model
  (mesh summary, integer label vocabularies, scene graph with definitions,
  placed instances and 4x4 transforms, text/dimension/name/description fields,
  model and scene cameras, and partial-read diagnostics);
- ``arrays/<model_id>.npz`` — compressed, timestamp-free NumPy arrays per model
  (world-space triangle mesh ``vertices``, ``normals``, ``uvs``, ``triangles``,
  ``triangle_face_index``, per-face integer labels ``face_tag``,
  ``face_material``, ``face_back_material``, ``face_definition``,
  ``face_instance_path``, and scene-graph ``instance_local_matrices`` /
  ``instance_world_matrices``);
- ``models.parquet`` — optional Parquet mirror of ``models.jsonl`` written
  automatically when ``pyarrow`` is installed (or controlled via ``parquet=``);
- ``summary.json`` — deterministic build manifest reporting counts, partially
  read / warned files (``unread_root_entities``, ``warnings``), and failed or
  timed-out files.
"""

from __future__ import annotations

import argparse
import collections
import ctypes
import gc
import hashlib
import io
import json
import logging
import math
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import _core
from ._face_groups import compute_face_uv, face_uv_basis, reconstruct_loop_vertices
from .errors import SkpParseError
from .instanced_scene import INCHES_TO_M, _is_generic_definition_name
from .legacy import is_legacy
from .model import Definition, Material, Page, SkpFile, SkpModel, ViewCamera, _paused_cyclic_gc
from .scene import _original_image_mime, _sniff_image_mime, _warn_skipped_texture

__all__ = [
    "SCHEMA_VERSION",
    "DatasetPartialFile",
    "DatasetFailedFile",
    "DatasetBuildSummary",
    "build",
    "extract_model",
]

SCHEMA_VERSION = "1.0"

_SLUG_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_FIXED_ZIP_DATETIME = (1980, 1, 1, 0, 0, 0)
_MAX_SCENE_GRAPH_NODES = 2_000_000
_MAX_EXPANDED_FACES = 25_000_000
_MIN_PARALLEL_COMMIT_BYTES = 10 * (1024**3)


@dataclass(frozen=True)
class DatasetPartialFile:
    """A model that succeeded with ``unread_root_entities > 0`` or reader warnings."""

    source_file: str
    model_id: str
    unread_root_entities: int
    warnings: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "model_id": self.model_id,
            "unread_root_entities": self.unread_root_entities,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class DatasetFailedFile:
    """A ``.skp`` file that could not be parsed or timed out."""

    source_file: str
    reason: str
    stage: str
    error: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_file": self.source_file,
            "reason": self.reason,
            "stage": self.stage,
            "error": self.error,
        }


@dataclass(frozen=True)
class DatasetBuildSummary:
    """Result returned by :func:`build` and persisted (without wall-clock timing) to ``summary.json``."""

    schema_version: str
    total_files: int
    succeeded_count: int
    partial_read_count: int
    warning_file_count: int
    failed_count: int
    parquet_written: bool
    totals: Dict[str, int]
    partial_files: Tuple[DatasetPartialFile, ...]
    failed_files: Tuple[DatasetFailedFile, ...]
    elapsed_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Deterministic JSON dictionary written to ``summary.json`` (no timestamps)."""
        return {
            "schema_version": self.schema_version,
            "total_files": self.total_files,
            "succeeded_count": self.succeeded_count,
            "partial_read_count": self.partial_read_count,
            "warning_file_count": self.warning_file_count,
            "failed_count": self.failed_count,
            "parquet_written": self.parquet_written,
            "totals": dict(self.totals),
            "partial_files": [p.to_dict() for p in self.partial_files],
            "failed_files": [f.to_dict() for f in self.failed_files],
        }

    def format_text(self) -> str:
        t = self.totals
        lines = [
            f"Dataset build complete ({self.succeeded_count}/{self.total_files} models, {self.elapsed_seconds:.2f}s)",
            f"  Partial reads: {self.partial_read_count} (files with warnings: {self.warning_file_count})",
            f"  Failed files:  {self.failed_count}",
            f"  Parquet:       {'written (models.parquet)' if self.parquet_written else 'skipped'}",
            f"  Faces:         {t.get('faces', 0)} ({t.get('triangles', 0)} triangles, {t.get('vertices', 0)} vertices)",
            f"  Labels:        {t.get('distinct_tags', 0)} tags, {t.get('distinct_materials', 0)} materials, "
            f"{t.get('distinct_definitions', 0)} definitions, {t.get('placed_instances', 0)} placed instances",
            f"  Annotations:   {t.get('texts', 0)} texts, {t.get('dimensions', 0)} dimensions, {t.get('scenes', 0)} scenes",
        ]
        if self.partial_files:
            lines.append("  Partially read / warned files:")
            for pf in self.partial_files:
                lines.append(
                    f"    - {pf.source_file}: unread_root_entities={pf.unread_root_entities}, "
                    f"warnings={len(pf.warnings)}"
                )
        if self.failed_files:
            lines.append("  Failed files:")
            for ff in self.failed_files:
                lines.append(f"    - {ff.source_file} [{ff.reason}/{ff.stage}]: {ff.error}")
        return "\n".join(lines)


class _WarningCollector(logging.Handler):
    """Thread-local / process-local handler collecting unique ``openskp.*`` warning messages."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: List[str] = []
        self._seen: set[str] = set()

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if msg and msg not in self._seen:
            self._seen.add(msg)
            self.messages.append(msg)


def _clean_float(val: float) -> float:
    v = float(val)
    if not math.isfinite(v) or v == 0.0:
        return 0.0
    return v


def _clean_float_list(vals: Sequence[float]) -> List[float]:
    return [_clean_float(x) for x in vals]


def _normalize_float_array(arr: np.ndarray) -> np.ndarray:
    """Ensure little-endian ``float32`` with ``-0.0`` and non-finite values canonicalized."""
    out = np.asarray(arr, dtype="<f4").copy()
    bad_or_zero = (~np.isfinite(out)) | (out == 0.0)
    if np.any(bad_or_zero):
        out[bad_or_zero] = np.float32(0.0)
    return out


def _write_deterministic_npz(npz_path: pathlib.Path, arrays: Dict[str, np.ndarray]) -> None:
    """Write a standard ``.npz`` archive with sorted entries, no pickle, and fixed ZIP headers."""
    npz_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(npz_path, mode="w") as zf:
        for key in sorted(arrays):
            arr = arrays[key]
            buf = io.BytesIO()
            np.lib.format.write_array(buf, arr, version=(1, 0), allow_pickle=False)
            zinfo = zipfile.ZipInfo(filename=f"{key}.npy", date_time=_FIXED_ZIP_DATETIME)
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.create_system = 0
            zinfo.external_attr = 0o600 << 16
            zinfo.flag_bits = 0
            zf.writestr(zinfo, buf.getvalue(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def _skp_matrix_to_yup_m_rowmajor(skp_mat: Sequence[float]) -> np.ndarray:
    """Convert a 13-element SketchUp matrix (inches, Z-up) to a 4x4 row-major matrix (metres, Y-up).

    Matches :func:`openskp.instanced_scene._to_gltf_matrix`: under the axis
    change ``C: (x, y, z) -> (x, z, -y)``, ``M_yup = C * M_skp * C^-1`` with
    translation scaled from inches to metres (``* 0.0254``), so
    ``p_world_yup_m = M_yup[:3, :3] @ p_local_yup_m + M_yup[:3, 3]`` and parent
    * child composition ``M_parent @ M_child`` matches ``multiply_matrices``
    identically.
    """
    m = _core._fold_scale(list(skp_mat)) if skp_mat else [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1.0]
    a, b, c = float(m[0]), float(m[1]), float(m[2])
    d, e, f = float(m[3]), float(m[4]), float(m[5])
    g, h, i = float(m[6]), float(m[7]), float(m[8])
    tx = float(m[9]) if len(m) > 9 else 0.0
    ty = float(m[10]) if len(m) > 10 else 0.0
    tz = float(m[11]) if len(m) > 11 else 0.0
    return np.array(
        [
            [a, c, -b, tx * INCHES_TO_M],
            [g, i, -h, tz * INCHES_TO_M],
            [-d, -f, e, -ty * INCHES_TO_M],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _pt_in_to_yup_m(pt: Tuple[float, float, float]) -> List[float]:
    return [
        _clean_float(pt[0] * INCHES_TO_M),
        _clean_float(pt[2] * INCHES_TO_M),
        _clean_float(-pt[1] * INCHES_TO_M),
    ]


def _vec_to_yup(vec: Tuple[float, float, float]) -> List[float]:
    return [
        _clean_float(vec[0]),
        _clean_float(vec[2]),
        _clean_float(-vec[1]),
    ]


@dataclass
class _CompiledDefinition:
    """Cached local-space triangulation of one :class:`Definition` (Y-up metres)."""

    face_count: int
    local_pts_yup_m: np.ndarray        # (V_def, 3) float64
    local_normals_yup: np.ndarray      # (V_def, 3) float64
    local_uv_in: np.ndarray            # (V_def, 2) float64 (inch-space before tile divide)
    vert_face_idx: np.ndarray          # (V_def,) int32 -> 0 .. face_count-1
    local_tris: np.ndarray             # (T_def, 3) int32 -> 0 .. V_def-1
    tri_face_idx: np.ndarray           # (T_def,) int32 -> 0 .. face_count-1
    face_own_tag_idx: np.ndarray       # (F_def,) int32 -> -1 when untagged/Layer0, else cand_tag idx
    face_own_mat_idx: np.ndarray       # (F_def,) int32 -> -1 when unpainted, else cand_mat idx
    face_own_back_mat_idx: np.ndarray  # (F_def,) int32 -> -1 when unpainted, else cand_mat idx
    face_own_tile_scale: np.ndarray    # (F_def, 2) float64 -> own front texture (w, h), or (1, 1)


def _material_tile_scale(mat: Optional[Material]) -> Tuple[float, float]:
    if mat is not None and mat.texture is not None:
        tw = mat.texture.width
        th = mat.texture.height
        return (
            float(tw) if tw and tw > 1e-9 else 1.0,
            float(th) if th and th > 1e-9 else 1.0,
        )
    return (1.0, 1.0)


def _builder_tables(raw_builder: Any) -> Tuple[Any, Any, Any]:
    if isinstance(raw_builder, _core._GeometryBuilder):
        return raw_builder._geometry_tables()
    return raw_builder.vertices, raw_builder.edges, raw_builder.faces


def _compile_definition(
    defn: Definition,
    raw_builder: Any,
    layer_id_to_name: Dict[int, str],
    materials_by_id: Dict[int, Material],
    cand_tag_to_idx: Dict[str, int],
    cand_mat_to_idx: Dict[str, int],
    *,
    include_hidden: bool,
) -> _CompiledDefinition:
    """Triangulate a definition's faces once in local space using OpenSKP's reader helpers."""
    if raw_builder is not None:
        verts_map = raw_builder.vertices
        edges_map = raw_builder.edges
        face_iter = raw_builder.faces.values()
        faces_are_dicts = True
    else:
        verts_map = {vid: (v.x, v.y, v.z) for vid, v in defn.vertices.items()}
        edges_map = {eid: (e.v1_id, e.v2_id) for eid, e in defn.edges.items()}
        face_iter = defn.faces.values()
        faces_are_dicts = False

    pts_list: List[Tuple[float, float, float]] = []
    nrm_list: List[Tuple[float, float, float]] = []
    uv_list: List[Tuple[float, float]] = []
    v_fidx_list: List[int] = []
    tris_list: List[Tuple[int, int, int]] = []
    t_fidx_list: List[int] = []
    own_tag_idxs: List[int] = []
    own_front_idxs: List[int] = []
    own_back_idxs: List[int] = []
    own_tiles: List[Tuple[float, float]] = []

    for face in face_iter:
        if faces_are_dicts:
            f_hidden = bool(face.get("hidden", False))
            if not include_hidden and f_hidden:
                continue
            f_layer = face.get("layer")
            f_mat_id = face.get("material_id")
            f_back_mat_id = face.get("back_material_id")
            f_loops = face.get("loops", ())
            f_normal = face.get("normal")
            f_uv_xform = face.get("uv_transform")
        else:
            if not include_hidden and face.hidden:
                continue
            f_layer = face.layer
            f_mat_id = face.material_id
            f_back_mat_id = face.back_material_id
            f_loops = face.loops
            f_normal = face.normal
            f_uv_xform = face.uv_transform

        local_f_idx = len(own_tag_idxs)
        ftag = layer_id_to_name.get(f_layer, "") if f_layer is not None else ""
        own_tag_idxs.append(
            cand_tag_to_idx[ftag] if (ftag and ftag != "Layer0" and ftag in cand_tag_to_idx) else -1
        )
        fm = materials_by_id.get(f_mat_id) if f_mat_id is not None else None
        bm = materials_by_id.get(f_back_mat_id) if f_back_mat_id is not None else None
        own_front_idxs.append(
            cand_mat_to_idx[fm.name] if (fm is not None and fm.name in cand_mat_to_idx) else -1
        )
        own_back_idxs.append(
            cand_mat_to_idx[bm.name] if (bm is not None and bm.name in cand_mat_to_idx) else -1
        )
        own_tiles.append(_material_tile_scale(fm))

        loops: List[List[int]] = []
        for loop in f_loops:
            lv = reconstruct_loop_vertices(loop, edges_map)
            if lv:
                loops.append(lv)
        if not loops:
            continue

        fn = f_normal if f_normal is not None else (0.0, 0.0, 1.0)
        try:
            raw_tris = _core.triangulate_face_3d(verts_map, loops, fn)
        except Exception as exc:
            raise SkpParseError(
                f"Failed to triangulate face: {exc}",
                stage="build_scene",
                definition_id=defn.id,
            ) from exc
        if not raw_tris:
            continue

        xr, yr = face_uv_basis(fn)
        nlen = math.sqrt(fn[0] * fn[0] + fn[1] * fn[1] + fn[2] * fn[2])
        un = (fn[0] / nlen, fn[1] / nlen, fn[2] / nlen) if nlen > 1e-12 else (0.0, 0.0, 1.0)
        un_yup = (un[0], un[2], -un[1])

        face_v_map: Dict[int, int] = {}
        for tri in raw_tris:
            if len(tri) < 3:
                continue
            v0, v1, v2 = tri[0], tri[1], tri[2]
            if v0 not in verts_map or v1 not in verts_map or v2 not in verts_map:
                continue
            mapped: List[int] = []
            for vid in (v0, v1, v2):
                g_idx = face_v_map.get(vid)
                if g_idx is None:
                    p = verts_map[vid]
                    u_in, v_in = compute_face_uv(p, xr, yr, f_uv_xform, 1.0, 1.0)
                    g_idx = len(pts_list)
                    pts_list.append((p[0] * INCHES_TO_M, p[2] * INCHES_TO_M, -p[1] * INCHES_TO_M))
                    nrm_list.append(un_yup)
                    uv_list.append((u_in, v_in))
                    v_fidx_list.append(local_f_idx)
                    face_v_map[vid] = g_idx
                mapped.append(g_idx)
            tris_list.append((mapped[0], mapped[1], mapped[2]))
            t_fidx_list.append(local_f_idx)

    if pts_list:
        pts_arr = np.asarray(pts_list, dtype=np.float64)
        nrm_arr = np.asarray(nrm_list, dtype=np.float64)
        uv_arr = np.asarray(uv_list, dtype=np.float64)
        vf_arr = np.asarray(v_fidx_list, dtype="<i4")
    else:
        pts_arr = np.zeros((0, 3), dtype=np.float64)
        nrm_arr = np.zeros((0, 3), dtype=np.float64)
        uv_arr = np.zeros((0, 2), dtype=np.float64)
        vf_arr = np.zeros((0,), dtype="<i4")

    if tris_list:
        tr_arr = np.asarray(tris_list, dtype="<i4")
        tf_arr = np.asarray(t_fidx_list, dtype="<i4")
    else:
        tr_arr = np.zeros((0, 3), dtype="<i4")
        tf_arr = np.zeros((0,), dtype="<i4")

    return _CompiledDefinition(
        face_count=len(own_tag_idxs),
        local_pts_yup_m=pts_arr,
        local_normals_yup=nrm_arr,
        local_uv_in=uv_arr,
        vert_face_idx=vf_arr,
        local_tris=tr_arr,
        tri_face_idx=tf_arr,
        face_own_tag_idx=np.asarray(own_tag_idxs, dtype="<i4"),
        face_own_mat_idx=np.asarray(own_front_idxs, dtype="<i4"),
        face_own_back_mat_idx=np.asarray(own_back_idxs, dtype="<i4"),
        face_own_tile_scale=(
            np.asarray(own_tiles, dtype=np.float64)
            if own_tiles
            else np.zeros((0, 2), dtype=np.float64)
        ),
    )


def _format_camera(cam: ViewCamera) -> Dict[str, Any]:
    return {
        "eye_in": _clean_float_list(cam.eye),
        "target_in": _clean_float_list(cam.target),
        "up": _clean_float_list(cam.up),
        "eye_yup_m": _pt_in_to_yup_m(cam.eye),
        "target_yup_m": _pt_in_to_yup_m(cam.target),
        "up_yup": _vec_to_yup(cam.up),
        "fov_deg": _clean_float(cam.fov),
        "parallel": bool(cam.parallel),
        "ortho_height_in": _clean_float(cam.ortho_height),
        "ortho_height_m": _clean_float(cam.ortho_height * INCHES_TO_M),
    }


def _format_scene_page(pg: Page) -> Dict[str, Any]:
    return {
        "name": pg.name,
        "selected": bool(pg.selected),
        "use_camera": pg.use_camera,
        "capture_flags": pg.capture_flags,
        "eye_in": _clean_float_list(pg.eye) if pg.eye is not None else None,
        "target_in": _clean_float_list(pg.target) if pg.target is not None else None,
        "up": _clean_float_list(pg.up) if pg.up is not None else None,
        "eye_yup_m": _pt_in_to_yup_m(pg.eye) if pg.eye is not None else None,
        "target_yup_m": _pt_in_to_yup_m(pg.target) if pg.target is not None else None,
        "up_yup": _vec_to_yup(pg.up) if pg.up is not None else None,
        "fov_deg": _clean_float(pg.fov),
        "parallel": bool(pg.parallel),
        "ortho_height_in": _clean_float(pg.ortho_height),
        "ortho_height_m": _clean_float(pg.ortho_height * INCHES_TO_M),
        "hidden_tags": list(pg.hidden_layers),
        "hidden_entity_ids": [int(eid) for eid in pg.hidden_entity_ids],
    }


def _hash_and_header(path: pathlib.Path) -> Tuple[str, bytes]:
    h = hashlib.sha256()
    header = b""
    with path.open("rb") as fh:
        first = fh.read(4 * 1024 * 1024)
        header = first[:512]
        if first:
            h.update(first)
        while True:
            chunk = fh.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest(), header


def extract_model(
    skp_path: str | os.PathLike[str],
    *,
    source_file: Optional[str] = None,
    model_id: Optional[str] = None,
    include_hidden: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, np.ndarray]]:
    """Extract a deterministic JSONL record and NumPy array dictionary for one ``.skp`` file."""
    path = pathlib.Path(skp_path)
    src_rel = source_file if source_file is not None else path.name
    mid = model_id if model_id is not None else _make_slug(src_rel)

    file_sha256, header = _hash_and_header(path)
    fmt = "classic" if is_legacy(header) else "vff"

    openskp_logger = logging.getLogger("openskp")
    collector = _WarningCollector()
    prev_level = openskp_logger.level
    if prev_level > logging.WARNING:
        openskp_logger.setLevel(logging.WARNING)
    openskp_logger.addHandler(collector)
    try:
        skp = SkpFile.open(path)
        with _paused_cyclic_gc():
            model: SkpModel = skp._parse_pipeline(include_geometry=False)
        parsed_raw = skp._parsed or {}
        layer_id_to_name: Dict[int, str] = parsed_raw.get("layer_id_to_name") or {}
        defs_dict_raw: Dict[Any, Any] = parsed_raw.get("defs_dict") or {}

        # Also surface unrecognized-texture warnings matching build_scene(original_textures=True).
        warned_textures: set = set()
        for mat in model.materials:
            if mat.texture is not None and mat.texture.data:
                data_b = mat.texture.data
                if _sniff_image_mime(data_b) is None and _original_image_mime(data_b) is None:
                    _warn_skipped_texture(
                        logging.getLogger("openskp.scene"),
                        warned_textures,
                        mat.name,
                        {"filename": mat.texture.filename},
                        data_b,
                    )
    finally:
        openskp_logger.removeHandler(collector)
        openskp_logger.setLevel(prev_level)

    # Deterministic definition table (ROOT at index 0, then sorted definitions 1..D-1)
    sorted_def_pairs = sorted(
        model.definitions.items(),
        key=lambda kv: (0 if kv[1].name else 1, kv[1].name, kv[1].guid, str(kv[0])),
    )
    raw_def_name_counts = collections.Counter(
        defn.name for _, defn in sorted_def_pairs if defn.name
    )
    raw_def_name_seen: Dict[str, int] = collections.Counter()
    def_id_to_key: Dict[Any, str] = {"ROOT": "ROOT"}
    def_id_to_label: Dict[Any, str] = {"ROOT": "ROOT"}
    def_id_to_index: Dict[Any, int] = {"ROOT": 0}
    for idx, (orig_id, defn) in enumerate(sorted_def_pairs):
        dkey = f"def_{idx}"
        def_id_to_key[orig_id] = dkey
        def_id_to_index[orig_id] = idx + 1
        if not defn.name:
            dlabel = dkey
        elif raw_def_name_counts[defn.name] > 1 or defn.name == "ROOT":
            occ = raw_def_name_seen[defn.name]
            raw_def_name_seen[defn.name] = occ + 1
            dlabel = f"{defn.name}[{occ}]"
        else:
            dlabel = defn.name
        def_id_to_label[orig_id] = dlabel

    # Pre-build candidate tag and material tables before releasing SkpModel
    base_layer_names = {lyr.name for lyr in model.layers if lyr.name}
    cand_tag_set = set(base_layer_names) | {n for n in layer_id_to_name.values() if n} | {"Layer0"}
    cand_tags = sorted(cand_tag_set)
    cand_tag_to_idx = {t: i for i, t in enumerate(cand_tags)}

    base_mat_names = {m.name for m in model.materials if m.name}
    cand_mat_set = set(base_mat_names) | {m.name for m in model.materials_by_id.values() if m.name}
    cand_mats = sorted(cand_mat_set)
    cand_mat_to_idx = {m: i for i, m in enumerate(cand_mats)}

    # Serialize metadata, scene-graph definitions, texts, dimensions, and cameras now
    def _serialize_definition(
        orig_did: Any,
        def_index_val: int,
        def_key: str,
        def_label_str: str,
        d_obj: Definition,
        is_root: bool,
    ) -> Dict[str, Any]:
        if is_root:
            dkind = "root"
        elif d_obj.is_image:
            dkind = "image"
        elif d_obj.is_group:
            dkind = "group"
        else:
            dkind = "component"

        raw_ent = defs_dict_raw.get(orig_did)
        raw_b = raw_ent.get("builder") if isinstance(raw_ent, dict) else None
        if raw_b is not None:
            b_v, b_e, b_f = _builder_tables(raw_b)
            own_v_cnt, own_e_cnt, own_f_cnt = len(b_v), len(b_e), len(b_f)
        else:
            own_v_cnt, own_e_cnt, own_f_cnt = len(d_obj.vertices), len(d_obj.edges), len(d_obj.faces)

        inst_entries: List[Dict[str, Any]] = []
        for inst in d_obj.instances:
            c_idx = def_id_to_index.get(inst.ref_idx, -1)
            c_key = def_id_to_key.get(inst.ref_idx, f"unknown_{inst.ref_idx}")
            c_lbl = def_id_to_label.get(inst.ref_idx, "")
            imat = model.materials_by_id.get(inst.material_id) if inst.material_id is not None else None
            lm4 = _skp_matrix_to_yup_m_rowmajor(inst.matrix)
            inst_entries.append(
                {
                    "name": inst.name,
                    "definition_index": c_idx,
                    "definition_key": c_key,
                    "definition_name": c_lbl,
                    "is_group": bool(inst.is_group),
                    "hidden": bool(inst.hidden),
                    "tag": inst.layer or "Layer0",
                    "material": imat.name if imat is not None else "",
                    "guid": inst.guid,
                    "skp_matrix_in": _clean_float_list(inst.matrix),
                    "local_matrix": _clean_float_list(lm4.reshape(16).tolist()),
                }
            )
        return {
            "definition_index": def_index_val,
            "key": def_key,
            "label": def_label_str,
            "name": d_obj.name if not is_root else "ROOT",
            "description": d_obj.description if not is_root else model.description,
            "guid": d_obj.guid if not is_root else "",
            "kind": dkind,
            "is_group": bool(d_obj.is_group),
            "is_image": bool(d_obj.is_image),
            "always_faces_camera": bool(d_obj.always_faces_camera),
            "own_vertex_count": own_v_cnt,
            "own_edge_count": own_e_cnt,
            "own_face_count": own_f_cnt,
            "instances": inst_entries,
        }

    definitions_json = [
        _serialize_definition("ROOT", 0, "ROOT", "ROOT", model.root, True),
        *[
            _serialize_definition(
                orig_id, def_id_to_index[orig_id], def_id_to_key[orig_id], def_id_to_label[orig_id], defn, False
            )
            for orig_id, defn in sorted_def_pairs
        ],
    ]

    all_owner_defs: List[Tuple[str, Definition]] = [
        ("ROOT", model.root),
        *[(def_id_to_label[orig_id], defn) for orig_id, defn in sorted_def_pairs],
    ]
    text_entries: List[Dict[str, Any]] = []
    dim_entries: List[Dict[str, Any]] = []
    section_names: List[str] = []
    instance_names_set: set[str] = set()

    for owner_name, d_obj in all_owner_defs:
        for inst in d_obj.instances:
            if inst.name:
                instance_names_set.add(inst.name)
        for sp in d_obj.section_planes:
            if sp.name:
                section_names.append(sp.name)
            if sp.label and sp.label != sp.name:
                section_names.append(sp.label)
        for tx in d_obj.texts:
            text_entries.append(
                {
                    "owner": owner_name,
                    "text": tx.text,
                    "tag": tx.layer or "Layer0",
                    "hidden": bool(tx.hidden),
                    "leader_type": int(tx.leader_type),
                    "point_in": _clean_float_list(tx.point) if tx.point is not None else None,
                    "leader_in": _clean_float_list(tx.leader) if tx.leader is not None else None,
                    "screen_position": (
                        _clean_float_list(tx.screen_position)
                        if tx.screen_position is not None
                        else None
                    ),
                }
            )
        for dm in d_obj.dimensions:
            meas_in: Optional[float] = None
            if dm.a is not None and dm.b is not None:
                dx = dm.b[0] - dm.a[0]
                dy = dm.b[1] - dm.a[1]
                dz = dm.b[2] - dm.a[2]
                meas_in = _clean_float(math.sqrt(dx * dx + dy * dy + dz * dz))
            dim_entries.append(
                {
                    "owner": owner_name,
                    "text": dm.text,
                    "measured_length_in": meas_in,
                    "tag": dm.layer or "Layer0",
                    "hidden": bool(dm.hidden),
                    "a_in": _clean_float_list(dm.a) if dm.a is not None else None,
                    "b_in": _clean_float_list(dm.b) if dm.b is not None else None,
                }
            )

    descriptions_list: List[Dict[str, str]] = []
    if model.description:
        descriptions_list.append(
            {
                "owner_kind": "model",
                "owner_name": model.name or "ROOT",
                "description": model.description,
            }
        )
    for orig_id, defn in sorted_def_pairs:
        if defn.description:
            descriptions_list.append(
                {
                    "owner_kind": "definition",
                    "owner_name": def_id_to_label[orig_id],
                    "description": defn.description,
                }
            )

    sorted_layers = sorted(model.layers, key=lambda lyr: lyr.name)
    sorted_materials = sorted(model.materials, key=lambda m: m.name)
    tag_metadata_json = [
        {
            "name": lyr.name,
            "color_rgb": [int(lyr.color_r), int(lyr.color_g), int(lyr.color_b)],
            "hidden": bool(lyr.hidden),
            "line_style": lyr.line_style,
        }
        for lyr in sorted_layers
    ]
    material_metadata_json = [
        {
            "name": m.name,
            "color_rgba": [int(c) for c in m.color],
            "opacity": _clean_float(
                (m.color[3] / 255.0) * m.transparency if len(m.color) >= 4 else m.transparency
            ),
            "has_texture": m.texture is not None,
            "texture_filename": (
                m.texture.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if m.texture is not None and m.texture.filename
                else ""
            ),
            "colorized": bool(m.colorized),
        }
        for m in sorted_materials
    ]
    text_fields_json = {
        "model_name": model.name,
        "model_description": model.description,
        "texts": text_entries,
        "dimension_texts": dim_entries,
        "names": {
            "model": model.name,
            "definitions": sorted({defn.name for _, defn in sorted_def_pairs if defn.name}),
            "instances": sorted(instance_names_set),
            "tags": [lyr.name for lyr in sorted_layers if lyr.name],
            "materials": [m.name for m in sorted_materials if m.name],
            "scenes": [pg.name for pg in model.pages if pg.name],
            "styles": sorted({st.name for st in model.styles if st.name}),
            "section_planes": sorted(set(section_names)),
        },
        "descriptions": descriptions_list,
    }
    cameras_json = {
        "model_camera": _format_camera(model.camera) if model.camera is not None else None,
        "scenes": [_format_scene_page(pg) for pg in model.pages],
    }
    sketchup_ver = model.version.strip("{}")
    model_units = model.units
    unread_root = int(model.unread_root_entities)
    warnings_list = list(collector.messages)
    def_vocab = ["ROOT", *(def_id_to_label[orig_id] for orig_id, _ in sorted_def_pairs)]

    # Build lightweight placement skeletons:
    # did -> (kind, raw_name, [(ref_idx, step, gen, own_tag, own_mat_name, own_mat_idx, own_tile, guid, hidden, matrix), ...])
    def_skeletons: Dict[Any, Tuple[str, str, List[Tuple[Any, str, bool, str, str, int, Tuple[float, float], str, bool, List[float]]]]] = {}
    all_did_objs: List[Tuple[Any, Definition]] = [("ROOT", model.root), *sorted_def_pairs]
    for did, dobj in all_did_objs:
        if did == "ROOT":
            sk_kind = "root"
        elif dobj.is_image:
            sk_kind = "image"
        elif dobj.is_group:
            sk_kind = "group"
        else:
            sk_kind = "component"
        vis_children = []
        for inst in dobj.instances:
            if not include_hidden and inst.hidden:
                continue
            c_def = model.definitions.get(inst.ref_idx)
            if c_def is None:
                continue
            c_def_name = c_def.name or ""
            step = (
                inst.name
                or (c_def_name if c_def_name and not _is_generic_definition_name(c_def_name) else "")
                or f"Component_{inst.ref_idx}"
            )
            gen = not (
                inst.name or (c_def_name and not _is_generic_definition_name(c_def_name))
            )
            c_own_tag = inst.layer or "Layer0"
            c_own_mat = model.materials_by_id.get(inst.material_id) if inst.material_id is not None else None
            c_own_mname = c_own_mat.name if c_own_mat is not None else ""
            c_own_midx = (
                cand_mat_to_idx[c_own_mname]
                if (c_own_mat is not None and c_own_mname in cand_mat_to_idx)
                else -1
            )
            c_own_tile = _material_tile_scale(c_own_mat)
            vis_children.append(
                (
                    inst.ref_idx,
                    step,
                    gen,
                    c_own_tag,
                    c_own_mname,
                    c_own_midx,
                    c_own_tile,
                    inst.guid,
                    bool(inst.hidden),
                    list(inst.matrix),
                )
            )
        def_skeletons[did] = (sk_kind, dobj.name or "", vis_children)

    # O(|D| + |I|) preflight check for cycles and exponential component doubling bombs
    subtree_counts: Dict[Any, int] = {}
    visiting_defs: set = set()

    def _count_expanded_nodes(did: Any) -> int:
        cached_n = subtree_counts.get(did)
        if cached_n is not None:
            return cached_n
        if did in visiting_defs:
            raise SkpParseError(
                "Recursive component definition",
                stage="build_scene",
                definition_id=did if did != "ROOT" else None,
            )
        visiting_defs.add(did)
        total_n = 1
        for child_entry in def_skeletons[did][2]:
            total_n += _count_expanded_nodes(child_entry[0])
            if total_n > _MAX_SCENE_GRAPH_NODES:
                raise SkpParseError(
                    f"Scene graph exceeds {_MAX_SCENE_GRAPH_NODES} placed nodes",
                    stage="build_scene",
                    definition_id=did if did != "ROOT" else None,
                )
        visiting_defs.discard(did)
        subtree_counts[did] = total_n
        return total_n

    _count_expanded_nodes("ROOT")

    # Compile only reachable definitions and immediately drop heavy raw geometry tables
    compiled_cache: Dict[Any, _CompiledDefinition] = {}
    for did, dobj in all_did_objs:
        if did in subtree_counts:
            raw_entry = defs_dict_raw.pop(did, None)
            raw_builder = raw_entry.get("builder") if isinstance(raw_entry, dict) else None
            compiled_cache[did] = _compile_definition(
                dobj,
                raw_builder,
                layer_id_to_name,
                model.materials_by_id,
                cand_tag_to_idx,
                cand_mat_to_idx,
                include_hidden=include_hidden,
            )
        else:
            defs_dict_raw.pop(did, None)
        dobj.vertices.clear()
        dobj.edges.clear()
        dobj.faces.clear()

    # Check total expanded faces ceiling in O(|D| + |I|) before allocating world-space arrays
    subtree_face_counts: Dict[Any, int] = {}

    def _count_expanded_faces(did: Any) -> int:
        cached_f = subtree_face_counts.get(did)
        if cached_f is not None:
            return cached_f
        total_f = compiled_cache[did].face_count
        for child_entry in def_skeletons[did][2]:
            total_f += _count_expanded_faces(child_entry[0])
            if total_f > _MAX_EXPANDED_FACES:
                raise SkpParseError(
                    f"Expanded mesh exceeds {_MAX_EXPANDED_FACES} faces",
                    stage="build_scene",
                    definition_id=did if did != "ROOT" else None,
                )
        subtree_face_counts[did] = total_f
        return total_f

    _count_expanded_faces("ROOT")

    # Release SkpModel + raw parse dictionaries + embedded texture bytes BEFORE world-space expansion
    skp = None  # type: ignore[assignment]
    parsed_raw.clear()
    defs_dict_raw.clear()
    model = None  # type: ignore[assignment]
    all_did_objs.clear()
    all_owner_defs.clear()
    sorted_def_pairs.clear()
    sorted_layers.clear()
    sorted_materials.clear()
    gc.collect()

    # Scene graph walk + vectorized world-space mesh accumulation
    nodes: List[Dict[str, Any]] = []
    local_matrices_list: List[np.ndarray] = []
    world_matrices_list: List[np.ndarray] = []

    vert_chunks: List[np.ndarray] = []
    norm_chunks: List[np.ndarray] = []
    uv_chunks: List[np.ndarray] = []
    tri_chunks: List[np.ndarray] = []
    tri_face_chunks: List[np.ndarray] = []
    face_tag_chunks: List[np.ndarray] = []
    face_mat_chunks: List[np.ndarray] = []
    face_back_mat_chunks: List[np.ndarray] = []
    face_def_chunks: List[np.ndarray] = []
    face_node_chunks: List[np.ndarray] = []
    total_verts = 0
    total_faces = 0

    def walk_node(
        def_id: Any,
        parent_idx: int,
        node_name: str,
        name_is_generated: bool,
        path_str: str,
        own_tag: str,
        placement_tag: str,
        placement_tag_idx: int,
        own_mat_name: str,
        inherited_mat_name: str,
        inherited_mat_idx: int,
        inherited_tile: Tuple[float, float],
        inst_guid: str,
        inst_hidden: bool,
        skp_local_mat: Sequence[float],
        skp_world_mat: Sequence[float],
    ) -> int:
        nonlocal total_verts, total_faces

        node_idx = len(nodes)
        local_m4 = _skp_matrix_to_yup_m_rowmajor(skp_local_mat)
        world_m4 = _skp_matrix_to_yup_m_rowmajor(skp_world_mat)
        local_matrices_list.append(local_m4)
        world_matrices_list.append(world_m4)

        n_kind, _raw_name, vis_children = def_skeletons[def_id]
        def_idx = def_id_to_index[def_id]

        node_rec: Dict[str, Any] = {
            "node_index": node_idx,
            "parent_index": parent_idx,
            "path": path_str,
            "name": node_name,
            "name_is_generated": name_is_generated,
            "definition_index": def_idx,
            "definition_key": def_id_to_key[def_id],
            "definition_name": def_id_to_label[def_id],
            "kind": n_kind,
            "own_tag": own_tag or "Layer0",
            "tag": placement_tag,
            "material": own_mat_name,
            "inherited_material": inherited_mat_name,
            "guid": inst_guid,
            "hidden": bool(inst_hidden),
            "local_matrix": _clean_float_list(local_m4.reshape(16).tolist()),
            "world_matrix": _clean_float_list(world_m4.reshape(16).tolist()),
            "children": [],
        }
        nodes.append(node_rec)

        comp = compiled_cache[def_id]
        f_offset = total_faces

        if comp.face_count > 0:
            eff_tag = np.where(
                comp.face_own_tag_idx >= 0, comp.face_own_tag_idx, np.int32(placement_tag_idx)
            ).astype("<i4", copy=False)
            eff_mat = np.where(
                comp.face_own_mat_idx >= 0, comp.face_own_mat_idx, np.int32(inherited_mat_idx)
            ).astype("<i4", copy=False)
            eff_back = np.where(
                comp.face_own_back_mat_idx >= 0, comp.face_own_back_mat_idx, np.int32(inherited_mat_idx)
            ).astype("<i4", copy=False)

            face_tag_chunks.append(eff_tag)
            face_mat_chunks.append(eff_mat)
            face_back_mat_chunks.append(eff_back)
            face_def_chunks.append(np.full(comp.face_count, def_idx, dtype="<i4"))
            face_node_chunks.append(np.full(comp.face_count, node_idx, dtype="<i4"))
            total_faces += comp.face_count

            if comp.local_pts_yup_m.shape[0] > 0 and comp.local_tris.shape[0] > 0:
                rot3 = world_m4[:3, :3]
                trans3 = world_m4[:3, 3]
                w_pts = comp.local_pts_yup_m @ rot3.T + trans3

                det3 = float(np.linalg.det(rot3))
                if abs(det3) > 1e-12:
                    n_xform = np.linalg.inv(rot3).T
                    w_nrm = comp.local_normals_yup @ n_xform.T
                else:
                    w_nrm = comp.local_normals_yup @ rot3.T
                n_lens = np.linalg.norm(w_nrm, axis=1, keepdims=True)
                good_n = n_lens[:, 0] > 1e-9
                w_nrm_unit = np.zeros_like(w_nrm)
                w_nrm_unit[good_n] = w_nrm[good_n] / n_lens[good_n]
                w_nrm_unit[~good_n, 1] = 1.0

                inh_tile_arr = np.asarray(inherited_tile, dtype=np.float64)
                tile_scales = np.where(
                    comp.face_own_mat_idx[:, None] >= 0, comp.face_own_tile_scale, inh_tile_arr
                )
                w_uv = comp.local_uv_in / tile_scales[comp.vert_face_idx]

                if det3 < 0.0:
                    w_tris = comp.local_tris[:, (0, 2, 1)] + total_verts
                else:
                    w_tris = comp.local_tris + total_verts
                w_tri_f = comp.tri_face_idx + f_offset

                vert_chunks.append(_normalize_float_array(w_pts))
                norm_chunks.append(_normalize_float_array(w_nrm_unit))
                uv_chunks.append(_normalize_float_array(w_uv))
                tri_chunks.append(np.asarray(w_tris, dtype="<i4"))
                tri_face_chunks.append(np.asarray(w_tri_f, dtype="<i4"))
                total_verts += int(w_pts.shape[0])

        step_counts: Dict[str, int] = collections.Counter(ch[1] for ch in vis_children)
        step_seen: Dict[str, int] = collections.Counter()
        child_indices: List[int] = []
        for (
            c_ref,
            step,
            gen,
            c_own_tag,
            c_own_mname,
            c_own_midx,
            c_own_tile,
            c_guid,
            c_hid,
            c_mat,
        ) in vis_children:
            if step_counts[step] > 1:
                occ = step_seen[step]
                step_seen[step] = occ + 1
                unique_step = f"{step}[{occ}]"
            else:
                unique_step = step

            c_path = f"{path_str} / {unique_step}"
            if c_own_tag and c_own_tag != "Layer0" and c_own_tag in cand_tag_to_idx:
                c_eff_tag = c_own_tag
                c_eff_tag_idx = cand_tag_to_idx[c_own_tag]
            else:
                c_eff_tag = placement_tag
                c_eff_tag_idx = placement_tag_idx

            if c_own_midx >= 0:
                c_inh_mname = c_own_mname
                c_inh_midx = c_own_midx
                c_inh_tile = c_own_tile
            else:
                c_inh_mname = inherited_mat_name
                c_inh_midx = inherited_mat_idx
                c_inh_tile = inherited_tile

            c_world_skp = _core.multiply_matrices(list(skp_world_mat), c_mat)
            c_node_idx = walk_node(
                c_ref,
                node_idx,
                step,
                gen,
                c_path,
                c_own_tag,
                c_eff_tag,
                c_eff_tag_idx,
                c_own_mname,
                c_inh_mname,
                c_inh_midx,
                c_inh_tile,
                c_guid,
                c_hid,
                c_mat,
                c_world_skp,
            )
            child_indices.append(c_node_idx)

        node_rec["children"] = child_indices
        return node_idx

    ident_skp = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    walk_node(
        "ROOT",
        -1,
        "ROOT",
        False,
        "ROOT",
        "Layer0",
        "Layer0",
        cand_tag_to_idx["Layer0"],
        "",
        "",
        -1,
        (1.0, 1.0),
        "",
        False,
        ident_skp,
        ident_skp,
    )

    compiled_cache.clear()
    def_skeletons.clear()

    # Assemble NumPy arrays
    if len(vert_chunks) == 1:
        vertices_arr = vert_chunks[0]
        normals_arr = norm_chunks[0]
        uvs_arr = uv_chunks[0]
    elif vert_chunks:
        vertices_arr = np.concatenate(vert_chunks, axis=0)
        normals_arr = np.concatenate(norm_chunks, axis=0)
        uvs_arr = np.concatenate(uv_chunks, axis=0)
    else:
        vertices_arr = np.zeros((0, 3), dtype="<f4")
        normals_arr = np.zeros((0, 3), dtype="<f4")
        uvs_arr = np.zeros((0, 2), dtype="<f4")
    vert_chunks.clear()
    norm_chunks.clear()
    uv_chunks.clear()

    if len(tri_chunks) == 1:
        triangles_arr = tri_chunks[0]
        tri_face_arr = tri_face_chunks[0]
    elif tri_chunks:
        triangles_arr = np.concatenate(tri_chunks, axis=0)
        tri_face_arr = np.concatenate(tri_face_chunks, axis=0)
    else:
        triangles_arr = np.zeros((0, 3), dtype="<i4")
        tri_face_arr = np.zeros((0,), dtype="<i4")
    tri_chunks.clear()
    tri_face_chunks.clear()

    if face_tag_chunks:
        face_tag_arr = np.concatenate(face_tag_chunks, axis=0)
        face_mat_arr = np.concatenate(face_mat_chunks, axis=0)
        face_back_mat_arr = np.concatenate(face_back_mat_chunks, axis=0)
        face_def_arr = np.concatenate(face_def_chunks, axis=0)
        face_inst_path_arr = np.concatenate(face_node_chunks, axis=0)
    else:
        face_tag_arr = np.zeros((0,), dtype="<i4")
        face_mat_arr = np.zeros((0,), dtype="<i4")
        face_back_mat_arr = np.zeros((0,), dtype="<i4")
        face_def_arr = np.zeros((0,), dtype="<i4")
        face_inst_path_arr = np.zeros((0,), dtype="<i4")
    face_tag_chunks.clear()
    face_mat_chunks.clear()
    face_back_mat_chunks.clear()
    face_def_chunks.clear()
    face_node_chunks.clear()

    # Finalize exact tag_vocab and mat_vocab (filtering any unused candidate not in model.layers/materials)
    used_tag_idxs = set(np.unique(face_tag_arr).tolist()) if face_tag_arr.size else set()
    all_tag_set = set(base_layer_names) | {cand_tags[i] for i in used_tag_idxs}
    if not all_tag_set:
        all_tag_set.add("Layer0")
    tag_vocab = sorted(all_tag_set)
    if tag_vocab != cand_tags:
        tag_to_idx = {t: i for i, t in enumerate(tag_vocab)}
        tag_remap = np.asarray([tag_to_idx.get(t, 0) for t in cand_tags], dtype="<i4")
        face_tag_arr = tag_remap[face_tag_arr]
    else:
        tag_to_idx = cand_tag_to_idx

    used_mat_idxs: set[int] = set()
    if face_mat_arr.size:
        used_mat_idxs.update(int(x) for x in np.unique(face_mat_arr[face_mat_arr >= 0]).tolist())
        used_mat_idxs.update(
            int(x) for x in np.unique(face_back_mat_arr[face_back_mat_arr >= 0]).tolist()
        )
    all_mat_set = set(base_mat_names) | {cand_mats[i] for i in used_mat_idxs}
    mat_vocab = sorted(all_mat_set)
    if mat_vocab != cand_mats:
        mat_to_idx = {m: i for i, m in enumerate(mat_vocab)}
        mat_remap = np.asarray([mat_to_idx.get(m, -1) for m in cand_mats], dtype="<i4")
        pos_f = face_mat_arr >= 0
        if np.any(pos_f):
            face_mat_arr = face_mat_arr.copy()
            face_mat_arr[pos_f] = mat_remap[face_mat_arr[pos_f]]
        pos_b = face_back_mat_arr >= 0
        if np.any(pos_b):
            face_back_mat_arr = face_back_mat_arr.copy()
            face_back_mat_arr[pos_b] = mat_remap[face_back_mat_arr[pos_b]]

    instance_path_vocab = [nd["path"] for nd in nodes]

    inst_local_arr = _normalize_float_array(np.stack(local_matrices_list, axis=0))
    inst_world_arr = _normalize_float_array(np.stack(world_matrices_list, axis=0))
    local_matrices_list.clear()
    world_matrices_list.clear()

    if vertices_arr.shape[0] > 0:
        bounds_min: Optional[List[float]] = _clean_float_list(vertices_arr.min(axis=0).tolist())
        bounds_max: Optional[List[float]] = _clean_float_list(vertices_arr.max(axis=0).tolist())
    else:
        bounds_min = None
        bounds_max = None

    layer0_idx = tag_to_idx.get("Layer0", -1)
    tagged_face_count = (
        int(np.count_nonzero(face_tag_arr != layer0_idx))
        if layer0_idx >= 0
        else int(face_tag_arr.shape[0])
    )

    record: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "model_id": mid,
        "source_file": src_rel,
        "file_sha256": file_sha256,
        "format": fmt,
        "sketchup_version": sketchup_ver,
        "units": model_units,
        "partial_read": unread_root > 0,
        "unread_root_entities": unread_root,
        "warnings": warnings_list,
        "arrays_path": f"arrays/{mid}.npz",
        "mesh": {
            "coordinate_frame": "gltf_y_up_meters",
            "vertex_count": int(vertices_arr.shape[0]),
            "triangle_count": int(triangles_arr.shape[0]),
            "face_count": int(face_tag_arr.shape[0]),
            "tagged_face_count": tagged_face_count,
            "painted_face_count": int(np.count_nonzero(face_mat_arr >= 0)),
            "definition_face_count": int(np.count_nonzero(face_def_arr > 0)),
            "bounds_min": bounds_min,
            "bounds_max": bounds_max,
        },
        "labels": {
            "tags": tag_vocab,
            "materials": mat_vocab,
            "definitions": def_vocab,
            "instance_paths": instance_path_vocab,
        },
        "tag_metadata": tag_metadata_json,
        "material_metadata": material_metadata_json,
        "scene_graph": {
            "definitions": definitions_json,
            "nodes": nodes,
        },
        "text_fields": text_fields_json,
        "cameras": cameras_json,
    }

    arrays: Dict[str, np.ndarray] = {
        "vertices": vertices_arr,
        "normals": normals_arr,
        "uvs": uvs_arr,
        "triangles": triangles_arr,
        "triangle_face_index": tri_face_arr,
        "face_tag": face_tag_arr,
        "face_material": face_mat_arr,
        "face_back_material": face_back_mat_arr,
        "face_definition": face_def_arr,
        "face_instance_path": face_inst_path_arr,
        "instance_local_matrices": inst_local_arr,
        "instance_world_matrices": inst_world_arr,
    }
    return record, arrays


def _make_slug(rel_posix: str) -> str:
    stem = rel_posix[:-4] if rel_posix.lower().endswith(".skp") else rel_posix
    slug = stem.replace("/", "__")
    slug = _SLUG_UNSAFE_RE.sub("_", slug).strip("._-")
    return slug or "model"


def _assign_model_ids(rel_paths: Sequence[str]) -> List[str]:
    raw_slugs = [_make_slug(rp) for rp in rel_paths]
    lower_counts = collections.Counter(s.lower() for s in raw_slugs)
    out: List[str] = []
    used_lower: set[str] = set()
    for rp, slug in zip(rel_paths, raw_slugs):
        needs_hash = len(slug) > 64 or lower_counts[slug.lower()] > 1
        if needs_hash:
            digest = hashlib.sha256(rp.encode("utf-8")).hexdigest()[:8]
            cand = f"{slug[:64]}__{digest}"
        else:
            cand = slug
        if cand.lower() in used_lower:
            digest = hashlib.sha256(rp.encode("utf-8")).hexdigest()[:12]
            cand = f"{slug[:56]}__{digest}"
        used_lower.add(cand.lower())
        out.append(cand)
    return out


def _discover_skp_files(
    src_path: pathlib.Path,
    out_path: pathlib.Path,
    *,
    recursive: bool,
) -> List[Tuple[str, pathlib.Path]]:
    if not src_path.exists():
        raise FileNotFoundError(f"Input path not found: {src_path}")
    src_resolved = src_path.resolve()
    out_resolved = out_path.resolve()

    if src_resolved.is_file():
        if src_resolved.suffix.lower() != ".skp":
            raise ValueError(f"Expected a .skp file or folder, got: {src_path}")
        return [(src_resolved.name, src_resolved)]

    it = src_resolved.rglob("*") if recursive else src_resolved.iterdir()
    found: List[Tuple[str, pathlib.Path]] = []
    for p in it:
        try:
            if not p.is_file() or p.suffix.lower() != ".skp":
                continue
            rp = p.resolve()
            if rp == out_resolved or out_resolved in rp.parents:
                continue
            rel_posix = rp.relative_to(src_resolved).as_posix()
            found.append((rel_posix, rp))
        except OSError:
            continue
    found.sort(key=lambda item: item[0])
    return found


def _has_pyarrow() -> bool:
    try:
        import pyarrow  # noqa: F401
        import pyarrow.parquet  # noqa: F401

        return True
    except ImportError:
        return False


def _parquet_schema() -> Any:
    """Build the explicit Arrow schema for ``models.parquet`` (deterministic, 0-row safe)."""
    import pyarrow as pa

    cam_struct = pa.struct(
        [
            ("eye_in", pa.list_(pa.float64())),
            ("target_in", pa.list_(pa.float64())),
            ("up", pa.list_(pa.float64())),
            ("eye_yup_m", pa.list_(pa.float64())),
            ("target_yup_m", pa.list_(pa.float64())),
            ("up_yup", pa.list_(pa.float64())),
            ("fov_deg", pa.float64()),
            ("parallel", pa.bool_()),
            ("ortho_height_in", pa.float64()),
            ("ortho_height_m", pa.float64()),
        ]
    )
    scene_cam_struct = pa.struct(
        [
            ("name", pa.string()),
            ("selected", pa.bool_()),
            ("use_camera", pa.bool_()),
            ("capture_flags", pa.int64()),
            ("eye_in", pa.list_(pa.float64())),
            ("target_in", pa.list_(pa.float64())),
            ("up", pa.list_(pa.float64())),
            ("eye_yup_m", pa.list_(pa.float64())),
            ("target_yup_m", pa.list_(pa.float64())),
            ("up_yup", pa.list_(pa.float64())),
            ("fov_deg", pa.float64()),
            ("parallel", pa.bool_()),
            ("ortho_height_in", pa.float64()),
            ("ortho_height_m", pa.float64()),
            ("hidden_tags", pa.list_(pa.string())),
            ("hidden_entity_ids", pa.list_(pa.int64())),
        ]
    )
    def_inst_struct = pa.struct(
        [
            ("name", pa.string()),
            ("definition_index", pa.int64()),
            ("definition_key", pa.string()),
            ("definition_name", pa.string()),
            ("is_group", pa.bool_()),
            ("hidden", pa.bool_()),
            ("tag", pa.string()),
            ("material", pa.string()),
            ("guid", pa.string()),
            ("skp_matrix_in", pa.list_(pa.float64())),
            ("local_matrix", pa.list_(pa.float64())),
        ]
    )
    def_struct = pa.struct(
        [
            ("definition_index", pa.int64()),
            ("key", pa.string()),
            ("label", pa.string()),
            ("name", pa.string()),
            ("description", pa.string()),
            ("guid", pa.string()),
            ("kind", pa.string()),
            ("is_group", pa.bool_()),
            ("is_image", pa.bool_()),
            ("always_faces_camera", pa.bool_()),
            ("own_vertex_count", pa.int64()),
            ("own_edge_count", pa.int64()),
            ("own_face_count", pa.int64()),
            ("instances", pa.list_(def_inst_struct)),
        ]
    )
    node_struct = pa.struct(
        [
            ("node_index", pa.int64()),
            ("parent_index", pa.int64()),
            ("path", pa.string()),
            ("name", pa.string()),
            ("name_is_generated", pa.bool_()),
            ("definition_index", pa.int64()),
            ("definition_key", pa.string()),
            ("definition_name", pa.string()),
            ("kind", pa.string()),
            ("own_tag", pa.string()),
            ("tag", pa.string()),
            ("material", pa.string()),
            ("inherited_material", pa.string()),
            ("guid", pa.string()),
            ("hidden", pa.bool_()),
            ("local_matrix", pa.list_(pa.float64())),
            ("world_matrix", pa.list_(pa.float64())),
            ("children", pa.list_(pa.int64())),
        ]
    )
    text_struct = pa.struct(
        [
            ("owner", pa.string()),
            ("text", pa.string()),
            ("tag", pa.string()),
            ("hidden", pa.bool_()),
            ("leader_type", pa.int64()),
            ("point_in", pa.list_(pa.float64())),
            ("leader_in", pa.list_(pa.float64())),
            ("screen_position", pa.list_(pa.float64())),
        ]
    )
    dim_struct = pa.struct(
        [
            ("owner", pa.string()),
            ("text", pa.string()),
            ("measured_length_in", pa.float64()),
            ("tag", pa.string()),
            ("hidden", pa.bool_()),
            ("a_in", pa.list_(pa.float64())),
            ("b_in", pa.list_(pa.float64())),
        ]
    )
    desc_struct = pa.struct(
        [
            ("owner_kind", pa.string()),
            ("owner_name", pa.string()),
            ("description", pa.string()),
        ]
    )

    schema = pa.schema(
        [
            ("schema_version", pa.string()),
            ("model_id", pa.string()),
            ("source_file", pa.string()),
            ("file_sha256", pa.string()),
            ("format", pa.string()),
            ("sketchup_version", pa.string()),
            ("units", pa.string()),
            ("partial_read", pa.bool_()),
            ("unread_root_entities", pa.int64()),
            ("warnings", pa.list_(pa.string())),
            ("arrays_path", pa.string()),
            (
                "mesh",
                pa.struct(
                    [
                        ("coordinate_frame", pa.string()),
                        ("vertex_count", pa.int64()),
                        ("triangle_count", pa.int64()),
                        ("face_count", pa.int64()),
                        ("tagged_face_count", pa.int64()),
                        ("painted_face_count", pa.int64()),
                        ("definition_face_count", pa.int64()),
                        ("bounds_min", pa.list_(pa.float64())),
                        ("bounds_max", pa.list_(pa.float64())),
                    ]
                ),
            ),
            (
                "labels",
                pa.struct(
                    [
                        ("tags", pa.list_(pa.string())),
                        ("materials", pa.list_(pa.string())),
                        ("definitions", pa.list_(pa.string())),
                        ("instance_paths", pa.list_(pa.string())),
                    ]
                ),
            ),
            (
                "tag_metadata",
                pa.list_(
                    pa.struct(
                        [
                            ("name", pa.string()),
                            ("color_rgb", pa.list_(pa.int64())),
                            ("hidden", pa.bool_()),
                            ("line_style", pa.string()),
                        ]
                    )
                ),
            ),
            (
                "material_metadata",
                pa.list_(
                    pa.struct(
                        [
                            ("name", pa.string()),
                            ("color_rgba", pa.list_(pa.int64())),
                            ("opacity", pa.float64()),
                            ("has_texture", pa.bool_()),
                            ("texture_filename", pa.string()),
                            ("colorized", pa.bool_()),
                        ]
                    )
                ),
            ),
            (
                "scene_graph",
                pa.struct(
                    [
                        ("definitions", pa.list_(def_struct)),
                        ("nodes", pa.list_(node_struct)),
                    ]
                ),
            ),
            (
                "text_fields",
                pa.struct(
                    [
                        ("model_name", pa.string()),
                        ("model_description", pa.string()),
                        ("texts", pa.list_(text_struct)),
                        ("dimension_texts", pa.list_(dim_struct)),
                        (
                            "names",
                            pa.struct(
                                [
                                    ("model", pa.string()),
                                    ("definitions", pa.list_(pa.string())),
                                    ("instances", pa.list_(pa.string())),
                                    ("tags", pa.list_(pa.string())),
                                    ("materials", pa.list_(pa.string())),
                                    ("scenes", pa.list_(pa.string())),
                                    ("styles", pa.list_(pa.string())),
                                    ("section_planes", pa.list_(pa.string())),
                                ]
                            ),
                        ),
                        ("descriptions", pa.list_(desc_struct)),
                    ]
                ),
            ),
            (
                "cameras",
                pa.struct(
                    [
                        ("model_camera", cam_struct),
                        ("scenes", pa.list_(scene_cam_struct)),
                    ]
                ),
            ),
        ]
    )
    return schema


def _safe_unlink(path: pathlib.Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _kill_worker_tree(proc: subprocess.Popen[bytes]) -> None:
    """Terminate a worker process and any launcher child processes (e.g. Windows venv stubs)."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
                check=False,
            )
        except Exception:
            pass
    else:
        killpg = getattr(os, "killpg", None)
        if killpg is not None:
            try:
                killpg(proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except Exception:
                pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5.0)
    except Exception:
        pass


class _WinMemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _has_parallel_memory_headroom() -> bool:
    """Return True when system free commit/swap headroom safely supports >1 concurrent worker."""
    if os.name == "nt":
        try:
            st = _WinMemoryStatusEx()
            st.dwLength = ctypes.sizeof(_WinMemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullAvailPageFile) >= _MIN_PARALLEL_COMMIT_BYTES
        except Exception:
            return True
    return True


def _worker_env() -> Dict[str, str]:
    env = dict(os.environ)
    pkg_src_root = str(pathlib.Path(__file__).resolve().parents[1])
    existing = env.get("PYTHONPATH", "")
    if existing:
        parts = existing.split(os.pathsep)
        if pkg_src_root not in parts:
            env["PYTHONPATH"] = pkg_src_root + os.pathsep + existing
    else:
        env["PYTHONPATH"] = pkg_src_root
    return env


def build(
    src: str | os.PathLike[str],
    out_dir: str | os.PathLike[str],
    *,
    workers: Optional[int] = None,
    timeout: Optional[float] = 120.0,
    parquet: Optional[bool] = None,
    include_hidden: bool = False,
    recursive: bool = True,
) -> DatasetBuildSummary:
    """Build a deterministic JSONL + ``.npz`` (and optional Parquet) dataset from ``src``.

    Each ``.skp`` file is processed in its own isolated child Python process
    with an enforced per-file timeout so memory is reclaimed after every file
    and neither hangs nor crashes can take down the batch.

    Args:
        src: Input folder containing ``.skp`` files (or path to a single ``.skp`` file).
        out_dir: Output directory for ``models.jsonl``, ``arrays/*.npz``,
            ``summary.json``, and optional ``models.parquet``.
        workers: Maximum concurrent worker processes (defaults to ``min(cpu_count, 4)``).
        timeout: Per-file timeout in seconds (``None`` or ``<= 0`` disables the timeout).
        parquet: ``None`` writes ``models.parquet`` automatically if ``pyarrow`` is
            installed; ``True`` requires ``pyarrow`` (raises :class:`ImportError` if
            missing); ``False`` skips Parquet output.
        include_hidden: Include faces and component/group placements marked hidden.
        recursive: Search subdirectories recursively when ``src`` is a directory.

    Returns:
        A :class:`DatasetBuildSummary` describing the completed build.
    """
    t0 = time.monotonic()
    pyarrow_available = _has_pyarrow()
    if parquet is True and not pyarrow_available:
        raise ImportError(
            "Writing Parquet requires optional dependency 'pyarrow' "
            "(install with: pip install 'openskp[parquet]')"
        )
    want_parquet = pyarrow_available if parquet is None else bool(parquet)

    src_path = pathlib.Path(src)
    out_path = pathlib.Path(out_dir)
    discovered = _discover_skp_files(src_path, out_path, recursive=recursive)

    out_path.mkdir(parents=True, exist_ok=True)
    arrays_dir = out_path / "arrays"
    arrays_dir.mkdir(parents=True, exist_ok=True)

    rel_paths = [rp for rp, _ in discovered]
    model_ids = _assign_model_ids(rel_paths)

    max_workers = max(1, int(workers)) if workers is not None else min(os.cpu_count() or 1, 4)
    if max_workers < 1:
        raise ValueError(f"workers must be >= 1, got {workers!r}")

    total_files = len(discovered)
    slot_outcomes: List[Optional[Dict[str, Any]]] = [None] * total_files
    env = _worker_env()

    with tempfile.TemporaryDirectory(
        prefix=".openskp_ds_", dir=str(out_path), ignore_cleanup_errors=True
    ) as work_tmp_str:
        work_tmp = pathlib.Path(work_tmp_str)
        next_i = 0
        # Active entries: (idx, proc, start_t, json_path, npz_path)
        active: List[Tuple[int, subprocess.Popen[bytes], float, pathlib.Path, pathlib.Path]] = []

        try:
            while next_i < total_files or active:
                while (
                    next_i < total_files
                    and len(active) < max_workers
                    and (not active or _has_parallel_memory_headroom())
                ):
                    idx = next_i
                    next_i += 1
                    rel_posix, abs_skp = discovered[idx]
                    mid = model_ids[idx]
                    npz_out = arrays_dir / f"{mid}.npz"
                    json_tmp = work_tmp / f"res_{idx:06d}.json"

                    cmd = [
                        sys.executable,
                        "-m",
                        "openskp.dataset",
                        "--_worker",
                        str(abs_skp),
                        rel_posix,
                        mid,
                        str(npz_out),
                        str(json_tmp),
                    ]
                    if include_hidden:
                        cmd.append("--include-hidden")

                    popen_kwargs: Dict[str, Any] = {
                        "stdin": subprocess.DEVNULL,
                        "stdout": subprocess.DEVNULL,
                        "stderr": subprocess.DEVNULL,
                        "env": env,
                    }
                    if os.name != "nt":
                        popen_kwargs["start_new_session"] = True

                    proc = subprocess.Popen(cmd, **popen_kwargs)
                    active.append((idx, proc, time.monotonic(), json_tmp, npz_out))

                still_running = []
                progressed = False
                now = time.monotonic()
                for idx, proc, start_t, json_tmp, npz_out in active:
                    rel_posix = discovered[idx][0]
                    rc = proc.poll()
                    if rc is not None:
                        progressed = True
                        if rc == 0 and json_tmp.is_file():
                            slot_outcomes[idx] = {"ok": True, "json_path": str(json_tmp)}
                        else:
                            _safe_unlink(npz_out)
                            if json_tmp.is_file():
                                try:
                                    slot_outcomes[idx] = json.loads(json_tmp.read_text(encoding="utf-8"))
                                except Exception:
                                    slot_outcomes[idx] = None
                            if slot_outcomes[idx] is None:
                                slot_outcomes[idx] = {
                                    "ok": False,
                                    "source_file": rel_posix,
                                    "reason": "worker_error",
                                    "stage": f"exit_{rc}",
                                    "error": f"worker exited with code {rc}",
                                }
                            _safe_unlink(json_tmp)
                    elif timeout is not None and timeout > 0 and (now - start_t) > timeout:
                        progressed = True
                        _kill_worker_tree(proc)
                        _safe_unlink(npz_out)
                        _safe_unlink(json_tmp)
                        slot_outcomes[idx] = {
                            "ok": False,
                            "source_file": rel_posix,
                            "reason": "timeout",
                            "stage": "timeout",
                            "error": f"Exceeded per-file timeout of {timeout:g}s",
                        }
                    else:
                        still_running.append((idx, proc, start_t, json_tmp, npz_out))

                active = still_running
                if active and not progressed:
                    time.sleep(0.01)
        finally:
            for _idx, proc, _st, _jt, npz_out in active:
                _kill_worker_tree(proc)
                _safe_unlink(npz_out)

        # Stream deterministic outputs in sorted source_file order (O(1) parent memory)
        succeeded_count = 0
        partial_files: List[DatasetPartialFile] = []
        failed_files: List[DatasetFailedFile] = []

        tot_vertices = 0
        tot_triangles = 0
        tot_faces = 0
        tot_tagged_faces = 0
        tot_painted_faces = 0
        tot_definition_faces = 0
        tot_definitions = 0
        tot_instance_paths = 0
        tot_placed_instances = 0
        tot_texts = 0
        tot_dimensions = 0
        tot_scenes = 0
        corpus_tags: set[str] = set()
        corpus_materials: set[str] = set()
        corpus_definitions: set[str] = set()
        partial_read_count = 0
        warning_file_count = 0

        kept_npz_names: set[str] = set()
        jsonl_path = out_path / "models.jsonl"
        parquet_path = out_path / "models.parquet"

        pq_mod: Any = None
        pa_mod: Any = None
        pq_schema: Any = None
        pq_writer: Any = None
        pq_batch: List[Dict[str, Any]] = []
        if want_parquet:
            import pyarrow as pa_mod
            import pyarrow.parquet as pq_mod

            pq_schema = _parquet_schema()
            pq_writer = pq_mod.ParquetWriter(
                parquet_path, pq_schema, compression="snappy", write_statistics=True
            )
        elif parquet_path.exists():
            _safe_unlink(parquet_path)

        try:
            with jsonl_path.open("wb") as jfh:
                for idx, outcome in enumerate(slot_outcomes):
                    rel_posix = discovered[idx][0]
                    mid = model_ids[idx]
                    if not outcome or not outcome.get("ok"):
                        failed_files.append(
                            DatasetFailedFile(
                                source_file=rel_posix,
                                reason=str((outcome or {}).get("reason") or "worker_error"),
                                stage=str((outcome or {}).get("stage") or "unknown"),
                                error=str((outcome or {}).get("error") or "Unknown worker failure"),
                            )
                        )
                        continue

                    jpath = pathlib.Path(outcome["json_path"])
                    try:
                        decoded = json.loads(jpath.read_text(encoding="utf-8"))
                    except Exception as exc:
                        _safe_unlink(arrays_dir / f"{mid}.npz")
                        failed_files.append(
                            DatasetFailedFile(
                                source_file=rel_posix,
                                reason="worker_error",
                                stage="ipc_decode",
                                error=str(exc),
                            )
                        )
                        continue
                    finally:
                        _safe_unlink(jpath)

                    if not decoded.get("ok"):
                        _safe_unlink(arrays_dir / f"{mid}.npz")
                        failed_files.append(
                            DatasetFailedFile(
                                source_file=rel_posix,
                                reason=str(decoded.get("reason") or "worker_error"),
                                stage=str(decoded.get("stage") or "unknown"),
                                error=str(decoded.get("error") or "Unknown worker failure"),
                            )
                        )
                        continue

                    rec: Dict[str, Any] = decoded["record"]
                    succeeded_count += 1
                    kept_npz_names.add(f"{rec['model_id']}.npz")

                    line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
                    jfh.write(line.encode("utf-8"))

                    if pq_writer is not None:
                        pq_batch.append(rec)
                        if len(pq_batch) >= 16:
                            pq_writer.write_table(pa_mod.Table.from_pylist(pq_batch, schema=pq_schema))
                            pq_batch.clear()

                    unread = int(rec["unread_root_entities"])
                    warns = tuple(rec.get("warnings") or ())
                    if unread > 0:
                        partial_read_count += 1
                    if warns:
                        warning_file_count += 1
                    if unread > 0 or warns:
                        partial_files.append(
                            DatasetPartialFile(
                                source_file=rec["source_file"],
                                model_id=rec["model_id"],
                                unread_root_entities=unread,
                                warnings=warns,
                            )
                        )

                    m_info = rec["mesh"]
                    tot_vertices += int(m_info["vertex_count"])
                    tot_triangles += int(m_info["triangle_count"])
                    tot_faces += int(m_info["face_count"])
                    tot_tagged_faces += int(m_info["tagged_face_count"])
                    tot_painted_faces += int(m_info["painted_face_count"])
                    tot_definition_faces += int(m_info["definition_face_count"])
                    tot_definitions += max(0, len(rec["scene_graph"]["definitions"]) - 1)
                    tot_instance_paths += len(rec["scene_graph"]["nodes"])
                    tot_placed_instances += max(0, len(rec["scene_graph"]["nodes"]) - 1)
                    tot_texts += len(rec["text_fields"]["texts"])
                    tot_dimensions += len(rec["text_fields"]["dimension_texts"])
                    tot_scenes += len(rec["cameras"]["scenes"])

                    corpus_tags.update(rec["labels"]["tags"])
                    corpus_materials.update(rec["labels"]["materials"])
                    corpus_definitions.update(
                        d for d in rec["labels"]["definitions"] if d != "ROOT"
                    )

                if pq_writer is not None and pq_batch:
                    pq_writer.write_table(pa_mod.Table.from_pylist(pq_batch, schema=pq_schema))
                    pq_batch.clear()
        finally:
            if pq_writer is not None:
                pq_writer.close()

        # Remove any stale .npz files in arrays/ from an earlier run into the same directory
        for existing_npz in arrays_dir.glob("*.npz"):
            if existing_npz.name not in kept_npz_names:
                _safe_unlink(existing_npz)

    totals = {
        "vertices": tot_vertices,
        "triangles": tot_triangles,
        "faces": tot_faces,
        "tagged_faces": tot_tagged_faces,
        "painted_faces": tot_painted_faces,
        "definition_faces": tot_definition_faces,
        "definitions": tot_definitions,
        "instance_paths": tot_instance_paths,
        "placed_instances": tot_placed_instances,
        "distinct_tags": len(corpus_tags),
        "distinct_materials": len(corpus_materials),
        "distinct_definitions": len(corpus_definitions),
        "texts": tot_texts,
        "dimensions": tot_dimensions,
        "scenes": tot_scenes,
    }

    summary = DatasetBuildSummary(
        schema_version=SCHEMA_VERSION,
        total_files=total_files,
        succeeded_count=succeeded_count,
        partial_read_count=partial_read_count,
        warning_file_count=warning_file_count,
        failed_count=len(failed_files),
        parquet_written=want_parquet,
        totals=totals,
        partial_files=tuple(partial_files),
        failed_files=tuple(failed_files),
        elapsed_seconds=round(time.monotonic() - t0, 4),
    )

    summary_path = out_path / "summary.json"
    summary_bytes = (json.dumps(summary.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    summary_path.write_bytes(summary_bytes)
    return summary


def _run_worker_cli(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--_worker", action="store_true")
    parser.add_argument("skp_path")
    parser.add_argument("source_file")
    parser.add_argument("model_id")
    parser.add_argument("npz_out")
    parser.add_argument("json_out")
    parser.add_argument("--include-hidden", action="store_true")
    args = parser.parse_args(argv)

    json_out_path = pathlib.Path(args.json_out)
    npz_out_path = pathlib.Path(args.npz_out)

    try:
        record, arrays = extract_model(
            args.skp_path,
            source_file=args.source_file,
            model_id=args.model_id,
            include_hidden=bool(args.include_hidden),
        )
        _write_deterministic_npz(npz_out_path, arrays)
        del arrays
        gc.collect()
        payload: Dict[str, Any] = {"ok": True, "record": record}
        json_out_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0
    except SkpParseError as exc:
        npz_out_path.unlink(missing_ok=True)
        payload = {
            "ok": False,
            "source_file": args.source_file,
            "reason": "parse_error",
            "stage": exc.stage or "parse",
            "error": str(exc),
        }
        json_out_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0
    except Exception as exc:
        npz_out_path.unlink(missing_ok=True)
        payload = {
            "ok": False,
            "source_file": args.source_file,
            "reason": "worker_error",
            "stage": type(exc).__name__,
            "error": str(exc),
        }
        json_out_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0


if __name__ == "__main__":
    raise SystemExit(_run_worker_cli(sys.argv[1:]))
