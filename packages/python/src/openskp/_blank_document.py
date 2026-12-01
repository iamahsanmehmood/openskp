"""Construct an empty classic-format (SketchUp 2017, v17) ``.skp`` document in code.

Every record of the empty MFC ``CArchive`` document is written field by field
through named builder methods and named OpenSKP defaults — no bundled binary
file, hex blob, or SDK-written template is read or embedded. As each section is
emitted, the builder tracks the 1-based MFC store-map slots and byte offsets
that :mod:`openskp.create` splices into or patches when writing geometry,
materials, layers, component definitions, scenes, and document options.

When :mod:`openskp.edit` opens an existing classic ``.skp`` file,
:func:`extract_classic_defaults` reads that file's units, start camera,
``Layer0`` colour and visibility, geo-location and shadow settings, annotation
fonts, and style settings so :func:`build_blank_v17` preserves the opened
file's own defaults instead of substituting OpenSKP's.
"""
from __future__ import annotations

import dataclasses
import math
import re
import struct
import uuid
from typing import Dict, List, Optional, Sequence, Tuple

Point3 = Tuple[float, float, float]
Rgba4 = Tuple[int, int, int, int]

# MFC CArchive UTF-16LE string prefix marker.
_UTF16_STRING_MARKER = b"\xff\xfe\xff"

# CAttributeNamed value-type tags used in OptionsManager providers and ModelProperties.
_ATTR_INT32 = 0x04
_ATTR_DOUBLE = 0x06
_ATTR_BOOL = 0x07

# CSkpStyle typed-property value tags.
_STYLE_BOOL = 1
_STYLE_UINT32 = 4
_STYLE_FLOAT32 = 6
_STYLE_FLOAT64 = 7

# File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
_FILE_MAGIC_TEXT = "SketchUp Model"
_VERSION_STRING_V17 = "{17.0.1}"
_DEFAULT_MODEL_GUID = "76774bbc-1cde-5fba-b9ba-6914fe7e4bda"
_DEFAULT_SAVE_TIMESTAMP_UNIX = 946684800  # 2000-01-01T00:00:00Z (time_t)
_UTF16LE_CODEPAGE = 1200  # Windows UTF-16LE code page (0x04B0)
_INITIAL_NEXT_PERSISTENT_ID = 6

# Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
_SAVED_STYLE_PID = 1
_DIM_STYLE_FONT_PID = 2
_TEXT_STYLE_FONT_PID = 3
_LAYER0_PID = 4
_LAYER0_MATERIAL_PID = 5

# Saved and working CSkpStyle GUIDs (deterministic OpenSKP UUIDv5 under OID namespace).
_DEFAULT_SAVED_STYLE_GUID = "d2957f00-13db-5621-8993-cee60bbb9f03"
_DEFAULT_WORKING_STYLE_GUID = "9cc8082f-1730-5af9-a42a-02571a0803bb"
_DEFAULT_STYLE_NAME = "OpenSKP Default"
_DEFAULT_STYLE_DESCRIPTION = "Plain white background with neutral front and back face shading."

# OpenSKP start camera rule:
#   - target at world origin (0, 0, 0);
#   - eye at (90, -120, 80) inches in the front-right-top (+X, -Y, +Z) octant:
#     horizontal distance hypot(90, -120) = 150 in (3-4-5 right triangle * 30),
#     eye-to-origin distance hypot(150, 80) = 170 in (8-15-17 right triangle * 10);
#   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17),
#     giving exact rational unit vector (-24/85, 32/85, 15/17);
#   - 35 deg vertical field of view in 3D perspective, 150 in parallel height,
#     near/far clip planes at 1 in and 2000 in.
_DEFAULT_CAMERA_EYE: Point3 = (90.0, -120.0, 80.0)
_DEFAULT_CAMERA_TARGET: Point3 = (0.0, 0.0, 0.0)
_DEFAULT_CAMERA_UP: Point3 = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0)
_DEFAULT_CAMERA_CLIP_NEAR = 1.0
_DEFAULT_CAMERA_CLIP_FAR = 2000.0
_DEFAULT_CAMERA_PERSPECTIVE = True
_DEFAULT_CAMERA_FOV = 35.0
_DEFAULT_CAMERA_ORTHO_HEIGHT = 150.0

# Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
_DEFAULT_SHADOW_TIME_UNIX = 1742479200  # 2025-03-20T14:00:00Z
_DEFAULT_CITY = ""
_DEFAULT_COUNTRY = ""
_DEFAULT_LONGITUDE = 0.0
_DEFAULT_LATITUDE = 0.0
_DEFAULT_TZ_OFFSET = 0.0
_DEFAULT_SHADOW_LIGHT = 75
_DEFAULT_SHADOW_DARK = 35

# Cross-platform annotation font available on both Windows and macOS.
_DEFAULT_FONT_NAME = "Verdana"
_DEFAULT_FONT_POINT_SIZE = 10

# Plain OpenSKP style and default layer colours (RGBA).
_DEFAULT_BACKGROUND_COLOR: Rgba4 = (255, 255, 255, 255)
_DEFAULT_FOREGROUND_COLOR: Rgba4 = (0, 0, 0, 255)
_DEFAULT_FACE_FRONT_COLOR: Rgba4 = (242, 242, 242, 255)
_DEFAULT_FACE_BACK_COLOR: Rgba4 = (148, 166, 184, 255)
_DEFAULT_SKY_COLOR: Rgba4 = (220, 232, 244, 255)
_DEFAULT_GROUND_COLOR: Rgba4 = (210, 208, 202, 255)
_DEFAULT_HORIZON_COLOR: Rgba4 = (255, 255, 255, 0)
_DEFAULT_HIGHLIGHT_COLOR: Rgba4 = (0, 120, 215, 255)
_DEFAULT_LOCKED_COLOR: Rgba4 = (200, 40, 40, 255)
_DEFAULT_CONSTRUCTION_COLOR: Rgba4 = (112, 112, 112, 255)
_DEFAULT_SECTION_ACTIVE_COLOR: Rgba4 = (80, 120, 160, 255)
_DEFAULT_SECTION_INACTIVE_COLOR: Rgba4 = (176, 176, 176, 255)
_DEFAULT_SECTION_CUT_COLOR: Rgba4 = (32, 32, 32, 255)
_DEFAULT_SECTION_FILL_COLOR: Rgba4 = (48, 48, 48, 255)
_DEFAULT_LAYER0_COLOR: Rgba4 = (120, 120, 120, 255)
_DEFAULT_CREASE_ANGLE_RAD = 0.2617993877991494  # 15 deg = pi / 12 rad

# SketchUp 2017 CVersionMap schema table (alphabetical class name -> schema version).
_VERSION_MAP_V17: Tuple[Tuple[str, int], ...] = (
    ("CArcCurve", 3),
    ("CAttribute", 0),
    ("CAttributeContainer", 0),
    ("CAttributeNamed", 1),
    ("CBackgroundImage", 10),
    ("CCamera", 5),
    ("CComponent", 11),
    ("CComponentBehavior", 5),
    ("CComponentDefinition", 10),
    ("CComponentInstance", 5),
    ("CConstructionGeometry", 0),
    ("CConstructionLine", 1),
    ("CConstructionPoint", 0),
    ("CCurve", 4),
    ("CDefinitionList", 0),
    ("CDib", 3),
    ("CDimension", 1),
    ("CDimensionLinear", 6),
    ("CDimensionRadial", 2),
    ("CDimensionStyle", 4),
    ("CDrawingElement", 9),
    ("CEdge", 2),
    ("CEdgeUse", 1),
    ("CEntity", 5),
    ("CFace", 3),
    ("CFaceTextureCoords", 4),
    ("CFontManager", 0),
    ("CGroup", 1),
    ("CImage", 1),
    ("CLayer", 2),
    ("CLayerManager", 4),
    ("CLoop", 1),
    ("CMaterial", 12),
    ("CMaterialManager", 4),
    ("CPageList", 1),
    ("CPolyline3d", 0),
    ("CRelationship", 0),
    ("CRelationshipMap", 0),
    ("CRenderingOptions", 36),
    ("CSchemaFile", 1),
    ("CSchemaFilterFile", 0),
    ("CSchemaZipFile", 1),
    ("CSectionPlane", 2),
    ("CShadowInfo", 7),
    ("CSkFont", 1),
    ("CSketchCS", 0),
    ("CSketchUpModel", 26),
    ("CSketchUpPage", 1),
    ("CSkpStyle", 1),
    ("CSkpStyleManager", 2),
    ("CText", 9),
    ("CTextStyle", 5),
    ("CTexture", 6),
    ("CThumbnail", 1),
    ("CVertex", 0),
    ("CViewPage", 12),
    ("CWatermark", 1),
    ("CWatermarkManager", 2),
)
_VERSION_MAP_SENTINEL = "End-Of-Version-Map"


def _pack_abgr(r: int, g: int, b: int, a: int = 255) -> int:
    """Pack an ``(r, g, b, a)`` colour into a little-endian ``uint32`` word
    whose in-memory bytes are ``[r, g, b, a]`` (SketchUp's ``COLORREF``/ABGR word)."""
    return (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16) | ((a & 0xFF) << 24)


def _unpack_abgr(word: int) -> Rgba4:
    u = int(word) & 0xFFFFFFFF
    return (u & 0xFF, (u >> 8) & 0xFF, (u >> 16) & 0xFF, (u >> 24) & 0xFF)


def _encode_utf16_str(text: str) -> bytes:
    """Encode ``text`` with SketchUp's ``FF FE FF`` UTF-16LE string framing."""
    raw = text.encode("utf-16-le")
    code_units = len(raw) // 2
    if code_units < 0xFF:
        return _UTF16_STRING_MARKER + struct.pack("<B", code_units) + raw
    if code_units < 0xFFFF:
        return _UTF16_STRING_MARKER + b"\xff" + struct.pack("<H", code_units) + raw
    return _UTF16_STRING_MARKER + b"\xff\xff\xff" + struct.pack("<I", code_units) + raw


def pack_skfont_body(
    face_name: str = _DEFAULT_FONT_NAME,
    point_size: int = _DEFAULT_FONT_POINT_SIZE,
    flags: int = 0,
    use_world_size: bool = False,
    world_size: float = 1.0,
) -> bytes:
    """Serialize the body of an inline ``CSkFont`` (schema 1, ``pid = 0``) after its MFC tag."""
    return (
        b"\x00\x00\x00"
        + _encode_utf16_str(face_name)
        + struct.pack(
            "<HIBd",
            flags & 0xFFFF,
            point_size & 0xFFFFFFFF,
            1 if use_world_size else 0,
            float(world_size),
        )
    )


def pack_camera_body(
    *,
    eye: Point3,
    target: Point3,
    up: Point3,
    clip_near: float = _DEFAULT_CAMERA_CLIP_NEAR,
    clip_far: float = _DEFAULT_CAMERA_CLIP_FAR,
    perspective: bool = _DEFAULT_CAMERA_PERSPECTIVE,
    fov: float = _DEFAULT_CAMERA_FOV,
    ortho_height: float = _DEFAULT_CAMERA_ORTHO_HEIGHT,
    window_params: Point3 = (0.0, 0.0, 0.0),
    aspect_ratio: float = 0.0,
    fov_is_height: bool = True,
    camera_flag: int = 0,
    description: str = "",
    image_width: float = 0.0,
    is_2d: bool = False,
    scale_2d: float = 1.0,
    center_2d: Tuple[float, float] = (0.0, 0.0),
) -> bytes:
    """Serialize the body of a ``CCamera`` (schema 5) object after its MFC tag.

    With an empty ``description`` string this body is 176 bytes.
    """
    out = bytearray()
    out += struct.pack("<3d", *eye)
    out += struct.pack("<3d", *target)
    out += struct.pack("<3d", *up)
    out += struct.pack("<2d", clip_near, clip_far)
    out += struct.pack("<B", 1 if perspective else 0)
    out += struct.pack("<2d", fov, ortho_height)
    out += struct.pack("<3d", *window_params)
    out += struct.pack("<d", aspect_ratio)
    out += struct.pack("<BB", 1 if fov_is_height else 0, camera_flag)
    out += _encode_utf16_str(description)
    out += struct.pack("<d", image_width)
    out += struct.pack("<B", 1 if is_2d else 0)
    out += struct.pack("<d", scale_2d)
    out += struct.pack("<2d", *center_2d)
    return bytes(out)


# Default 56-entry CSkpStyle property table: (key_id, value_kind, value).
# value_kind is None when the property carries 0 typed values (key 5001: watermark list).
_DEFAULT_STYLE_PROPERTIES: Tuple[Tuple[int, Optional[int], float], ...] = (
    (1000, _STYLE_UINT32, 1),                                      # EdgeDisplayMode: show edges
    (1001, _STYLE_UINT32, 0),                                      # EdgeType: standard strokes
    (1002, _STYLE_UINT32, 1),                                      # EdgeColorMode: all same
    (1004, _STYLE_BOOL, 0),                                        # ExtendLines: false
    (1005, _STYLE_UINT32, 4),                                      # LineExtension: 4 px
    (1006, _STYLE_BOOL, 1),                                        # DrawSilhouettes (Profiles): true
    (1007, _STYLE_UINT32, 2),                                      # SilhouetteWidth: 2 px
    (1008, _STYLE_BOOL, 0),                                        # DrawDepthQue: false
    (1009, _STYLE_UINT32, 3),                                      # DepthQueWidth: 3 px
    (1010, _STYLE_BOOL, 0),                                        # DrawLineEnds (Endpoints): false
    (1011, _STYLE_UINT32, 4),                                      # LineEndWidth: 4 px
    (1012, _STYLE_BOOL, 0),                                        # JitterEdges: false
    (1014, _STYLE_UINT32, _pack_abgr(*_DEFAULT_FOREGROUND_COLOR)), # ForegroundColor: black
    (1015, _STYLE_BOOL, 0),                                        # DrawBackEdges: false
    (1016, _STYLE_BOOL, 1),                                        # Edge halo / stroke flag: true
    (2001, _STYLE_UINT32, 2),                                      # RenderMode: ShadedWithTextures
    (2002, _STYLE_UINT32, _pack_abgr(*_DEFAULT_FACE_FRONT_COLOR)), # FaceFrontColor: neutral light grey
    (2003, _STYLE_UINT32, _pack_abgr(*_DEFAULT_FACE_BACK_COLOR)),  # FaceBackColor: slate blue-grey
    (2004, _STYLE_BOOL, 0),                                        # ModelTransparency (X-ray): false
    (2005, _STYLE_BOOL, 1),                                        # MaterialTransparency: true
    (2006, _STYLE_UINT32, 0),                                      # TransparencySort: faster (0)
    (2007, _STYLE_BOOL, 1),                                        # Texture: true
    (2008, _STYLE_FLOAT64, 0.5),                                   # X-ray transparency factor: 0.5
    (4000, _STYLE_UINT32, _pack_abgr(*_DEFAULT_BACKGROUND_COLOR)), # BackgroundColor: white
    (4001, _STYLE_UINT32, _pack_abgr(*_DEFAULT_SKY_COLOR)),        # SkyColor
    (4002, _STYLE_BOOL, 0),                                        # DrawHorizon (Sky): false
    (4003, _STYLE_UINT32, _pack_abgr(*_DEFAULT_GROUND_COLOR)),     # GroundColor
    (4004, _STYLE_BOOL, 0),                                        # DrawGround: false
    (4005, _STYLE_UINT32, 50),                                     # GroundTransparency: 50
    (4006, _STYLE_BOOL, 1),                                        # DrawUnderground: true
    (4007, _STYLE_UINT32, _pack_abgr(*_DEFAULT_HORIZON_COLOR)),    # HorizonColor: transparent white
    (5000, _STYLE_BOOL, 0),                                        # DisplayWatermarks: false
    (5001, None, 0),                                               # Watermarks list: empty (count = 0)
    (7000, _STYLE_UINT32, _pack_abgr(*_DEFAULT_HIGHLIGHT_COLOR)),  # HighlightColor
    (7001, _STYLE_UINT32, _pack_abgr(*_DEFAULT_LOCKED_COLOR)),     # LockedColor
    (7002, _STYLE_UINT32, _pack_abgr(*_DEFAULT_CONSTRUCTION_COLOR)),   # ConstructionColor
    (7003, _STYLE_UINT32, _pack_abgr(*_DEFAULT_SECTION_ACTIVE_COLOR)), # SectionActiveColor
    (7004, _STYLE_UINT32, _pack_abgr(*_DEFAULT_SECTION_INACTIVE_COLOR)),  # SectionInactiveColor
    (7005, _STYLE_UINT32, _pack_abgr(*_DEFAULT_SECTION_CUT_COLOR)),    # SectionDefaultCutColor
    (7008, _STYLE_BOOL, 1),                                        # DisplaySketchAxes: true
    (7010, _STYLE_BOOL, 0),                                        # DrawHidden: false
    (7011, _STYLE_BOOL, 0),                                        # DisplayColorByLayer: false
    (7012, _STYLE_BOOL, 0),                                        # HideConstructionGeometry: false
    (7013, _STYLE_UINT32, 3),                                      # SectionDisplayMode: planes (1) | cuts (2)
    (7014, _STYLE_UINT32, 3),                                      # SectionCutWidth: 3 px
    (7015, _STYLE_BOOL, 0),                                        # SectionCutFilled: false
    (7016, _STYLE_UINT32, _pack_abgr(*_DEFAULT_SECTION_FILL_COLOR)),   # SectionDefaultFillColor
    (7017, _STYLE_BOOL, 0),                                        # DrawHiddenGeometry: false
    (7018, _STYLE_BOOL, 0),                                        # DrawHiddenObjects: false
    (8000, _STYLE_BOOL, 1),                                        # Match Photo background image: true
    (8001, _STYLE_FLOAT64, 1.0),                                   # Match Photo background opacity: 1.0
    (8002, _STYLE_BOOL, 0),                                        # Match Photo foreground photo: false
    (8003, _STYLE_FLOAT64, 0.5),                                   # Match Photo foreground opacity: 0.5
    (8100, _STYLE_BOOL, 0),                                        # AmbientOcclusion: false
    (8102, _STYLE_FLOAT32, 10.0),                                  # AmbientOcclusionDistance: 10.0
    (8103, _STYLE_FLOAT32, 0.0),                                   # AmbientOcclusionIntensity: 0.0
)


@dataclasses.dataclass
class ClassicDefaults:
    """Document-level settings extracted from an opened classic ``.skp`` file
    so :func:`openskp.edit.open_existing` preserves the source file's defaults."""

    model_guid: str = _DEFAULT_MODEL_GUID
    has_model_guid: bool = False
    save_timestamp: int = _DEFAULT_SAVE_TIMESTAMP_UNIX
    no_scale_mask: int = 0
    model_description: str = ""

    # PageOptions & SlideshowOptions
    show_transition: bool = True
    transition_time: float = 1.0
    loop_slideshow: bool = True
    slide_time: float = 2.0

    # UnitsOptions
    length_precision: int = 3
    length_format: int = 0
    length_unit: int = 0
    length_snap_enabled: bool = False
    length_snap_length: float = 0.1
    angle_precision: int = 1
    angle_snap_enabled: bool = True
    snap_angle: float = 15.0
    suppress_units_display: bool = False
    force_inch_display: bool = False
    area_unit: int = 0
    volume_unit: int = 0
    area_precision: int = 3
    volume_precision: int = 3

    # Start CCamera
    camera_eye: Point3 = _DEFAULT_CAMERA_EYE
    camera_target: Point3 = _DEFAULT_CAMERA_TARGET
    camera_up: Point3 = _DEFAULT_CAMERA_UP
    camera_clip_near: float = _DEFAULT_CAMERA_CLIP_NEAR
    camera_clip_far: float = _DEFAULT_CAMERA_CLIP_FAR
    camera_perspective: bool = _DEFAULT_CAMERA_PERSPECTIVE
    camera_fov: float = _DEFAULT_CAMERA_FOV
    camera_ortho_height: float = _DEFAULT_CAMERA_ORTHO_HEIGHT
    camera_window_params: Point3 = (0.0, 0.0, 0.0)
    camera_aspect_ratio: float = 0.0
    camera_fov_is_height: bool = True
    camera_flag: int = 0
    camera_description: str = ""
    camera_image_width: float = 0.0
    camera_is_2d: bool = False
    camera_scale_2d: float = 1.0
    camera_center_2d: Tuple[float, float] = (0.0, 0.0)

    # Layer0
    layer0_color: Rgba4 = _DEFAULT_LAYER0_COLOR
    layer0_hidden: bool = False

    # CShadowInfo
    shadow_time: int = _DEFAULT_SHADOW_TIME_UNIX
    daylight_savings: bool = False
    city: str = _DEFAULT_CITY
    country: str = _DEFAULT_COUNTRY
    longitude: float = _DEFAULT_LONGITUDE
    latitude: float = _DEFAULT_LATITUDE
    tz_offset: float = _DEFAULT_TZ_OFFSET
    north_angle: float = 0.0
    north_dir_x: float = 1.0
    north_dir_y: float = 0.0
    display_north: bool = False
    display_on_all_faces: bool = True
    display_on_ground_plane: bool = True
    edges_cast_shadows: bool = False
    shadow_light: int = _DEFAULT_SHADOW_LIGHT
    shadow_dark: int = _DEFAULT_SHADOW_DARK
    use_sun_for_all_shading: bool = False

    # CDimensionStyle & CTextStyle fonts
    dim_font_name: str = _DEFAULT_FONT_NAME
    dim_font_flags: int = 0
    dim_font_point_size: int = _DEFAULT_FONT_POINT_SIZE
    dim_font_use_world_size: bool = False
    dim_font_world_size: float = 1.0
    text_font_name: str = _DEFAULT_FONT_NAME
    text_font_flags: int = 0
    text_font_point_size: int = _DEFAULT_FONT_POINT_SIZE
    text_font_use_world_size: bool = False
    text_font_world_size: float = 1.0

    # CSkpStyleManager (saved + working styles)
    saved_style_guid: str = _DEFAULT_SAVED_STYLE_GUID
    saved_style_name: str = _DEFAULT_STYLE_NAME
    saved_style_description: str = _DEFAULT_STYLE_DESCRIPTION
    saved_style_items: Dict[int, float] = dataclasses.field(default_factory=dict)
    working_style_guid: str = _DEFAULT_WORKING_STYLE_GUID
    working_style_name: str = _DEFAULT_STYLE_NAME
    working_style_description: str = _DEFAULT_STYLE_DESCRIPTION
    working_style_items: Dict[int, float] = dataclasses.field(default_factory=dict)
    active_style_changed: bool = False


@dataclasses.dataclass(frozen=True)
class BlankDocument:
    """Serialized empty v17 ``.skp`` document together with every named splice
    position, field offset, length, and MFC store-map slot :mod:`openskp.create`
    needs."""

    data: bytes
    model_guid_offset: int
    pid_counter_offset: int
    next_pid: int
    unit_option_offsets: Dict[str, int]
    attr_container_slot: int
    attribute_named_slot: int
    ccamera_slot: int
    camera_body_offset: int
    camera_body_len: int
    rendering_options_offset: int
    rendering_options_len: int
    rendering_option_fields: Tuple[Tuple[int, int, bool], ...]
    material_count_pos: int
    material_insert_pos: int
    material_base_slot: int
    layer_count_pos: int
    orig_layer_count: int
    layer_insert_pos: int
    layer_writer_base_slot: int
    active_layer_ref_pos: int
    def_count_pos: int
    orig_def_count: int
    root_count_pos: int
    orig_root_count: int
    tail_pos: int
    scaffold_next_slot: int
    scaffold_class_slot: Dict[str, int]
    shadow_info_tail_rel: int
    shadow_info_len: int
    page_list_tail_rel: int
    font_tail_refs: Tuple[int, ...]
    style_object_tail_rel: int
    style_tail_refs: Tuple[int, int]
    tail_ref_positions: Tuple[int, ...]
    saved_style_guid_tail_rel: int
    working_style_guid_tail_rel: int
    saved_style_items_tail_rel: int
    working_style_items_tail_rel: int
    style_item_count: int
    dim_font_name: str = _DEFAULT_FONT_NAME
    dim_font_flags: int = 0
    dim_font_point_size: int = _DEFAULT_FONT_POINT_SIZE
    dim_font_use_world_size: bool = False
    dim_font_world_size: float = 1.0


class _BlankArchiveBuilder:
    """Sequential writer for the empty classic MFC ``CArchive`` document."""

    def __init__(self, defaults: ClassicDefaults) -> None:
        self.d = defaults
        self.buf = bytearray()
        self.next_slot = 1
        self.class_slot: Dict[str, int] = {}

    def _u8(self, value: int) -> None:
        self.buf.append(value & 0xFF)

    def _u16(self, value: int) -> None:
        self.buf += struct.pack("<H", value & 0xFFFF)

    def _u32(self, value: int) -> None:
        self.buf += struct.pack("<I", value & 0xFFFFFFFF)

    def _i32(self, value: int) -> None:
        self.buf += struct.pack("<i", value)

    def _u64(self, value: int) -> None:
        self.buf += struct.pack("<Q", value)

    def _f32(self, value: float) -> None:
        self.buf += struct.pack("<f", value)

    def _f64(self, value: float) -> None:
        self.buf += struct.pack("<d", value)

    def _rgba(self, r: int, g: int, b: int, a: int = 255) -> None:
        self.buf += bytes((r & 0xFF, g & 0xFF, b & 0xFF, a & 0xFF))

    def _uuid(self, canonical_guid: str) -> None:
        self.buf += uuid.UUID(canonical_guid).bytes_le

    def _str(self, text: str) -> None:
        self.buf += _encode_utf16_str(text)

    def _zeros(self, count: int) -> None:
        self.buf += bytes(count)

    def _alloc_slot(self) -> int:
        slot = self.next_slot
        self.next_slot += 1
        return slot

    def _null_ref(self) -> None:
        self._u16(0)

    def _backref(self, slot: int) -> None:
        self._u16(slot)

    def _new_object(self, class_name: str, schema: int) -> int:
        """Emit an MFC new-class declaration on first use or a short ``0x8000|slot``
        class-reference thereafter, and return the allocated object slot."""
        if class_name not in self.class_slot:
            self._u16(0xFFFF)
            self._u16(schema)
            self._u16(len(class_name))
            self.buf += class_name.encode("ascii")
            self.class_slot[class_name] = self._alloc_slot()
            return self._alloc_slot()
        cslot = self.class_slot[class_name]
        self._u16(0x8000 | cslot)
        return self._alloc_slot()

    def _encode_pid(self, pid: int) -> None:
        mask = 0
        payload = bytearray()
        for bit in range(8):
            byte_val = (pid >> (8 * bit)) & 0xFF
            if byte_val:
                mask |= 1 << bit
                payload.append(byte_val)
        self._u8(mask)
        self.buf += payload

    def _entity_preamble(self, pid: int = 0) -> None:
        """Write a ``CEntity`` preamble with a null ``CAttributeContainer`` ref."""
        self._null_ref()
        self._encode_pid(pid)

    def _write_attr_entry(self, key: str, tag: int, value: object) -> int:
        """Write one ``(key, type_tag, value)`` option/attribute entry and return
        the byte offset of ``value``."""
        self._str(key)
        self._u8(tag)
        val_offset = len(self.buf)
        if tag == _ATTR_BOOL:
            self._u8(1 if value else 0)
        elif tag == _ATTR_INT32:
            self._i32(int(value))  # type: ignore[arg-type]
        elif tag == _ATTR_DOUBLE:
            self._f64(float(value))  # type: ignore[arg-type]
        else:
            raise ValueError(f"unsupported attribute tag {tag:#x}")
        return val_offset

    # ── document sections ────────────────────────────────────────────────────

    def write_file_header(self) -> int:
        self._str(_FILE_MAGIC_TEXT)
        self._str(_VERSION_STRING_V17)
        model_guid_offset = len(self.buf)
        self._uuid(self.d.model_guid)
        self._str("")  # saved file path string (empty in a fresh document)
        self._u32(self.d.save_timestamp)
        return model_guid_offset

    def write_version_map(self) -> None:
        self._new_object("CVersionMap", schema=0)
        for cls_name, schema_ver in _VERSION_MAP_V17:
            self._str(cls_name)
            self._u32(schema_ver)
        self._str(_VERSION_MAP_SENTINEL)

    def write_model_preamble(self) -> int:
        self._u32(0)                 # model header word 0
        self._u32(1)                 # model header format flag (1 in v17+)
        self._u32(_UTF16LE_CODEPAGE)
        self._u32(0)                 # preview thumbnail status (0 = none)
        pid_counter_offset = len(self.buf)
        self._u64(_INITIAL_NEXT_PERSISTENT_ID)
        self._null_ref()             # null model preview CDib pointer
        self._u32(1)                 # post-thumbnail model flag
        self._zeros(7)               # reserved pre-behavior model header bytes (all 0)
        self._u32(self.d.no_scale_mask)
        self._str(self.d.model_description)
        self._u32(3)                 # options-manager format version
        return pid_counter_offset

    def write_options_providers(self) -> Dict[str, int]:
        d = self.d
        self._u32(4)  # four named SUOptionsProvider tables follow

        # 1. NamedOptions (empty)
        self._str("NamedOptions")
        self._str("")

        # 2. PageOptions
        self._str("PageOptions")
        self._write_attr_entry("ShowTransition", _ATTR_BOOL, d.show_transition)
        self._write_attr_entry("TransitionTime", _ATTR_DOUBLE, d.transition_time)
        self._str("")

        # 3. SlideshowOptions
        self._str("SlideshowOptions")
        self._write_attr_entry("LoopSlideshow", _ATTR_BOOL, d.loop_slideshow)
        self._write_attr_entry("SlideTime", _ATTR_DOUBLE, d.slide_time)
        self._str("")

        # 4. UnitsOptions
        self._str("UnitsOptions")
        unit_offsets: Dict[str, int] = {}
        unit_offsets["LengthPrecision"] = self._write_attr_entry(
            "LengthPrecision", _ATTR_INT32, d.length_precision
        )
        unit_offsets["LengthFormat"] = self._write_attr_entry(
            "LengthFormat", _ATTR_INT32, d.length_format
        )
        unit_offsets["LengthUnit"] = self._write_attr_entry(
            "LengthUnit", _ATTR_INT32, d.length_unit
        )
        self._write_attr_entry("LengthSnapEnabled", _ATTR_BOOL, d.length_snap_enabled)
        self._write_attr_entry("LengthSnapLength", _ATTR_DOUBLE, d.length_snap_length)
        self._write_attr_entry("AnglePrecision", _ATTR_INT32, d.angle_precision)
        self._write_attr_entry("AngleSnapEnabled", _ATTR_BOOL, d.angle_snap_enabled)
        self._write_attr_entry("SnapAngle", _ATTR_DOUBLE, d.snap_angle)
        self._write_attr_entry("SuppressUnitsDisplay", _ATTR_BOOL, d.suppress_units_display)
        self._write_attr_entry("ForceInchDisplay", _ATTR_BOOL, d.force_inch_display)
        unit_offsets["AreaUnit"] = self._write_attr_entry("AreaUnit", _ATTR_INT32, d.area_unit)
        unit_offsets["VolumeUnit"] = self._write_attr_entry(
            "VolumeUnit", _ATTR_INT32, d.volume_unit
        )
        self._write_attr_entry("AreaPrecision", _ATTR_INT32, d.area_precision)
        self._write_attr_entry("VolumePrecision", _ATTR_INT32, d.volume_precision)
        self._str("")
        return unit_offsets

    def write_model_properties(self) -> None:
        # CAttributeContainer holding one CAttributeNamed("ModelProperties")
        self._new_object("CAttributeContainer", schema=0)
        self._entity_preamble(pid=0)

        self._new_object("CAttributeNamed", schema=1)
        self._entity_preamble(pid=0)
        self._u32(0)  # CAttribute flags
        self._str("ModelProperties")
        self._write_attr_entry("IsClassified", _ATTR_BOOL, False)
        self._write_attr_entry("IsDynamic", _ATTR_BOOL, False)
        self._write_attr_entry("IsLive", _ATTR_BOOL, False)
        self._str("")  # end of CAttributeNamed entries

        self._null_ref()  # end of CAttributeContainer children
        self._zeros(6)    # three null u16 fields before model CCamera

    def write_model_camera(self) -> Tuple[int, int]:
        d = self.d
        self._new_object("CCamera", schema=5)
        body_offset = len(self.buf)
        body = pack_camera_body(
            eye=d.camera_eye,
            target=d.camera_target,
            up=d.camera_up,
            clip_near=d.camera_clip_near,
            clip_far=d.camera_clip_far,
            perspective=d.camera_perspective,
            fov=d.camera_fov,
            ortho_height=d.camera_ortho_height,
            window_params=d.camera_window_params,
            aspect_ratio=d.camera_aspect_ratio,
            fov_is_height=d.camera_fov_is_height,
            camera_flag=d.camera_flag,
            description=d.camera_description,
            image_width=d.camera_image_width,
            is_2d=d.camera_is_2d,
            scale_2d=d.camera_scale_2d,
            center_2d=d.camera_center_2d,
        )
        self.buf += body
        return body_offset, len(body)

    def write_rendering_options(self) -> Tuple[int, int, Tuple[Tuple[int, int, bool], ...]]:
        self._entity_preamble(pid=0)  # CRenderingOptions CEntity preamble
        ro_start = len(self.buf)
        fields: List[Tuple[int, int, bool]] = []
        overrides = self.d.working_style_items

        def style_u8(default_val: int, style_item: Optional[int] = None) -> int:
            if style_item is not None and style_item in overrides:
                return 1 if overrides[style_item] != 0.0 else 0
            return default_val

        def style_u32(default_val: int, style_item: Optional[int] = None) -> int:
            if style_item is not None and style_item in overrides:
                return int(overrides[style_item]) & 0xFFFFFFFF
            return default_val

        def style_f64(default_val: float, style_item: int) -> float:
            if style_item in overrides:
                return float(overrides[style_item])
            return default_val

        def ro_u8(val: int, style_item: Optional[int] = None) -> None:
            if style_item is not None:
                fields.append((style_item, len(self.buf), True))
            self._u8(style_u8(val, style_item))

        def ro_u32(val: int, style_item: Optional[int] = None) -> None:
            if style_item is not None:
                fields.append((style_item, len(self.buf), False))
            self._u32(style_u32(val, style_item))

        def ro_rgba(rgba: Rgba4, style_item: Optional[int] = None) -> None:
            if style_item is not None:
                fields.append((style_item, len(self.buf), False))
                if style_item in overrides:
                    self._rgba(*_unpack_abgr(int(overrides[style_item])))
                    return
            self._rgba(*rgba)

        ro_u32(2, style_item=2001)                                  # RenderMode: ShadedWithTextures
        ro_u8(0, style_item=2004)                                   # ModelTransparency (X-ray)
        ro_u8(1, style_item=2005)                                   # MaterialTransparency
        ro_u8(0, style_item=1012)                                   # JitterEdges
        ro_u32(1, style_item=1000)                                  # EdgeDisplayMode: show edges
        ro_rgba(_DEFAULT_BACKGROUND_COLOR, style_item=4000)         # BackgroundColor
        ro_rgba(_DEFAULT_FOREGROUND_COLOR, style_item=1014)         # ForegroundColor
        ro_rgba(_DEFAULT_HIGHLIGHT_COLOR, style_item=7000)          # HighlightColor
        ro_rgba(_DEFAULT_CONSTRUCTION_COLOR, style_item=7002)       # ConstructionColor
        ro_u8(0)                                                    # DisplayShadows
        ro_u8(0)                                                    # DisplayInstanceAxes
        ro_u8(0, style_item=7011)                                   # DisplayColorByLayer (Color by Tag)
        ro_u8(1, style_item=2007)                                   # Texture
        ro_u32(1, style_item=1002)                                  # EdgeColorMode: all same
        ro_u8(0, style_item=1004)                                   # ExtendLines
        ro_u32(4, style_item=1005)                                  # LineExtension: 4 px
        ro_u8(1, style_item=1006)                                   # DrawSilhouettes (Profiles)
        ro_u32(2, style_item=1007)                                  # SilhouetteWidth: 2 px
        ro_u8(0, style_item=1008)                                   # DrawDepthQue
        ro_u32(3, style_item=1009)                                  # DepthQueWidth: 3 px
        ro_u8(0, style_item=1010)                                   # DrawLineEnds (Endpoints)
        ro_u32(4, style_item=1011)                                  # LineEndWidth: 4 px
        ro_u8(0)                                                    # DrawProfilesOnly
        ro_u8(0, style_item=7010)                                   # DrawHidden
        self._u32(0)                                                # reserved rendering-options word (0)
        ro_rgba(_DEFAULT_FACE_FRONT_COLOR, style_item=2002)         # FaceFrontColor
        ro_rgba(_DEFAULT_FACE_BACK_COLOR, style_item=2003)          # FaceBackColor
        self._f64(0.70)                                             # InactiveFade
        self._f64(0.50)                                             # InstanceFade
        ro_u8(0)                                                    # InactiveHidden
        ro_u8(0)                                                    # InstanceHidden
        ro_u8(0)                                                    # DisplayFog
        ro_rgba(_DEFAULT_BACKGROUND_COLOR)                          # FogColor
        ro_u8(1)                                                    # FogUseBkColor
        self._f64(-1.0)                                             # FogStartDist (-1 = automatic)
        self._f64(-1.0)                                             # FogEndDist (-1 = automatic)
        self._u32(1)                                                # fog / stroke mode constant (1)
        ro_u32(0, style_item=1001)                                  # EdgeType: standard strokes
        ro_u8(1, style_item=7008)                                   # DisplaySketchAxes
        ro_u8(1)                                                    # DisplayText
        ro_u8(1)                                                    # DisplayDims
        ro_u8(0, style_item=7012)                                   # HideConstructionGeometry
        ro_rgba(_DEFAULT_SKY_COLOR, style_item=4001)                # SkyColor
        ro_rgba(_DEFAULT_HORIZON_COLOR, style_item=4007)            # HorizonColor
        ro_rgba(_DEFAULT_GROUND_COLOR, style_item=4003)             # GroundColor
        ro_u8(0, style_item=4002)                                   # DrawHorizon
        ro_u8(0, style_item=4004)                                   # DrawGround
        ro_u8(1, style_item=4006)                                   # DrawUnderground
        ro_u32(50, style_item=4005)                                 # GroundTransparency: 50
        ro_rgba(_DEFAULT_SECTION_ACTIVE_COLOR, style_item=7003)     # SectionActiveColor
        ro_rgba(_DEFAULT_SECTION_INACTIVE_COLOR, style_item=7004)   # SectionInactiveColor
        ro_rgba(_DEFAULT_SECTION_CUT_COLOR, style_item=7005)        # SectionDefaultCutColor
        ro_u32(3, style_item=7014)                                  # SectionCutWidth: 3 px
        self._u32(style_u32(3, style_item=7013))                    # SectionDisplayMode: planes (1) | cuts (2)
        ro_u32(0, style_item=2006)                                  # TransparencySort: faster (0)
        self._u8(style_u8(1, style_item=1016))                      # edge halo flag (style item 1016)
        self._f64(_DEFAULT_CREASE_ANGLE_RAD)                        # 15 deg in radians (crease / halo angle)
        ro_u8(1)                                                    # ShowViewName: true
        ro_rgba(_DEFAULT_LOCKED_COLOR, style_item=7001)             # LockedColor
        ro_u8(0, style_item=5000)                                   # DisplayWatermarks: false
        self._f64(style_f64(0.5, 2008))                             # transparency factor (style item 2008)
        ro_u8(0, style_item=1015)                                   # DrawBackEdges
        self._u8(style_u8(1, style_item=8000))                      # Match Photo background image (item 8000)
        self._f64(style_f64(1.0, 8001))                             # Match Photo background opacity (item 8001)
        self._u8(style_u8(0, style_item=8002))                      # Match Photo foreground photo (item 8002)
        self._f64(style_f64(0.5, 8003))                             # Match Photo foreground opacity (item 8003)

        ro_len = len(self.buf) - ro_start
        fields_sorted = tuple(sorted(fields, key=lambda item: item[0]))
        return ro_start, ro_len, fields_sorted

    def write_component_and_material_manager(self) -> Tuple[int, int, int]:
        self._u32(0)                 # post-rendering-options word 0
        self._u32(1)                 # post-rendering-options word 1
        self._entity_preamble(pid=0)  # CSketchUpModel CEntity preamble (null model attributes)
        self._zeros(3)               # CComponent base header pad (offsets 0..2)
        self._u8(1)                  # CComponent base flag 0
        self._u8(1)                  # CComponent base flag 1
        self._entity_preamble(pid=0)  # CMaterialManager CEntity preamble
        self._zeros(5)               # CMaterialManager header pad
        material_count_pos = len(self.buf)
        self._u32(0)                 # material_count = 0
        material_insert_pos = len(self.buf)
        material_base_slot = self.next_slot
        return material_count_pos, material_insert_pos, material_base_slot

    def write_layer_manager(self) -> Tuple[int, int, int, int, int, Dict[str, int]]:
        self._null_ref()             # active material ref (null = default unpainted)
        self._entity_preamble(pid=0)  # CLayerManager CEntity preamble
        layer_count_pos = len(self.buf)
        orig_layer_count = 1
        self._u32(orig_layer_count)

        # Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
        layer0_slot = self._new_object("CLayer", schema=3)
        middle_class_slot = {"CLayer": self.class_slot["CLayer"]}
        self._entity_preamble(pid=_LAYER0_PID)
        self._str("Layer0")
        self._u8(1 if self.d.layer0_hidden else 0)
        self._u16(0)                 # layer flags = 0
        self._encode_pid(_LAYER0_MATERIAL_PID)
        self._str("Layer_Layer0")
        self._u16(0x0100)            # embedded layer-colour material flag (256)
        self._rgba(*self.d.layer0_color)
        self._str("")                # empty texture path
        self._u32(0)                 # colorize mode = 0
        self._u32(0)                 # colorize flags = 0
        self._f64(0.5)               # default layer material alpha/transparency
        self._u8(0)                  # use_opacity = False
        self._u32(0)                 # layer trailer word = 0

        layer_insert_pos = len(self.buf)
        layer_writer_base_slot = self.next_slot
        active_layer_ref_pos = len(self.buf)
        self._backref(layer0_slot)   # active layer back-ref -> Layer0
        return (
            layer_count_pos,
            orig_layer_count,
            layer_insert_pos,
            layer_writer_base_slot,
            active_layer_ref_pos,
            middle_class_slot,
        )

    def write_definition_and_root_lists(self) -> Tuple[int, int, int, int, int, int]:
        def_count_pos = len(self.buf)
        orig_def_count = 0
        self._u32(orig_def_count)

        root_count_pos = len(self.buf)
        orig_root_count = 0
        self._u32(orig_root_count)

        tail_pos = len(self.buf)
        scaffold_next_slot = self.next_slot
        return (
            def_count_pos,
            orig_def_count,
            root_count_pos,
            orig_root_count,
            tail_pos,
            scaffold_next_slot,
        )

    def write_shadow_info(self, tail_pos: int) -> Tuple[int, int, int]:
        d = self.d
        self._u32(0)                 # root CRelationship list count = 0
        self._u16(0)                 # root component closing word = 0
        self._entity_preamble(pid=0)  # CShadowInfo CEntity preamble

        shadow_start = len(self.buf)
        self._u32(d.shadow_time)
        self._u8(1 if d.daylight_savings else 0)
        self._str(d.city)
        self._str(d.country)
        self._f64(d.longitude)
        self._f64(d.latitude)
        self._f64(d.tz_offset)
        self._f64(d.north_angle)
        self._f64(d.north_dir_x)
        self._f64(d.north_dir_y)
        self._u8(1 if d.display_north else 0)
        self._u8(1 if d.display_on_all_faces else 0)
        self._u8(1 if d.display_on_ground_plane else 0)
        self._u8(1 if d.edges_cast_shadows else 0)
        self._u32(d.shadow_light)
        self._u32(d.shadow_dark)
        shadow_len = len(self.buf) - shadow_start

        page_list_tail_rel = len(self.buf) - tail_pos
        self._u8(1 if d.use_sun_for_all_shading else 0)
        return shadow_start - tail_pos, shadow_len, page_list_tail_rel

    def write_page_list(self) -> None:
        self._entity_preamble(pid=0)  # CPageList CEntity preamble
        self._u32(0)                 # page_count = 0
        self._null_ref()             # selected_page_ref = null

    def write_model_axes(self) -> None:
        self._zeros(3)               # page-list closing bytes (0)
        self._entity_preamble(pid=0)  # CSketchCS CEntity preamble
        self._u8(1)                  # axis flag 0
        self._u8(1)                  # axis flag 1
        self._zeros(5)               # axis header pad
        self._f64(0.0)               # origin.x
        self._f64(0.0)               # origin.y
        self._f64(0.0)               # origin.z
        self._f64(1.0)               # x_axis.x
        self._f64(0.0)               # x_axis.y
        self._f64(0.0)               # x_axis.z
        self._f64(0.0)               # y_axis.x
        self._f64(1.0)               # y_axis.y
        self._f64(0.0)               # y_axis.z
        self._f64(0.0)               # z_axis.x
        self._f64(0.0)               # z_axis.y
        self._f64(1.0)               # z_axis.z
        self._zeros(68)              # empty post-axes model tables before CDimensionStyle

    def _write_skfont(
        self,
        face_name: str,
        point_size: int,
        pid: int,
        flags: int = 0,
        use_world_size: bool = False,
        world_size: float = 1.0,
    ) -> int:
        slot = self._new_object("CSkFont", schema=1)
        self._entity_preamble(pid=pid)
        self._str(face_name)
        self._u16(flags)
        self._u32(point_size)
        self._u8(1 if use_world_size else 0)
        self._f64(world_size)
        return slot

    def write_dimension_style(self) -> int:
        d = self.d
        self._entity_preamble(pid=0)  # CDimensionStyle CEntity preamble
        dim_font_slot = self._write_skfont(
            d.dim_font_name,
            point_size=d.dim_font_point_size,
            pid=_DIM_STYLE_FONT_PID,
            flags=d.dim_font_flags,
            use_world_size=d.dim_font_use_world_size,
            world_size=d.dim_font_world_size,
        )
        self._u8(0)                  # has_3d = False
        self._u8(1)                  # dimension text visibility / placement flag
        self._u32(4)                 # extension_line_offset = 4
        self._u32(8)                 # extension_line_overshoot = 8
        self._u32(1)                 # line_weight = 1
        self._u32(3)                 # arrow_type = 3 (closed arrow)
        self._u32(8)                 # arrow_size = 8
        self._u8(0)                  # highlight_non_associative = False
        self._rgba(*_DEFAULT_LOCKED_COLOR)
        self._u8(1)                  # show_radial_prefix = True
        self._u8(0)                  # hide_out_of_plane = False
        self._f64(0.5)               # hide_out_of_plane_value = 0.5
        self._u8(0)                  # hide_small = False
        self._f64(8.0)               # hide_small_value = 8.0
        self._rgba(48, 48, 48, 255)  # dimension colour = dark charcoal
        self._u8(0)                  # use_text_color = False
        self._zeros(3)               # text alignment / flags = 0
        self._u8(1)                  # show_units = True
        self._zeros(3)               # dimension-style trailer pad
        return dim_font_slot

    def write_text_style_and_font_manager(
        self, tail_pos: int, dim_font_slot: int,
    ) -> Tuple[int, ...]:
        d = self.d
        font_refs: List[int] = []
        self._entity_preamble(pid=0)  # CTextStyle CEntity preamble

        # Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots grow.
        font_refs.append(len(self.buf) - tail_pos)
        text_font_slot = self._write_skfont(
            d.text_font_name,
            point_size=d.text_font_point_size,
            pid=_TEXT_STYLE_FONT_PID,
            flags=d.text_font_flags,
            use_world_size=d.text_font_use_world_size,
            world_size=d.text_font_world_size,
        )
        self._u32(2)                 # leader_type = 2 (pushpin)
        self._u32(1)                 # display_leader = 1
        self._u8(0)                  # text-style flag = 0
        self._u32(3)                 # arrow_type = 3 (closed arrow)
        self._u8(1)                  # leader visibility flag = 1
        self._rgba(32, 32, 32, 255)  # text colour = dark charcoal
        self._rgba(32, 32, 32, 255)  # leader colour = dark charcoal
        font_refs.append(len(self.buf) - tail_pos)
        self._backref(text_font_slot)

        # CFontManager: [preamble][count = 2][dim_font ref][text_font ref][closing u16 = 0]
        self._entity_preamble(pid=0)
        self._u32(2)
        font_refs.append(len(self.buf) - tail_pos)
        self._backref(dim_font_slot)
        font_refs.append(len(self.buf) - tail_pos)
        self._backref(text_font_slot)
        self._u16(0)
        return tuple(font_refs)

    def _write_style_properties(
        self,
        properties: Sequence[Tuple[int, Optional[int], float]],
        overrides: Dict[int, float],
    ) -> int:
        self._u32(len(properties))
        items_start = len(self.buf)
        for key_id, kind, default_val in properties:
            self._u32(key_id)
            if kind is None:
                self._u32(0)
                continue
            value = overrides.get(key_id, default_val)
            self._u32(1)
            self._u32(kind)
            if kind == _STYLE_BOOL:
                self._u8(1 if value != 0.0 else 0)
            elif kind == _STYLE_UINT32:
                self._u32(int(value) & 0xFFFFFFFF)
            elif kind == _STYLE_FLOAT32:
                self._f32(float(value))
            elif kind == _STYLE_FLOAT64:
                self._f64(float(value))
            else:
                raise ValueError(f"unsupported style property kind {kind}")
        return items_start

    def _write_skp_style(
        self,
        *,
        name: str,
        description: str,
        guid: str,
        pid: int,
        overrides: Dict[int, float],
    ) -> Tuple[int, int, int]:
        slot = self._new_object("CSkpStyle", schema=2)
        self._entity_preamble(pid=pid)
        guid_offset = len(self.buf)
        self._uuid(guid)
        self._str("")                # source .style path
        self._u32(3)                 # style format version = 3
        self._str(name)
        self._str(description)
        items_offset = self._write_style_properties(_DEFAULT_STYLE_PROPERTIES, overrides)
        return slot, guid_offset, items_offset

    def write_style_manager(
        self, tail_pos: int,
    ) -> Tuple[int, Tuple[int, int], int, int, int, int, int]:
        d = self.d
        self._entity_preamble(pid=0)  # CSkpStyleManager CEntity preamble
        self._u32(1)                 # saved style count = 1

        style_object_tail_rel = len(self.buf) - tail_pos
        saved_slot, saved_guid_off, saved_items_off = self._write_skp_style(
            name=d.saved_style_name,
            description=d.saved_style_description,
            guid=d.saved_style_guid,
            pid=_SAVED_STYLE_PID,
            overrides=d.saved_style_items,
        )

        selected_ref_tail_rel = len(self.buf) - tail_pos
        self._backref(saved_slot)    # selected saved style back-ref

        working_ref_tail_rel = len(self.buf) - tail_pos
        _, working_guid_off, working_items_off = self._write_skp_style(
            name=d.working_style_name,
            description=d.working_style_description,
            guid=d.working_style_guid,
            pid=0,
            overrides=d.working_style_items,
        )

        self._u8(1 if d.active_style_changed else 0)
        return (
            style_object_tail_rel,
            (selected_ref_tail_rel, working_ref_tail_rel),
            saved_guid_off - tail_pos,
            working_guid_off - tail_pos,
            saved_items_off - tail_pos,
            working_items_off - tail_pos,
            len(_DEFAULT_STYLE_PROPERTIES),
        )

    def write_watermark_manager_and_trailer(self) -> None:
        display_wm = self.d.working_style_items.get(5000, 0.0) != 0.0
        self._entity_preamble(pid=0)  # CWatermarkManager CEntity preamble
        self._u32(0)                 # watermark_count = 0
        self._u32(0)                 # watermark flags / selection = 0
        self._u8(1 if display_wm else 0)
        self._u32(0)                 # closing model trailer = 0


def build_blank_v17(defaults: Optional[ClassicDefaults] = None) -> BlankDocument:
    """Build the empty classic SketchUp 2017 (v17) document and return its
    serialized bytes alongside every splice offset and slot index."""
    d = defaults if defaults is not None else ClassicDefaults()
    b = _BlankArchiveBuilder(d)
    model_guid_offset = b.write_file_header()
    b.write_version_map()
    pid_counter_offset = b.write_model_preamble()
    unit_option_offsets = b.write_options_providers()
    b.write_model_properties()
    camera_body_offset, camera_body_len = b.write_model_camera()
    ro_offset, ro_len, ro_fields = b.write_rendering_options()
    mat_count_pos, mat_insert_pos, mat_base_slot = b.write_component_and_material_manager()
    (
        layer_count_pos,
        orig_layer_count,
        layer_insert_pos,
        layer_writer_base_slot,
        active_layer_ref_pos,
        scaffold_class_slot,
    ) = b.write_layer_manager()
    (
        def_count_pos,
        orig_def_count,
        root_count_pos,
        orig_root_count,
        tail_pos,
        scaffold_next_slot,
    ) = b.write_definition_and_root_lists()
    shadow_tail_rel, shadow_len, page_list_tail_rel = b.write_shadow_info(tail_pos)
    b.write_page_list()
    b.write_model_axes()
    dim_font_slot = b.write_dimension_style()
    font_tail_refs = b.write_text_style_and_font_manager(tail_pos, dim_font_slot)
    (
        style_object_tail_rel,
        style_tail_refs,
        saved_guid_tail_rel,
        working_guid_tail_rel,
        saved_items_tail_rel,
        working_items_tail_rel,
        style_item_count,
    ) = b.write_style_manager(tail_pos)
    b.write_watermark_manager_and_trailer()

    return BlankDocument(
        data=bytes(b.buf),
        model_guid_offset=model_guid_offset,
        pid_counter_offset=pid_counter_offset,
        next_pid=_INITIAL_NEXT_PERSISTENT_ID,
        unit_option_offsets=unit_option_offsets,
        attr_container_slot=b.class_slot["CAttributeContainer"],
        attribute_named_slot=b.class_slot["CAttributeNamed"],
        ccamera_slot=b.class_slot["CCamera"],
        camera_body_offset=camera_body_offset,
        camera_body_len=camera_body_len,
        rendering_options_offset=ro_offset,
        rendering_options_len=ro_len,
        rendering_option_fields=ro_fields,
        material_count_pos=mat_count_pos,
        material_insert_pos=mat_insert_pos,
        material_base_slot=mat_base_slot,
        layer_count_pos=layer_count_pos,
        orig_layer_count=orig_layer_count,
        layer_insert_pos=layer_insert_pos,
        layer_writer_base_slot=layer_writer_base_slot,
        active_layer_ref_pos=active_layer_ref_pos,
        def_count_pos=def_count_pos,
        orig_def_count=orig_def_count,
        root_count_pos=root_count_pos,
        orig_root_count=orig_root_count,
        tail_pos=tail_pos,
        scaffold_next_slot=scaffold_next_slot,
        scaffold_class_slot=scaffold_class_slot,
        shadow_info_tail_rel=shadow_tail_rel,
        shadow_info_len=shadow_len,
        page_list_tail_rel=page_list_tail_rel,
        font_tail_refs=font_tail_refs,
        style_object_tail_rel=style_object_tail_rel,
        style_tail_refs=style_tail_refs,
        tail_ref_positions=font_tail_refs + style_tail_refs,
        saved_style_guid_tail_rel=saved_guid_tail_rel,
        working_style_guid_tail_rel=working_guid_tail_rel,
        saved_style_items_tail_rel=saved_items_tail_rel,
        working_style_items_tail_rel=working_items_tail_rel,
        style_item_count=style_item_count,
        dim_font_name=d.dim_font_name,
        dim_font_flags=d.dim_font_flags,
        dim_font_point_size=d.dim_font_point_size,
        dim_font_use_world_size=d.dim_font_use_world_size,
        dim_font_world_size=d.dim_font_world_size,
    )


# ── classic defaults extraction for open_existing() ──────────────────────


def _read_utf16_at(data: bytes, pos: int) -> Optional[Tuple[str, int]]:
    if pos + 4 > len(data) or data[pos : pos + 3] != _UTF16_STRING_MARKER:
        return None
    count = data[pos + 3]
    p = pos + 4
    if count == 0xFF:
        if p + 2 > len(data):
            return None
        count = struct.unpack_from("<H", data, p)[0]
        p += 2
        if count == 0xFFFF:
            if p + 4 > len(data):
                return None
            count = struct.unpack_from("<I", data, p)[0]
            p += 4
    end = p + 2 * count
    if end > len(data) or count > 16384:
        return None
    return data[p:end].decode("utf-16-le", errors="replace"), end


def _skip_pid_at(data: bytes, pos: int, has_pid: bool) -> Optional[int]:
    if not has_pid:
        return pos
    if pos >= len(data):
        return None
    mask = data[pos]
    pos += 1
    while mask:
        pos += mask & 1
        mask >>= 1
    return pos if pos <= len(data) else None


def _parse_skfont_body_at(
    data: bytes, pos: int, has_pid: bool,
) -> Optional[Tuple[str, int, int, bool, float, int]]:
    if pos + 2 > len(data) or struct.unpack_from("<H", pos_buf := data, pos)[0] != 0:
        return None
    p = _skip_pid_at(pos_buf, pos + 2, has_pid)
    if p is None:
        return None
    face_res = _read_utf16_at(pos_buf, p)
    if face_res is None:
        return None
    face_name, p = face_res
    if not (1 <= len(face_name) <= 128) or any(ord(ch) < 32 for ch in face_name):
        return None
    if p + 15 > len(pos_buf):
        return None
    flags, point_size, use_world_u8, world_size = struct.unpack_from("<HIBd", pos_buf, p)
    if flags > 15 or not (1 <= point_size <= 512) or use_world_u8 > 1:
        return None
    if not math.isfinite(world_size) or world_size <= 0.0 or world_size > 1e6:
        return None
    return face_name, flags, point_size, bool(use_world_u8), world_size, p + 15


def extract_classic_defaults(raw: bytes, model: Optional[object] = None) -> ClassicDefaults:
    """Extract document-level defaults from a classic ``.skp`` byte buffer and
    optional parsed :class:`~openskp.model.SkpModel`."""
    defaults = ClassicDefaults()

    s0 = _read_utf16_at(raw, 0)
    if s0 is None or s0[0] != _FILE_MAGIC_TEXT:
        return defaults
    s1 = _read_utf16_at(raw, s0[1])
    if s1 is None:
        return defaults
    ver_str, p = s1
    m_ver = re.match(r"\{(\d+)\.", ver_str)
    ver = int(m_ver.group(1)) if m_ver else 0
    has_pid = ver >= 17

    # 1. File header GUID & timestamp (present when CVersionMap follows [16B guid][utf16][u32]).
    if p + 20 <= len(raw):
        s_note = _read_utf16_at(raw, p + 16)
        if s_note is not None and s_note[1] + 4 + 17 <= len(raw):
            after_ts = s_note[1] + 4
            if raw[after_ts : after_ts + 17] == b"\xff\xff\x00\x00\x0b\x00CVersionMap":
                defaults.model_guid = str(uuid.UUID(bytes_le=raw[p : p + 16]))
                defaults.has_model_guid = True
                defaults.save_timestamp = struct.unpack_from("<I", raw, s_note[1])[0]

    # 2. Model CCamera (first CCamera class declaration in the archive).
    cam_m = re.search(rb"\xff\xff[\x01-\x05]\x00\x07\x00CCamera", raw, re.DOTALL)
    prefix_end = cam_m.start() if cam_m else min(len(raw), 65536)
    if cam_m is not None:
        cam_schema = struct.unpack_from("<H", raw, cam_m.start() + 2)[0]
        cp = cam_m.end()
        if cp + 139 <= len(raw):
            vals = struct.unpack_from("<3d3d3d2dB2d3ddBB", raw, cp)
            desc_res = _read_utf16_at(raw, cp + 139)
            floats_ok = all(
                math.isfinite(float(v))
                for v in vals[:11] + vals[12:18]
            )
            if desc_res is not None and floats_ok and vals[12] > 0.0 and vals[13] >= 0.0:
                defaults.camera_eye = (vals[0], vals[1], vals[2])
                defaults.camera_target = (vals[3], vals[4], vals[5])
                defaults.camera_up = (vals[6], vals[7], vals[8])
                defaults.camera_clip_near = vals[9]
                defaults.camera_clip_far = vals[10]
                defaults.camera_perspective = bool(vals[11])
                defaults.camera_fov = vals[12]
                defaults.camera_ortho_height = vals[13]
                defaults.camera_window_params = (vals[14], vals[15], vals[16])
                defaults.camera_aspect_ratio = vals[17]
                defaults.camera_fov_is_height = bool(vals[18])
                defaults.camera_flag = int(vals[19])
                defaults.camera_description = desc_res[0]
                cp2 = desc_res[1]
                if cam_schema >= 3 and cp2 + 33 <= len(raw):
                    iw, is2d, s2d, cx2d, cy2d = struct.unpack_from("<dB3d", raw, cp2)
                    if all(math.isfinite(x) for x in (iw, s2d, cx2d, cy2d)):
                        defaults.camera_image_width = iw
                        defaults.camera_is_2d = bool(is2d)
                        defaults.camera_scale_2d = s2d
                        defaults.camera_center_2d = (cx2d, cy2d)

    # 3. OptionsProviders in prefix before CCamera.
    def _read_provider(pname: str) -> Dict[str, object]:
        marker = _encode_utf16_str(pname)
        idx = raw.find(marker, 0, prefix_end)
        if idx < 0:
            return {}
        op = idx + len(marker)
        entries: Dict[str, object] = {}
        while op < prefix_end:
            kr = _read_utf16_at(raw, op)
            if kr is None:
                return {}
            key, op = kr
            if key == "":
                return entries
            if op >= prefix_end:
                return {}
            tag = raw[op]
            op += 1
            if tag == _ATTR_BOOL and op + 1 <= prefix_end:
                entries[key] = bool(raw[op])
                op += 1
            elif tag == _ATTR_INT32 and op + 4 <= prefix_end:
                entries[key] = struct.unpack_from("<i", raw, op)[0]
                op += 4
            elif tag == _ATTR_DOUBLE and op + 8 <= prefix_end:
                entries[key] = struct.unpack_from("<d", raw, op)[0]
                op += 8
            else:
                return {}
        return {}

    page_opts = _read_provider("PageOptions")
    if "ShowTransition" in page_opts:
        defaults.show_transition = bool(page_opts["ShowTransition"])
    if "TransitionTime" in page_opts:
        defaults.transition_time = float(page_opts["TransitionTime"])  # type: ignore[arg-type]

    slide_opts = _read_provider("SlideshowOptions")
    if "LoopSlideshow" in slide_opts:
        defaults.loop_slideshow = bool(slide_opts["LoopSlideshow"])
    if "SlideTime" in slide_opts:
        defaults.slide_time = float(slide_opts["SlideTime"])  # type: ignore[arg-type]

    unit_opts = _read_provider("UnitsOptions")
    if "LengthPrecision" in unit_opts:
        defaults.length_precision = int(unit_opts["LengthPrecision"])  # type: ignore[arg-type]
    if "LengthFormat" in unit_opts:
        defaults.length_format = int(unit_opts["LengthFormat"])  # type: ignore[arg-type]
    if "LengthUnit" in unit_opts:
        defaults.length_unit = int(unit_opts["LengthUnit"])  # type: ignore[arg-type]
    if "LengthSnapEnabled" in unit_opts:
        defaults.length_snap_enabled = bool(unit_opts["LengthSnapEnabled"])
    if "LengthSnapLength" in unit_opts:
        defaults.length_snap_length = float(unit_opts["LengthSnapLength"])  # type: ignore[arg-type]
    if "AnglePrecision" in unit_opts:
        defaults.angle_precision = int(unit_opts["AnglePrecision"])  # type: ignore[arg-type]
    if "AngleSnapEnabled" in unit_opts:
        defaults.angle_snap_enabled = bool(unit_opts["AngleSnapEnabled"])
    if "SnapAngle" in unit_opts:
        defaults.snap_angle = float(unit_opts["SnapAngle"])  # type: ignore[arg-type]
    if "SuppressUnitsDisplay" in unit_opts:
        defaults.suppress_units_display = bool(unit_opts["SuppressUnitsDisplay"])
    if "ForceInchDisplay" in unit_opts:
        defaults.force_inch_display = bool(unit_opts["ForceInchDisplay"])
    if "AreaUnit" in unit_opts:
        defaults.area_unit = int(unit_opts["AreaUnit"])  # type: ignore[arg-type]
    if "VolumeUnit" in unit_opts:
        defaults.volume_unit = int(unit_opts["VolumeUnit"])  # type: ignore[arg-type]
    if "AreaPrecision" in unit_opts:
        defaults.area_precision = int(unit_opts["AreaPrecision"])  # type: ignore[arg-type]
    if "VolumePrecision" in unit_opts:
        defaults.volume_precision = int(unit_opts["VolumePrecision"])  # type: ignore[arg-type]

    # 4. Parsed model properties (Layer0, root scale mask, CRenderingOptions colours / color_by_tag).
    if model is not None:
        root = getattr(model, "root", None)
        no_scale = getattr(root, "no_scale_mask", None)
        if isinstance(no_scale, int):
            defaults.no_scale_mask = no_scale & 0xFFFFFFFF
        for lay in getattr(model, "layers", ()):
            if getattr(lay, "name", "") == "Layer0":
                defaults.layer0_color = (
                    int(lay.color_r) & 0xFF,
                    int(lay.color_g) & 0xFF,
                    int(lay.color_b) & 0xFF,
                    255,
                )
                defaults.layer0_hidden = bool(lay.hidden)
                break

    # 5. CSkpStyle saved + working styles.
    style_decl = re.search(rb"\xff\xff[\x01\x02]\x00\x09\x00CSkpStyle", raw, re.DOTALL)
    if style_decl is not None:
        style_schema = struct.unpack_from("<H", raw, style_decl.start() + 2)[0]

        def _parse_style_body(sp: int) -> Optional[Tuple[Optional[str], str, str, Dict[int, float], int]]:
            if sp + 2 > len(raw) or struct.unpack_from("<H", raw, sp)[0] != 0:
                return None
            sp2 = _skip_pid_at(raw, sp + 2, has_pid)
            if sp2 is None:
                return None
            sp = sp2
            sguid: Optional[str] = None
            if style_schema >= 2 or ver >= 6:
                if sp + 16 > len(raw):
                    return None
                sguid = str(uuid.UUID(bytes_le=raw[sp : sp + 16]))
                sp += 16
            r_path = _read_utf16_at(raw, sp)
            if r_path is None or r_path[1] + 4 > len(raw):
                return None
            sp = r_path[1]
            fmt_ver = struct.unpack_from("<I", raw, sp)[0]
            if fmt_ver > 10:
                return None
            sp += 4
            r_name = _read_utf16_at(raw, sp)
            if r_name is None:
                return None
            r_desc = _read_utf16_at(raw, r_name[1])
            if r_desc is None or r_desc[1] + 4 > len(raw):
                return None
            sp = r_desc[1]
            nprops = struct.unpack_from("<I", raw, sp)[0]
            if nprops > 256:
                return None
            sp += 4
            items: Dict[int, float] = {}
            for _ in range(nprops):
                if sp + 8 > len(raw):
                    return None
                prop_id, valid = struct.unpack_from("<2I", raw, sp)
                sp += 8
                if valid == 0:
                    continue
                if sp + 4 > len(raw):
                    return None
                kind = struct.unpack_from("<I", raw, sp)[0]
                sp += 4
                if kind == _STYLE_BOOL and sp + 1 <= len(raw):
                    items[prop_id] = 1.0 if raw[sp] != 0 else 0.0
                    sp += 1
                elif kind == _STYLE_UINT32 and sp + 4 <= len(raw):
                    items[prop_id] = float(struct.unpack_from("<I", raw, sp)[0])
                    sp += 4
                elif kind == _STYLE_FLOAT32 and sp + 4 <= len(raw):
                    items[prop_id] = float(struct.unpack_from("<f", raw, sp)[0])
                    sp += 4
                elif kind == _STYLE_FLOAT64 and sp + 8 <= len(raw):
                    items[prop_id] = float(struct.unpack_from("<d", raw, sp)[0])
                    sp += 8
                else:
                    return None
            return sguid, r_name[0], r_desc[0], items, sp

        parsed_styles: List[Tuple[Optional[str], str, str, Dict[int, float], int]] = []
        first_st = _parse_style_body(style_decl.end())
        if first_st is not None:
            parsed_styles.append(first_st)
            scan_pos = first_st[4]
            while scan_pos + 20 < len(raw):
                idx3 = raw.find(b"\x03\x00\x00\x00\xff\xfe\xff", scan_pos)
                if idx3 < 0:
                    break
                found_next = False
                for cand_sp in range(max(first_st[4], idx3 - 96), idx3 - 18):
                    st_next = _parse_style_body(cand_sp)
                    if st_next is not None and st_next[4] > idx3:
                        parsed_styles.append(st_next)
                        scan_pos = st_next[4]
                        found_next = True
                        break
                if not found_next:
                    scan_pos = idx3 + 4

        if parsed_styles:
            saved = parsed_styles[0]
            working = parsed_styles[-1]
            if saved[0]:
                defaults.saved_style_guid = saved[0]
            defaults.saved_style_name = saved[1]
            defaults.saved_style_description = saved[2]
            defaults.saved_style_items = dict(saved[3])

            if working[0]:
                defaults.working_style_guid = working[0]
            elif saved[0]:
                defaults.working_style_guid = saved[0]
            defaults.working_style_name = working[1]
            defaults.working_style_description = working[2]
            defaults.working_style_items = dict(working[3])
            end_working = working[4]
            if end_working < len(raw) and raw[end_working] <= 1:
                defaults.active_style_changed = bool(raw[end_working])

    if model is not None:
        fc = getattr(model, "face_front_color", None)
        if fc is not None and len(fc) >= 3:
            defaults.working_style_items[2002] = float(_pack_abgr(fc[0], fc[1], fc[2], 255))
            defaults.saved_style_items.setdefault(2002, defaults.working_style_items[2002])
        bc = getattr(model, "face_back_color", None)
        if bc is not None and len(bc) >= 3:
            defaults.working_style_items[2003] = float(_pack_abgr(bc[0], bc[1], bc[2], 255))
            defaults.saved_style_items.setdefault(2003, defaults.working_style_items[2003])
        cbt = getattr(model, "color_by_tag", None)
        if isinstance(cbt, bool):
            defaults.working_style_items[7011] = 1.0 if cbt else 0.0
            defaults.saved_style_items.setdefault(7011, defaults.working_style_items[7011])

    # 6. Model CShadowInfo (first valid CShadowInfo after prefix_end, immediately before CPageList).
    pos = prefix_end
    while True:
        idx = raw.find(_UTF16_STRING_MARKER, pos)
        if idx < 5 or idx + 70 > len(raw):
            break
        dst = raw[idx - 1]
        if dst <= 1:
            rcity = _read_utf16_at(raw, idx)
            if rcity is not None and len(rcity[0]) <= 128:
                rcountry = _read_utf16_at(raw, rcity[1])
                if rcountry is not None and len(rcountry[0]) <= 128 and rcountry[1] + 63 <= len(raw):
                    ep = rcountry[1]
                    lon, lat, tz, na, nx, ny = struct.unpack_from("<6d", raw, ep)
                    f0, f1, f2, f3 = raw[ep + 48 : ep + 52]
                    light, dark = struct.unpack_from("<2I", raw, ep + 52)
                    use_sun = raw[ep + 60]
                    next_u16 = struct.unpack_from("<H", raw, ep + 61)[0]
                    if (
                        all(math.isfinite(x) for x in (lon, lat, tz, na, nx, ny))
                        and -180.5 <= lon <= 180.5
                        and -90.5 <= lat <= 90.5
                        and -24.5 <= tz <= 24.5
                        and 0.99 <= math.hypot(nx, ny) <= 1.01
                        and max(f0, f1, f2, f3, use_sun) <= 1
                        and light <= 100
                        and dark <= 100
                        and next_u16 == 0
                    ):
                        defaults.shadow_time = struct.unpack_from("<I", raw, idx - 5)[0]
                        defaults.daylight_savings = bool(dst)
                        defaults.city = rcity[0]
                        defaults.country = rcountry[0]
                        defaults.longitude = lon
                        defaults.latitude = lat
                        defaults.tz_offset = tz
                        defaults.north_angle = na
                        defaults.north_dir_x = nx
                        defaults.north_dir_y = ny
                        defaults.display_north = bool(f0)
                        defaults.display_on_all_faces = bool(f1)
                        defaults.display_on_ground_plane = bool(f2)
                        defaults.edges_cast_shadows = bool(f3)
                        defaults.shadow_light = light
                        defaults.shadow_dark = dark
                        defaults.use_sun_for_all_shading = bool(use_sun)
                        break
        pos = idx + 3

    # 7. CDimensionStyle & CTextStyle CSkFont records in the tail before CSkpStyleManager.
    font_search_end = style_decl.start() if style_decl is not None else len(raw)
    font_search_start = max(prefix_end, font_search_end - 1024)
    found_fonts: List[Tuple[str, int, int, bool, float]] = []
    fpos = font_search_start
    while fpos + 20 <= font_search_end:
        f_idx = raw.find(_UTF16_STRING_MARKER, fpos, font_search_end)
        if f_idx < 2:
            break
        # CEntity preamble before UTF-16 face_name is 2 bytes (v3..v16) or 3..10 bytes (v17+).
        parsed_font = None
        for back in range(2, 11 if has_pid else 3):
            cand = f_idx - back
            if cand < font_search_start:
                continue
            pf = _parse_skfont_body_at(raw, cand, has_pid)
            if pf is not None and pf[5] > f_idx:
                parsed_font = pf
                break
        if parsed_font is not None:
            found_fonts.append(parsed_font[:5])
            fpos = parsed_font[5]
        else:
            fpos = f_idx + 3

    if len(found_fonts) >= 2:
        df, tf = found_fonts[-2], found_fonts[-1]
        defaults.dim_font_name = df[0]
        defaults.dim_font_flags = df[1]
        defaults.dim_font_point_size = df[2]
        defaults.dim_font_use_world_size = df[3]
        defaults.dim_font_world_size = df[4]
        defaults.text_font_name = tf[0]
        defaults.text_font_flags = tf[1]
        defaults.text_font_point_size = tf[2]
        defaults.text_font_use_world_size = tf[3]
        defaults.text_font_world_size = tf[4]
    elif len(found_fonts) == 1:
        df = found_fonts[0]
        defaults.dim_font_name = df[0]
        defaults.dim_font_flags = df[1]
        defaults.dim_font_point_size = df[2]
        defaults.dim_font_use_world_size = df[3]
        defaults.dim_font_world_size = df[4]
        defaults.text_font_name = df[0]
        defaults.text_font_flags = df[1]
        defaults.text_font_point_size = df[2]
        defaults.text_font_use_world_size = df[3]
        defaults.text_font_world_size = df[4]

    return defaults
