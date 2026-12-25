"""Create new legacy-format (v17) ``.skp`` files from scratch.

This is a genuine, from-scratch binary writer for the same MFC ``CArchive``
object-stream format :mod:`openskp.legacy` reads - built by inverting that
reader's own decoding logic (the class-ref/back-ref protocol, entity preambles,
drawbase records) and constructing the empty SketchUp 2017 document in code via
:mod:`openskp._blank_document`. No SketchUp SDK is called at runtime and no
SDK-written file or byte blob is bundled; this module never links against or
shells out to any proprietary library.

**Scope (deliberately limited for this first version):**

* Faces built directly from vertex coordinates, sharing vertices and edges
  automatically wherever coordinates coincide exactly. Solid-color and
  PNG/JPEG-textured materials, named layers, reusable component
  definitions with multiple positioned instances, and groups are all
  supported - see :meth:`SkpBuilder.add_material` / :meth:`SkpBuilder.
  add_texture_material` / :meth:`SkpBuilder.add_layer` / :meth:`SkpBuilder.
  add_component_definition` / :meth:`SkpBuilder.add_group`. A definition
  can also nest instances (or group instances) of another, already-built
  definition inside its own body (an assembly containing its own
  sub-parts) via :meth:`ComponentDefinitionBuilder.add_instance` /
  :meth:`ComponentDefinitionBuilder.add_group_instance` - nested groups
  can't be declared inline the way :meth:`SkpBuilder.add_group` is at the
  root level (this format has no way to embed one definition's
  declaration inside another's), so build the group's geometry with a
  normal `add_component_definition` first, then place it as a group.
  A face's texture can be explicitly positioned (scaled/rotated/sheared/
  offset, independently per side) instead of the default planar
  projection, on a face of any orientation - see `write_face`'s
  ``front_uv``/``back_uv`` parameters. Component definitions, instances,
  faces, and groups can also carry custom key/value metadata (any of
  ``str``/``int``/``float``/``bool``/``None``/:class:`Point3d`/
  :class:`Vector3d`/:class:`Length`/:class:`Timestamp`, or a nestable
  list of these) - the same mechanism SketchUp's own "dynamic component"
  attributes use - via each of their ``attributes``/``attribute_dicts``
  parameters. A group only pays for a real attribute container when it
  actually has one (ground truth: an un-attributed group's own attribute
  pointer is null, same as an un-attributed face's), unlike a component
  instance, which always carries a real (if often empty) one.
  Circular faces and partial (open) arcs - real, editable-by-radius
  SketchUp arc/circle entities, not disconnected straight edges that
  merely trace that shape - are supported via :meth:`SkpBuilder.
  add_circle` / :meth:`SkpBuilder.add_arc`, as are freeform polyline
  curves (``CCurve`` - a labeled grouping of straight edges, distinct
  from a true arc's own geometric frame) via :meth:`SkpBuilder.
  add_polyline`; all three have :class:`ComponentDefinitionBuilder`
  equivalents. An instance/group placement's rotation can be given
  directly as ``rotation=(axis, angle_radians)`` instead of a hand-
  derived ``matrix3x3`` - see :func:`_rotation_matrix3x3`. ``add_face``'s
  ``auto_triangulate`` fan-splits a non-coplanar polygon into real,
  always-planar triangular faces instead of raising - the same thing
  real SketchUp's own UI does silently for a not-quite-flat quad.
* Coordinates are in **inches** - SketchUp's own native internal unit for
  this era of the format. Converting from another unit is the caller's
  responsibility for now.
* Every new file opens in OpenSKP's default 3D perspective start view
  (looking at the world origin from ``(90, -120, 80)`` inches with a 35°
  vertical field of view), synthesized directly in
  :func:`openskp._blank_document.build_blank_v17`.
* Scenes - a named camera plus the layers it hides, switched with one
  click in SketchUp's Scenes tabs - via :meth:`SkpBuilder.add_scene`.
  Each captures everything, as SketchUp's own new scenes do; the file
  still opens in the model camera above, with the first scene selected.
* This module builds a brand-new file starting from the empty classic v17
  document constructed by :func:`openskp._blank_document.build_blank_v17` -
  it has no notion of an existing input file at all (real SketchUp does
  not simply append to a file on save, it re-serializes the whole
  document). :mod:`openskp.edit` builds on top of this module and
  :mod:`openskp.legacy` to load an *existing* legacy file by fully parsing
  it and replaying its content back through this module's own API - see
  that module's docstring for the exact scope and gaps.

**Empty-document construction.** :func:`openskp._blank_document.build_blank_v17`
synthesizes the entire classic v17 empty document field by field in Python
(file header, ``CVersionMap`` schema table, ``CSketchUpModel`` options and
properties, ``CCamera``, ``CRenderingOptions``, ``CMaterialManager``,
``CLayerManager`` with ``Layer0``, empty definition and root entity lists,
``CShadowInfo``, ``CPageList``, ``CSketchCS`` axes, ``CDimensionStyle``,
``CTextStyle``, ``CFontManager``, ``CSkpStyleManager``, and
``CWatermarkManager``) and returns both the serialized bytes and the exact
named offsets and MFC store-map slots where this module splices new records
and renumbers downstream object references.
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import math
import os
import struct
import sys
import time
import uuid
from typing import Dict, FrozenSet, Iterator, List, NamedTuple, Optional, Sequence, Tuple, Union

from ._blank_document import (
    AttrByte,
    AttrColor,
    AttrFloat,
    AttrShort,
    BlankDocument,
    ClassicDefaults,
    Length,
    Point3d,
    Timestamp,
    Vector3d,
    build_blank_v17,
    encode_classic_attr_dicts,
    pack_camera_body,
    pack_skfont_body,
)
from ._face_groups import face_uv_basis

__all__ = [
    "SkpWriteError", "DocumentOptions", "SkpBuilder", "ComponentDefinitionBuilder", "create",
    "Point3d", "Vector3d", "Length", "Timestamp",
    "AttrByte", "AttrShort", "AttrFloat", "AttrColor",
]

Point3 = Tuple[float, float, float]


class _DefaultOffset(float):
    __slots__ = ()

    def __repr__(self) -> str:
        return "10.0"


_DEFAULT_OFFSET = _DefaultOffset(10.0)


def _is_offset_sequence(value: object) -> bool:
    if isinstance(value, (str, bytes)):
        return False
    if isinstance(value, Sequence):
        return True
    return hasattr(value, "__getitem__") and getattr(value, "ndim", None) == 1


#: The full set of value types :meth:`_ArchiveWriter.write_attribute_dict`
#: accepts, mirroring every type ``legacy._read_attr_named`` decodes.
AttributeValue = Union[
    None, bool, int, float, str, Point3d, Vector3d, Length, Timestamp,
    AttrByte, AttrShort, AttrFloat, AttrColor,
    List["AttributeValue"],
]


class SkpWriteError(Exception):
    """Raised when a ``.skp`` file cannot be constructed."""


def _resolve_attribute_dicts(
    attributes: Optional[Dict[str, object]],
    attribute_dict_name: str,
    attribute_dicts: Sequence[Tuple[str, Dict[str, object]]],
) -> List[Tuple[str, Dict[str, object]]]:
    """Resolve the two ways to attach custom attribute dictionaries to an
    entity into a single ordered list: the ``attributes``/
    ``attribute_dict_name`` shorthand for exactly one dictionary, or
    ``attribute_dicts`` for several at once (real SketchUp entities
    routinely carry more than one - e.g. a FrameBuilder-authored instance
    typically has three). Passing both is an error rather than a silent
    merge, to keep the resulting ordering unambiguous (openskp#256)."""
    if attributes and attribute_dicts:
        raise SkpWriteError(
            "pass either attributes/attribute_dict_name or attribute_dicts, not both"
        )
    if attributes:
        return [(attribute_dict_name, attributes)]
    return list(attribute_dicts)


_SCAFFOLD_SHA256 = "2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5"


def _load_blank_document() -> BlankDocument:
    doc = build_blank_v17()
    digest = hashlib.sha256(doc.data).hexdigest()
    if digest != _SCAFFOLD_SHA256:
        raise SkpWriteError(
            "built blank document does not match the expected SHA-256 "
            f"({digest} != {_SCAFFOLD_SHA256})"
        )
    return doc


_BLANK_DOC = _load_blank_document()

# Named offsets, lengths, and MFC store-map slots computed directly while
# building the blank v17 document (see openskp._blank_document.build_blank_v17).
_PID_COUNTER_POS = _BLANK_DOC.pid_counter_offset
_RENDERING_OPTIONS_OFFSET = _BLANK_DOC.rendering_options_offset
_RENDERING_OPTIONS_LEN = _BLANK_DOC.rendering_options_len
_CCAMERA_SLOT = _BLANK_DOC.ccamera_slot
_ATTR_CONTAINER_SLOT = _BLANK_DOC.attr_container_slot
_ATTRIBUTE_NAMED_SLOT = _BLANK_DOC.attribute_named_slot


def _average_pil_grey16_rgba(picture: object, count: int) -> Optional[Tuple[int, int, int, int]]:
    """Average RGBA for 16-bit / integer greyscale Pillow modes via ``value >> 8``.

    Pillow's ``convert("RGBA")`` / ``convert("RGB")`` clips ``I;16`` / ``I;16B`` /
    ``I`` pixel values above ``255`` to ``255`` instead of shifting down to the
    high byte like SketchUp's texture loader.
    """
    mode = getattr(picture, "mode", None)
    if mode not in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        return None
    raw = picture.tobytes()  # type: ignore[attr-defined]
    trns = getattr(picture, "info", {}).get("transparency")
    has_trns = isinstance(trns, int) and not isinstance(trns, bool)
    if mode == "I":
        if len(raw) != count * 4:
            raise ValueError("unexpected raw buffer length for mode I")
        samples = struct.unpack(f"={count}i", raw)
        avg_g = sum(
            0 if v <= 0 else (255 if v >= 65535 else (v >> 8))
            for v in samples
        ) // count
        if has_trns:
            opaque = sum(1 for v in samples if v != trns)
            avg_a = (255 * opaque) // count
        else:
            avg_a = 255
        return (avg_g, avg_g, avg_g, avg_a)
    if len(raw) != count * 2:
        raise ValueError(f"unexpected raw buffer length for mode {mode}")
    big_endian = mode == "I;16B" or (mode == "I;16N" and sys.byteorder == "big")
    avg_g = sum(raw[0::2] if big_endian else raw[1::2]) // count
    if has_trns and 0 <= trns <= 65535:
        b0 = (trns >> 8) & 0xFF if big_endian else trns & 0xFF
        b1 = trns & 0xFF if big_endian else (trns >> 8) & 0xFF
        opaque = sum(
            1 for i in range(0, len(raw), 2) if raw[i] != b0 or raw[i + 1] != b1
        )
        avg_a = (255 * opaque) // count
    else:
        avg_a = 255
    return (avg_g, avg_g, avg_g, avg_a)


_LAYER_SCHEMA = 3
_MATERIAL_SCHEMA = 12
_DIB_SCHEMA = 3

_DEFINITION_SCHEMA = 11
_INSTANCE_SCHEMA = 6
_GROUP_SCHEMA = 1
_THUMBNAIL_SCHEMA = 1
# UNVERIFIED - unlike every other schema constant in this file, not
# calibrated against a real SketchUp-authored file: no sample containing a
# CImage entity (File > Import > Image) was available. legacy.py's
# _read_image never branches on schema the way _read_instance does for
# CComponentInstance/CGroup (see that function's own comment on schema-gated
# fields), so this project's OWN reader round-trips correctly regardless of
# the exact value - this only affects whether real SketchUp accepts the
# file. Chosen to match _INSTANCE_SCHEMA since CImage's read function always
# expects the trailing GUID unconditionally, the same "always present" shape
# CComponentInstance has at schema >= 5.
_IMAGE_SCHEMA = 6

# CAttributeNamed's own value-type tags - the full set legacy.py's
# _read_attr_named already decodes; write_attribute_dict below inverts
# every one of them.
_ATTR_TYPE_NULL = 0x00
_ATTR_TYPE_BYTE = 0x02      # uint8
_ATTR_TYPE_SHORT = 0x03     # int16
_ATTR_TYPE_INT32 = 0x04
_ATTR_TYPE_FLOAT = 0x05     # float32
_ATTR_TYPE_DOUBLE = 0x06
_ATTR_TYPE_BOOL = 0x07
_ATTR_TYPE_COLOR = 0x08     # 4 x u8 RGBA
_ATTR_TYPE_TIME = 0x09       # 32-bit time_t
_ATTR_TYPE_STRING = 0x0A
_ATTR_TYPE_ARRAY = 0x0B      # u32 count + that many (type-tag, value) pairs
_ATTR_TYPE_LENGTH = 0x0C     # double, inches
_ATTR_TYPE_POINT3D = 0x11    # 3 x f64
_ATTR_TYPE_VECTOR3D = 0x12   # 3 x f64

# Unit camera body serialized inside each CComponentDefinition's CThumbnail
# (no preview CDib image is stored alongside it).
_THUMBNAIL_CAMERA_BODY = pack_camera_body(
    eye=(0.0, 0.0, 1.0),
    target=(0.0, 0.0, 0.0),
    up=(0.0, 1.0, 0.0),
    clip_near=0.0,
    clip_far=0.0,
    perspective=True,
    fov=35.0,
    ortho_height=1.0,
)

# ── scenes (CViewPage) ──────────────────────────────────────────────────
#
# SketchUp 2016+ writes CViewPage with schema 13; the version map still says
# 12, the class declaration is what counts. Every scene captures everything
# (flags 0x7F, SketchUp's default for a new scene).
_VIEW_PAGE_SCHEMA = 13
_PAGE_CAPTURE_ALL = 0x7F  # camera, style, shadows, axes, hidden, layers, sections


def _page_camera(eye: Point3, target: Point3, up: Point3, perspective: bool,
                 fov: float, ortho_height: float) -> bytes:
    """The 176 bytes after a scene camera's class-ref: eye, target and up
    (inches), near/far clip planes (1.0, 1000.0), projection flag (1 =
    perspective), field of view in degrees, and parallel-view height in inches."""
    return pack_camera_body(
        eye=eye,
        target=target,
        up=up,
        clip_near=1.0,
        clip_far=1000.0,
        perspective=perspective,
        fov=fov,
        ortho_height=ortho_height,
    )


def _default_up(eye: Point3, target: Point3) -> Point3:
    """World Z made orthogonal to the view direction - SketchUp's own up
    vector for an unrolled camera. Looking straight down, +Y."""
    d = [t - e for t, e in zip(target, eye)]
    n = math.sqrt(sum(c * c for c in d))
    if not math.isfinite(n):
        raise SkpWriteError("scene camera values must be finite numbers")
    if n == 0:
        raise SkpWriteError("scene camera eye and target coincide")
    d = [c / n for c in d]
    up = [-d[2] * d[0], -d[2] * d[1], 1 - d[2] * d[2]]
    n = math.sqrt(sum(c * c for c in up))
    if not math.isfinite(n) or n < 1e-9:
        return (0.0, 1.0, 0.0)
    return (up[0] / n, up[1] / n, up[2] / n)


# 64x32 plain light-grey RGB PNG; SketchUp re-renders scene thumbnails itself
# and only needs a valid image here. Carried as fixed bytes (matching C++,
# TypeScript, .NET, Dart, and Rust) so output never varies across zlib builds
# (e.g. zlib-ng in Python 3.14 on Windows).
_SCENE_THUMBNAIL_PNG = bytes([
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x20, 0x08, 0x02, 0x00, 0x00, 0x00, 0x2D, 0xFF, 0xE9,
    0xD3, 0x00, 0x00, 0x00, 0x3F, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0xED, 0xCF, 0x31, 0x0D, 0x00,
    0x30, 0x0C, 0xC0, 0xB0, 0xF2, 0x47, 0x36, 0x58, 0x05, 0xB1, 0xC3, 0xAA, 0x14, 0x23, 0x48, 0xE6,
    0x1D, 0x37, 0x3A, 0xE0, 0x57, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
    0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
    0x5A, 0x03, 0xDA, 0x02, 0x59, 0x77, 0xC1, 0x0F, 0xFB, 0x62, 0x1F, 0x32, 0x00, 0x00, 0x00, 0x00,
    0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
])


def _scene_thumbnail_png() -> bytes:
    """The thumbnail every scene record ends with: fixed 120-byte 64x32 plain
    light-grey RGB PNG matching the other five classic writers."""
    return _SCENE_THUMBNAIL_PNG


class _Scene(NamedTuple):
    name: str
    eye: Point3
    target: Point3
    up: Point3
    perspective: bool
    fov: float
    ortho_height: float
    hidden_layers: Tuple[int, ...]


class _SceneBlock(NamedTuple):
    """The serialized scene list, as SkpBuilder._write_scenes returns it."""
    data: bytes
    slots_used: int
    first_scene_slot: int
    style_slot: int
    style_class_slot: int
    next_pid: int


# The definition record's 22-byte "base block" (immediately after its own
# preamble, before the embedded layer list) - all zero except offsets 3-4,
# matching the same 1,1 padding convention _drawbase already requires.
# This project has not reverse-engineered its meaning, only confirmed via
# ground truth that a definition with these bytes zeroed loads correctly
# (unlike drawbase's padding, which real SketchUp silently drops without).
_DEFINITION_BASE_BLOCK = bytes([0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])

_FTC_SCHEMA = 4

_ARCCURVE_SCHEMA = 3

_CCURVE_SCHEMA = 4

# A face with no explicit texture positioning stores no CFaceTextureCoords
# at all, so this identity is only ever used to fill the *other* side's slot
# when just one of front/back is explicitly positioned - real SketchUp still
# writes a full 24-f64 block either way, just with the unpositioned side's
# matrix left as identity, ground-truth confirmed by positioning only one
# side and reading the other back as (1,0,0, 0,1,0, 0,0,1).
_IDENTITY_UV_MATRIX = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def _det3(m: Sequence[Sequence[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def _solve3x3(a: Sequence[Sequence[float]], b: Sequence[float]) -> Tuple[float, float, float]:
    """Solve the 3x3 linear system ``a @ x = b`` via Cramer's rule."""
    d = _det3(a)
    if not math.isfinite(d) or abs(d) < 1e-9:
        raise SkpWriteError(
            "the 3 texture-positioning points map to collinear (u, v) coordinates - "
            "cannot determine a texture mapping from them"
        )
    cols = []
    for col in range(3):
        ai = [list(row) for row in a]
        for r in range(3):
            ai[r][col] = b[r]
        val = _det3(ai) / d
        if not math.isfinite(val):
            raise SkpWriteError("texture-positioning points produce a non-finite texture mapping")
        cols.append(val)
    return cols[0], cols[1], cols[2]


def _cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _normalize3(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if not math.isfinite(length):
        raise SkpWriteError("vector must contain finite numbers that do not overflow")
    if length < 1e-9:
        raise SkpWriteError("cannot determine a texture-positioning basis: the face's first edge is degenerate")
    return (v[0] / length, v[1] / length, v[2] / length)


def _rotation_matrix3x3(
    axis: Tuple[float, float, float], angle: float,
) -> Tuple[float, float, float, float, float, float, float, float, float]:
    """The row-major 3x3 rotation matrix for rotating by ``angle`` radians
    (right-hand rule) around ``axis`` (need not be a unit vector) -
    Rodrigues' rotation formula. Same row-major convention `add_instance`'s
    own ``matrix3x3`` parameter already uses, so this is a drop-in way to
    get a rotation without hand-deriving the matrix.
    """
    ax, ay, az = float(axis[0]), float(axis[1]), float(axis[2])
    length = math.sqrt(ax * ax + ay * ay + az * az)
    if not math.isfinite(length) or length < 1e-9:
        raise SkpWriteError("rotation axis must not be the zero vector")
    x, y, z = (ax / length, ay / length, az / length)
    c = math.cos(angle)
    s = math.sin(angle)
    t = 1.0 - c
    return (
        t * x * x + c, t * x * y - s * z, t * x * z + s * y,
        t * x * y + s * z, t * y * y + c, t * y * z - s * x,
        t * x * z - s * y, t * y * z + s * x, t * z * z + c,
    )


def _resolve_matrix3x3(
    matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]],
    rotation: Optional[Tuple[Tuple[float, float, float], float]],
) -> Optional[Tuple[float, float, float, float, float, float, float, float, float]]:
    """Shared by every ``add_instance``/``add_group``/``add_group_instance``
    call - ``matrix3x3`` and ``rotation`` are alternate ways to specify the
    same underlying transform field, not two separate ones, so exactly one
    (or neither, for identity) may be given."""
    if matrix3x3 is not None and rotation is not None:
        raise SkpWriteError("pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3")
    if rotation is not None:
        axis, angle = rotation
        return _rotation_matrix3x3(axis, angle)
    return matrix3x3


def _resolve_placement(
    translation: Sequence[float],
    matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]],
    rotation: Optional[Tuple[Tuple[float, float, float], float]],
) -> Optional[Tuple[float, float, float, float, float, float, float, float, float]]:
    """:func:`_resolve_matrix3x3`, after rejecting a placement whose
    translation, matrix or rotation holds a NaN or an infinite number."""
    if rotation is not None:
        axis, angle = rotation
        if not all(math.isfinite(float(v)) for v in axis) or not math.isfinite(float(angle)):
            raise SkpWriteError("rotation axis and angle must contain only finite numbers")
    matrix = _resolve_matrix3x3(matrix3x3, rotation)
    if matrix is not None and not all(math.isfinite(float(v)) for v in matrix):
        raise SkpWriteError("matrix3x3 must contain only finite numbers")
    if not all(math.isfinite(float(v)) for v in translation):
        raise SkpWriteError("translation must contain only finite numbers")
    return matrix


def _check_finite_curve(
    center: Point3,
    normal: Tuple[float, float, float],
    radius: float,
    *angles: float,
) -> None:
    """Reject a circle or arc whose centre, normal, radius or angles hold
    a NaN or an infinite number. ``normal`` is the normalized one: a
    non-finite input normal normalizes to NaN."""
    if not all(math.isfinite(c) for c in center):
        raise SkpWriteError("a curve centre must contain only finite numbers")
    if not all(math.isfinite(c) for c in normal):
        raise SkpWriteError("a curve normal must contain only finite numbers")
    if not math.isfinite(radius):
        raise SkpWriteError("a curve radius must be finite")
    if not all(math.isfinite(a) for a in angles):
        raise SkpWriteError("arc angles must contain only finite numbers")


def _finite_points(points: Sequence[Sequence[float]], label: str) -> List[Point3]:
    out: List[Point3] = []
    for p in points:
        try:
            pt = (float(p[0]), float(p[1]), float(p[2]))
        except (TypeError, ValueError, OverflowError) as exc:
            raise SkpWriteError(f"{label} point coordinate must be a finite number, got {p!r}") from exc
        if not all(math.isfinite(c) for c in pt):
            raise SkpWriteError(f"{label} point coordinate must be finite, got {pt!r}")
        out.append(pt)
    return out


def _circle_basis(
    normal: Tuple[float, float, float],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """An arbitrary orthonormal in-plane basis (U, W) for a circle/arc's
    plane, given only its normal - any consistent choice works for an arc
    (unlike a texture matrix, whose basis SketchUp fixes), so pick whichever of world
    +Z/+X is less parallel to ``normal`` as a seed and Gram-Schmidt it
    against ``normal`` to get U, then W = normal x U. This choice of seed
    only affects where angle 0 points around the circle, not its shape.
    """
    seed = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (1.0, 0.0, 0.0)
    dot = seed[0] * normal[0] + seed[1] * normal[1] + seed[2] * normal[2]
    u_raw = (seed[0] - dot * normal[0], seed[1] - dot * normal[1], seed[2] - dot * normal[2])
    u = _normalize3(u_raw)
    w = _normalize3(_cross(normal, u))
    return u, w


def _positive_radius(radius: float) -> float:
    """``radius`` as a float, refusing zero and negative values: a negative
    radius would be stored as given and flip the curve half a turn about
    its normal."""
    radius = float(radius)
    if radius <= 0:
        raise SkpWriteError(f"a curve radius must be positive, got {radius}")
    return radius


def _circle_points(
    center: Point3,
    normal: Tuple[float, float, float],
    radius: float,
    num_segments: int,
    u: Tuple[float, float, float],
    w: Tuple[float, float, float],
) -> List[Point3]:
    """The ``num_segments`` polygon vertices approximating a full circle
    in ``center``/``radius``/``normal``'s plane, walking counter-clockwise
    around ``normal`` (right-hand rule) starting at ``center + radius*u``
    - so the resulting face's own computed normal (Newell's method on
    these points, see :func:`_plane_from_polygon`) comes out parallel to
    ``normal``, not anti-parallel to it.
    """
    pts: List[Point3] = []
    for i in range(num_segments):
        angle = 2.0 * math.pi * i / num_segments
        c, s = math.cos(angle), math.sin(angle)
        pt = (
            center[0] + radius * (c * u[0] + s * w[0]),
            center[1] + radius * (c * u[1] + s * w[1]),
            center[2] + radius * (c * u[2] + s * w[2]),
        )
        if not all(math.isfinite(coord) for coord in pt):
            raise SkpWriteError(
                "curve points overflowed to a non-finite coordinate; use a smaller centre, radius or angle"
            )
        pts.append(pt)
    return pts


def _arc_points(
    center: Point3,
    normal: Tuple[float, float, float],
    radius: float,
    num_segments: int,
    u: Tuple[float, float, float],
    w: Tuple[float, float, float],
    start_angle: float,
    end_angle: float,
) -> List[Point3]:
    """The ``num_segments + 1`` points (both endpoints included) tracing a
    PARTIAL arc from ``start_angle`` to ``end_angle`` (radians, measured
    from ``u`` toward ``w`` - the same convention :func:`_circle_points`
    and :meth:`_ArchiveWriter.write_arc_curve` use, so this is a strict
    generalization: ``_circle_points(...)`` is equivalent to
    ``_arc_points(..., 0.0, 2*pi)[:-1]``, the closing point dropped since
    a full circle's own last edge back to the start is implicit).
    """
    pts: List[Point3] = []
    for i in range(num_segments + 1):
        angle = start_angle + (end_angle - start_angle) * i / num_segments
        c, s = math.cos(angle), math.sin(angle)
        pt = (
            center[0] + radius * (c * u[0] + s * w[0]),
            center[1] + radius * (c * u[1] + s * w[1]),
            center[2] + radius * (c * u[2] + s * w[2]),
        )
        if not all(math.isfinite(coord) for coord in pt):
            raise SkpWriteError(
                "curve points overflowed to a non-finite coordinate; use a smaller centre, radius or angle"
            )
        pts.append(pt)
    return pts


def _solve_uv_matrix(
    pairs: Sequence[Tuple[Point3, Tuple[float, float]]],
    basis: Tuple[Tuple[float, float, float], Tuple[float, float, float]],
) -> Tuple[float, ...]:
    """Fit the 3x3 UV-to-world affine matrix ground truth shows real
    SketchUp stores for a positioned texture, from exactly 3 (world point,
    (u, v)) correspondences - the minimum that fully determines an affine
    map (scale, rotation, shear, translation; no perspective/keystone term,
    matching the third column ground truth always shows as (0, 0, 1)).

    ``basis`` is the (U, W) in-plane unit pair the stored matrix is
    expressed in - SketchUp's own, derived from the face NORMAL alone
    (`face_uv_basis` in `_face_groups`: ``U = normalize(Z × n)``,
    ``W = n × U``; ``(X, ±Y)`` for a horizontal face), the same basis the
    reader inverts the matrix in. Each correspondence's world point is
    projected onto them via a plain dot product (ground truth confirms this
    uses the point's raw coordinates with no origin subtraction - confirmed
    by positioning a face far from the world origin, where an "obviously
    sensible" points[0]-relative hypothesis predicted the wrong translation
    terms) before fitting.

    This writer first used the face's own first edge as U. That agrees with
    SketchUp's basis exactly when the first edge happens to run along
    ``Z × n`` - which every axis-aligned test square did - and otherwise
    turns the mapping by the angle between the two: a horizontal face
    listed from a different corner came out rotated 90° or 180°, a curved
    surface of many small quads shattered. Measured through the SDK's own
    ``SUMeshHelperGetFrontSTQCoords`` on 11 orientations (2026-09-04).

    Ground truth (see ``_read_ftc`` in legacy.py, which this inverts) shows
    the stored matrix satisfies ``(u, v, 1) @ M == (world_x, world_y, 1)``
    in row-vector convention - i.e. it maps a UV coordinate to the world
    point it should land on, which is the natural direction for *defining*
    a mapping (a caller says where each UV coordinate goes).
    """
    if len(pairs) != 3:
        raise SkpWriteError("texture positioning needs exactly 3 (point, uv) pairs")
    u_axis, w_axis = basis
    a = [[uv[0], uv[1], 1.0] for _, uv in pairs]
    bx = [pt[0] * u_axis[0] + pt[1] * u_axis[1] + pt[2] * u_axis[2] for pt, _ in pairs]
    by = [pt[0] * w_axis[0] + pt[1] * w_axis[1] + pt[2] * w_axis[2] for pt, _ in pairs]
    col_x = _solve3x3(a, bx)
    col_y = _solve3x3(a, by)
    a0, c0, e0 = col_x
    b0, d0, f0 = col_y
    return (a0, b0, 0.0, c0, d0, 0.0, e0, f0, 1.0)


def _uv_matrix_for_face(
    points: Sequence[Point3],
    pairs: Sequence[Tuple[Point3, Tuple[float, float]]],
    normal: Tuple[float, float, float],
) -> Tuple[float, ...]:
    """`_solve_uv_matrix` in the basis SketchUp reads the face's matrix in
    (`face_uv_basis` of the plane normal; ``points`` no longer matter, kept
    for the call sites)."""
    return _solve_uv_matrix(pairs, face_uv_basis(normal))


def _scale_pins(
    pins: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]],
    size: Optional[Tuple[float, float]],
) -> Optional[Sequence[Tuple[Point3, Tuple[float, float]]]]:
    """A caller's ``front_uv``/``back_uv`` pins are in TILES of the image
    ((1, 0) = one full repeat along U, however big the material's applied
    size makes a tile). The matrix real SketchUp stores is in INCHES of
    texture space - it divides by the material's applied width/height when
    it reads a face's UV back (`_face_groups.compute_face_uv`, calibrated
    against SDK-authored files, does the same) - so the pins are scaled up
    by that size before the fit. Without this a texture applied at 2 m per
    tile (78.74 in) came out 78.74× too big on every pinned face."""
    if pins is None or size is None:
        return pins
    w, h = size
    if w == 1.0 and h == 1.0:
        return pins
    return [(pt, (uv[0] * w, uv[1] * h)) for pt, uv in pins]


def _u32(v: int) -> bytes:
    return struct.pack("<I", v)


# Sentinel a CConstructionLine's start/end distance-parameter carries when
# unbounded in that direction - real SketchUp's own value, ground-truth
# verified (2026-09) against Sketchup::ConstructionLine#start/#end
# returning nil for that side.
_CLINE_INFINITE = 1e30


_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def _archive_uuid(value: Optional[str] = None) -> bytes:
    """Parse a canonical UUID string (32 hex digits or 8-4-4-4-12) into 16
    Windows-order GUID bytes, or generate a new v4 UUID when empty/None."""
    if not value:
        return uuid.uuid4().bytes_le
    if len(value) == 32:
        hex_str = value
    elif (len(value) == 36 and value[8] == "-" and value[13] == "-"
          and value[18] == "-" and value[23] == "-"):
        hex_str = value[:8] + value[9:13] + value[14:18] + value[19:23] + value[24:]
    else:
        raise SkpWriteError("GUID must contain 32 hex digits or use 8-4-4-4-12 notation")
    if len(hex_str) != 32 or not all(ch in _HEX_DIGITS for ch in hex_str):
        raise SkpWriteError("GUID contains a non-hex digit")
    return uuid.UUID(hex=hex_str).bytes_le


def _f64(v: float) -> bytes:
    return struct.pack("<d", v)


def _shift_ref(buf: bytearray, pos: int, shift: int) -> int:
    """Renumber the u16 archive slot-reference at ``pos`` by ``shift``,
    preserving the 0x8000 class-ref tag bit if the reference carries one.

    Widens to the 6-byte escape form (same encoding `_backref`/
    `_new_of_known_class` use, and the same `< 0x7FFF` boundary - see
    their comments) if the shifted slot would land at or past 0x7FFF.
    The scaffold's own references always start small enough to fit in 2
    bytes on their own (it's a blank document), but a large enough shift
    - a big model's total material/layer/definition/geometry slot count -
    can push one past that boundary; masking it back into 15 bits instead
    of widening would silently renumber it to the wrong slot entirely,
    corrupting whatever it points to.

    Returns the number of bytes the field grew by (0 or 4), so a caller
    patching several positions in the same buffer can shift every
    position after this one by the accumulated growth before acting on
    it - the buffer's own length changes under it otherwise.
    """
    u16 = struct.unpack_from("<H", buf, pos)[0]
    tag_bit = u16 & 0x8000
    slot = u16 & 0x7FFF
    new_slot = slot + shift
    if new_slot < 0x7FFF:
        struct.pack_into("<H", buf, pos, tag_bit | new_slot)
        return 0
    val = (0x80000000 | new_slot) if tag_bit else new_slot
    buf[pos : pos + 2] = struct.pack("<H", 0x7FFF) + _u32(val)
    return 4


def _backref_bytes(slot: int) -> bytes:
    """A plain object back-ref to ``slot``, in the 2-byte form or the
    6-byte escape form - same rule as `_ArchiveWriter._backref`."""
    w = _ArchiveWriter(next_slot=0, class_slot={})
    w._backref(slot)
    return bytes(w.buf)


def _detect_image_subtype(image_bytes: bytes) -> int:
    """CDib's format tag for the image formats real SketchUp embeds as the
    source file's bytes verbatim inside a classic ``CDib`` object: PNG (4),
    JPEG (1), and little- or big-endian TIFF (3), confirmed against
    SDK-authored classic files."""
    if image_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return 4
    if image_bytes[:3] == b"\xff\xd8\xff":
        return 1
    if image_bytes[:4] in (b"II*\x00", b"MM\x00*"):
        return 3
    raise SkpWriteError(
        "unrecognized image format - only PNG, JPEG, and TIFF textures are supported "
        "(detected from the file's own magic bytes, not its extension)"
    )


def _load_scaffold() -> bytes:
    return _load_blank_document().data


class _ArchiveWriter:
    """Write-side mirror of :class:`legacy._Archive`'s slot/class-ref
    bookkeeping - emits the same MFC ``CArchive`` tag protocol
    (``0xFFFF`` new-class, ``0x8000|slot`` short class-ref, plain ``u16``
    back-ref) that :mod:`openskp.legacy` decodes, inverted for writing.
    """

    def __init__(self, next_slot: int, class_slot: Dict[str, int], next_pid: int = 1):
        self.next_slot = next_slot
        self.class_slot = dict(class_slot)
        self.next_pid = next_pid
        self.buf = bytearray()

    def _alloc(self) -> int:
        s = self.next_slot
        self.next_slot += 1
        return s

    def _alloc_pid(self) -> int:
        p = self.next_pid
        self.next_pid += 1
        return p

    def _new_of_known_class(self, class_name: str, schema: Optional[int] = None) -> int:
        if class_name not in self.class_slot:
            if schema is None:
                raise SkpWriteError(f"{class_name} not yet declared and no schema given")
            self.buf += struct.pack("<H", 0xFFFF)
            self.buf += struct.pack("<H", schema)
            self.buf += struct.pack("<H", len(class_name))
            self.buf += class_name.encode("ascii")
            self.class_slot[class_name] = self._alloc()
            return self._alloc()
        slot = self.class_slot[class_name]
        # slot == 0x7FFF is deliberately excluded from the short form even
        # though it numerically fits in 15 bits: 0x8000 | 0x7FFF == 0xFFFF,
        # which _Archive.read_object (legacy.py) checks for "new class
        # declaration" BEFORE it ever checks the class-ref high bit - a
        # class landing at exactly that slot would be silently
        # misinterpreted as the start of a bogus class record, desyncing
        # every read after it. The escape form has no such collision.
        if slot < 0x7FFF:
            self.buf += struct.pack("<H", 0x8000 | slot)
        else:
            self.buf += struct.pack("<H", 0x7FFF)
            self.buf += _u32(0x80000000 | slot)
        return self._alloc()

    def _null(self) -> None:
        self.buf += struct.pack("<H", 0)

    def _backref(self, slot: int) -> None:
        # Same exclusion as _new_of_known_class, for the plain (no
        # class-ref bit) case: a bare slot value of 0x7FFF is
        # indistinguishable from the big-tag escape marker itself -
        # read_object checks `tag == 0x7FFF` before it ever falls through
        # to "plain object back-ref", so it would consume the next 4
        # bytes as a bogus slot number instead. Confirmed both collisions
        # empirically, not just from the protocol table.
        if slot < 0x7FFF:
            self.buf += struct.pack("<H", slot)
        else:
            self.buf += struct.pack("<H", 0x7FFF)
            self.buf += _u32(slot)

    def _encode_pid(self, pid: int) -> bytes:
        mask = 0
        pid_bytes = []
        for bit in range(8):
            byte_val = (pid >> (8 * bit)) & 0xFF
            if byte_val:
                mask |= 1 << bit
                pid_bytes.append(byte_val)
        return bytes([mask]) + bytes(pid_bytes)

    def _preamble(self, pid: Optional[int] = None, real_attrs: bool = False) -> None:
        if real_attrs:
            # Ground truth: CComponentDefinition and CComponentInstance both
            # reference a real (but childless) CAttributeContainer here
            # instead of the null pointer every other entity in this
            # project uses - CAttributeContainer's own class is pre-existing
            # in the scaffold's prefix, same pattern as _CCAMERA_SLOT.
            self.buf += struct.pack("<H", 0x8000 | _ATTR_CONTAINER_SLOT)
            self._alloc()  # a class-ref always allocates a new object slot, even a bookkeeping-only one
            self.buf += bytes(3)  # the container's own nested preamble: null attrs (2) + mask=0 (1)
            self.buf += struct.pack("<H", 0)  # empty children-list terminator
        else:
            self._null()  # no CAttributeContainer
        if pid is None:
            pid = self._alloc_pid()
        self.buf += self._encode_pid(pid)

    def _preamble_with_real_attrs(
        self,
        front_matrix: Optional[Tuple[float, ...]] = None,
        back_matrix: Optional[Tuple[float, ...]] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        pid: Optional[int] = None,
    ) -> None:
        """Like `_preamble(real_attrs=True)`, but the attribute container's
        children list holds real content instead of closing immediately:
        zero or more named `CAttributeNamed` dictionaries (``attribute_dicts``,
        custom key/value metadata - the same mechanism SketchUp's own
        "dynamic component" attributes use) followed by an optional
        `CFaceTextureCoords` (``front_matrix``/``back_matrix`` - faces with
        explicit texture positioning only; written after any named
        dictionaries so SketchUp's ``SUEntityGetAttributeDictionaries`` does
        not return the unnamed texture-coords child in place of a dictionary)."""
        self.buf += struct.pack("<H", 0x8000 | _ATTR_CONTAINER_SLOT)
        self._alloc()
        self.buf += bytes(3)  # the container's own nested preamble: null attrs (2) + mask=0 (1)
        for dict_name, entries in attribute_dicts:
            self.write_attribute_dict(dict_name, entries)
        if front_matrix is not None or back_matrix is not None:
            self.write_face_texture_coords(front_matrix, back_matrix)
        self._null()  # children-list terminator
        if pid is None:
            pid = self._alloc_pid()
        self.buf += self._encode_pid(pid)

    def _validate_attribute_entries(self, entries: Dict[str, object]) -> None:
        """Raise ``SkpWriteError`` for the first unsupported key/value in
        ``entries``, without writing anything - shares
        `_write_attr_value`'s own exact type dispatch so a caller can
        check every attribute dict a multi-part write will need BEFORE
        that write starts mutating ``self.buf`` (and any shared
        vertex/edge-sharing dicts a caller passes in), see `write_face`'s
        own upfront-validation comment for why that ordering matters.
        """
        for key, value in entries.items():
            self._check_attribute_value(key, value)

    def _check_attribute_value(self, key: str, value: object) -> None:
        """Recursively validate one attribute value (array elements are
        each checked in turn, so a bad value nested inside an array is
        still caught before any writing starts)."""
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, (Point3d, Vector3d)):
            if len(value) != 3 or not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in value):
                raise SkpWriteError(f"attribute {key!r}: {type(value).__name__} needs exactly 3 numeric components")
            return
        if isinstance(value, AttrColor):
            if len(value) != 4 or not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in value):
                raise SkpWriteError(f"attribute {key!r}: AttrColor needs 4 integer RGBA components in 0..255")
            return
        if isinstance(value, AttrByte):
            if not (0 <= int(value) <= 255):
                raise SkpWriteError(f"attribute {key!r}: AttrByte value {int(value)} out of 0..255 range")
            return
        if isinstance(value, AttrShort):
            if not (-32768 <= int(value) <= 32767):
                raise SkpWriteError(f"attribute {key!r}: AttrShort value {int(value)} out of signed 16-bit range")
            return
        if isinstance(value, Timestamp):
            if not (0 <= int(value) < 2**32):
                raise SkpWriteError(f"attribute {key!r}: Timestamp value {int(value)} out of unsigned 32-bit range")
            return
        if isinstance(value, AttrFloat):
            fv = float(value)
            if not math.isfinite(fv):
                raise SkpWriteError(f"attribute {key!r}: AttrFloat value must be finite")
            try:
                struct.pack("<f", fv)
            except OverflowError as exc:
                raise SkpWriteError(
                    f"attribute {key!r}: AttrFloat value {fv} out of 32-bit float range"
                ) from exc
            return
        if isinstance(value, (Length, str, float)):
            return
        if isinstance(value, int):
            if not (-(2**31) <= value < 2**31):
                raise SkpWriteError(f"attribute {key!r}: int value {value} out of signed 32-bit range")
            return
        if isinstance(value, (list, tuple)):
            for i, item in enumerate(value):
                self._check_attribute_value(f"{key}[{i}]", item)
            return
        raise SkpWriteError(
            f"attribute {key!r}: unsupported value type {type(value).__name__} "
            "(supported: None, bool, int, float, str, Point3d, Vector3d, Length, "
            "Timestamp, AttrByte, AttrShort, AttrFloat, AttrColor, or a list of these)"
        )

    def _write_attr_value(self, value: object) -> None:
        """Write one type-tagged attribute value - the recursive core
        both a top-level entry and each element of an array (tag
        ``0x0B``) go through, since an array element is itself just
        another type-tagged value."""
        if value is None:
            self.buf.append(_ATTR_TYPE_NULL)
        elif isinstance(value, bool):
            self.buf.append(_ATTR_TYPE_BOOL)
            self.buf.append(1 if value else 0)
        elif isinstance(value, Point3d):
            self.buf.append(_ATTR_TYPE_POINT3D)
            self.buf += b"".join(_f64(float(c)) for c in value)
        elif isinstance(value, Vector3d):
            self.buf.append(_ATTR_TYPE_VECTOR3D)
            self.buf += b"".join(_f64(float(c)) for c in value)
        elif isinstance(value, AttrColor):
            self.buf.append(_ATTR_TYPE_COLOR)
            self.buf += bytes((int(value[0]), int(value[1]), int(value[2]), int(value[3])))
        elif isinstance(value, Length):
            self.buf.append(_ATTR_TYPE_LENGTH)
            self.buf += _f64(float(value))
        elif isinstance(value, AttrFloat):
            self.buf.append(_ATTR_TYPE_FLOAT)
            self.buf += struct.pack("<f", float(value))
        elif isinstance(value, AttrByte):
            self.buf.append(_ATTR_TYPE_BYTE)
            self.buf.append(int(value) & 0xFF)
        elif isinstance(value, AttrShort):
            self.buf.append(_ATTR_TYPE_SHORT)
            self.buf += struct.pack("<h", int(value))
        elif isinstance(value, Timestamp):
            self.buf.append(_ATTR_TYPE_TIME)
            self.buf += _u32(int(value) & 0xFFFFFFFF)
        elif isinstance(value, str):
            self.buf.append(_ATTR_TYPE_STRING)
            self._write_str(value)
        elif isinstance(value, int):
            self.buf.append(_ATTR_TYPE_INT32)
            self.buf += struct.pack("<i", value)
        elif isinstance(value, float):
            self.buf.append(_ATTR_TYPE_DOUBLE)
            self.buf += _f64(value)
        elif isinstance(value, (list, tuple)):
            self.buf.append(_ATTR_TYPE_ARRAY)
            self.buf += _u32(len(value))
            for item in value:
                self._write_attr_value(item)
        else:
            raise SkpWriteError(f"unsupported attribute value type {type(value).__name__}")

    def write_attribute_dict(self, dict_name: str, entries: Dict[str, object]) -> None:
        """Write one ``CAttributeNamed`` record - a named dictionary of
        custom key/value metadata attached to an entity's real attribute
        container (the same mechanism SketchUp's own "dynamic component"
        attributes use). Inverts ``legacy._read_attr_named`` field-for-
        field, covering every value type that reader decodes: ``None``,
        ``bool``, ``int`` (32-bit signed), ``float``, ``str``,
        :class:`Point3d`, :class:`Vector3d`, :class:`Length`,
        :class:`Timestamp`, and a ``list``/``tuple`` of any of these
        (nestable, tag ``0x0B``) - see those classes' own docstrings for
        when to reach for a wrapper type instead of a plain ``int``/
        ``float``/3-tuple.

        Unlike every other class this project declares, ``CAttributeNamed``
        is already pre-declared in the scaffold's own prefix (ground
        truth: found by attaching a real attribute dictionary to a face
        via the SDK's own attribute-dictionary API and reading back where
        its class-ref pointed) - so this always writes a short class-ref
        to ``_ATTRIBUTE_NAMED_SLOT``, never a fresh ``0xFFFF`` declaration.
        """
        self.buf += struct.pack("<H", 0x8000 | _ATTRIBUTE_NAMED_SLOT)
        self._alloc()
        self.buf += bytes(3)  # this dict's own preamble: null attrs (2) + mask=0 (1), pid=0
        self.buf += _u32(0)  # ground truth: read and discarded by legacy.py's reader too
        self._validate_attribute_entries(entries)
        self._write_str(dict_name)
        for key, value in entries.items():
            self._write_str(key)
            self._write_attr_value(value)
        self._write_str("")  # empty-key terminator
        self.buf += _u32(0)  # ground truth: read and discarded by legacy.py's reader too

    def write_face_texture_coords(
        self,
        front_matrix: Optional[Tuple[float, ...]],
        back_matrix: Optional[Tuple[float, ...]],
    ) -> None:
        """Write one ``CFaceTextureCoords`` record - the explicit
        front/back texture-positioning data a face's attribute container
        holds when either side has been explicitly positioned (as opposed
        to the default planar projection, which needs no such record at
        all). Inverts ``legacy._read_ftc`` field-for-field; see that
        function's docstring for what each field means.

        ``front_matrix``/``back_matrix`` are the 9-value row-major
        UV-to-world affine matrices from `_uv_matrix_for_face`, or
        ``None`` for a side that isn't explicitly positioned (written as
        identity, matching ground truth for the untouched side).
        """
        self._new_of_known_class("CFaceTextureCoords", schema=_FTC_SCHEMA)
        self._preamble(pid=0)
        self.buf += _u32(0)  # ground truth: read and discarded by legacy.py's reader too
        ks = [0.0] * 24
        ks[0:9] = front_matrix if front_matrix is not None else _IDENTITY_UV_MATRIX
        ks[12:21] = back_matrix if back_matrix is not None else _IDENTITY_UV_MATRIX
        for v in ks:
            self.buf += _f64(v)
        self.buf += _u32(0)  # front pin count - this writer always emits a solved matrix, never raw pins
        self.buf += _u32(0)  # back pin count
        self.buf += _u32(1 if front_matrix is not None else 0)  # fflags bit 0: front painted/positioned
        self.buf += _u32(1 if back_matrix is not None else 0)  # bflags bit 0: back painted/positioned

    def _drawbase(
        self, mat: int = 0, layer: int = 0,
        hidden: bool = False, soft: bool = False, smooth: bool = False,
        locked: bool = False,
    ) -> None:
        b = bytearray(10)
        struct.pack_into("<H", b, 0, mat)
        b[2] = 1 if hidden else 0
        # offsets 3-4: legacy.py's reader documents these as unused padding
        # (_drawbase's docstring), but real SketchUp silently drops any
        # entity whose drawbase has them zeroed - ground-truth-confirmed by
        # diffing real SDK-authored files. Must be 1, 1.
        b[3] = 1
        b[4] = 1
        b[5] = 1 if soft else 0
        b[6] = 1 if smooth else 0
        b[7] = 1 if locked else 0
        struct.pack_into("<H", b, 8, layer)
        self.buf += bytes(b)

    def _write_vertex(self, point: Point3) -> int:
        slot = self._new_of_known_class("CVertex", schema=0)
        self._preamble()
        self.buf += _f64(point[0]) + _f64(point[1]) + _f64(point[2])
        return slot

    def write_arc_curve(
        self,
        center: Point3,
        normal: Tuple[float, float, float],
        xaxis: Tuple[float, float, float],
        start_angle: float,
        end_angle: float,
        radius: float,
        num_segments: int,
    ) -> int:
        """Write one ``CArcCurve`` record and return its slot - the shared
        geometric-parameter object a circle/arc's straight ``CEdge``
        segments each carry a backref to (via `write_face`'s
        ``curve_params``, which calls this inline as the first newly
        declared edge's own "curve" field - ground truth shows that's
        where a real SDK-authored file declares it, not as a standalone
        entity before the edges), so real SketchUp recognizes the result
        as a true circle/arc (editable by radius, re-tessellatable)
        rather than N disconnected straight edges that merely happen to
        form that shape.

        ``xaxis`` is the arc's own fixed 0-angle reference direction
        (a unit vector times ``radius``, in the plane perpendicular to
        ``normal``) - ``start_angle``/``end_angle`` (radians) are offsets
        from it, not the direction to the start point itself. Ground
        truth: found by creating full circles and partial arcs via the
        SDK's own ``SUGeometryInputAddArcCurve`` and reading back the
        resulting bytes - a full circle has ``start_angle=0``,
        ``end_angle=2*pi``. Two of the 14 stored values (ground truth
        offsets 11 and 13, interleaved with the fields above) were 0 in
        every sample tested and are written as 0 here too; their meaning
        hasn't been reverse-engineered.
        """
        if not (0 <= num_segments <= 0xFF):
            raise SkpWriteError(f"num_segments must be between 0 and 255, got {num_segments}")
        slot = self._new_of_known_class("CArcCurve", schema=_ARCCURVE_SCHEMA)
        self._preamble()
        self.buf += bytes([0, num_segments]) + bytes(3)
        for v in (*center, *normal, *xaxis, start_angle, end_angle, 0.0, radius, 0.0):
            self.buf += _f64(v)
        return slot

    def write_curve(self, num_edges: int) -> int:
        """Write one ``CCurve`` record and return its slot - a freeform
        polyline curve grouping (as opposed to ``CArcCurve``'s arc
        geometry): a labeled set of already-straight ``CEdge`` segments,
        with no geometric data of its own beyond how many edges share it.

        Ground truth (SDK-authored open and closed polylines, of several
        different edge counts, read back and byte-decoded): the record
        is just a 1-byte field - always ``1`` in every sample tested
        (open or closed), written as a constant here since its meaning
        (beyond a "this is a curve" type tag) hasn't been reverse-
        engineered - followed by ``num_edges`` as a u32, matching
        :mod:`openskp.legacy`'s own ``_read_curve`` shape exactly
        (``r.u8()`` then ``r.u32()``).
        """
        slot = self._new_of_known_class("CCurve", schema=_CCURVE_SCHEMA)
        self._preamble()
        self.buf += bytes([1]) + _u32(num_edges)
        return slot

    def _write_str(self, s: str) -> None:
        encoded = s.encode("utf-16-le")
        n = len(encoded) // 2
        if n >= 0xFFFFFFFF:
            raise SkpWriteError("string too long to encode")
        if n < 0xFF:
            header = b"\xff\xfe\xff" + struct.pack("<B", n)
        elif n < 0xFFFE:
            header = b"\xff\xfe\xff\xff" + struct.pack("<H", n)
        else:
            header = b"\xff\xfe\xff\xff\xff\xff" + struct.pack("<I", n)
        self.buf += header + encoded

    def write_material(
        self,
        name: str,
        rgba: Tuple[int, int, int, int],
        opacity: Optional[float] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Write one solid-color ``CMaterial`` record and return its slot."""
        if opacity is not None and not math.isfinite(float(opacity)):
            raise SkpWriteError("material opacity must be finite")
        for _dn, entries in attribute_dicts:
            self._validate_attribute_entries(entries)
        slot = self._new_of_known_class("CMaterial", schema=_MATERIAL_SCHEMA)
        if attribute_dicts:
            self._preamble_with_real_attrs(attribute_dicts=attribute_dicts)
        else:
            self._preamble()
        self._write_str(name)
        self.buf += struct.pack("<H", 0)  # texflag: solid color, no texture
        self.buf += bytes(rgba)
        self._write_str("")  # texture path (empty - no texture)
        self.buf += bytes(8)  # unknown/padding - ground truth is all-zero here
        # Stored TRANSPARENCY (0 = opaque); see write_textured_material.
        self.buf += _f64(1.0 if opacity is None else 1.0 - float(opacity))
        self.buf.append(0 if opacity is None else 1)  # use_opacity gates it
        return slot

    @staticmethod
    def _average_texture_rgba(image_bytes: bytes) -> Tuple[int, int, int, int]:
        """Unweighted integer-floor RGBA average via Pillow, else opaque white."""
        try:
            import io

            from PIL import Image
        except Exception:
            return (255, 255, 255, 255)
        try:
            with Image.open(io.BytesIO(image_bytes)) as picture:
                w, h = picture.size
                count = w * h
                if count <= 0 or count > 178_956_970:
                    return (255, 255, 255, 255)
                grey16 = _average_pil_grey16_rgba(picture, count)
                if grey16 is not None:
                    return grey16
                data = picture.convert("RGBA").tobytes()
            if len(data) != count * 4:
                return (255, 255, 255, 255)
            return (
                sum(data[0::4]) // count,
                sum(data[1::4]) // count,
                sum(data[2::4]) // count,
                sum(data[3::4]) // count,
            )
        except Exception:
            return (255, 255, 255, 255)

    def write_textured_material(
        self, name: str, image_bytes: bytes, texture_path: str, subtype: int,
        applied_width: Optional[float] = None,
        applied_height: Optional[float] = None,
        opacity: Optional[float] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Write one image-textured ``CMaterial`` record (embedding
        ``image_bytes`` verbatim inside a ``CDib`` sub-object) and return
        its slot. ``texture_path`` is stored as-is - ground truth shows
        real SketchUp stores the original absolute file path, but any
        string round-trips fine structurally. ``subtype`` is CDib's image
        format tag (4 for PNG, 1 for JPEG - see :func:`_detect_image_subtype`).

        ``applied_width``/``applied_height`` both default to 1.0. Pass the
        material's real-world tile size for a textured material used with
        default (unpositioned) projection, to make the texture repeat at a
        specific size instead of every 1 inch (real SketchUp writes the
        material's own size here - a file authored in SketchUp Web carries
        8.0 x 16.0 for a brick) - `_face_groups.compute_face_uv`, this
        project's own
        reverse-engineered read-side formula, divides a face's final UV by
        the material's applied width/height, for a default-projected face
        exactly as much as a `front_uv`/`back_uv`-positioned one.
        """
        if opacity is not None and not math.isfinite(float(opacity)):
            raise SkpWriteError("texture opacity must be finite")
        for _dn, entries in attribute_dicts:
            self._validate_attribute_entries(entries)
        slot = self._new_of_known_class("CMaterial", schema=_MATERIAL_SCHEMA)
        if attribute_dicts:
            self._preamble_with_real_attrs(attribute_dicts=attribute_dicts)
        else:
            self._preamble()
        self._write_str(name)
        self.buf += struct.pack("<H", 1)  # texflag: textured
        self.buf += bytes(2)  # texture-flag pad (v17+)
        self._new_of_known_class("CDib", schema=_DIB_SCHEMA)
        self.buf += struct.pack("<I", subtype)
        self.buf += struct.pack("<I", len(image_bytes))
        self.buf += image_bytes
        if subtype == 1:
            # JPEG only: one extra u32 real SketchUp always writes here -
            # ground-truth confirmed constant 90 regardless of the source
            # JPEG's own actual encoded quality (tested at two different
            # qualities, same value both times), so not something this
            # project computes from the image; PNG has no such field.
            self.buf += _u32(90)
        # Applied size: how much MODEL SPACE one tile of the image covers, in
        # inches - two plain f64s, which is what legacy.py's
        # ``_texture_block`` reads back as ``tex_w``/``tex_h``. For a texture
        # applied WITHOUT positioning it is the only thing that says how big
        # the image is - such faces carry no per-face UV record at all, so a
        # wrong size here is the whole mapping wrong.
        self.buf += _f64(1.0 if applied_width is None else float(applied_width))
        self.buf += _f64(1.0 if applied_height is None else float(applied_height))
        self._write_str(texture_path)
        avg_r, avg_g, avg_b, avg_a = self._average_texture_rgba(image_bytes)
        # Image average RGBA, 0x00 separator, then material paint RGBA (alpha 255).
        # Colorization is gated on the u32 material-type field below (1=textured,
        # 2=colorized texture).
        self.buf += bytes([avg_r, avg_g, avg_b, avg_a, 0, avg_r, avg_g, avg_b, 255])
        self._write_str("")  # second name field - empty in ground truth
        self.buf += struct.pack("<I", 1) + struct.pack("<I", 0)  # blob (colorize-related, ground truth: 1, 0)
        # Opacity, and the u8 that GATES it. The stored f64 is TRANSPARENCY
        # (0 = opaque) - legacy.py turns it into the opacity factor
        # ``Material.transparency`` exposes with ``1.0 - stored``, and only
        # when the flag is set - so an ``opacity`` argument is written
        # inverted and round-trips as itself. Hardcoding 1.0/False meant a
        # translucent material came out solid: a pool's water, 0.6 in the
        # source, exported as an opaque slab.
        self.buf += _f64(1.0 if opacity is None else 1.0 - float(opacity))
        self.buf.append(0 if opacity is None else 1)
        return slot

    def write_layer(
        self,
        name: str,
        with_pids: bool = True,
        hidden: bool = False,
        rgba: Optional[Tuple[int, int, int, int]] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Write one ``CLayer`` record and return its slot. CLayer is
        always already declared (the scaffold's Layer0 guarantees it), so
        this never emits a new-class declaration - only a short class-ref.

        Ground truth shows each top-level layer record contains a second,
        embedded pid (inside a 5-byte block after the visible name - byte 0
        is the hidden flag, bytes 1-2 are always zero, then a mask+pidbytes
        pair matching the same encoding _preamble uses) - so each layer
        consumes 2 pids, not 1. ``with_pids=False`` (used only for the
        layer a component definition embeds internally - see
        `write_definition_header`) omits both: ground truth shows that
        copy carries neither its own preamble pid nor this second one.

        ``rgba``, if given, is this layer's own color (:mod:`openskp.
        legacy`'s reader already exposes it as ``Layer.color_r/g/b``) -
        ``None`` keeps the previous default of all-zero bytes here,
        unchanged from before this parameter existed.
        """
        for _dn, entries in attribute_dicts:
            self._validate_attribute_entries(entries)
        slot = self._new_of_known_class("CLayer", schema=_LAYER_SCHEMA)
        if attribute_dicts:
            self._preamble_with_real_attrs(attribute_dicts=attribute_dicts, pid=None if with_pids else 0)
        else:
            self._preamble(pid=None if with_pids else 0)
        self._write_str(name)
        pid2 = self._alloc_pid() if with_pids else 0
        # byte 0 is the hidden flag, bytes 1-2 are always zero (ground truth)
        self.buf += bytes([1 if hidden else 0, 0, 0]) + self._encode_pid(pid2)
        self._write_str(f"Layer_{name}")
        self.buf += struct.pack("<H", 256)  # ground truth is a constant 256 here
        self.buf += bytes(rgba) if rgba is not None else bytes(4)
        self._write_str("")  # second name field - empty in ground truth
        self.buf += bytes(8) + _f64(0.5) + bytes(5)  # 21-byte tail, opacity-like f64=0.5
        return slot

    def write_thumbnail(self) -> None:
        """Write a ``CThumbnail`` with a default camera and no image -
        ground truth shows the image itself is optional (a null CDib
        reference is valid and is what real SketchUp writes for a
        definition whose thumbnail was never explicitly rendered)."""
        self._new_of_known_class("CThumbnail", schema=_THUMBNAIL_SCHEMA)
        self._preamble(pid=0)  # structural container: ground truth carries no pid
        self.buf += struct.pack("<H", 0x8000 | _CCAMERA_SLOT)
        self._alloc()  # a class-ref always allocates a new object slot, even a bookkeeping-only one
        self.buf += _THUMBNAIL_CAMERA_BODY
        self._null()  # no thumbnail image

    def write_definition_header(
        self, attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> Tuple[int, int]:
        """Begin a ``CComponentDefinition`` record - everything up to (not
        including) its internal entity list. Returns ``(definition_slot,
        count_patch_pos)``: the caller writes the definition's geometry via
        further `write_face` calls (appended directly to ``self.buf``),
        then must patch a u32 entity count into ``self.buf`` at
        ``count_patch_pos`` and call `write_definition_tail` to close it out.

        ``attribute_dicts``, if given, is a sequence of ``(dict_name,
        entries)`` pairs - custom key/value metadata attached to this
        definition (the same mechanism SketchUp's own "dynamic component"
        attributes use).
        """
        slot = self._new_of_known_class("CComponentDefinition", schema=_DEFINITION_SCHEMA)
        if attribute_dicts:
            self._preamble_with_real_attrs(attribute_dicts=attribute_dicts)
        else:
            self._preamble(real_attrs=True)  # ground truth: a real pid and a real (empty) attr container
        self.buf += _DEFINITION_BASE_BLOCK
        self.buf += _u32(1)  # nlayers: always 1, an embedded copy of Layer0
        embedded_layer_slot = self.write_layer("Layer0", with_pids=False)
        self._backref(embedded_layer_slot)  # "decl": this definition's own active layer
        # A separate field from nested instances (which live in the entity
        # list just below, like any other entity) - ground truth shows this
        # counts CComponentDefinition classes declared inline within this
        # definition's own header, a distinct and rarer construct this
        # project has not needed: every definition this writer produces is
        # declared at the top level, so this stays 0 even when its entity
        # list below places instances of other top-level definitions.
        self.buf += _u32(0)
        count_patch_pos = len(self.buf)
        self.buf += _u32(0)  # placeholder entity count, patched by the caller
        return slot, count_patch_pos

    def write_definition_tail(
        self, name: str, behavior: int = 0, is_group: bool = False,
        guid: Optional[bytes] = None,
    ) -> int:
        """Close out a ``CComponentDefinition`` record: relationship count,
        GUID, name, timestamp, behavior flags, and a default thumbnail.

        ``behavior`` is SketchUp's component-behavior byte: bit 0 "always
        face camera" (2D people and cut-out trees turn toward the eye), bit
        1 "shadows face sun" - the same two bits legacy.py's
        ``_read_definition`` decodes from byte -9 of the 43-byte gap.

        ``is_group`` marks the definition SketchUp makes for a group: the last
        u32 of the gap is 1 for a group's definition and 0 for a component's
        (what SketchUp's own API reports as ``SUComponentType_Group``). Returns
        the buffer offset of that u32, so a definition first closed as a
        component can be flagged later, when it is placed as a group."""
        self.buf += _u32(0)  # nrel: CRelationship count - always 0, not supported
        self.buf += struct.pack("<H", 0)
        self.buf += guid if guid is not None else _archive_uuid()
        self._write_str(name)
        self._write_str("")  # description - empty in ground truth
        self._write_str("")  # second name field - empty in ground truth
        self.buf += _u32(int(time.time()))
        # 43-byte gap; byte -9 carries the always-faces-camera (bit 0) /
        # shadows-face-sun (bit 1) behavior flags (legacy.py's
        # _read_definition reads exactly that byte).
        gap = bytearray(43)
        gap[43 - 9] = behavior & 0xFF
        gap[43 - 4] = 1 if is_group else 0
        group_flag_pos = len(self.buf) + 43 - 4
        self.buf += bytes(gap)
        self.write_thumbnail()
        return group_flag_pos

    def _write_instance_like(
        self,
        class_name: str,
        schema: int,
        real_attrs: bool,
        definition_slot: int,
        name: str,
        translation: Tuple[float, float, float],
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]],
        mat: int,
        layer: int,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> None:
        self._new_of_known_class(class_name, schema=schema)
        if real_attrs and attribute_dicts:
            self._preamble_with_real_attrs(attribute_dicts=attribute_dicts)
        else:
            self._preamble(real_attrs=real_attrs)
        self._drawbase(mat=mat, layer=layer, hidden=hidden)
        self._backref(definition_slot)
        if matrix3x3 is None:
            matrix3x3 = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
        for v in (*matrix3x3, *translation, 1.0):
            self.buf += _f64(v)
        self._write_str(name)
        self.buf += uuid.uuid4().bytes

    def write_instance(
        self,
        definition_slot: int,
        name: str,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        instance_material: int = 0,
        instance_layer: int = 0,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> int:
        """Write one ``CComponentInstance`` placing a copy of
        ``definition_slot`` (from `write_definition_header`) and return how
        many new root-entity-list slots it consumed - always 1, matching
        `write_face`'s return contract (the caller accumulates this into
        the file's total root count; an instance has no sub-entities of
        its own the way a face has edges).

        ``matrix3x3`` is a row-major 3x3 rotation/scale matrix (identity if
        omitted); ``translation`` is applied after it. Ground truth shows
        the file's transform encoding is exactly this 3x3 matrix (9 f64s) +
        translation (3 f64s) + a trailing 1.0 - the 4th row of a standard
        4x4 affine matrix, always [0, 0, 0, 1], is omitted entirely rather
        than stored.

        ``attribute_dicts``, if given, is a sequence of ``(dict_name,
        entries)`` pairs - custom key/value metadata attached to this
        instance (the same mechanism SketchUp's own "dynamic component"
        attributes use). `write_group` supports the same parameter, but
        conditionally (a container only when actually given) rather than
        unconditionally like this method - see its own docstring.

        ``hidden`` hides the instance itself (SketchUp's "Hide" on this
        specific placement) - the same drawbase bit `write_face` already
        uses for a face, ground truth confirms it means the same thing
        here.
        """
        # ground truth: an instance always carries a real (possibly empty) attr container
        self._write_instance_like(
            "CComponentInstance", _INSTANCE_SCHEMA, True,
            definition_slot, name, translation, matrix3x3, instance_material, instance_layer,
            attribute_dicts, hidden,
        )
        return 1

    def write_group(
        self,
        definition_slot: int,
        name: str,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        group_material: int = 0,
        group_layer: int = 0,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> int:
        """Write one ``CGroup`` placing a copy of ``definition_slot`` and
        return how many new root-entity-list slots it consumed - always 1,
        same contract as `write_instance`.

        A group is structurally almost identical to a component instance
        (same preamble/drawbase/def-backref/transform/name/guid shape,
        confirmed via SDK ground truth) - the two real differences are its
        class name/schema (CGroup, schema 1) and its attribute pointer:
        unlike CComponentInstance (which always carries a real, if often
        empty, ``CAttributeContainer`` regardless of whether attributes
        are given), a group only gets one when ``attribute_dicts`` is
        actually given - matching `write_face`'s conditional pattern
        instead. A real production Group WITH attributes (SketchUp 2020
        export, ground truth) carries a genuine ``CAttributeContainer`` at
        this exact schema; a plain, never-attributed Group correctly gets
        a null pointer either way, so this doesn't change that case at
        all - only makes attributes on a group possible for the first
        time (openskp#261).
        """
        self._write_instance_like(
            "CGroup", _GROUP_SCHEMA, bool(attribute_dicts),
            definition_slot, name, translation, matrix3x3, group_material, group_layer,
            attribute_dicts=attribute_dicts, hidden=hidden,
        )
        return 1

    def write_image(
        self,
        definition_slot: int,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        image_layer: int = 0,
        hidden: bool = False,
    ) -> int:
        """Write one ``CImage`` placing ``definition_slot`` (the quad +
        texture material `add_image` built for it) and return how many new
        root-entity-list slots it consumed - always 1, same contract as
        `write_instance`/`write_group`.

        legacy.py's `_read_image` docstring calls CImage "instance-shaped":
        preamble, drawbase, a definition back-ref, a 3x4 placement, a
        constant 1.0, a source-path string, and a 16-byte GUID - field-for-
        field identical in count and order to `write_instance`'s own
        matrix3x3(9)+translation(3)+1.0(1)=13 f64s, name string, GUID. The
        source-path string is always empty - ground truth (`_read_image`'s
        own docstring) shows real SketchUp writes it empty too, so this
        isn't a fidelity gap, just an unused field. No material argument -
        ground truth shows an Image entity isn't painted a material the way
        a face or instance can be; its appearance comes entirely from the
        definition's own textured face.
        """
        self._write_instance_like(
            "CImage", _IMAGE_SCHEMA, False,
            definition_slot, "", translation, matrix3x3, 0, image_layer,
            hidden=hidden,
        )
        return 1

    def _write_edge_chain(
        self,
        points: Sequence[Point3],
        vertex_slots: Dict[Point3, int],
        edge_registry: Dict[FrozenSet[int], Tuple[int, int]],
        closed: bool,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        curve_params: Optional[
            Tuple[Point3, Tuple[float, float, float], Tuple[float, float, float], float, float, float, int]
        ] = None,
        polyline_num_edges: Optional[int] = None,
        edge_layer: int = 0,
    ) -> Tuple[List[int], List[int], int]:
        """Write a chain of straight ``CEdge`` records connecting ``points``
        in order, sharing vertices/edges via ``vertex_slots``/
        ``edge_registry`` exactly like `write_face` (which uses this for
        its own, always-``closed`` polygon boundary) - ``closed=True``
        also connects the last point back to the first (an ``n``-edge
        loop); ``closed=False`` stops after the last pair (an ``n-1``-edge
        open chain, for a partial arc or polyline curve with no face).

        Returns ``(edge_slots, edge_senses, new_entities)`` - the last is
        how many new root-entity-list slots were consumed (edges newly
        declared; the caller adds any of its own, e.g. a face record).

        At most one of ``curve_params``/``polyline_num_edges`` should be
        given - both describe the SAME first-use-inline-declaration
        pattern (ground truth shows the shared curve object is declared
        inline as the FIRST newly-declared edge's own "curve" field, and
        every other edge newly declared by this call backrefs that same
        slot instead of writing a null curve), just for two different
        curve record types: ``curve_params`` is a ``(center, normal,
        xaxis, start_angle, end_angle, radius, num_segments)`` tuple for
        :meth:`write_arc_curve` (a circle/arc); ``polyline_num_edges`` is
        the edge count :meth:`write_curve` needs (a freeform polyline).
        """
        n = len(points)
        pair_count = n if closed else n - 1
        curve_for_seg: List[Optional[Tuple[str, object, int]]] = [None] * pair_count
        if (curve_params is not None or polyline_num_edges is not None) and pair_count >= 2:
            temp_slots: Dict[Point3, int] = {}
            next_temp = -1
            added_edges: set[FrozenSet[int]] = set()
            seg_is_new = [False] * pair_count
            for i in range(pair_count):
                p1, p2 = points[i], points[(i + 1) % n]
                if p1 == p2:
                    continue
                s1 = vertex_slots.get(p1)
                if s1 is None:
                    if p1 not in temp_slots:
                        temp_slots[p1] = next_temp
                        next_temp -= 1
                    s1 = temp_slots[p1]
                s2 = vertex_slots.get(p2)
                if s2 is None:
                    if p2 not in temp_slots:
                        temp_slots[p2] = next_temp
                        next_temp -= 1
                    s2 = temp_slots[p2]
                ek = frozenset((s1, s2))
                if ek not in edge_registry and ek not in added_edges:
                    seg_is_new[i] = True
                    added_edges.add(ek)
            runs: List[List[int]] = []
            cur_run: List[int] = []
            for i in range(pair_count):
                if seg_is_new[i]:
                    cur_run.append(i)
                elif cur_run:
                    runs.append(cur_run)
                    cur_run = []
            if cur_run:
                runs.append(cur_run)
            if closed and len(runs) >= 2 and runs[0][0] == 0 and runs[-1][-1] == pair_count - 1:
                runs = [runs[-1] + runs[0]] + runs[1:-1]
            for run_id, run in enumerate(runs):
                run_len = len(run)
                if run_len < 2:
                    continue
                if curve_params is not None:
                    center, normal, xaxis, start_a, end_a, radius, total_segs = curve_params
                    if run_len == total_segs:
                        sub_params = curve_params
                    else:
                        s0 = run[0]
                        sweep = end_a - start_a
                        a0 = start_a + sweep * (s0 / total_segs)
                        a1 = start_a + sweep * ((s0 + run_len) / total_segs)
                        if closed and s0 + run_len > total_segs:
                            a0 -= 2.0 * math.pi
                            a1 -= 2.0 * math.pi
                        sub_params = (center, normal, xaxis, a0, a1, radius, run_len)
                    for seg_idx in run:
                        curve_for_seg[seg_idx] = ("arc", sub_params, run_id)
                else:
                    for seg_idx in run:
                        curve_for_seg[seg_idx] = ("poly", run_len, run_id)

        edge_slots: List[int] = []
        edge_senses: List[int] = []
        new_entities = 0
        run_curve_slots: Dict[int, int] = {}

        for i in range(pair_count):
            p1, p2 = points[i], points[(i + 1) % n]
            if p1 == p2:
                continue
            v1_known = vertex_slots.get(p1)
            v2_known = vertex_slots.get(p2)
            key = (
                frozenset((v1_known, v2_known))
                if v1_known is not None and v2_known is not None
                else None
            )
            if key is not None and key in edge_registry:
                edge_slot, fwd_v1 = edge_registry[key]
                edge_slots.append(edge_slot)
                edge_senses.append(0 if fwd_v1 == v1_known else 1)
                continue

            edge_slot = self._new_of_known_class("CEdge", schema=2)
            self._preamble()
            self._drawbase(layer=edge_layer, hidden=hidden_edges, soft=soft_edges, smooth=smooth_edges)
            for p in (p1, p2):
                s = vertex_slots.get(p)
                if s is None:
                    vertex_slots[p] = self._write_vertex(p)
                else:
                    self._backref(s)
            spec = curve_for_seg[i]
            if spec is None:
                self._null()  # curve = None
            else:
                kind, param, rid = spec
                if rid in run_curve_slots:
                    self._backref(run_curve_slots[rid])
                elif kind == "arc":
                    run_curve_slots[rid] = self.write_arc_curve(*param)  # type: ignore[misc]
                else:
                    run_curve_slots[rid] = self.write_curve(param)  # type: ignore[arg-type]
            edge_slots.append(edge_slot)
            edge_senses.append(0)
            new_entities += 1
            s1_final, s2_final = vertex_slots[p1], vertex_slots[p2]
            edge_registry[frozenset((s1_final, s2_final))] = (
                edge_slot,
                s1_final,
            )

        return edge_slots, edge_senses, new_entities

    def write_arc(
        self,
        points: Sequence[Point3],
        vertex_slots: Dict[Point3, int],
        edge_registry: Dict[FrozenSet[int], Tuple[int, int]],
        curve_params: Tuple[Point3, Tuple[float, float, float], Tuple[float, float, float], float, float, float, int],
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
    ) -> int:
        """Write a partial (open) arc as a chain of straight ``CEdge``
        records - no face, unlike `write_face`'s always-closed polygon
        boundary. ``points`` are the ``num_segments + 1`` points along the
        arc in order (see :func:`_arc_points`); ``curve_params`` are the
        same args :meth:`write_arc_curve` needs, shared by every edge here
        exactly like `write_face`'s ``curve_params``. Returns how many new
        root-entity-list slots were consumed (edges newly declared).
        """
        _, _, new_entities = self._write_edge_chain(
            points, vertex_slots, edge_registry, False,
            hidden_edges, soft_edges, smooth_edges, curve_params,
        )
        return new_entities

    def write_polyline(
        self,
        points: Sequence[Point3],
        vertex_slots: Dict[Point3, int],
        edge_registry: Dict[FrozenSet[int], Tuple[int, int]],
        closed: bool = False,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        layer: int = 0,
    ) -> int:
        """Write a freeform polyline curve - a chain of straight ``CEdge``
        records connecting ``points`` in order, all sharing one ``CCurve``
        grouping (see :meth:`write_curve`), no face. ``closed=True``
        additionally connects the last point back to the first. Distinct
        from `write_arc`: there's no geometric arc frame here, just a
        labeled set of already-straight edges - the same grouping real
        SketchUp's own Freehand/multi-segment-line tools produce.
        Returns how many new root-entity-list slots were consumed (edges
        newly declared; the ``CCurve`` itself is declared inline as the
        first one's own "curve" field, so it doesn't consume a separate
        slot - the same pattern `write_arc`/`write_face` use for
        ``CArcCurve``).
        """
        n = len(points)
        pair_count = n if closed else n - 1
        _, _, new_entities = self._write_edge_chain(
            points, vertex_slots, edge_registry, closed,
            hidden_edges, soft_edges, smooth_edges,
            polyline_num_edges=pair_count,
            edge_layer=layer,
        )
        return new_entities

    def write_face(
        self,
        points: Sequence[Point3],
        vertex_slots: Dict[Point3, int],
        edge_registry: Dict[FrozenSet[int], Tuple[int, int]],
        face_material: int = 0,
        face_layer: int = 0,
        back_material: int = 0,
        hidden: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        hidden_edges: bool = False,
        front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        curve_params: Optional[
            Tuple[Point3, Tuple[float, float, float], Tuple[float, float, float], float, float, float, int]
        ] = None,
        holes: Sequence[Sequence[Point3]] = (),
    ) -> int:
        """Write one planar face and return how many new root-entity-list
        slots it consumed (edges newly declared, plus the face itself) -
        the caller accumulates this into the file's total root count.

        ``points`` form a closed polygon in order (do not repeat the first
        point at the end). Vertices and edges are shared automatically
        across calls via ``vertex_slots``/``edge_registry`` wherever
        coordinates coincide exactly - pass the same dicts across every
        `write_face` call building one mesh. ``face_material``/
        ``back_material`` are material slots (from :meth:`write_material`)
        applied to the face's front/back side; ``face_layer`` is a layer
        slot (from :meth:`write_layer`). 0 means the default in all three
        cases. Edges always keep drawbase mat=0 and layer=0 (default) even
        when their face has a material or layer - ground truth confirms
        this for both fields.

        ``hidden`` hides the face itself. ``soft_edges``/``smooth_edges``/
        ``hidden_edges`` apply to any edge NEWLY declared by this call
        (typical for tessellated curved surfaces, where the internal edges
        between adjacent faces should shade smoothly and stay invisible) -
        an edge already shared with a previous face keeps whatever flags
        it was first declared with; these have no effect on it.

        ``front_uv``/``back_uv``, if given, explicitly position that
        side's texture instead of the default planar projection - exactly
        3 ``(point, (u, v))`` pairs (a world point on the face's plane
        paired with the texture coordinate it should land on), which fully
        determines an affine mapping (scale/rotation/shear/translation, no
        perspective). Works on a face of any orientation, not just
        axis-aligned ones. See :meth:`SkpBuilder.add_face` for a worked
        example.

        ``attribute_dicts``, if given, is a sequence of ``(dict_name,
        entries)`` pairs - custom key/value metadata attached to this
        face (``entries`` values may be ``str``, ``int``, or ``float``).

        ``curve_params``, if given, is a ``(center, normal, xaxis,
        start_angle, end_angle, radius, num_segments)`` tuple - the args
        :meth:`write_arc_curve` needs. Ground truth (an SDK-authored
        circle's own byte layout) shows the shared ``CArcCurve`` is
        declared inline as the FIRST newly-declared edge's own "curve"
        field (the same first-use-inline-declaration pattern
        :meth:`_write_vertex` already follows for vertices) - every
        OTHER edge newly declared by this call then backrefs that same
        slot instead of writing a null curve. An edge already shared
        with a previous face is left alone either way.

        ``holes``, if given, is a sequence of point lists - each an
        independent closed polygon, cut out of the face. Pass a hole
        wound either way: it is saved wound opposite to the outer
        boundary, as SketchUp itself saves it. Ground truth (an SDK-authored
        window-in-a-wall face) shows a hole is just another ``CLoop`` in
        the face's own ``nloops`` list, with its own independent edges -
        the ONLY difference from the outer boundary loop is its first
        flag byte (``0`` instead of ``1``; ground truth confirms this
        exact byte marks a loop as a hole rather than the boundary,
        tested with 2 holes in one face - both showed the same ``0``).
        Every hole's points must lie on the same plane as ``points``
        itself - a hole floating off the face's own plane doesn't mean
        anything.
        """
        # Validate everything that CAN fail (a degenerate UV correspondence,
        # an unsupported attribute value) before writing a single byte or
        # touching vertex_slots/edge_registry below - _write_edge_chain
        # mutates both this writer's own buffer AND those caller-owned,
        # shared-across-calls dicts as it goes, with no rollback if
        # something later in this method raises; a caller that catches the
        # exception and tries to keep building (e.g. skipping one bad face
        # while replaying many) would otherwise be left with orphaned,
        # uncounted edges silently corrupting the rest of the file - a real
        # bug found via exactly that usage pattern (see openskp.edit).
        nx, ny, nz, d = _plane_from_polygon(points)
        front_matrix = _uv_matrix_for_face(points, front_uv, (nx, ny, nz)) if front_uv is not None else None
        back_matrix = _uv_matrix_for_face(points, back_uv, (nx, ny, nz)) if back_uv is not None else None
        for _, entries in attribute_dicts:
            self._validate_attribute_entries(entries)
        span = max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))
        tol = max(span, 1.0) * 1e-6
        for hole in holes:
            if len(hole) < 3:
                raise SkpWriteError("a hole needs at least 3 points")
            for p in hole:
                dist = nx * p[0] + ny * p[1] + nz * p[2] - d
                if not math.isfinite(dist) or abs(dist) > tol:
                    raise SkpWriteError(
                        f"hole point {p} is {abs(dist):.6g} units off the face's own "
                        "plane - a hole must lie on the same plane as the outer boundary"
                    )
        holes = [_wound_opposite(hole, (nx, ny, nz)) for hole in holes]

        edge_slots, edge_senses, new_entities = self._write_edge_chain(
            points, vertex_slots, edge_registry, True,
            hidden_edges, soft_edges, smooth_edges, curve_params,
        )
        hole_loops: List[Tuple[List[int], List[int]]] = []
        for hole in holes:
            h_edge_slots, h_edge_senses, h_new = self._write_edge_chain(
                list(hole), vertex_slots, edge_registry, True,
                hidden_edges, soft_edges, smooth_edges, None,
            )
            hole_loops.append((h_edge_slots, h_edge_senses))
            new_entities += h_new

        self._new_of_known_class("CFace", schema=3)
        if front_uv is not None or back_uv is not None or attribute_dicts:
            self._preamble_with_real_attrs(front_matrix, back_matrix, attribute_dicts)
        else:
            self._preamble()
        self._drawbase(mat=face_material, layer=face_layer, hidden=hidden)
        # SketchUp stores a face's plane as n.p + d = 0 (checked on real files), so d is minus the
        # fitted n.centroid; the fit above returns +n.centroid.
        self.buf += _f64(nx) + _f64(ny) + _f64(nz) + _f64(-d)
        self.buf += _u32(1 + len(holes))  # nloops

        loop_slot = self._new_of_known_class("CLoop", schema=1)
        self._preamble(pid=0)  # structural object: ground truth uses pid 0
        # legacy.py's reader treats these 2 bytes as opaque (_read_loop just
        # does r.raw(2)), but real SketchUp requires 01 01, not 00 00 - same
        # silent-drop failure mode as the drawbase padding above.
        self.buf += bytes([1, 1])

        for i in range(len(edge_slots)):
            self._new_of_known_class("CEdgeUse", schema=1)
            self._preamble(pid=0)
            self._backref(edge_slots[i])
            self.buf.append(edge_senses[i])
            self._backref(loop_slot)
        self._null()  # loop terminator

        for h_edge_slots, h_edge_senses in hole_loops:
            h_loop_slot = self._new_of_known_class("CLoop", schema=1)
            self._preamble(pid=0)
            self.buf += bytes([0, 1])  # ground truth: 0 marks a hole loop, not the boundary
            for i in range(len(h_edge_slots)):
                self._new_of_known_class("CEdgeUse", schema=1)
                self._preamble(pid=0)
                self._backref(h_edge_slots[i])
                self.buf.append(h_edge_senses[i])
                self._backref(h_loop_slot)
            self._null()

        self.buf += struct.pack("<H", back_material)
        new_entities += 1  # the face itself
        return new_entities


def _plane_from_polygon(points: Sequence[Point3]) -> Tuple[float, float, float, float]:
    # Newell's method: sums a cross-product-like term over every edge
    # rather than reading the normal off just the first 3 points. That
    # first-3-points approach breaks for concave polygons whenever the
    # first vertex happens to be a reflex corner (wrong-signed normal) -
    # Newell's sum is the polygon's true area-weighted normal regardless
    # of convexity, as long as it's planar and simple (non-self-intersecting).
    n = len(points)
    nx = ny = nz = 0.0
    for i in range(n):
        x0, y0, z0 = points[i]
        x1, y1, z1 = points[(i + 1) % n]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if not math.isfinite(length) or length < 1e-9:
        raise SkpWriteError("face points are collinear or degenerate; cannot compute a plane")
    nx, ny, nz = nx / length, ny / length, nz / length
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    cz = sum(p[2] for p in points) / n
    d = nx * cx + ny * cy + nz * cz

    # Every point must actually lie on the fitted plane - a mesh built
    # from slightly-off-plane input would otherwise silently warp instead
    # of failing loudly. Tolerance scales with the face's own size so it
    # means the same thing for a 1-inch face and a 1000-inch one.
    span = max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))
    tol = max(span, 1.0) * 1e-6
    if not (math.isfinite(d) and math.isfinite(span) and math.isfinite(tol)):
        raise SkpWriteError("face points overflow plane calculation")
    for p in points:
        dist = nx * p[0] + ny * p[1] + nz * p[2] - d
        if not math.isfinite(dist) or abs(dist) > tol:
            raise SkpWriteError(
                f"face points are not coplanar (point {p} is {abs(dist):.6g} units "
                "off the fitted plane) - openskp.create only supports planar faces"
            )
    return nx, ny, nz, d


def _wound_opposite(hole: Sequence[Point3], normal: Tuple[float, float, float]) -> List[Point3]:
    """``hole`` in the order SketchUp saves it: reversed when its Newell
    normal points the same way as ``normal``, the outer boundary's."""
    n = len(hole)
    hx = hy = hz = 0.0
    for i in range(n):
        x0, y0, z0 = hole[i]
        x1, y1, z1 = hole[(i + 1) % n]
        hx += (y0 - y1) * (z0 + z1)
        hy += (z0 - z1) * (x0 + x1)
        hz += (x0 - x1) * (y0 + y1)
    if hx * normal[0] + hy * normal[1] + hz * normal[2] > 0:
        return list(reversed(hole))
    return list(hole)


def _is_coplanar(points: Sequence[Point3]) -> bool:
    """Same fit/tolerance `_plane_from_polygon` uses, but returns a bool
    for "not coplanar" instead of raising - used by `add_face`'s
    ``auto_triangulate`` to decide whether a fan-triangulation fallback
    is even needed. Still raises for a collinear/degenerate input (no
    triangulation fixes that - it's not a "not flat enough" problem)."""
    n = len(points)
    nx = ny = nz = 0.0
    for i in range(n):
        x0, y0, z0 = points[i]
        x1, y1, z1 = points[(i + 1) % n]
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if not math.isfinite(length) or length < 1e-9:
        raise SkpWriteError("face points are collinear or degenerate; cannot compute a plane")
    nx, ny, nz = nx / length, ny / length, nz / length
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    cz = sum(p[2] for p in points) / n
    d = nx * cx + ny * cy + nz * cz
    span = max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))
    tol = max(span, 1.0) * 1e-6
    if not (math.isfinite(d) and math.isfinite(span) and math.isfinite(tol)):
        raise SkpWriteError("face points overflow plane calculation")
    for p in points:
        dist = nx * p[0] + ny * p[1] + nz * p[2] - d
        if not math.isfinite(dist) or abs(dist) > tol:
            return False
    return True


def _write_face_or_triangulate(
    writer: "_ArchiveWriter",
    points: List[Point3],
    vertex_slots: Dict[Point3, int],
    edge_registry: Dict[FrozenSet[int], Tuple[int, int]],
    material: int,
    layer: int,
    back_material: int,
    hidden: bool,
    soft_edges: bool,
    smooth_edges: bool,
    hidden_edges: bool,
    front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]],
    back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]],
    attribute_dicts: Sequence[Tuple[str, Dict[str, object]]],
    auto_triangulate: bool,
    holes: Sequence[Sequence[Point3]] = (),
) -> int:
    """Shared by :meth:`SkpBuilder.add_face` and
    :meth:`ComponentDefinitionBuilder.add_face` - writes ``points`` as one
    face normally, unless ``auto_triangulate`` is set AND the points
    aren't coplanar, in which case it fan-triangulates from ``points[0]``
    and writes one real, always-planar triangular face per fan wedge
    instead of raising. This mirrors real SketchUp's own UI behavior: a
    4-point face you draw that isn't quite flat is silently split into 2
    triangles rather than rejected. Not attempted for a genuinely
    degenerate (collinear) input - `_is_coplanar` still raises for that,
    since no triangulation fixes it. Not attempted either when ``holes``
    is given - a triangulated-with-holes face isn't supported, so a
    non-planar boundary combined with holes just falls through to
    `write_face`'s own (in that case, hole-plane) validation error.

    Not compatible with ``front_uv``/``back_uv``: positioning a texture
    from one 3-point correspondence doesn't generalize to a fan of
    independently-drawn triangles.

    Returns the total new-root-entity-list-slot count (same contract as
    `write_face`/`write_arc`/`write_polyline`).
    """
    if holes or not auto_triangulate or len(points) == 3 or _is_coplanar(points):
        return writer.write_face(
            points, vertex_slots, edge_registry,
            material, layer, back_material,
            hidden, soft_edges, smooth_edges, hidden_edges,
            front_uv, back_uv, attribute_dicts,
            holes=holes,
        )
    if front_uv is not None or back_uv is not None:
        raise SkpWriteError("auto_triangulate cannot be combined with front_uv/back_uv positioning")
    for p in points:
        for c in p:
            if not math.isfinite(float(c)):
                raise SkpWriteError("face contains non-finite coordinates")
    triangles: List[List[Point3]] = []
    for i in range(1, len(points) - 1):
        tri = [points[0], points[i], points[i + 1]]
        try:
            _plane_from_polygon(tri)
        except SkpWriteError:
            continue
        triangles.append(tri)
    if not triangles:
        raise SkpWriteError("triangulation has no non-degenerate faces")
    total = 0
    for tri in triangles:
        total += writer.write_face(
            tri, vertex_slots, edge_registry,
            material, layer, back_material,
            hidden, soft_edges, smooth_edges, hidden_edges,
            None, None, attribute_dicts,
        )
    return total


@dataclasses.dataclass
class DocumentOptions:
    """Display settings supported by the legacy v17 document scaffold.

    Attributes:
        length_unit: Native ``UnitsOptions`` values: ``0`` = inches, ``1`` = feet,
            ``2`` = mm, ``3`` = cm, ``4`` = metres, ``5`` = yards.
        length_precision: Decimal display precision ``0``..``6``.
        style_items: Native style item IDs mapped to scalar values (colours are
            packed ABGR ``uint32`` values). Only items present in the bundled
            legacy style are updated; newer items are ignored.
    """

    length_unit: int = 0
    length_precision: int = 3
    style_items: Dict[int, float] = dataclasses.field(default_factory=dict)


def _patch_document_prefix(
    prefix: bytearray, options: DocumentOptions, doc: BlankDocument = _BLANK_DOC,
) -> None:
    unit_offs = doc.unit_option_offsets
    struct.pack_into("<I", prefix, unit_offs["LengthPrecision"], options.length_precision)
    struct.pack_into("<I", prefix, unit_offs["LengthFormat"], 0)  # LengthFormat: decimal
    struct.pack_into("<I", prefix, unit_offs["LengthUnit"], options.length_unit)
    struct.pack_into("<I", prefix, unit_offs["AreaUnit"], options.length_unit)
    struct.pack_into("<I", prefix, unit_offs["VolumeUnit"], options.length_unit)
    for item_id, offset, is_bool in doc.rendering_option_fields:
        if item_id not in options.style_items:
            continue
        v = options.style_items[item_id]
        if is_bool:
            prefix[offset] = 1 if v != 0.0 else 0
        else:
            struct.pack_into("<I", prefix, offset, int(v) & 0xFFFFFFFF)


def _patch_style_items(
    tail: bytearray, pos: int, options: DocumentOptions, doc: BlankDocument = _BLANK_DOC,
) -> None:
    for _ in range(doc.style_item_count):
        item_id = struct.unpack_from("<I", tail, pos)[0]
        valid = struct.unpack_from("<I", tail, pos + 4)[0] != 0
        pos += 8
        if not valid:
            continue
        kind = struct.unpack_from("<I", tail, pos)[0]
        pos += 4
        size = 1 if kind == 1 else (8 if kind == 7 else 4)
        if item_id in options.style_items:
            v = options.style_items[item_id]
            if kind == 1:
                tail[pos] = 1 if v != 0.0 else 0
            elif kind == 4:
                struct.pack_into("<I", tail, pos, int(v) & 0xFFFFFFFF)
            elif kind == 6:
                struct.pack_into("<f", tail, pos, v)
            elif kind == 7:
                struct.pack_into("<d", tail, pos, v)
        pos += size


def _finite_point3(value: object, caller: str) -> Point3:
    if isinstance(value, (str, bytes, bytearray)):
        raise SkpWriteError(f"{caller}: expected a 3-coordinate point or vector")
    try:
        items = tuple(value)  # type: ignore[arg-type]
    except TypeError as exc:
        raise SkpWriteError(f"{caller}: expected a 3-coordinate point or vector") from exc
    if len(items) != 3:
        raise SkpWriteError(f"{caller}: expected 3 coordinates, got {len(items)}")
    try:
        pt = (float(items[0]), float(items[1]), float(items[2]))
    except (TypeError, ValueError, OverflowError) as exc:
        raise SkpWriteError(f"{caller}: coordinates must be numeric") from exc
    if not all(math.isfinite(c) for c in pt):
        raise SkpWriteError(f"{caller}: coordinates must be finite")
    return pt


def _resolve_construction_line_params(
    point: Point3,
    point2: Optional[Point3],
    direction: Optional[Point3],
) -> Tuple[Point3, Point3, float, float]:
    p = _finite_point3(point, "add_construction_line")
    if (point2 is None) == (direction is None):
        raise SkpWriteError("add_construction_line: pass exactly one of point2 or direction")
    if point2 is not None:
        p2 = _finite_point3(point2, "add_construction_line")
        dx, dy, dz = p2[0] - p[0], p2[1] - p[1], p2[2] - p[2]
        length = math.hypot(dx, dy, dz)
        if not math.isfinite(length) or length == 0.0:
            raise SkpWriteError("add_construction_line: point and point2 coincide")
        return p, (dx / length, dy / length, dz / length), 0.0, length
    d = _finite_point3(direction, "add_construction_line")
    dlen = math.hypot(d[0], d[1], d[2])
    if not math.isfinite(dlen) or dlen == 0.0:
        raise SkpWriteError("add_construction_line: direction must be finite and nonzero")
    return p, (d[0] / dlen, d[1] / dlen, d[2] / dlen), -_CLINE_INFINITE, _CLINE_INFINITE


def _validate_dimension_text(text: str) -> str:
    if not isinstance(text, str):
        raise SkpWriteError("add_dimension: text must be a str")
    try:
        encoded = text.encode("utf-16-le")
    except UnicodeEncodeError as exc:
        raise SkpWriteError("add_dimension: text contains an unpaired UTF-16 surrogate") from exc
    if len(encoded) // 2 >= 0xFFFFFFFF:
        raise SkpWriteError("string too long to encode")
    return text


def _prepare_section_plane(point: Point3, normal: Point3) -> Tuple[float, float, float, float]:
    p = _finite_point3(point, "add_section_plane")
    n = _finite_point3(normal, "add_section_plane")
    nlen = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
    if not math.isfinite(nlen) or nlen == 0.0:
        raise SkpWriteError("add_section_plane: normal must be nonzero")
    a, b, c = n[0] / nlen, n[1] / nlen, n[2] / nlen
    d = -(a * p[0] + b * p[1] + c * p[2])
    if not math.isfinite(d):
        raise SkpWriteError("add_section_plane: section plane offset must be finite")
    return a, b, c, d


class ComponentDefinitionBuilder:
    """Accumulates one component/group definition's geometry. Construct via
    :meth:`SkpBuilder.add_component_definition` or :meth:`SkpBuilder.
    add_group`, not directly - use it as a context manager. A component
    definition needs a separate :meth:`SkpBuilder.add_instance` call per
    placement; a group places itself automatically when its ``with`` block
    exits.

    >>> with builder.add_component_definition("Chair") as chair:
    ...     chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
    >>> builder.add_instance(chair, translation=(100, 0, 0))
    """

    def __init__(
        self, skp: "SkpBuilder", slot: int, name: str, count_patch_pos: int,
        group_placement: Optional[Tuple[Tuple[float, float, float], Optional[Tuple[float, ...]], int, int, Sequence[Tuple[str, Dict[str, object]]], bool]] = None,
    ):
        self._skp = skp
        self.slot = slot
        self.name = name
        self._guid: bytes = _archive_uuid()
        #: SketchUp's behavior byte, set by `SkpBuilder.add_component_definition`
        #: (bit 0 always-faces-camera, bit 1 shadows-face-sun).
        self.behavior = 0
        #: Offset of this definition's group flag in the definition buffer, set when
        #: it closes; `add_group_instance` flags it as a group's definition.
        self._group_flag_pos: Optional[int] = None
        self._is_group: bool = False
        self._count_patch_pos = count_patch_pos
        self._vertex_slots: Dict[Point3, int] = {}
        self._edge_registry: Dict[FrozenSet[int], Tuple[int, int]] = {}
        self._new_entity_count = 0
        self._closed = False
        # set only by SkpBuilder.add_group - a group places itself
        # immediately on close, unlike a plain component definition, which
        # needs an explicit later add_instance call.
        self._group_placement = group_placement

    def _check_writable(self, action: str) -> None:
        if self._closed:
            raise SkpWriteError(
                f"component definition {self.name!r} has already closed "
                f"(its `with` block exited) - cannot add more {action} to it"
            )

    def add_face(
        self,
        points: Sequence[Point3],
        material: Optional[int] = None,
        layer: Optional[int] = None,
        back_material: Optional[int] = None,
        hidden: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        hidden_edges: bool = False,
        front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        auto_triangulate: bool = False,
        holes: Sequence[Sequence[Point3]] = (),
    ) -> None:
        """Add one planar face to this definition - same signature and
        behavior as :meth:`SkpBuilder.add_face`, except vertices/edges are
        shared only within this definition, never with the root model or
        other definitions."""
        self._check_writable("faces")
        self._skp._check_material_handle(material, "material")
        self._skp._check_material_handle(back_material, "back_material")
        self._skp._check_layer_handle(layer)
        points = _finite_points(points, "face")
        if len(points) < 3:
            raise SkpWriteError("a face needs at least 3 points")
        holes = [_finite_points(hole, "face hole") for hole in holes]
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        front_uv = _scale_pins(front_uv, self._skp._applied_sizes.get(material or 0))
        back_uv = _scale_pins(back_uv, self._skp._applied_sizes.get(back_material or 0))
        self._new_entity_count += _write_face_or_triangulate(
            self._skp._definition_writer, points, self._vertex_slots, self._edge_registry,
            material or 0, layer or 0, back_material or 0,
            hidden, soft_edges, smooth_edges, hidden_edges,
            front_uv, back_uv, resolved_attribute_dicts, auto_triangulate,
            holes=holes,
        )

    def add_circle(
        self,
        center: Point3,
        normal: Tuple[float, float, float],
        radius: float,
        num_segments: int = 24,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        back_material: Optional[int] = None,
        hidden: bool = False,
        front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> None:
        """Add one circular face to this definition - same signature and
        behavior as :meth:`SkpBuilder.add_circle`, except vertices/edges
        are shared only within this definition."""
        self._check_writable("faces")
        self._skp._check_material_handle(material, "material")
        self._skp._check_material_handle(back_material, "back_material")
        self._skp._check_layer_handle(layer)
        if not (3 <= num_segments <= 255):
            raise SkpWriteError(f"num_segments must be between 3 and 255, got {num_segments}")
        center = (float(center[0]), float(center[1]), float(center[2]))
        normal = _normalize3((float(normal[0]), float(normal[1]), float(normal[2])))
        radius = _positive_radius(radius)
        _check_finite_curve(center, normal, radius)
        writer = self._skp._definition_writer
        u, w = _circle_basis(normal)
        xaxis = (radius * u[0], radius * u[1], radius * u[2])
        curve_params = (center, normal, xaxis, 0.0, 2.0 * math.pi, radius, num_segments)
        points = _circle_points(center, normal, radius, num_segments, u, w)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        front_uv = _scale_pins(front_uv, self._skp._applied_sizes.get(material or 0))
        back_uv = _scale_pins(back_uv, self._skp._applied_sizes.get(back_material or 0))
        self._new_entity_count += writer.write_face(
            points, self._vertex_slots, self._edge_registry,
            material or 0, layer or 0, back_material or 0,
            hidden, False, False, False,
            front_uv, back_uv, resolved_attribute_dicts,
            curve_params=curve_params,
        )

    def add_arc(
        self,
        center: Point3,
        normal: Tuple[float, float, float],
        radius: float,
        start_angle: float,
        end_angle: float,
        num_segments: int = 24,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
    ) -> None:
        """Add one partial (open) arc to this definition - same signature
        and behavior as :meth:`SkpBuilder.add_arc`, except vertices/edges
        are shared only within this definition."""
        self._check_writable("arcs")
        if not (3 <= num_segments <= 255):
            raise SkpWriteError(f"num_segments must be between 3 and 255, got {num_segments}")
        if end_angle == start_angle:
            raise SkpWriteError("start_angle and end_angle must differ - use add_circle for a full circle")
        center = (float(center[0]), float(center[1]), float(center[2]))
        normal = _normalize3((float(normal[0]), float(normal[1]), float(normal[2])))
        radius = _positive_radius(radius)
        _check_finite_curve(center, normal, radius, float(start_angle), float(end_angle))
        writer = self._skp._definition_writer
        u, w = _circle_basis(normal)
        xaxis = (radius * u[0], radius * u[1], radius * u[2])
        curve_params = (center, normal, xaxis, float(start_angle), float(end_angle), radius, num_segments)
        points = _arc_points(center, normal, radius, num_segments, u, w, float(start_angle), float(end_angle))
        self._new_entity_count += writer.write_arc(
            points, self._vertex_slots, self._edge_registry, curve_params,
            hidden_edges, soft_edges, smooth_edges,
        )

    def add_polyline(
        self,
        points: Sequence[Point3],
        closed: bool = False,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        layer: Optional[int] = None,
    ) -> None:
        """Add one freeform polyline curve to this definition - same
        signature and behavior as :meth:`SkpBuilder.add_polyline`, except
        vertices/edges are shared only within this definition."""
        self._check_writable("polylines")
        self._skp._check_layer_handle(layer)
        points = _finite_points(points, "polyline")
        if len(points) < 2:
            raise SkpWriteError("a polyline needs at least 2 points")
        self._new_entity_count += self._skp._definition_writer.write_polyline(
            points, self._vertex_slots, self._edge_registry,
            closed, hidden_edges, soft_edges, smooth_edges, layer or 0,
        )

    def add_instance(
        self,
        definition: "ComponentDefinitionBuilder",
        name: Optional[str] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> None:
        """Place one instance of another, already-closed component
        definition inside this one - the same nesting real SketchUp
        supports (an assembly definition containing instances of its own
        sub-part definitions), same signature and behavior as
        :meth:`SkpBuilder.add_instance` otherwise.

        >>> with builder.add_component_definition("Wheel") as wheel:
        ...     wheel.add_face([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)])
        >>> with builder.add_component_definition("Car") as car:
        ...     car.add_instance(wheel, translation=(0, 0, 0))
        ...     car.add_instance(wheel, translation=(100, 0, 0))

        ``definition`` must come from this same builder - a definition
        from a different `create()` call has a slot number that means
        nothing in this document. It is always already closed by the time
        it's valid to pass here: only one definition can be open on a
        given builder at once (see `add_component_definition`), and that
        one is always ``self`` while its own `with` block is active - so
        any *other* definition from this builder reachable here was
        necessarily closed before ``self`` was even opened. That
        ordering is also what rules out cycles: a definition can only
        ever nest others fully built strictly before it existed, never
        itself or anything still in progress.

        ``rotation``, if given, is a ``(axis, angle_radians)`` pair - an
        alternative to hand-deriving ``matrix3x3`` for the common case of
        a pure rotation; pass at most one of the two. ``hidden`` hides
        this specific placement (SketchUp's "Hide" on the instance).
        """
        self._check_writable("instances")
        self._skp._check_material_handle(material, "material")
        self._skp._check_layer_handle(layer)
        if definition._skp is not self._skp:
            raise SkpWriteError(
                f"component definition {definition.name!r} belongs to a different "
                "builder (a different create() call) - its slot number is meaningless here"
            )
        if definition is self:
            raise SkpWriteError(f"component definition {self.name!r} cannot nest an instance of itself")
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        # See SkpBuilder.add_instance's own comment on `name if name is not
        # None else ...` vs `name or ...` - an explicit empty string must
        # round-trip as empty, not silently become the definition's name.
        self._new_entity_count += self._skp._definition_writer.write_instance(
            definition.slot, name if name is not None else definition.name, translation, matrix3x3,
            material or 0, layer or 0, resolved_attribute_dicts, hidden,
        )

    def add_group_instance(
        self,
        definition: "ComponentDefinitionBuilder",
        name: Optional[str] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> None:
        """Place another, already-closed component definition inside this
        one as a *group* (``CGroup``) rather than a component instance -
        otherwise identical to `add_instance`, including the same
        already-closed/same-builder/no-self-reference requirements.

        Unlike the self-placing :meth:`SkpBuilder.add_group` at the root
        level, a nested group can't be declared inline: this format has
        no way to embed one definition's declaration inside another's -
        every definition is a flat, top-level record, and a definition
        can only reference others already fully closed strictly before
        it was opened, the same constraint `add_instance` relies on for
        cycle-safety. So build the group's geometry with a normal
        `add_component_definition` first, then place it here:

        >>> with builder.add_component_definition("Engine") as engine:
        ...     engine.add_face([(0, 0, 0), (30, 0, 0), (30, 30, 0), (0, 30, 0)])
        >>> with builder.add_component_definition("Car") as car:
        ...     car.add_face([(0, 0, 0), (150, 0, 0), (150, 60, 0), (0, 60, 0)])
        ...     car.add_group_instance(engine, translation=(50, 0, 10))

        ``rotation``, if given, is a ``(axis, angle_radians)`` pair - an
        alternative to hand-deriving ``matrix3x3`` for the common case of
        a pure rotation; pass at most one of the two. ``hidden`` hides
        this specific placement.

        ``attributes``/``attribute_dict_name``/``attribute_dicts`` are the
        same as `add_instance` - real production groups (SketchUp 2021+)
        routinely carry them; a group with none given still writes the
        same null attribute pointer as before (openskp#261).
        """
        self._check_writable("groups")
        self._skp._check_material_handle(material, "material")
        self._skp._check_layer_handle(layer)
        if definition._skp is not self._skp:
            raise SkpWriteError(
                f"component definition {definition.name!r} belongs to a different "
                "builder (a different create() call) - its slot number is meaningless here"
            )
        if definition is self:
            raise SkpWriteError(f"component definition {self.name!r} cannot nest a group instance of itself")
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        self._new_entity_count += self._skp._definition_writer.write_group(
            definition.slot, name if name is not None else definition.name, translation, matrix3x3, material or 0, layer or 0,
            attribute_dicts=resolved_attribute_dicts, hidden=hidden,
        )
        # the definition behind a group is a group's definition to SketchUp: flag it (it closed
        # earlier in the same definition buffer, which is only copied out on save). A definition
        # placed both as a group and as a component instance reads as a group.
        if definition._group_flag_pos is not None:
            struct.pack_into("<I", self._skp._definition_writer.buf, definition._group_flag_pos, 1)

    def add_dimension(
        self,
        p1: Point3,
        p2: Point3,
        offset: Union[float, Point3] = _DEFAULT_OFFSET,
        *,
        offset_vector: Optional[Point3] = None,
        layer: Optional[int] = None,
        hidden: bool = False,
        text: str = "",
    ) -> None:
        """Add a FREE linear dimension between two explicit points (inches,
        local to this definition) - same signature and behavior as
        :meth:`SkpBuilder.add_dimension`."""
        self._check_writable("dimensions")
        self._skp._check_layer_handle(layer)
        text = _validate_dimension_text(text)
        prepared = self._skp._prepare_dimension(p1, p2, offset=offset, offset_vector=offset_vector)
        self._skp._emit_dimension(
            self._skp._definition_writer, *prepared, layer=layer, hidden=hidden, text=text,
        )
        self._new_entity_count += 1

    def add_text(
        self,
        text: str,
        point: Point3,
        leader: Point3 = (15.0, 15.0, 15.0),
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
        leader_type: int = 2,
        arrow_type: int = 3,
        screen_position: Optional[Tuple[float, float]] = None,
        display_leader: bool = True,
    ) -> None:
        """Add a leader or screen text anchored at ``point`` (inches, local
        to this definition) - same signature and behavior as
        :meth:`SkpBuilder.add_text`."""
        self._check_writable("text")
        self._skp._check_layer_handle(layer)
        self._skp._write_text(
            self._skp._definition_writer,
            text,
            point,
            leader=leader,
            layer=layer,
            hidden=hidden,
            leader_type=leader_type,
            arrow_type=arrow_type,
            screen_position=screen_position,
            display_leader=display_leader,
        )
        self._new_entity_count += 1

    def add_construction_line(
        self,
        point: Point3,
        point2: Optional[Point3] = None,
        direction: Optional[Point3] = None,
        layer: Optional[int] = None,
        hidden: bool = False,
    ) -> None:
        """Add a construction/guide line (SketchUp's Construction Line tool) in
        this definition's local coordinates (inches) - same signature and
        behavior as :meth:`SkpBuilder.add_construction_line`."""
        self._check_writable("construction lines")
        self._skp._check_layer_handle(layer)
        p, dirv, start_param, end_param = _resolve_construction_line_params(point, point2, direction)
        w = self._skp._definition_writer
        w._new_of_known_class("CConstructionLine", schema=1)
        w._preamble()
        w._drawbase(layer=layer or 0, hidden=hidden)
        for v in (p[0], p[1], p[2], dirv[0], dirv[1], dirv[2], start_param, end_param):
            w.buf += _f64(v)
        w.buf += bytes(4)
        self._new_entity_count += 1

    def add_construction_point(
        self,
        position: Point3,
        layer: Optional[int] = None,
        hidden: bool = False,
    ) -> None:
        """Add a construction/guide point (SketchUp's Construction Point
        tool) at ``position`` (inches, local to this definition) - same
        signature and behavior as :meth:`SkpBuilder.add_construction_point`
        (openskp#380)."""
        self._check_writable("construction points")
        self._skp._check_layer_handle(layer)
        p = _finite_point3(position, "add_construction_point")
        writer = self._skp._definition_writer
        writer._new_of_known_class("CConstructionPoint", schema=0)
        writer._preamble()
        writer._drawbase(layer=layer or 0, hidden=hidden)
        for v in (p[0], p[1], p[2], 0.0, 0.0, 0.0):
            writer.buf += _f64(v)
        writer.buf += bytes(1)
        self._new_entity_count += 1

    def add_section_plane(
        self,
        point: Point3,
        normal: Point3,
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
        locked: bool = False,
    ) -> None:
        """Add a section plane inside this component definition."""
        self._check_writable("section planes")
        self._skp._check_layer_handle(layer)
        a, b, c, d = _prepare_section_plane(point, normal)
        w = self._skp._definition_writer
        w._new_of_known_class("CSectionPlane", schema=3)
        w._preamble()
        w._drawbase(mat=0, layer=layer or 0, hidden=hidden, locked=locked)
        for v in (a, b, c, d):
            w.buf += _f64(v)
        self._new_entity_count += 1

    def __enter__(self) -> "ComponentDefinitionBuilder":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is not None:
            return None
        if self._new_entity_count == 0:
            raise SkpWriteError(f"component definition {self.name!r} has no geometry - add at least one face")
        writer = self._skp._definition_writer
        struct.pack_into("<I", writer.buf, self._count_patch_pos, self._new_entity_count)
        self._group_flag_pos = writer.write_definition_tail(
            self.name, behavior=self.behavior, is_group=self._is_group or (self._group_placement is not None),
            guid=self._guid)
        self._closed = True
        self._skp._open_definition = None
        if self._group_placement is not None:
            # Deferred rather than written here: writing immediately would
            # call _ensure_geometry_writer() and lock in root-level slot
            # numbering right away, which would wrongly reject any
            # further add_group/add_component_definition call after this
            # one - group placements are flushed together the first time
            # anything actually needs the geometry writer (see
            # _ensure_geometry_writer and to_bytes).
            self._skp._pending_groups.append((self, self._group_placement))
        return None


class SkpBuilder:
    """Accumulates geometry and writes it into a new legacy-format (v17)
    ``.skp`` file. Construct via :func:`create`, not directly."""

    def __init__(
        self,
        _doc: Optional[BlankDocument] = None,
        *,
        _preserve_doc_guid: bool = False,
    ) -> None:
        doc = _doc if _doc is not None else _BLANK_DOC
        self._doc = doc
        self._data = doc.data
        self._material_insert_pos = doc.material_insert_pos
        self._base = doc.material_base_slot
        self._layer_count_pos = doc.layer_count_pos
        self._orig_layer_count = doc.orig_layer_count
        self._layer_insert_pos = doc.layer_insert_pos
        self._def_count_pos = doc.def_count_pos
        self._orig_def_count = doc.orig_def_count
        self._root_count_pos = doc.root_count_pos
        self._orig_root_count = doc.orig_root_count
        self._tail_pos = doc.tail_pos
        # Starting archive slot for anything written after the middle
        # layer/definition/root-entity region when zero materials or layers
        # are added. Materials splice in before Layer0 and layers splice in
        # right after Layer0, shifting downstream slots accordingly.
        self._scaffold_next_slot = doc.scaffold_next_slot
        self._scaffold_class_slot = dict(doc.scaffold_class_slot)
        self._pid_start = doc.next_pid
        self._material_writer = _ArchiveWriter(
            next_slot=self._base, class_slot={}, next_pid=self._pid_start,
        )
        #: Every material registered so far, by name - populated by
        #: `add_material`/`add_texture_material` as a side effect (they
        #: already de-dupe by name through this same dict), not something
        #: a caller needs to maintain separately. Useful for reusing a
        #: handle without having kept the one `add_material` originally
        #: returned - e.g. after `openskp.open_existing()`, every material
        #: the source file had is already here.
        self.materials_by_name: Dict[str, int] = {}
        self._material_count = 0
        #: Applied size (inches) each TEXTURED material slot was written
        #: with - `add_face` scales its ``front_uv``/``back_uv`` pins by it
        #: (see `_scale_pins`).
        self._applied_sizes: Dict[int, Tuple[float, float]] = {}
        # Deferred: layers splice in AFTER materials, so the layer writer's
        # starting slot depends on the final material count. Constructed
        # lazily on the first add_layer() call, once material_shift is
        # locked in (add_material enforces that ordering) - see add_layer.
        self._layer_writer_base = doc.layer_writer_base_slot
        self._layer_writer: Optional[_ArchiveWriter] = None
        self._layer_writer_start: Optional[int] = None
        #: Every layer registered so far, by name - same pattern as
        #: `materials_by_name`, populated automatically by `add_layer`.
        self.layers_by_name: Dict[str, int] = {}
        self._layer_count = 0
        # Scenes are only collected here; to_bytes splices them into the
        # document tail (see _write_scenes).
        self._scenes: List[_Scene] = []
        # Deferred the same way as the layer writer: component definitions
        # splice in after layers, before root-level geometry, so their
        # starting slot depends on the final material+layer shift.
        self._definition_writer: Optional[_ArchiveWriter] = None
        self._definition_writer_start: Optional[int] = None
        self._definition_count = 0
        self._open_definition: Optional["ComponentDefinitionBuilder"] = None
        self._pending_groups: List[Tuple["ComponentDefinitionBuilder", tuple]] = []
        self._geometry_writer: Optional[_ArchiveWriter] = None
        self._vertex_slots: Dict[Point3, int] = {}
        self._edge_registry: Dict[FrozenSet[int], Tuple[int, int]] = {}
        self._new_entity_count = 0
        self._face_count = 0
        self._dim_font_slot: Optional[int] = None
        self._document_options: Optional[DocumentOptions] = None
        has_custom_doc_guid = (
            _preserve_doc_guid
            or self._data[doc.model_guid_offset : doc.model_guid_offset + 16]
            != _BLANK_DOC.data[_BLANK_DOC.model_guid_offset : _BLANK_DOC.model_guid_offset + 16]
        )
        self._model_guid: Optional[bytes] = None if has_custom_doc_guid else _archive_uuid("")

    def set_document_options(
        self,
        options: Optional[DocumentOptions] = None,
        *,
        length_unit: int = 0,
        length_precision: int = 3,
        style_items: Optional[Dict[int, float]] = None,
    ) -> None:
        """Set decimal display units and working/saved style values without
        scaling geometry."""
        opts = (
            DocumentOptions(
                length_unit=options.length_unit,
                length_precision=options.length_precision,
                style_items=dict(options.style_items),
            )
            if options is not None
            else DocumentOptions(
                length_unit=length_unit,
                length_precision=length_precision,
                style_items=dict(style_items) if style_items is not None else {},
            )
        )
        if (
            isinstance(opts.length_unit, bool)
            or isinstance(opts.length_precision, bool)
            or not hasattr(opts.length_unit, "__index__")
            or not hasattr(opts.length_precision, "__index__")
            or not (0 <= opts.length_unit <= 5)
            or not (0 <= opts.length_precision <= 6)
        ):
            raise SkpWriteError("invalid decimal display units or precision")
        normalized_items: Dict[int, float] = {}
        for k, raw_v in opts.style_items.items():
            fv = float(raw_v)
            if not math.isfinite(fv) or fv < -2_147_483_648.0 or fv > 4_294_967_295.0:
                raise SkpWriteError("style scalar is out of range")
            normalized_items[int(k)] = fv
        opts.style_items = normalized_items
        self._document_options = opts

    def set_guid(self, guid: str) -> None:
        """Set the file/model UUID (also its identity when imported as a
        component). Accepts 32 hex digits or 8-4-4-4-12, case-insensitive;
        empty generates a new UUID; invalid values raise :class:`SkpWriteError`."""
        self._model_guid = _archive_uuid(guid)

    @contextlib.contextmanager
    def definitions(self) -> Iterator["SkpBuilder"]:
        """Context manager marking this builder's "definitions phase" -
        purely organizational, a place to visibly group every
        `add_material`/`add_texture_material`/`add_layer`/
        `add_component_definition` call together (openskp#257). It does
        not itself relax or add to the underlying rule that all of those
        must happen before the first `add_face`/`add_instance` call -
        see `instances()`, which is the half that actually enforces
        anything, for why a plain call to any of those methods (with or
        without wrapping them in this block) already raises
        `SkpWriteError` immediately if the ordering is wrong.

        >>> with builder.definitions():
        ...     chair = builder.add_component_definition("Chair")
        ...     with chair:
        ...         chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
        >>> with builder.instances():
        ...     builder.add_instance(chair)
        """
        yield self

    @contextlib.contextmanager
    def instances(self) -> Iterator["SkpBuilder"]:
        """Context manager marking the start of this builder's "instance
        phase" (openskp#257) - see `definitions()`'s own docstring for
        the pair's full intent. Entering this block immediately locks in
        this builder's geometry-section slot numbering, the same
        irreversible step the first `add_face`/`add_instance` call would
        trigger anyway - so a `add_material`/`add_layer`/
        `add_component_definition` call misplaced inside (or after) this
        block raises `SkpWriteError` right there, at the top of the
        block, instead of only whenever the first real geometry call
        happens to occur deep inside a long build. Safe to enter more
        than once (a second `with builder.instances():` is a no-op, same
        as calling `add_face` again already is)."""
        self._ensure_geometry_writer()
        yield self

    def add_material(
        self,
        name: str,
        rgba: Sequence[int],
        opacity: Optional[float] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Register a solid-color material and return a handle to pass as
        `add_face`'s ``material`` argument. ``rgba`` is ``(r, g, b)`` or
        ``(r, g, b, a)``, each 0-255; alpha defaults to 255 (opaque). An
        alpha below 255 without ``opacity`` is written as the material's
        opacity (``a / 255``), since SketchUp ignores the colour's own alpha;
        an explicit ``opacity`` wins over the alpha.

        Calling this again with a name already registered returns the same
        handle rather than creating a duplicate material.

        All materials must be added before the first `add_face` call - the
        geometry section's slot numbering is fixed once writing begins, and
        depends on the final material count. They must also come before any
        `add_layer` or `add_component_definition` call - materials are
        spliced in earlier in the file, so both of those sections' own slot
        numbering depends on the final material count too.
        """
        if self._geometry_writer is not None:
            raise SkpWriteError("add_material must be called before any add_face calls")
        if self._layer_writer is not None:
            raise SkpWriteError("add_material must be called before any add_layer calls")
        if self._definition_writer is not None:
            raise SkpWriteError("add_material must be called before any add_component_definition calls")
        if name in self.materials_by_name:
            return self.materials_by_name[name]
        if len(rgba) == 3:
            rgba = (*rgba, 255)
        if len(rgba) != 4 or not all(isinstance(c, int) and 0 <= c <= 255 for c in rgba):
            raise SkpWriteError("rgba must be 3 or 4 integers in 0-255")
        if rgba[3] < 255:
            if opacity is None:
                opacity = rgba[3] / 255.0
            rgba = (*rgba[:3], 255)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        slot = self._material_writer.write_material(
            name, tuple(rgba), opacity=opacity, attribute_dicts=resolved_attribute_dicts
        )
        self.materials_by_name[name] = slot
        self._material_count += 1
        return slot

    def add_texture_material(
        self, name: str, image_path: str,
        applied_width: Optional[float] = None,
        applied_height: Optional[float] = None,
        opacity: Optional[float] = None,
        filename: Optional[str] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Register an image-textured material from a local PNG, JPEG, or
        TIFF file and return a handle to pass as `add_face`'s ``material``
        argument.

        ``applied_width``/``applied_height``, if given, are the applied
        size in INCHES - how much model space one tile of the image
        covers. Both default to 1.0. A texture applied without positioning
        carries no per-face UV record, so this size IS its mapping; a face
        positioned with `add_face`'s ``front_uv``/``back_uv`` keeps its
        pins in tiles of the image regardless of it (`add_face` scales
        them by this size, since SketchUp stores and reads the per-face
        matrix in inches of texture space - see `_scale_pins`).

        ``filename``, if given, overrides the stored ``CTexture`` path
        (including ``""`` for a texture with no file name); ``None`` stores
        the file name of ``image_path`` without its folder.

        The format is detected from the file's own magic bytes, not its
        extension - PNG, JPEG, and little-/big-endian TIFF carry on-disk
        ``CDib`` subtype tags 4, 1, and 3 respectively (see :meth:`_ArchiveWriter.
        write_textured_material`).

        Same ordering rules as `add_material` - must be called before any
        `add_layer`, `add_component_definition`, or `add_face` call.
        """
        if self._geometry_writer is not None:
            raise SkpWriteError("add_texture_material must be called before any add_face calls")
        if self._layer_writer is not None:
            raise SkpWriteError("add_texture_material must be called before any add_layer calls")
        if self._definition_writer is not None:
            raise SkpWriteError("add_texture_material must be called before any add_component_definition calls")
        if name in self.materials_by_name:
            return self.materials_by_name[name]
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        with open(image_path, "rb") as f:
            image_bytes = f.read()
        subtype = _detect_image_subtype(image_bytes)
        # Never the folder: it would put the author's own folders into every shared file.
        stored_path = os.path.basename(os.fsdecode(image_path)) if filename is None else filename
        slot = self._material_writer.write_textured_material(
            name, image_bytes, stored_path, subtype=subtype,
            applied_width=applied_width, applied_height=applied_height,
            opacity=opacity, attribute_dicts=resolved_attribute_dicts,
        )
        self.materials_by_name[name] = slot
        self._applied_sizes[slot] = (
            1.0 if applied_width is None else float(applied_width),
            1.0 if applied_height is None else float(applied_height),
        )
        self._material_count += 1
        return slot

    def add_texture_material_bytes(
        self, name: str, image_bytes: Union[bytes, bytearray, memoryview],
        applied_width: Optional[float] = None,
        applied_height: Optional[float] = None,
        opacity: Optional[float] = None,
        filename: Optional[str] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Register an image-textured material from PNG, JPEG, or TIFF bytes
        already in memory and return a handle to pass as `add_face`'s
        ``material`` argument.

        When ``filename`` is ``None``, the stored ``CTexture`` path defaults
        to ``name`` plus ``.png``, ``.jpg``, or ``.tif`` according to the
        detected image subtype.
        """
        if self._geometry_writer is not None:
            raise SkpWriteError("add_texture_material_bytes must be called before any add_face calls")
        if self._layer_writer is not None:
            raise SkpWriteError("add_texture_material_bytes must be called before any add_layer calls")
        if self._definition_writer is not None:
            raise SkpWriteError("add_texture_material_bytes must be called before any add_component_definition calls")
        if name in self.materials_by_name:
            return self.materials_by_name[name]
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        if not isinstance(image_bytes, (bytes, bytearray, memoryview)):
            raise SkpWriteError("image_bytes must be bytes-like")
        raw_bytes = bytes(image_bytes)
        if not raw_bytes:
            raise SkpWriteError(f"empty texture image bytes for material: {name}")
        subtype = _detect_image_subtype(raw_bytes)
        ext = ".jpg" if subtype == 1 else (".tif" if subtype == 3 else ".png")
        stored_path = f"{name}{ext}" if filename is None else filename
        slot = self._material_writer.write_textured_material(
            name, raw_bytes, stored_path, subtype=subtype,
            applied_width=applied_width, applied_height=applied_height,
            opacity=opacity, attribute_dicts=resolved_attribute_dicts,
        )
        self.materials_by_name[name] = slot
        self._applied_sizes[slot] = (
            1.0 if applied_width is None else float(applied_width),
            1.0 if applied_height is None else float(applied_height),
        )
        self._material_count += 1
        return slot

    def add_layer(
        self,
        name: str,
        color: Optional[Sequence[int]] = None,
        hidden: bool = False,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> int:
        """Register a layer and return a handle to pass as `add_face`'s
        ``layer`` argument.

        Calling this again with a name already registered returns the same
        handle rather than creating a duplicate layer (``color``/``hidden``
        are ignored on a repeat call - only the first registration sets them).

        All layers must be added before the first `add_face` call, for the
        same reason as `add_material`. They must also come before any
        `add_component_definition` call - layers are spliced in earlier in
        the file, so a definition's own slot numbering depends on the
        final layer count too.

        ``color``, if given, is ``(r, g, b)`` or ``(r, g, b, a)``, each
        0-255 (alpha defaults to 255) - :mod:`openskp.legacy`'s reader
        already exposes this back as ``Layer.color_r/g/b``. ``hidden``
        sets the layer's own visibility (SketchUp's layer-panel checkbox),
        exposed back as ``Layer.hidden``.
        """
        if self._geometry_writer is not None:
            raise SkpWriteError("add_layer must be called before any add_face calls")
        if self._definition_writer is not None:
            raise SkpWriteError("add_layer must be called before any add_component_definition calls")
        if name in self.layers_by_name:
            return self.layers_by_name[name]
        rgba: Optional[Tuple[int, int, int, int]] = None
        if color is not None:
            if len(color) == 3:
                color = (*color, 255)
            if len(color) != 4 or not all(isinstance(c, int) and 0 <= c <= 255 for c in color):
                raise SkpWriteError("color must be 3 or 4 integers in 0-255")
            rgba = tuple(color)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        if self._layer_writer is None:
            material_shift = self._material_writer.next_slot - self._base
            self._layer_writer_start = self._layer_writer_base + material_shift
            # CLayer's class declaration lives inside Layer0's copied-through
            # bytes, which - like everything else after the material
            # section - shifts by material_shift. The scaffold-derived
            # class_slot dict still has its raw, unshifted value, so correct
            # every entry before handing it to a writer that might look one
            # up (write_layer's short class-ref for CLayer needs the true
            # post-shift slot, not the baseline one).
            self._layer_writer = _ArchiveWriter(
                next_slot=self._layer_writer_start, class_slot=self._material_shifted_class_slot(),
                next_pid=self._material_writer.next_pid,
            )
        slot = self._layer_writer.write_layer(
            name, hidden=hidden, rgba=rgba, attribute_dicts=resolved_attribute_dicts
        )
        self.layers_by_name[name] = slot
        self._layer_count += 1
        return slot

    def _check_material_handle(self, value: Optional[int], param: str) -> None:
        """Reject a material/back_material argument that isn't a handle
        this builder's own add_material()/add_texture_material() actually
        returned. Without this, a stray value - most commonly a layer
        handle passed to the wrong parameter by mistake - gets written
        straight into the file as a material reference: this project's own
        reader tolerates the dangling reference silently, but real
        SketchUp rejects the whole file as corrupt on open, with no
        indication of which call caused it."""
        # `value` rather than `value is not None`: every call site already
        # treats `material or 0` as its own "no material" sentinel, so an
        # explicit falsy 0 is just as much "not given" as None is.
        if value and value not in self.materials_by_name.values():
            raise SkpWriteError(
                f"{param}={value!r} is not a handle this builder's add_material()/"
                "add_texture_material() returned - passing an unrelated value "
                "(e.g. a layer handle by mistake) would silently write an "
                "invalid material reference that real SketchUp rejects on open"
            )

    def _check_layer_handle(self, value: Optional[int], param: str = "layer") -> None:
        """Reject a layer argument that isn't a handle this builder's own
        add_layer() actually returned - see `_check_material_handle` for
        why this matters."""
        if value and value not in self.layers_by_name.values():
            raise SkpWriteError(
                f"{param}={value!r} is not a handle this builder's add_layer() "
                "returned - passing an unrelated value (e.g. a material handle "
                "by mistake) would silently write an invalid layer reference "
                "that real SketchUp rejects on open"
            )

    def _material_shifted_class_slot(self) -> Dict[str, int]:
        material_shift = self._material_writer.next_slot - self._base
        return {n: s + material_shift for n, s in self._scaffold_class_slot.items()}

    def _layer_shift(self) -> int:
        if self._layer_writer is None:
            return 0
        return self._layer_writer.next_slot - self._layer_writer_start

    def _post_layer_class_slot(self) -> Dict[str, int]:
        """The class_slot dict a writer positioned right after the layer
        section (a definition writer, or root geometry if no definitions
        exist) should start from."""
        if self._layer_writer is not None:
            return dict(self._layer_writer.class_slot)
        return self._material_shifted_class_slot()

    def _start_definition(
        self, name: str, caller: str,
        group_placement: Optional[Tuple[Tuple[float, float, float], Optional[Tuple[float, ...]], int, int, Sequence[Tuple[str, Dict[str, object]]], bool]] = None,
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> "ComponentDefinitionBuilder":
        if self._geometry_writer is not None:
            raise SkpWriteError(
                f"{caller} must be called before any add_face/add_instance calls "
                f"({self._face_count} already written). Collect all definitions first, "
                "then place instances - see SkpBuilder.definitions()/instances()."
            )
        if self._open_definition is not None:
            raise SkpWriteError(
                f"component definition {self._open_definition.name!r} is still open - "
                "exit its `with` block before starting another"
            )
        if self._definition_writer is None:
            self._definition_writer_start = self._scaffold_next_slot + (
                self._material_writer.next_slot - self._base
            ) + self._layer_shift()
            self._definition_writer = _ArchiveWriter(
                next_slot=self._definition_writer_start, class_slot=self._post_layer_class_slot(),
                next_pid=self._next_pid(),
            )
        slot, count_patch_pos = self._definition_writer.write_definition_header(attribute_dicts)
        self._definition_count += 1
        comp = ComponentDefinitionBuilder(self, slot, name, count_patch_pos, group_placement)
        self._open_definition = comp
        return comp

    def add_component_definition(
        self, name: str,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        always_faces_camera: bool = False,
        shadows_face_sun: bool = False,
        guid: Optional[str] = None,
        is_group: bool = False,
    ) -> "ComponentDefinitionBuilder":
        """Start a new reusable component definition. Use the returned
        object as a context manager, adding its geometry via `.add_face`
        inside the ``with`` block; once closed, pass it to `add_instance`
        to place copies of it in the model.

        ``always_faces_camera`` makes the definition a SketchUp face-me
        component - 2D people and cut-out trees that turn about their own Z
        so their local -Y axis points at the camera; ``shadows_face_sun``
        keeps such a component's cast shadow still while the camera moves.
        Both read back as ``Definition.always_faces_camera`` /
        ``Definition.shadows_face_sun``.

        >>> with builder.add_component_definition("Chair") as chair:
        ...     chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
        >>> builder.add_instance(chair, translation=(100, 0, 0))

        Must be called before any `add_face`/`add_instance` call on the
        builder itself - component definitions splice in after materials
        and layers, before root-level geometry, so their slot numbering
        depends on the final material and layer counts.

        ``attributes``, if given, is custom key/value metadata attached
        to the definition itself, under a dictionary named
        ``attribute_dict_name`` - the same mechanism SketchUp's own
        "dynamic component" attributes use. Pass ``attribute_dicts``
        instead (a sequence of ``(dict_name, entries)`` pairs) to attach
        several dictionaries at once - real SketchUp entities routinely
        carry more than one. Passing both raises.
        """
        resolved_guid = _archive_uuid(guid)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        db = self._start_definition(name, "add_component_definition", attribute_dicts=resolved_attribute_dicts)
        db.behavior = (1 if always_faces_camera else 0) | (2 if shadows_face_sun else 0)
        db._guid = resolved_guid
        db._is_group = bool(is_group)
        return db

    def add_group(
        self,
        name: Optional[str] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> "ComponentDefinitionBuilder":
        """Start a new group. Use the returned object as a context manager,
        adding its geometry via `.add_face` inside the ``with`` block - the
        group is placed at ``translation``/``matrix3x3`` automatically when
        the block exits, unlike `add_component_definition` there is no
        separate placement call, matching how groups are normally used
        (defined and placed once, not reused across multiple positions).

        >>> with builder.add_group("Table", translation=(50, 0, 0)) as table:
        ...     table.add_face([(0, 0, 0), (30, 0, 0), (30, 30, 0), (0, 30, 0)])

        Same ordering rule as `add_component_definition` - must be called
        before any `add_face`/`add_instance`/`add_group` call already in
        progress on the builder itself.

        ``rotation``, if given, is a ``(axis, angle_radians)`` pair - an
        alternative to hand-deriving ``matrix3x3`` for the common case of
        a pure rotation; pass at most one of the two. ``hidden`` hides
        this group once placed.

        ``attributes``/``attribute_dict_name``/``attribute_dicts`` are the
        same as `add_instance` - real production groups (SketchUp 2021+)
        routinely carry them; a group with none given still writes the
        same null attribute pointer as before (openskp#261).
        """
        self._check_material_handle(material, "material")
        self._check_layer_handle(layer)
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        return self._start_definition(
            name or "Group", "add_group",
            group_placement=(translation, matrix3x3, material or 0, layer or 0, resolved_attribute_dicts, hidden),
        )

    def _definition_shift(self) -> int:
        if self._definition_writer is None:
            return 0
        return self._definition_writer.next_slot - self._definition_writer_start

    def _post_definition_class_slot(self) -> Dict[str, int]:
        if self._definition_writer is not None:
            return dict(self._definition_writer.class_slot)
        return self._post_layer_class_slot()

    def add_instance(
        self,
        definition: "ComponentDefinitionBuilder",
        name: Optional[str] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> None:
        """Place one instance of ``definition`` (from
        `add_component_definition`, already closed) in the model.

        ``matrix3x3`` is a row-major 3x3 rotation/scale matrix (identity if
        omitted); ``translation`` is applied after it, in inches.
        ``material``/``layer``, if given, are handles from `add_material`/
        `add_layer` applied to the instance itself (not its contents).

        ``rotation``, if given, is a ``(axis, angle_radians)`` pair - an
        alternative to ``matrix3x3`` for the common case of a pure
        rotation, so the caller doesn't have to hand-derive a rotation
        matrix (Rodrigues' formula) themselves; pass at most one of the
        two.

        >>> import math
        >>> builder.add_instance(chair, rotation=((0, 0, 1), math.radians(90)))

        ``attributes``, if given, is custom key/value metadata (values
        may be ``str``, ``int``, or ``float``) attached to this instance
        specifically (as opposed to its definition), under a dictionary
        named ``attribute_dict_name`` - the same mechanism SketchUp's own
        "dynamic component" attributes use for per-instance overrides.

        ``hidden`` hides this specific placement (SketchUp's "Hide" on
        the instance) - its contents still exist in the file, just not
        shown by default.
        """
        self._check_material_handle(material, "material")
        self._check_layer_handle(layer)
        if definition._skp is not self:
            raise SkpWriteError(
                f"component definition {definition.name!r} belongs to a different "
                "builder (a different create() call) - its slot number is meaningless here"
            )
        if not definition._closed:
            raise SkpWriteError(
                f"component definition {definition.name!r} is still open - "
                "exit its `with` block before calling add_instance"
            )
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        self._ensure_geometry_writer()
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        # `name if name is not None else definition.name`, not `name or
        # definition.name` - an explicit empty string is a real, valid
        # instance name (SketchUp itself stores it that way when a
        # placement was never renamed, showing the definition's name in
        # the Outliner only as a UI-level fallback) - `or` would silently
        # replace it with the definition's name instead, permanently
        # baking in a name the source instance never actually had. Found
        # via the codegen module's own real-fixture testing (TypeScript's
        # `toTypeScriptCode`), where every root instance in a real file had
        # an empty stored name.
        self._new_entity_count += self._geometry_writer.write_instance(
            definition.slot, name if name is not None else definition.name, translation, matrix3x3,
            material or 0, layer or 0, resolved_attribute_dicts, hidden,
        )
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_group_instance(
        self,
        definition: "ComponentDefinitionBuilder",
        name: Optional[str] = None,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        hidden: bool = False,
    ) -> None:
        """Place one root-level ``CGroup`` referencing ``definition`` (already
        closed) and mark ``definition`` as a group definition."""
        self._check_material_handle(material, "material")
        self._check_layer_handle(layer)
        if definition._skp is not self:
            raise SkpWriteError(
                f"component definition {definition.name!r} belongs to a different "
                "builder (a different create() call) - its slot number is meaningless here"
            )
        if not definition._closed:
            raise SkpWriteError(
                f"component definition {definition.name!r} is still open - "
                "exit its `with` block before calling add_group_instance"
            )
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        self._ensure_geometry_writer()
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        if definition._group_flag_pos is not None:
            struct.pack_into("<I", self._definition_writer.buf, definition._group_flag_pos, 1)
        self._new_entity_count += self._geometry_writer.write_group(
            definition.slot, name if name is not None else definition.name, translation, matrix3x3,
            material or 0, layer or 0, attribute_dicts=resolved_attribute_dicts, hidden=hidden,
        )
        self._face_count += 1

    def add_image(
        self,
        image_path: str,
        width: float,
        height: float,
        translation: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        matrix3x3: Optional[Tuple[float, float, float, float, float, float, float, float, float]] = None,
        rotation: Optional[Tuple[Tuple[float, float, float], float]] = None,
        layer: Optional[int] = None,
        hidden: bool = False,
        filename: Optional[str] = None,
    ) -> None:
        """Place a SketchUp Image entity (File > Import > Image) - a
        picture placed as its own object, distinct from painting a texture
        material onto an ordinary face (an Image gets its own Outliner
        classification and explode behavior a plain textured face doesn't).

        ``width``/``height`` size the image's quad in inches; the image
        covers it edge to edge, undistorted regardless of the source
        file's own pixel aspect ratio (get the ratio right yourself if
        that matters - this does not auto-derive it).
        ``translation``/``matrix3x3``/``rotation``/``hidden`` place it
        exactly like `add_instance` - the quad starts in the XY plane
        (matching every other `add_face` example in this file); rotate it
        to stand upright (e.g. on a wall) the same way you would any other
        placement. ``layer``, if given, is a handle from `add_layer`.
        ``filename``, if given, overrides the stored ``CTexture`` path;
        ``None`` stores the file name of ``image_path`` without its folder.

        >>> painting = builder.add_material  # (not used directly here)
        >>> builder.add_image("photo.jpg", width=48, height=36,
        ...                    translation=(0, 0, 40),
        ...                    rotation=((1, 0, 0), math.radians(90)))

        Must be called before any `add_layer`/`add_component_definition`/
        `add_group`/`add_face`/`add_instance` call - like
        `add_texture_material` (which this calls internally to register
        the image itself), it needs a material, and this writer's file
        format requires every material to be registered before any
        geometry section begins.

        The image's quad and UV mapping are pinned explicitly (`add_face`'s
        ``front_uv``), not left to the default per-material tile-size
        projection - the read-side UV formula divides by the material's
        applied height even for a pinned mapping, and `add_texture_material`'s
        default height (1.0) makes that division a no-op against this
        method's own 0..1 pins.

        ⚠️ Unlike every other entity this writer produces, CImage's exact
        binary schema version (see `_IMAGE_SCHEMA`) is a best-effort guess,
        not calibrated against a real SketchUp-authored Image entity - none
        was available. This project's own reader round-trips the result
        correctly (verified), but real SketchUp's acceptance of the file is
        unverified - open the output in real SketchUp before relying on
        this, and please report back what you find either way.
        """
        self._check_layer_handle(layer)
        mat = self.add_texture_material(
            f"__openskp_image_{self._material_count}", image_path, filename=filename
        )
        with self.add_component_definition(f"Image{self._definition_count}") as image_def:
            # Standard (0,0)-at-bottom-left, V increasing upward - no
            # vertical flip. Every other UV-related fact in this file is
            # calibrated against real SketchUp output; this one specific
            # sense is NOT (no ground truth available - see this method's
            # own warning above) and could come out upside down in real
            # SketchUp if its texture sampling flips V the other way.
            image_def.add_face(
                [(0.0, 0.0, 0.0), (width, 0.0, 0.0), (width, height, 0.0), (0.0, height, 0.0)],
                material=mat,
                front_uv=[
                    ((0.0, 0.0, 0.0), (0.0, 0.0)),
                    ((width, 0.0, 0.0), (1.0, 0.0)),
                    ((0.0, height, 0.0), (0.0, 1.0)),
                ],
            )
        matrix3x3 = _resolve_placement(translation, matrix3x3, rotation)
        self._ensure_geometry_writer()
        self._new_entity_count += self._geometry_writer.write_image(
            image_def.slot, translation, matrix3x3, layer or 0, hidden,
        )
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def _next_pid(self) -> int:
        """The next free persistent ID: sections are written in order
        (materials, layers, definitions, root geometry), each continuing
        where the previous one stopped."""
        for w in (self._geometry_writer, self._definition_writer,
                  self._layer_writer, self._material_writer):
            if w is not None:
                return w.next_pid
        return self._pid_start

    def _ensure_geometry_writer(self) -> None:
        if self._geometry_writer is not None:
            return
        if self._open_definition is not None:
            # Calling this while a definition/group is still open would
            # lock in the geometry writer's starting slot before that
            # definition (and anything added to it afterward) finishes
            # growing _definition_writer - the locked-in slot would then be
            # too low, corrupting every back-reference root-level geometry
            # makes. A real, previously-unguarded gap: nothing stopped
            # calling add_face/add_instance on the root builder from
            # inside an open `with add_component_definition(...)` block,
            # which silently produced a file whose root entities didn't
            # parse (found while testing group nesting - not related to
            # it otherwise).
            raise SkpWriteError(
                f"component definition {self._open_definition.name!r} is still open - "
                "exit its `with` block before adding root-level geometry"
            )
        material_shift = self._material_writer.next_slot - self._base
        self._geometry_writer = _ArchiveWriter(
            next_slot=self._scaffold_next_slot + material_shift + self._layer_shift() + self._definition_shift(),
            class_slot=self._post_definition_class_slot(),
            next_pid=self._next_pid(),
        )
        # Flush any groups that closed earlier, in the order they were
        # created - deferred until now so closing one group doesn't lock in
        # root-level slot numbering before a later add_group/
        # add_component_definition call has had a chance to run.
        for comp, (translation, matrix3x3, mat, layer, attribute_dicts, hidden) in self._pending_groups:
            self._new_entity_count += self._geometry_writer.write_group(
                comp.slot, comp.name, translation, matrix3x3, mat, layer,
                attribute_dicts=attribute_dicts, hidden=hidden,
            )
            self._face_count += 1
        self._pending_groups = []

    def add_face(
        self,
        points: Sequence[Point3],
        material: Optional[int] = None,
        layer: Optional[int] = None,
        back_material: Optional[int] = None,
        hidden: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        hidden_edges: bool = False,
        front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
        auto_triangulate: bool = False,
        holes: Sequence[Sequence[Point3]] = (),
    ) -> None:
        """Add one planar face, defined by 3 or more coplanar points (in
        inches) forming a closed polygon in order - do not repeat the
        first point at the end.

        Vertices and edges are automatically shared with previously-added
        faces wherever a point's ``(x, y, z)`` coordinates match exactly
        (same float values) - build a connected mesh by reusing the same
        point tuples across `add_face` calls, not by re-deriving
        numerically-close-but-not-identical coordinates.

        ``material``/``back_material``, if given, are handles returned by
        `add_material` (or `add_texture_material`) - applied to the face's
        front/back side respectively. ``layer``, if given, is a handle
        returned by `add_layer`. Leave any unset for the default.

        ``hidden`` hides the face. ``soft_edges``/``smooth_edges``/
        ``hidden_edges`` control any edge newly created by this call (not
        one already shared with a previous face) - typical for a
        tessellated curved surface, where the seams between adjacent
        facets should shade smoothly and stay invisible.

        ``front_uv``/``back_uv``, if given, explicitly position that
        side's texture instead of the default planar projection: exactly
        3 ``(point, (u, v))`` pairs, each a world point on the face paired
        with the texture coordinate that should land there, in TILES of
        the image ((1, 0) is one full repeat along U whatever the
        material's applied size). Works on a face of any orientation and
        any vertex order, not just axis-aligned ones.

        >>> brick = builder.add_texture_material("Brick", "brick.png")
        >>> builder.add_face(
        ...     [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)],
        ...     material=brick,
        ...     front_uv=[
        ...         ((0, 0, 0), (0.0, 0.0)),
        ...         ((50, 0, 0), (1.0, 0.0)),
        ...         ((0, 50, 0), (0.0, 1.0)),
        ...     ],
        ... )

        ``attributes``, if given, is custom key/value metadata (values
        may be ``str``, ``int``, or ``float``) attached to this face,
        under a dictionary named ``attribute_dict_name``.

        By default, non-coplanar ``points`` raise `SkpWriteError` - this
        writer only stores true planar faces, since that's all a single
        ``CFace`` record can represent. ``auto_triangulate=True`` instead
        mirrors real SketchUp's own behavior when you draw a not-quite-flat
        polygon: it's silently fan-triangulated from ``points[0]`` into
        several always-planar triangular faces (2 for a quad) rather than
        rejected. Each triangle gets its own copy of ``attributes``, if
        given; not compatible with ``front_uv``/``back_uv`` (positioning a
        texture from one 3-point correspondence doesn't generalize to an
        unpredictable number of independently-drawn triangles). Already-
        planar input is written as a single face either way - this only
        changes behavior for input that would otherwise be rejected.

        ``holes``, if given, is a sequence of point lists - each an
        independent closed polygon cut out of the face (pass it wound
        either way: it is saved wound opposite to the outer boundary, as
        SketchUp saves it), e.g. a window opening in a wall:

        >>> wall = [(0, 0, 0), (200, 0, 0), (200, 100, 0), (0, 100, 0)]
        >>> window = [(80, 30, 0), (120, 30, 0), (120, 70, 0), (80, 70, 0)]
        >>> builder.add_face(wall, holes=[window])

        Every hole's points must lie on the same plane as ``points``
        itself. Not combined with ``auto_triangulate`` - see that
        parameter's own note.
        """
        self._check_material_handle(material, "material")
        self._check_material_handle(back_material, "back_material")
        self._check_layer_handle(layer)
        points = _finite_points(points, "face")
        if len(points) < 3:
            raise SkpWriteError("a face needs at least 3 points")
        holes = [_finite_points(hole, "face hole") for hole in holes]
        self._ensure_geometry_writer()
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        front_uv = _scale_pins(front_uv, self._applied_sizes.get(material or 0))
        back_uv = _scale_pins(back_uv, self._applied_sizes.get(back_material or 0))
        self._new_entity_count += _write_face_or_triangulate(
            self._geometry_writer, points, self._vertex_slots, self._edge_registry,
            material or 0, layer or 0, back_material or 0,
            hidden, soft_edges, smooth_edges, hidden_edges,
            front_uv, back_uv, resolved_attribute_dicts, auto_triangulate,
            holes=holes,
        )
        self._face_count += 1

    def add_circle(
        self,
        center: Point3,
        normal: Tuple[float, float, float],
        radius: float,
        num_segments: int = 24,
        material: Optional[int] = None,
        layer: Optional[int] = None,
        back_material: Optional[int] = None,
        hidden: bool = False,
        front_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        back_uv: Optional[Sequence[Tuple[Point3, Tuple[float, float]]]] = None,
        attributes: Optional[Dict[str, object]] = None,
        attribute_dict_name: str = "attributes",
        attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
    ) -> None:
        """Add one circular face - a true SketchUp circle (editable by
        radius, re-tessellatable, selectable as a single "Curve" entity),
        not ``num_segments`` disconnected straight edges that merely
        happen to trace that shape.

        ``center``/``radius`` are in inches; ``normal`` is the circle's
        plane normal (need not be a unit vector - it's normalized
        automatically), also the resulting face's front-side normal.
        ``num_segments`` (3-255) controls tessellation, matching
        SketchUp's own circle tool default of 24.

        ``material``/``back_material``/``layer``/``hidden``/`front_uv`/
        ``back_uv``/``attributes``/``attribute_dict_name`` are the same
        as :meth:`add_face`.

        >>> builder.add_circle((50, 50, 0), (0, 0, 1), radius=40)
        """
        self._check_material_handle(material, "material")
        self._check_material_handle(back_material, "back_material")
        self._check_layer_handle(layer)
        if not (3 <= num_segments <= 255):
            raise SkpWriteError(f"num_segments must be between 3 and 255, got {num_segments}")
        center = (float(center[0]), float(center[1]), float(center[2]))
        normal = _normalize3((float(normal[0]), float(normal[1]), float(normal[2])))
        radius = _positive_radius(radius)
        _check_finite_curve(center, normal, radius)
        self._ensure_geometry_writer()
        u, w = _circle_basis(normal)
        xaxis = (radius * u[0], radius * u[1], radius * u[2])
        curve_params = (center, normal, xaxis, 0.0, 2.0 * math.pi, radius, num_segments)
        points = _circle_points(center, normal, radius, num_segments, u, w)
        resolved_attribute_dicts = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
        front_uv = _scale_pins(front_uv, self._applied_sizes.get(material or 0))
        back_uv = _scale_pins(back_uv, self._applied_sizes.get(back_material or 0))
        self._new_entity_count += self._geometry_writer.write_face(
            points, self._vertex_slots, self._edge_registry,
            material or 0, layer or 0, back_material or 0,
            hidden, False, False, False,
            front_uv, back_uv, resolved_attribute_dicts,
            curve_params=curve_params,
        )
        self._face_count += 1

    def add_arc(
        self,
        center: Point3,
        normal: Tuple[float, float, float],
        radius: float,
        start_angle: float,
        end_angle: float,
        num_segments: int = 24,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
    ) -> None:
        """Add one partial (open) arc - a genuine SketchUp arc entity
        (editable by radius/angle, re-tessellatable), not disconnected
        straight edges that merely trace that shape. Unlike `add_circle`,
        this creates edges only, no face.

        ``center``/``radius`` are in inches; ``normal`` is the arc's
        plane normal (need not be a unit vector). ``start_angle``/
        ``end_angle`` (radians) measure the sweep from an arbitrary but
        fixed 0-angle reference direction in that plane (perpendicular to
        ``normal``, chosen automatically the same way for every arc/circle
        built by this same normal) - there's no vertex/edge to derive a
        caller-visible "angle 0" from the way a face has its own first
        edge, so the reference direction itself isn't exposed. Sweeps in
        either direction (``end_angle`` less than or greater than
        ``start_angle``) and sweeps beyond a full turn are both valid.
        ``num_segments`` (3-255) controls tessellation. ``hidden_edges``/
        ``soft_edges``/``smooth_edges`` apply to every edge (all newly
        declared, since an arc's own points are essentially never shared
        with prior geometry).

        >>> import math
        >>> builder.add_arc((50, 50, 0), (0, 0, 1), radius=40, start_angle=0, end_angle=math.pi / 2)
        """
        if not (3 <= num_segments <= 255):
            raise SkpWriteError(f"num_segments must be between 3 and 255, got {num_segments}")
        if end_angle == start_angle:
            raise SkpWriteError("start_angle and end_angle must differ - use add_circle for a full circle")
        center = (float(center[0]), float(center[1]), float(center[2]))
        normal = _normalize3((float(normal[0]), float(normal[1]), float(normal[2])))
        radius = _positive_radius(radius)
        _check_finite_curve(center, normal, radius, float(start_angle), float(end_angle))
        self._ensure_geometry_writer()
        u, w = _circle_basis(normal)
        xaxis = (radius * u[0], radius * u[1], radius * u[2])
        curve_params = (center, normal, xaxis, float(start_angle), float(end_angle), radius, num_segments)
        points = _arc_points(center, normal, radius, num_segments, u, w, float(start_angle), float(end_angle))
        self._new_entity_count += self._geometry_writer.write_arc(
            points, self._vertex_slots, self._edge_registry, curve_params,
            hidden_edges, soft_edges, smooth_edges,
        )
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_polyline(
        self,
        points: Sequence[Point3],
        closed: bool = False,
        hidden_edges: bool = False,
        soft_edges: bool = False,
        smooth_edges: bool = False,
        layer: Optional[int] = None,
    ) -> None:
        """Add one freeform polyline curve - a chain of straight edges
        (``points`` in order, at least 2) grouped into one genuine
        SketchUp "Curve" entity (selectable/editable as a whole, the same
        grouping real SketchUp's own Freehand/multi-segment-line tools
        produce), not disconnected individual edges that merely happen to
        connect end-to-end. No face, unlike `add_face`. Distinct from
        `add_arc`: there's no arc geometry here, just a labeled set of
        already-straight edges - use this for an arbitrary polyline shape
        that isn't a circular arc.

        ``closed``, if true, also connects the last point back to the
        first. ``hidden_edges``/``soft_edges``/``smooth_edges`` apply to
        every edge (all newly declared, since a polyline's own points are
        essentially never shared with prior geometry). ``layer``, if given,
        assigns every newly declared edge of the polyline to that tag.

        >>> builder.add_polyline([(0, 0, 0), (10, 10, 0), (20, 0, 0), (30, 10, 0)])
        """
        self._check_layer_handle(layer)
        points = _finite_points(points, "polyline")
        if len(points) < 2:
            raise SkpWriteError("a polyline needs at least 2 points")
        self._ensure_geometry_writer()
        self._new_entity_count += self._geometry_writer.write_polyline(
            points, self._vertex_slots, self._edge_registry,
            closed, hidden_edges, soft_edges, smooth_edges, layer or 0,
        )
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_scene(
        self,
        name: str,
        eye: Point3,
        target: Point3,
        up: Optional[Point3] = None,
        *,
        perspective: bool = True,
        fov: float = 35.0,
        ortho_height: float = 200.0,
        hidden_layers: Sequence[int] = (),
    ) -> None:
        """Add a scene (SketchUp's Scenes tabs; a "page" in the SDK): a
        named camera plus the layers (tags) it hides. Clicking its tab in
        SketchUp switches to that camera and shows every layer except
        ``hidden_layers``.

        Args:
            name: The scene's tab label.
            eye: Camera position, inches.
            target: Point the camera looks at, inches.
            up: Camera up vector; by default world Z made orthogonal to
                the view direction (+Y when looking straight down).
            perspective: ``False`` for a parallel (orthographic) view.
            fov: Field of view in degrees, for a perspective view.
            ortho_height: Visible height in inches, for a parallel view.
            hidden_layers: Layer handles (from :meth:`add_layer`) this
                scene hides.

        Like SketchUp's own default for a new scene, the scene also
        captures the model's style, shadow settings and axes. Scenes keep
        the order they were added in, and the file has the first one
        selected. The file's start view stays the model camera, which this
        method doesn't change.
        """
        if not name:
            raise SkpWriteError("a scene needs a name")
        try:
            units = len(name.encode("utf-16-le")) // 2   # what _write_str stores
        except UnicodeEncodeError as e:
            raise SkpWriteError(f"scene name is not valid text: {e}") from None
        if units >= 0xFF:
            raise SkpWriteError("scene name too long to encode (255 char limit)")
        if any(s.name == name for s in self._scenes):
            raise SkpWriteError(f"a scene named {name!r} already exists")
        hidden = tuple(dict.fromkeys(hidden_layers))      # once each, any iterable
        known = set(self.layers_by_name.values())
        unknown = [h for h in hidden if h not in known]
        if unknown:
            raise SkpWriteError(f"hidden_layers has handles add_layer never returned: {unknown}")
        eye = (float(eye[0]), float(eye[1]), float(eye[2]))
        target = (float(target[0]), float(target[1]), float(target[2]))
        numbers = eye + target + (fov, ortho_height) + (tuple(up) if up is not None else ())
        if not all(math.isfinite(float(v)) for v in numbers):
            raise SkpWriteError("scene camera values must be finite numbers")
        d = [t - e for t, e in zip(target, eye)]
        if not all(math.isfinite(v) for v in d):
            raise SkpWriteError("scene camera values must be finite numbers")
        if not any(d):
            raise SkpWriteError("scene camera eye and target coincide")
        up = _default_up(eye, target) if up is None else (float(up[0]), float(up[1]), float(up[2]))
        cross =(d[1] * up[2] - d[2] * up[1], d[2] * up[0] - d[0] * up[2], d[0] * up[1] - d[1] * up[0])
        if math.hypot(*cross) <= 1e-9 * math.hypot(*d) * max(math.hypot(*up), 1e-300):
            raise SkpWriteError("scene up vector is zero or parallel to the view direction")
        if not 0 < fov < 180:
            raise SkpWriteError("scene field of view must be between 0 and 180 degrees")
        if ortho_height <= 0:
            raise SkpWriteError("scene ortho_height must be positive")
        self._scenes.append(_Scene(name, eye, target, up, perspective, float(fov),
                                   float(ortho_height), hidden))

    def _write_scenes(self, first_slot: int, next_pid: int, tail: bytes) -> "_SceneBlock":
        """Serialize the collected scenes, numbering their archive objects
        from ``first_slot`` (where the scene list sits in the tail) and
        their persistent IDs from ``next_pid``.

        The first scene declares the document's saved style object inline -
        its bytes come from ``tail``, and ``to_bytes`` re-points the style
        manager at it (see ``BlankDocument.style_object_tail_rel``).
        """
        doc = self._doc
        w = _ArchiveWriter(next_slot=first_slot, class_slot={}, next_pid=next_pid)
        # The scene carries its own copy of the rendering options, so it needs
        # the document options set on the model too.
        data = bytearray(self._data[: self._material_insert_pos])
        if self._document_options is not None:
            _patch_document_prefix(data, self._document_options, doc)
        ro_off = doc.rendering_options_offset
        ro_len = doc.rendering_options_len
        rendering = bytes(data[ro_off : ro_off + ro_len])
        sh_off = doc.shadow_info_tail_rel
        sh_len = doc.shadow_info_len
        shadow = tail[sh_off : sh_off + sh_len]
        style_object = tail[doc.style_object_tail_rel : doc.style_tail_refs[0]]
        if not (len(rendering) == ro_len
                and len(shadow) == sh_len
                and style_object.startswith(b"\xff\xff\x02\x00\x09\x00CSkpStyle")):
            raise SkpWriteError("scaffold layout not as expected for scenes")
        thumbnail = _scene_thumbnail_png()
        style_slot = style_class_slot = first_scene_slot = 0
        for i, scene in enumerate(self._scenes):
            scene_slot = w._new_of_known_class("CViewPage", schema=_VIEW_PAGE_SCHEMA)
            if i == 0:
                first_scene_slot = scene_slot
            w._preamble()  # no attributes, then the scene's persistent ID
            w._write_str(scene.name)
            w._write_str("")  # description
            w.buf += _u32(_PAGE_CAPTURE_ALL)
            w.buf += struct.pack("<H", 0x8000 | doc.ccamera_slot)
            w._alloc()  # a class-ref always allocates a new object slot
            w.buf += _page_camera(scene.eye, scene.target, scene.up, scene.perspective,
                                  scene.fov, scene.ortho_height)
            w._null()  # no thumbnail CDib
            w.buf += bytes(1)
            w.buf += rendering
            if i == 0:  # the style object itself: class declaration + object
                w.buf += style_object
                style_class_slot = w._alloc()
                style_slot = w._alloc()
            else:
                w._backref(style_slot)
            w.buf += bytes(3) + shadow
            # axes: a flag, 7 bytes, two flags, 5 bytes, then origin, x, y, z
            w.buf += b"\x01" + bytes(7) + b"\x01\x01" + bytes(5)
            w.buf += struct.pack("<12d", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)
            w.buf += bytes(1) + _u32(0)  # no hidden entities
            w.buf += _u32(len(scene.hidden_layers))
            for handle in scene.hidden_layers:
                w._backref(handle)
            w.buf += _u32(0)  # no section planes
            # transition and delay time (-1: the model's defaults), flags
            w.buf += b"\x01" + _f64(-1.0) + _f64(-1.0) + b"\x00\x00\x01\x01\x01"
            w.buf += _u32(len(thumbnail)) + thumbnail
        return _SceneBlock(bytes(w.buf), w.next_slot - first_slot, first_scene_slot,
                           style_slot, style_class_slot, w.next_pid)

    def _prepare_dimension(
        self,
        p1: Point3,
        p2: Point3,
        offset: Union[float, Point3] = _DEFAULT_OFFSET,
        offset_vector: Optional[Point3] = None,
    ) -> Tuple[Point3, Point3, Point3, Point3, float, bool]:
        if offset_vector is not None and offset is not _DEFAULT_OFFSET:
            raise SkpWriteError("pass either offset or offset_vector, not both")
        if _is_offset_sequence(offset):
            offset_vector = offset  # type: ignore[assignment]
            scalar_offset = 0.0
        else:
            try:
                scalar_offset = float(offset)  # type: ignore[arg-type]
            except (TypeError, ValueError) as exc:
                raise SkpWriteError(f"invalid dimension offset: {offset!r}") from exc

        k1 = _finite_point3(p1, "add_dimension")
        k2 = _finite_point3(p2, "add_dimension")
        if offset_vector is not None:
            ov = _finite_point3(offset_vector, "add_dimension")
            if k1 == k2:
                raise SkpWriteError("add_dimension endpoints coincide")
            dx, dy, dz = k2[0] - k1[0], k2[1] - k1[1], k2[2] - k1[2]
            length = math.hypot(dx, dy, dz)
            if not math.isfinite(length) or length == 0.0:
                raise SkpWriteError("add_dimension segment length must be finite and nonzero")
            xaxis = (dx / length, dy / length, dz / length)
            nx = xaxis[1] * ov[2] - xaxis[2] * ov[1]
            ny = xaxis[2] * ov[0] - xaxis[0] * ov[2]
            nz = xaxis[0] * ov[1] - xaxis[1] * ov[0]
            scalar_offset = math.hypot(nx, ny, nz)
            if not math.isfinite(scalar_offset):
                raise SkpWriteError("add_dimension offset must be finite")
            if scalar_offset > 0.0:
                normal = (nx / scalar_offset, ny / scalar_offset, nz / scalar_offset)
            else:
                seed = (0.0, 0.0, 1.0) if abs(xaxis[2]) < 0.9 else (0.0, 1.0, 0.0)
                cx = xaxis[1] * seed[2] - xaxis[2] * seed[1]
                cy = xaxis[2] * seed[0] - xaxis[0] * seed[2]
                cz = xaxis[0] * seed[1] - xaxis[1] * seed[0]
                clen = math.hypot(cx, cy, cz)
                normal = (cx / clen, cy / clen, cz / clen)
        else:
            if not math.isfinite(scalar_offset):
                raise SkpWriteError("add_dimension coordinates must be finite")
            if k1 == k2:
                raise SkpWriteError("add_dimension endpoints coincide")
            normal = (0.0, 0.0, 1.0)
            xaxis = (1.0, 0.0, 0.0)
        return k1, k2, normal, xaxis, scalar_offset, offset_vector is not None

    def _emit_dimension(
        self,
        w: _ArchiveWriter,
        k1: Point3,
        k2: Point3,
        normal: Point3,
        xaxis: Point3,
        scalar_offset: float,
        has_vector: bool,
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
        text: str = "",
    ) -> None:
        w._new_of_known_class("CDimensionLinear", schema=6)
        w._preamble()
        w._drawbase(mat=0, layer=layer or 0, hidden=hidden)
        w._write_str(text)                   # empty = auto-computed measurement text
        if self._dim_font_slot is None:
            # one CSkFont per file, serialized INLINE at the first
            # annotation's font field and reused by back-ref afterwards
            self._dim_font_slot = w._new_of_known_class("CSkFont", schema=1)
            w.buf += pack_skfont_body(
                self._doc.dim_font_name,
                self._doc.dim_font_point_size,
                self._doc.dim_font_flags,
                self._doc.dim_font_use_world_size,
                self._doc.dim_font_world_size,
            )
        else:
            w._backref(self._dim_font_slot)
        # connection 1: [u8 0][u32 0][u32 type=1][u32 4][point A], null ref
        w.buf += bytes(5) + _u32(1) + _u32(4)
        w.buf += _f64(k1[0]) + _f64(k1[1]) + _f64(k1[2])
        w.buf += struct.pack("<H", 0)
        # connection 2: [u16 0][f64 0][u32 type=1][u32 4][point B], null ref
        w.buf += bytes(10) + _u32(1) + _u32(4)
        w.buf += _f64(k2[0]) + _f64(k2[1]) + _f64(k2[2])
        w.buf += struct.pack("<H", 0)
        # placement block: SDK free-dimension defaults or constrained plane + offset
        w.buf += bytes(2) + _f64(0.0)
        for val in (*normal, *xaxis):
            w.buf += _f64(val)
        w.buf += _u32(1 if has_vector else 0)
        w.buf += _f64(scalar_offset) + _f64(0.0) + _u32(1)

    def _prepare_text(
        self,
        text: str,
        point: Point3,
        leader: Point3 = (15.0, 15.0, 15.0),
        leader_type: int = 2,
        arrow_type: int = 3,
        screen_position: Optional[Tuple[float, float]] = None,
        display_leader: bool = True,
    ) -> Tuple[str, Point3, Point3, Tuple[float, float], int, int, bool]:
        if not isinstance(text, str):
            raise SkpWriteError("add_text: text must be a str")
        try:
            encoded = text.encode("utf-16-le")
        except UnicodeEncodeError as exc:
            raise SkpWriteError("add_text: text contains an unpaired UTF-16 surrogate") from exc
        if len(encoded) // 2 >= 0xFFFFFFFF:
            raise SkpWriteError("string too long to encode")
        p = _finite_point3(point, "add_text")
        lb = _finite_point3(leader, "add_text")
        if (
            isinstance(leader_type, bool)
            or not isinstance(leader_type, int)
            or isinstance(arrow_type, bool)
            or not isinstance(arrow_type, int)
            or leader_type < 0
            or leader_type > 2
            or arrow_type < 0
            or arrow_type > 4
        ):
            raise SkpWriteError("add_text invalid leader or arrow type")
        screen = (0.0, 0.0)
        if screen_position is not None:
            if isinstance(screen_position, (str, bytes, bytearray)):
                raise SkpWriteError("add_text screen_position must have 2 elements")
            try:
                sp_items = tuple(screen_position)
            except TypeError as exc:
                raise SkpWriteError("add_text screen_position must have 2 elements") from exc
            if len(sp_items) != 2:
                raise SkpWriteError(f"add_text screen_position must have 2 elements, got {len(sp_items)}")
            try:
                sx, sy = float(sp_items[0]), float(sp_items[1])
            except (TypeError, ValueError) as exc:
                raise SkpWriteError("add_text screen position must be numeric") from exc
            if not (math.isfinite(sx) and math.isfinite(sy) and 0.0 <= sx <= 1.0 and 0.0 <= sy <= 1.0):
                raise SkpWriteError("add_text screen position must be between zero and one")
            screen = (sx, sy)
        eff_leader_type = (
            0 if screen_position is not None else (2 if leader_type == 0 else leader_type)
        )
        eff_display_leader = bool(
            display_leader and (screen_position is not None or leader_type != 0)
        )
        return text, p, lb, screen, eff_leader_type, arrow_type, eff_display_leader

    def _emit_text(
        self,
        w: _ArchiveWriter,
        text: str,
        p: Point3,
        lb: Point3,
        screen: Tuple[float, float],
        eff_leader_type: int,
        arrow_type: int,
        eff_display_leader: bool,
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
    ) -> None:
        w._new_of_known_class("CText", schema=9)
        w._preamble()
        w._drawbase(mat=0, layer=layer or 0, hidden=hidden)
        if self._dim_font_slot is None:
            self._dim_font_slot = w._new_of_known_class("CSkFont", schema=1)
            w.buf += pack_skfont_body(
                self._doc.dim_font_name,
                self._doc.dim_font_point_size,
                self._doc.dim_font_flags,
                self._doc.dim_font_use_world_size,
                self._doc.dim_font_world_size,
            )
        else:
            w._backref(self._dim_font_slot)
        w.buf += _f64(screen[0]) + _f64(screen[1])
        w.buf += _u32(1) + _u32(4)
        w.buf += _f64(p[0]) + _f64(p[1]) + _f64(p[2])
        w.buf += bytes(12)
        w.buf += _f64(lb[0]) + _f64(lb[1]) + _f64(lb[2])
        w.buf += bytes(16)
        w.buf += _f64(1.0)
        w.buf += _u32(eff_leader_type)
        w.buf += _u32(1) + struct.pack("<H", 1) + _u32(arrow_type) + bytes([1 if eff_display_leader else 0])
        w._write_str(text)
        w.buf += bytes(5)

    def _write_text(
        self,
        w: _ArchiveWriter,
        text: str,
        point: Point3,
        leader: Point3 = (15.0, 15.0, 15.0),
        layer: Optional[int] = None,
        hidden: bool = False,
        leader_type: int = 2,
        arrow_type: int = 3,
        screen_position: Optional[Tuple[float, float]] = None,
        display_leader: bool = True,
    ) -> None:
        prepared = self._prepare_text(
            text,
            point,
            leader=leader,
            leader_type=leader_type,
            arrow_type=arrow_type,
            screen_position=screen_position,
            display_leader=display_leader,
        )
        self._emit_text(w, *prepared, layer=layer, hidden=hidden)

    def add_dimension(
        self,
        p1: Point3,
        p2: Point3,
        offset: Union[float, Point3] = _DEFAULT_OFFSET,
        *,
        offset_vector: Optional[Point3] = None,
        layer: Optional[int] = None,
        hidden: bool = False,
        text: str = "",
    ) -> None:
        """Add a FREE linear dimension between two explicit points (inches,
        world space). ``offset`` is either a signed scalar distance in inches
        or a 3D offset vector (whose component perpendicular to ``p1 -> p2``
        determines the plane and side of the dimension line); ``offset_vector``
        can also be passed by keyword. ``text`` overrides the displayed label
        (empty string keeps SketchUp's auto-computed measurement).
        """
        self._check_layer_handle(layer)
        text = _validate_dimension_text(text)
        prepared = self._prepare_dimension(p1, p2, offset=offset, offset_vector=offset_vector)
        self._ensure_geometry_writer()
        self._emit_dimension(self._geometry_writer, *prepared, layer=layer, hidden=hidden, text=text)
        self._new_entity_count += 1
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_text(
        self,
        text: str,
        point: Point3,
        leader: Point3 = (15.0, 15.0, 15.0),
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
        leader_type: int = 2,
        arrow_type: int = 3,
        screen_position: Optional[Tuple[float, float]] = None,
        display_leader: bool = True,
    ) -> None:
        """Add a leader or screen text anchored at ``point`` (inches, world
        space), with the label floating at ``point + leader`` and a leader
        line joining them."""
        self._check_layer_handle(layer)
        prepared = self._prepare_text(
            text,
            point,
            leader=leader,
            leader_type=leader_type,
            arrow_type=arrow_type,
            screen_position=screen_position,
            display_leader=display_leader,
        )
        self._ensure_geometry_writer()
        self._emit_text(self._geometry_writer, *prepared, layer=layer, hidden=hidden)
        self._new_entity_count += 1
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_construction_line(
        self, point: Point3,
        point2: Optional[Point3] = None,
        direction: Optional[Point3] = None,
        layer: Optional[int] = None,
        hidden: bool = False,
    ) -> None:
        """Add a construction/guide line (SketchUp's Construction Line
        tool). Pass exactly one of ``point2`` (a bounded segment between
        ``point`` and ``point2``, matching ``Entities#add_cline(p1, p2)``)
        or ``direction`` (an unbounded guide line through ``point``,
        matching ``Entities#add_cline(point, vector)``).

        Ground truth (real SketchUp 2025, SDK/Ruby cross-checked, against
        BOTH a v2020-downgrade save and a genuinely v17-native save -
        schema, field values, and this trailer all matched exactly between
        the two independently-produced real files): the record stores a
        point + normalized direction + two signed distance parameters
        along that direction marking the visible segment's start/end -
        exactly the shape ``Sketchup::ConstructionLine#start``/``#end``/
        ``#direction`` exposes, confirmed byte-for-byte including the
        segment length itself. An unbounded direction is written as the
        real ``±1e30`` sentinel SketchUp itself uses
        (``Sketchup::ConstructionLine#start``/``#end`` return ``nil`` for
        that side). A 4-byte trailer follows - present (with different,
        evidently-inert content) in both real samples, so written as
        zero rather than omitted (an earlier version of this method wrote
        zero trailer bytes, matching an older/different SketchUp build's
        historical variant documented in the reader's own comment, not
        this one - real SketchUp rejected the result as an unrecognized
        file).
        """
        self._check_layer_handle(layer)
        p, dirv, start_param, end_param = _resolve_construction_line_params(point, point2, direction)
        self._ensure_geometry_writer()
        w = self._geometry_writer
        w._new_of_known_class("CConstructionLine", schema=1)
        w._preamble()
        w._drawbase(layer=layer or 0, hidden=hidden)
        for v in (p[0], p[1], p[2], dirv[0], dirv[1], dirv[2], start_param, end_param):
            w.buf += _f64(v)
        w.buf += bytes(4)  # trailer - see docstring
        self._new_entity_count += 1
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_construction_point(
        self,
        position: Point3,
        layer: Optional[int] = None,
        hidden: bool = False,
    ) -> None:
        """Add a construction/guide point (SketchUp's Construction Point
        tool) at ``position`` (inches, world space).

        Ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a
        second, always-zero 3-double block and a trailing zero byte follow
        the position - reserved/unused (no corresponding
        ``Sketchup::ConstructionPoint`` property exists to name them
        after), written as zero to match every real-file sample seen.
        """
        self._check_layer_handle(layer)
        p = _finite_point3(position, "add_construction_point")
        self._ensure_geometry_writer()
        w = self._geometry_writer
        w._new_of_known_class("CConstructionPoint", schema=0)
        w._preamble()
        w._drawbase(layer=layer or 0, hidden=hidden)
        for v in (p[0], p[1], p[2], 0.0, 0.0, 0.0):
            w.buf += _f64(v)
        w.buf += bytes(1)
        self._new_entity_count += 1
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def add_section_plane(
        self,
        point: Point3,
        normal: Point3,
        *,
        layer: Optional[int] = None,
        hidden: bool = False,
        locked: bool = False,
    ) -> None:
        """Add a section plane (SketchUp's Section Plane tool) through
        ``point`` with the given ``normal`` (need not be unit length),
        matching ``Entities#add_section_plane([point, normal])``.

        Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against a
        genuinely v17-native save): the record is preamble + drawbase +
        the plane as 4 doubles ``(a, b, c, d)`` satisfying
        ``a*x + b*y + c*z + d = 0`` for every point on the plane - the
        same implicit form ``Sketchup::SectionPlane#get_plane`` returns,
        confirmed to match exactly (``normal`` normalized, ``d = -(normal
        . point)``). A name/short-label pair can follow on v18+ saves per
        the reader (``legacy.py``'s ``_read_sectionplane``) - omitted
        here since this writer only ever produces v17-tagged files, same
        scope as ``add_dimension``/``add_text``/``add_construction_line``.
        """
        self._check_layer_handle(layer)
        a, b, c, d = _prepare_section_plane(point, normal)
        self._ensure_geometry_writer()
        w = self._geometry_writer
        w._new_of_known_class("CSectionPlane", schema=3)
        w._preamble()
        w._drawbase(mat=0, layer=layer or 0, hidden=hidden, locked=locked)
        for v in (a, b, c, d):
            w.buf += _f64(v)
        self._new_entity_count += 1
        self._face_count += 1  # reuses the "at least one root entity" check in to_bytes

    def to_bytes(self) -> bytes:
        """Return the finished file's bytes."""
        if self._pending_groups:
            # A file with only groups (no add_face/add_instance call) would
            # otherwise never flush them - _ensure_geometry_writer is a
            # no-op once already created, so this is safe to call
            # unconditionally alongside every other call site.
            self._ensure_geometry_writer()
        if self._face_count == 0:
            raise SkpWriteError("no geometry added - call add_face at least once before saving")

        doc = self._doc
        # Every new-class declaration and every new object allocation each
        # consume one archive slot; next_slot already reflects the running
        # total, so each shift is just the delta since its writer started.
        material_shift = self._material_writer.next_slot - self._base
        layer_shift = self._layer_shift()
        definition_shift = self._definition_shift()
        geometry_initial_slot = self._scaffold_next_slot + material_shift + layer_shift + definition_shift
        geometry_shift = self._geometry_writer.next_slot - geometry_initial_slot
        new_root_count = self._orig_root_count + self._new_entity_count
        total_tail_shift = material_shift + layer_shift + definition_shift + geometry_shift

        # Scenes go first in the tail's slot order (right after the shadow
        # info), so they are numbered from the slot the scaffold's font
        # manager would otherwise start at, and take the next pids.
        scenes = None
        if self._scenes:
            patched_tail = bytearray(self._data[self._tail_pos :])
            if self._document_options is not None:
                _patch_style_items(patched_tail, doc.saved_style_items_tail_rel, self._document_options, doc)
                _patch_style_items(patched_tail, doc.working_style_items_tail_rel, self._document_options, doc)
            scenes = self._write_scenes(self._scaffold_next_slot + total_tail_shift,
                                        self._next_pid(), bytes(patched_tail))

        out = bytearray()

        # Prefix up to material_count_pos: overwrites material_count in place.
        prefix = bytearray(self._data[: doc.material_count_pos])
        if self._model_guid is not None:
            guid_off = doc.model_guid_offset
            prefix[guid_off : guid_off + 16] = self._model_guid
        if self._document_options is not None:
            _patch_document_prefix(prefix, self._document_options, doc)
        # The model's 64-bit next-persistent-ID counter: the next unused pid
        # after every section has allocated its entities.
        next_pid = scenes.next_pid if scenes else self._next_pid()
        struct.pack_into("<Q", prefix, doc.pid_counter_offset, next_pid)
        out += prefix
        out += _u32(self._material_count)
        out += self._material_writer.buf

        # material_insert_pos -> layer_insert_pos: Layer0 (and any other
        # already-existing layers) plus the layer_count field, unmodified
        # except for that count.
        middle1 = bytearray(self._data[self._material_insert_pos : self._layer_insert_pos])
        layer_count_rel = self._layer_count_pos - self._material_insert_pos
        struct.pack_into("<I", middle1, layer_count_rel, self._orig_layer_count + self._layer_count)
        out += middle1
        if self._layer_writer is not None:
            out += self._layer_writer.buf

        # layer_insert_pos -> def_count_pos: just the active-layer anchor,
        # which needs +material_shift (never +layer_shift - Layer0 itself
        # never moves just because more layers are appended after it).
        middle2a = bytearray(self._data[self._layer_insert_pos : self._def_count_pos])
        if material_shift:
            _shift_ref(middle2a, doc.active_layer_ref_pos - doc.layer_insert_pos, material_shift)
        out += middle2a

        out += _u32(self._orig_def_count + self._definition_count)
        if self._definition_writer is not None:
            out += self._definition_writer.buf

        # def_count_pos+4 -> root_count_pos: any already-existing
        # definitions (none in the blank document), unmodified.
        out += self._data[self._def_count_pos + 4 : self._root_count_pos]

        out += _u32(new_root_count)
        out += self._data[self._root_count_pos + 4 : self._tail_pos]
        out += self._geometry_writer.buf

        tail = bytearray(self._data[self._tail_pos :])
        if self._document_options is not None:
            _patch_style_items(tail, doc.saved_style_items_tail_rel, self._document_options, doc)
            _patch_style_items(tail, doc.working_style_items_tail_rel, self._document_options, doc)
        # A ref-shift that widens to the 6-byte escape form (see _shift_ref)
        # grows the tail buffer at that point, pushing every later position
        # forward - so every reference is shifted in ascending original-offset
        # order, tracking that growth.
        tail_refs = sorted(doc.tail_ref_positions)
        shifts = dict.fromkeys(tail_refs, total_tail_shift)
        if scenes:
            for pos in doc.font_tail_refs:
                shifts[pos] += scenes.slots_used
            scaffold_style = struct.unpack_from("<H", self._data, self._tail_pos + doc.style_tail_refs[0])[0]
            scaffold_class = (
                struct.unpack_from("<H", self._data, self._tail_pos + doc.style_tail_refs[1])[0] & 0x7FFF
            )
            shifts[doc.style_tail_refs[0]] = scenes.style_slot - scaffold_style
            shifts[doc.style_tail_refs[1]] = scenes.style_class_slot - scaffold_class
        growth = 0
        style_start = style_end = 0
        for pos in tail_refs:
            here = pos + growth
            if pos == doc.style_tail_refs[0]:
                style_end = here
            growth += _shift_ref(tail, here, shifts[pos])
            if pos < doc.style_object_tail_rel:
                style_start = doc.style_object_tail_rel + growth
        if scenes:
            # Later offsets first, so the earlier ones stay valid: the style
            # manager's list keeps only a back-ref to the moved style object,
            # then the scene list goes in, with its count and the selected
            # scene (the first) replacing the scaffold's 0 and null ref.
            if not (doc.page_list_tail_rel < style_start < style_end
                    and tail[style_start : style_start + 2] == b"\xff\xff"):
                raise SkpWriteError("scaffold style object not where expected")
            tail[style_start:style_end] = _backref_bytes(scenes.style_slot)
            count_pos = doc.page_list_tail_rel + 4
            if tail[count_pos : count_pos + 6] != bytes(6):
                raise SkpWriteError("scaffold scene list is not empty where expected")
            struct.pack_into("<I", tail, count_pos, len(self._scenes))
            tail[count_pos + 4 : count_pos + 6] = scenes.data + _backref_bytes(scenes.first_scene_slot)
        out += tail
        return bytes(out)

    def save(self, path: str) -> None:
        """Write the finished file to ``path``."""
        with open(path, "wb") as f:
            f.write(self.to_bytes())


def create(
    *,
    attributes: Optional[Dict[str, object]] = None,
    attribute_dict_name: str = "attributes",
    attribute_dicts: Sequence[Tuple[str, Dict[str, object]]] = (),
) -> SkpBuilder:
    """Start building a new legacy-format (v17) ``.skp`` file from scratch.

    >>> builder = create()
    >>> red = builder.add_material("Red", (255, 0, 0))
    >>> roof = builder.add_layer("Roof")
    >>> builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], material=red, layer=roof)
    >>> builder.save("output.skp")

    See the :mod:`openskp.create` module docstring for the current scope
    and limitations (no inline-declared nested groups; inches only).
    """
    resolved = _resolve_attribute_dicts(attributes, attribute_dict_name, attribute_dicts)
    if resolved:
        validator = _ArchiveWriter(next_slot=1, class_slot={})
        for _dn, entries in resolved:
            validator._validate_attribute_entries(entries)
        defaults = ClassicDefaults(model_attribute_dicts=encode_classic_attr_dicts(resolved))
        return SkpBuilder(_doc=build_blank_v17(defaults))
    return SkpBuilder()
