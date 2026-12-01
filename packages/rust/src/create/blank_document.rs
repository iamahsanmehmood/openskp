//! Construct an empty classic-format (SketchUp 2017, v17) `.skp` document in code.
//!
//! Every record of the empty MFC `CArchive` document is written field by field through named
//! builder methods and named constants — no bundled binary file, hex blob, or compressed template
//! is read or embedded. As each section is emitted, the builder tracks the 1-based MFC store-map
//! slots and byte offsets that `create` splices into or patches when writing geometry, materials,
//! layers, component definitions, scenes, and document options.

use std::collections::HashMap;

use crate::model::{AttributeValue, OrderedAttributeDict, OrderedAttributeDictList};

pub type BlankPoint3 = [f64; 3];
pub type BlankColor4 = [u8; 4];

pub const SCAFFOLD_SHA256: &str =
    "2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5";

// MFC CArchive UTF-16LE string prefix marker.
const UTF16_STRING_MARKER: [u8; 3] = [0xFF, 0xFE, 0xFF];

// CAttributeNamed value-type tags used in OptionsManager providers, ModelProperties, and model/Layer0 dicts.
const ATTR_NULL: u8 = 0x00;
const ATTR_BYTE: u8 = 0x02;
const ATTR_SHORT: u8 = 0x03;
const ATTR_INT32: u8 = 0x04;
const ATTR_FLOAT: u8 = 0x05;
const ATTR_DOUBLE: u8 = 0x06;
const ATTR_BOOL: u8 = 0x07;
const ATTR_COLOR: u8 = 0x08;
const ATTR_TIME: u8 = 0x09;
const ATTR_STRING: u8 = 0x0A;
const ATTR_ARRAY: u8 = 0x0B;
const ATTR_LENGTH: u8 = 0x0C;
const ATTR_POINT3D: u8 = 0x11;
const ATTR_VECTOR3D: u8 = 0x12;

// CSkpStyle typed-property value tags.
const STYLE_BOOL: u32 = 1;
const STYLE_INT32: u32 = 3;
const STYLE_UINT32: u32 = 4;
const STYLE_COLOR: u32 = 5;
const STYLE_FLOAT32: u32 = 6;
const STYLE_FLOAT64: u32 = 7;

// File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
const FILE_MAGIC_TEXT: &str = "SketchUp Model";
const VERSION_STRING_V17: &str = "{17.0.1}";
pub const DEFAULT_MODEL_GUID: &str = "76774bbc-1cde-5fba-b9ba-6914fe7e4bda";
pub const DEFAULT_SAVE_TIMESTAMP_UNIX: u32 = 946_684_800; // 2000-01-01T00:00:00Z
const UTF16LE_CODEPAGE: u32 = 1200; // Windows UTF-16LE code page (0x04B0)
pub const INITIAL_NEXT_PERSISTENT_ID: u64 = 6;

// Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
const SAVED_STYLE_PID: u64 = 1;
const DIM_STYLE_FONT_PID: u64 = 2;
const TEXT_STYLE_FONT_PID: u64 = 3;
const LAYER0_PID: u64 = 4;
const LAYER0_MATERIAL_PID: u64 = 5;

// Saved and working CSkpStyle GUIDs and plain OpenSKP style metadata.
pub const DEFAULT_SAVED_STYLE_GUID: &str = "d2957f00-13db-5621-8993-cee60bbb9f03";
pub const DEFAULT_WORKING_STYLE_GUID: &str = "9cc8082f-1730-5af9-a42a-02571a0803bb";
pub const DEFAULT_STYLE_NAME: &str = "OpenSKP Default";
pub const DEFAULT_STYLE_DESCRIPTION: &str =
    "Plain white background with neutral front and back face shading.";

// OpenSKP start camera rule:
//   - target at world origin (0, 0, 0);
//   - eye at (90, -120, 80) inches in the front-right-top (+X, -Y, +Z) octant:
//     horizontal distance hypot(90, -120) = 150 in (3-4-5 right triangle * 30),
//     eye-to-origin distance hypot(150, 80) = 170 in (8-15-17 right triangle * 10);
//   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17),
//     giving exact rational unit vector (-24/85, 32/85, 15/17);
//   - 35 deg vertical field of view in 3D perspective, 150 in parallel height,
//     near/far clip planes at 1 in and 2000 in.
pub const DEFAULT_CAMERA_EYE: BlankPoint3 = [90.0, -120.0, 80.0];
pub const DEFAULT_CAMERA_TARGET: BlankPoint3 = [0.0, 0.0, 0.0];
pub const DEFAULT_CAMERA_UP: BlankPoint3 = [-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0];
pub const DEFAULT_CAMERA_CLIP_NEAR: f64 = 1.0;
pub const DEFAULT_CAMERA_CLIP_FAR: f64 = 2000.0;
pub const DEFAULT_CAMERA_PERSPECTIVE: bool = true;
pub const DEFAULT_CAMERA_FOV: f64 = 35.0;
pub const DEFAULT_CAMERA_ORTHO_HEIGHT: f64 = 150.0;

// Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
pub const DEFAULT_SHADOW_TIME_UNIX: u32 = 1_742_479_200; // 2025-03-20T14:00:00Z
pub const DEFAULT_CITY: &str = "";
pub const DEFAULT_COUNTRY: &str = "";
pub const DEFAULT_LONGITUDE: f64 = 0.0;
pub const DEFAULT_LATITUDE: f64 = 0.0;
pub const DEFAULT_TZ_OFFSET: f64 = 0.0;
pub const DEFAULT_SHADOW_LIGHT: u32 = 75;
pub const DEFAULT_SHADOW_DARK: u32 = 35;

// Cross-platform annotation font available on both Windows and macOS.
pub const DEFAULT_FONT_NAME: &str = "Verdana";
pub const DEFAULT_FONT_POINT_SIZE: u32 = 10;

// Plain OpenSKP style and default layer colours (RGBA).
const DEFAULT_BACKGROUND_COLOR: BlankColor4 = [255, 255, 255, 255];
const DEFAULT_FOREGROUND_COLOR: BlankColor4 = [0, 0, 0, 255];
const DEFAULT_FACE_FRONT_COLOR: BlankColor4 = [242, 242, 242, 255];
const DEFAULT_FACE_BACK_COLOR: BlankColor4 = [148, 166, 184, 255];
const DEFAULT_SKY_COLOR: BlankColor4 = [220, 232, 244, 255];
const DEFAULT_GROUND_COLOR: BlankColor4 = [210, 208, 202, 255];
const DEFAULT_HORIZON_COLOR: BlankColor4 = [255, 255, 255, 0];
const DEFAULT_HIGHLIGHT_COLOR: BlankColor4 = [0, 120, 215, 255];
const DEFAULT_LOCKED_COLOR: BlankColor4 = [200, 40, 40, 255];
const DEFAULT_CONSTRUCTION_COLOR: BlankColor4 = [112, 112, 112, 255];
const DEFAULT_SECTION_ACTIVE_COLOR: BlankColor4 = [80, 120, 160, 255];
const DEFAULT_SECTION_INACTIVE_COLOR: BlankColor4 = [176, 176, 176, 255];
const DEFAULT_SECTION_CUT_COLOR: BlankColor4 = [32, 32, 32, 255];
const DEFAULT_SECTION_FILL_COLOR: BlankColor4 = [48, 48, 48, 255];
pub const DEFAULT_LAYER0_COLOR: BlankColor4 = [120, 120, 120, 255];
const DEFAULT_CREASE_ANGLE_RAD: f64 = 0.261_799_387_799_149_4; // 15 deg = pi / 12 rad

/// SketchUp 2017 `CVersionMap` schema table (alphabetical class name -> schema version).
pub const VERSION_MAP_V17: [(&str, u32); 58] = [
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
];

const VERSION_MAP_SENTINEL: &str = "End-Of-Version-Map";

pub(crate) const fn pack_abgr(c: BlankColor4) -> u32 {
    (c[0] as u32) | ((c[1] as u32) << 8) | ((c[2] as u32) << 16) | ((c[3] as u32) << 24)
}

const fn unpack_abgr(v: f64) -> BlankColor4 {
    let u = v as i64 as u32;
    [
        (u & 0xFF) as u8,
        ((u >> 8) & 0xFF) as u8,
        ((u >> 16) & 0xFF) as u8,
        ((u >> 24) & 0xFF) as u8,
    ]
}

fn hex_nibble(b: u8) -> u8 {
    match b {
        b'0'..=b'9' => b - b'0',
        b'a'..=b'f' => b - b'a' + 10,
        b'A'..=b'F' => b - b'A' + 10,
        _ => panic!("invalid hex digit in canonical UUID"),
    }
}

pub(crate) fn uuid_to_bytes_le(canonical_guid: &str) -> [u8; 16] {
    let mut raw = [0u8; 16];
    let mut idx = 0usize;
    let bytes = canonical_guid.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'-' {
            i += 1;
            continue;
        }
        raw[idx] = (hex_nibble(bytes[i]) << 4) | hex_nibble(bytes[i + 1]);
        idx += 1;
        i += 2;
    }
    assert_eq!(idx, 16);
    const ORDER: [usize; 16] = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
    let mut out = [0u8; 16];
    for (dst, &src) in out.iter_mut().zip(ORDER.iter()) {
        *dst = raw[src];
    }
    out
}

pub(crate) fn bytes_le_to_uuid(data: &[u8], pos: usize) -> String {
    const ORDER: [usize; 16] = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
    let mut raw = [0u8; 16];
    for (dst, &src) in raw.iter_mut().zip(ORDER.iter()) {
        *dst = data[pos + src];
    }
    format!(
        "{:02x}{:02x}{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}-{:02x}{:02x}{:02x}{:02x}{:02x}{:02x}",
        raw[0], raw[1], raw[2], raw[3],
        raw[4], raw[5], raw[6], raw[7],
        raw[8], raw[9], raw[10], raw[11],
        raw[12], raw[13], raw[14], raw[15],
    )
}

fn encode_utf16_str(text: &str) -> Vec<u8> {
    let units: Vec<u16> = text.encode_utf16().collect();
    let n = units.len();
    let mut out = Vec::with_capacity(10 + n * 2);
    out.extend_from_slice(&UTF16_STRING_MARKER);
    if n < 0xFF {
        out.push(n as u8);
    } else if n < 0xFFFF {
        out.push(0xFF);
        out.extend_from_slice(&(n as u16).to_le_bytes());
    } else {
        out.extend_from_slice(&[0xFF, 0xFF, 0xFF]);
        out.extend_from_slice(&(n as u32).to_le_bytes());
    }
    for cu in units {
        out.extend_from_slice(&cu.to_le_bytes());
    }
    out
}

/// Serialize the body of an inline `CSkFont` (schema 1, pid 0) after its MFC tag.
pub(crate) fn pack_skfont_body(
    face_name: &str,
    point_size: u32,
    flags: u16,
    use_world_size: bool,
    world_size: f64,
) -> Vec<u8> {
    let mut out = Vec::with_capacity(32 + face_name.len() * 2);
    out.extend_from_slice(&[0, 0, 0]); // CEntity preamble: null attrs (2B) + pid=0 mask (1B)
    out.extend_from_slice(&encode_utf16_str(face_name));
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&point_size.to_le_bytes());
    out.push(u8::from(use_world_size));
    out.extend_from_slice(&world_size.to_le_bytes());
    out
}

/// Parameters for [`pack_camera_body`].
#[derive(Clone, Debug)]
pub struct CameraBodyParams<'a> {
    pub eye: BlankPoint3,
    pub target: BlankPoint3,
    pub up: BlankPoint3,
    pub clip_near: f64,
    pub clip_far: f64,
    pub perspective: bool,
    pub fov: f64,
    pub ortho_height: f64,
    pub window_params: BlankPoint3,
    pub aspect_ratio: f64,
    pub fov_is_height: bool,
    pub camera_flag: u8,
    pub description: &'a str,
    pub image_width: f64,
    pub is_2d: bool,
    pub scale_2d: f64,
    pub center_2d: [f64; 2],
}

impl Default for CameraBodyParams<'_> {
    fn default() -> Self {
        Self {
            eye: DEFAULT_CAMERA_EYE,
            target: DEFAULT_CAMERA_TARGET,
            up: DEFAULT_CAMERA_UP,
            clip_near: DEFAULT_CAMERA_CLIP_NEAR,
            clip_far: DEFAULT_CAMERA_CLIP_FAR,
            perspective: DEFAULT_CAMERA_PERSPECTIVE,
            fov: DEFAULT_CAMERA_FOV,
            ortho_height: DEFAULT_CAMERA_ORTHO_HEIGHT,
            window_params: [0.0, 0.0, 0.0],
            aspect_ratio: 0.0,
            fov_is_height: true,
            camera_flag: 0,
            description: "",
            image_width: 0.0,
            is_2d: false,
            scale_2d: 1.0,
            center_2d: [0.0, 0.0],
        }
    }
}

/// Serialize the body of a `CCamera` (schema 5) object after its MFC tag.
/// With an empty `description` string this body is 176 bytes.
pub fn pack_camera_body(params: &CameraBodyParams<'_>) -> Vec<u8> {
    let mut out = Vec::with_capacity(176 + params.description.len() * 2);
    for &c in &params.eye {
        out.extend_from_slice(&c.to_le_bytes());
    }
    for &c in &params.target {
        out.extend_from_slice(&c.to_le_bytes());
    }
    for &c in &params.up {
        out.extend_from_slice(&c.to_le_bytes());
    }
    out.extend_from_slice(&params.clip_near.to_le_bytes());
    out.extend_from_slice(&params.clip_far.to_le_bytes());
    out.push(u8::from(params.perspective));
    out.extend_from_slice(&params.fov.to_le_bytes());
    out.extend_from_slice(&params.ortho_height.to_le_bytes());
    for &c in &params.window_params {
        out.extend_from_slice(&c.to_le_bytes());
    }
    out.extend_from_slice(&params.aspect_ratio.to_le_bytes());
    out.push(u8::from(params.fov_is_height));
    out.push(params.camera_flag);
    out.extend_from_slice(&encode_utf16_str(params.description));
    out.extend_from_slice(&params.image_width.to_le_bytes());
    out.push(u8::from(params.is_2d));
    out.extend_from_slice(&params.scale_2d.to_le_bytes());
    for &c in &params.center_2d {
        out.extend_from_slice(&c.to_le_bytes());
    }
    out
}

// Default 56-entry CSkpStyle property table: (key_id, value_kind, value).
const DEFAULT_STYLE_PROPERTIES: [(u32, Option<u32>, f64); 56] = [
    (1000, Some(STYLE_UINT32), 1.0), // EdgeDisplayMode: show edges
    (1001, Some(STYLE_UINT32), 0.0), // EdgeType: standard strokes
    (1002, Some(STYLE_UINT32), 1.0), // EdgeColorMode: all same
    (1004, Some(STYLE_BOOL), 0.0),   // ExtendLines: false
    (1005, Some(STYLE_UINT32), 4.0), // LineExtension: 4 px
    (1006, Some(STYLE_BOOL), 1.0),   // DrawSilhouettes (Profiles): true
    (1007, Some(STYLE_UINT32), 2.0), // SilhouetteWidth: 2 px
    (1008, Some(STYLE_BOOL), 0.0),   // DrawDepthQue: false
    (1009, Some(STYLE_UINT32), 3.0), // DepthQueWidth: 3 px
    (1010, Some(STYLE_BOOL), 0.0),   // DrawLineEnds (Endpoints): false
    (1011, Some(STYLE_UINT32), 4.0), // LineEndWidth: 4 px
    (1012, Some(STYLE_BOOL), 0.0),   // JitterEdges: false
    (
        1014,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_FOREGROUND_COLOR) as f64,
    ), // ForegroundColor: black
    (1015, Some(STYLE_BOOL), 0.0),   // DrawBackEdges: false
    (1016, Some(STYLE_BOOL), 1.0),   // Edge halo / stroke flag: true
    (2001, Some(STYLE_UINT32), 2.0), // RenderMode: ShadedWithTextures
    (
        2002,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_FACE_FRONT_COLOR) as f64,
    ), // FaceFrontColor
    (
        2003,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_FACE_BACK_COLOR) as f64,
    ), // FaceBackColor
    (2004, Some(STYLE_BOOL), 0.0),   // ModelTransparency (X-ray): false
    (2005, Some(STYLE_BOOL), 1.0),   // MaterialTransparency: true
    (2006, Some(STYLE_UINT32), 0.0), // TransparencySort: faster (0)
    (2007, Some(STYLE_BOOL), 1.0),   // Texture: true
    (2008, Some(STYLE_FLOAT64), 0.5), // X-ray transparency factor: 0.5
    (
        4000,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_BACKGROUND_COLOR) as f64,
    ), // BackgroundColor: white
    (
        4001,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_SKY_COLOR) as f64,
    ), // SkyColor
    (4002, Some(STYLE_BOOL), 0.0),   // DrawHorizon (Sky): false
    (
        4003,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_GROUND_COLOR) as f64,
    ), // GroundColor
    (4004, Some(STYLE_BOOL), 0.0),   // DrawGround: false
    (4005, Some(STYLE_UINT32), 50.0), // GroundTransparency: 50
    (4006, Some(STYLE_BOOL), 1.0),   // DrawUnderground: true
    (
        4007,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_HORIZON_COLOR) as f64,
    ), // HorizonColor: transparent white
    (5000, Some(STYLE_BOOL), 0.0),   // DisplayWatermarks: false
    (5001, None, 0.0),               // Watermarks list: empty
    (
        7000,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_HIGHLIGHT_COLOR) as f64,
    ), // HighlightColor
    (
        7001,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_LOCKED_COLOR) as f64,
    ), // LockedColor
    (
        7002,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_CONSTRUCTION_COLOR) as f64,
    ), // ConstructionColor
    (
        7003,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_SECTION_ACTIVE_COLOR) as f64,
    ), // SectionActiveColor
    (
        7004,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_SECTION_INACTIVE_COLOR) as f64,
    ), // SectionInactiveColor
    (
        7005,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_SECTION_CUT_COLOR) as f64,
    ), // SectionDefaultCutColor
    (7008, Some(STYLE_BOOL), 1.0),   // DisplaySketchAxes: true
    (7010, Some(STYLE_BOOL), 0.0),   // DrawHidden: false
    (7011, Some(STYLE_BOOL), 0.0),   // DisplayColorByLayer: false
    (7012, Some(STYLE_BOOL), 0.0),   // HideConstructionGeometry: false
    (7013, Some(STYLE_UINT32), 3.0), // SectionDisplayMode
    (7014, Some(STYLE_UINT32), 3.0), // SectionCutWidth: 3 px
    (7015, Some(STYLE_BOOL), 0.0),   // SectionCutFilled: false
    (
        7016,
        Some(STYLE_UINT32),
        pack_abgr(DEFAULT_SECTION_FILL_COLOR) as f64,
    ), // SectionDefaultFillColor
    (7017, Some(STYLE_BOOL), 0.0),   // DrawHiddenGeometry: false
    (7018, Some(STYLE_BOOL), 0.0),   // DrawHiddenObjects: false
    (8000, Some(STYLE_BOOL), 1.0),   // Match Photo background image
    (8001, Some(STYLE_FLOAT64), 1.0), // Match Photo background opacity
    (8002, Some(STYLE_BOOL), 0.0),   // Match Photo foreground photo
    (8003, Some(STYLE_FLOAT64), 0.5), // Match Photo foreground opacity
    (8100, Some(STYLE_BOOL), 0.0),   // AmbientOcclusion: false
    (8102, Some(STYLE_FLOAT32), 10.0), // AmbientOcclusionDistance: 10.0
    (8103, Some(STYLE_FLOAT32), 0.0), // AmbientOcclusionIntensity: 0.0
];

/// Typed entry in a classic `CAttributeNamed` dictionary (`GeoReference`, `OptionsManager`, etc.).
#[derive(Clone, Debug, PartialEq)]
pub enum ClassicAttrVal {
    Bool(bool),
    Int32(i32),
    Time(u32),
    Double(f64),
    String(String),
}

/// Document-level settings extracted from an opened classic `.skp` file so `open_existing`
/// preserves the source file's defaults.
#[derive(Clone, Debug)]
pub struct ClassicDefaults {
    pub model_guid: String,
    pub has_model_guid: bool,
    pub save_timestamp: u32,
    pub no_scale_mask: u32,
    pub model_description: String,

    // PageOptions & SlideshowOptions
    pub show_transition: bool,
    pub transition_time: f64,
    pub loop_slideshow: bool,
    pub slide_time: f64,

    // UnitsOptions
    pub length_precision: i32,
    pub length_format: i32,
    pub length_unit: i32,
    pub length_snap_enabled: bool,
    pub length_snap_length: f64,
    pub angle_precision: i32,
    pub angle_snap_enabled: bool,
    pub snap_angle: f64,
    pub suppress_units_display: bool,
    pub force_inch_display: bool,
    pub area_unit: i32,
    pub volume_unit: i32,
    pub area_precision: i32,
    pub volume_precision: i32,

    // Start CCamera
    pub camera_eye: BlankPoint3,
    pub camera_target: BlankPoint3,
    pub camera_up: BlankPoint3,
    pub camera_clip_near: f64,
    pub camera_clip_far: f64,
    pub camera_perspective: bool,
    pub camera_fov: f64,
    pub camera_ortho_height: f64,
    pub camera_window_params: BlankPoint3,
    pub camera_aspect_ratio: f64,
    pub camera_fov_is_height: bool,
    pub camera_flag: u8,
    pub camera_description: String,
    pub camera_image_width: f64,
    pub camera_is_2d: bool,
    pub camera_scale_2d: f64,
    pub camera_center_2d: [f64; 2],

    // Layer0
    pub layer0_color: BlankColor4,
    pub layer0_hidden: bool,

    // CShadowInfo
    pub shadow_time: u32,
    pub daylight_savings: bool,
    pub city: String,
    pub country: String,
    pub longitude: f64,
    pub latitude: f64,
    pub tz_offset: f64,
    pub north_angle: f64,
    pub north_dir_x: f64,
    pub north_dir_y: f64,
    pub display_north: bool,
    pub display_on_all_faces: bool,
    pub display_on_ground_plane: bool,
    pub edges_cast_shadows: bool,
    pub shadow_light: u32,
    pub shadow_dark: u32,
    pub use_sun_for_all_shading: bool,

    // CDimensionStyle & CTextStyle fonts
    pub dim_font_name: String,
    pub dim_font_flags: u16,
    pub dim_font_point_size: u32,
    pub dim_font_use_world_size: bool,
    pub dim_font_world_size: f64,
    pub text_font_name: String,
    pub text_font_flags: u16,
    pub text_font_point_size: u32,
    pub text_font_use_world_size: bool,
    pub text_font_world_size: f64,

    // CSkpStyleManager (saved + working styles)
    pub saved_style_guid: String,
    pub saved_style_name: String,
    pub saved_style_description: String,
    pub saved_style_items: HashMap<i32, f64>,
    pub working_style_guid: String,
    pub working_style_name: String,
    pub working_style_description: String,
    pub working_style_items: HashMap<i32, f64>,
    pub active_style_changed: bool,
    pub parsed_rendering_options: bool,

    // Non-style CRenderingOptions fields
    pub display_shadows: bool,
    pub display_instance_axes: bool,
    pub draw_profiles_only: bool,
    pub inactive_fade: f64,
    pub instance_fade: f64,
    pub inactive_hidden: bool,
    pub instance_hidden: bool,
    pub display_fog: bool,
    pub fog_color: BlankColor4,
    pub fog_use_bk_color: bool,
    pub fog_start_dist: f64,
    pub fog_end_dist: f64,
    pub display_text: bool,
    pub display_dims: bool,
    pub crease_angle_rad: f64,
    pub show_view_name: bool,

    // Model GeoReference CAttributeNamed dictionary entries
    pub geo_reference_entries: Vec<(String, ClassicAttrVal)>,
    // Full ordered model and Layer0 CAttributeNamed dictionaries
    pub model_attribute_dicts: OrderedAttributeDictList,
    pub layer0_attribute_dicts: OrderedAttributeDictList,
}

impl Default for ClassicDefaults {
    fn default() -> Self {
        Self {
            model_guid: DEFAULT_MODEL_GUID.to_owned(),
            has_model_guid: false,
            save_timestamp: DEFAULT_SAVE_TIMESTAMP_UNIX,
            no_scale_mask: 0,
            model_description: String::new(),
            show_transition: true,
            transition_time: 1.0,
            loop_slideshow: true,
            slide_time: 2.0,
            length_precision: 3,
            length_format: 0,
            length_unit: 0,
            length_snap_enabled: false,
            length_snap_length: 0.1,
            angle_precision: 1,
            angle_snap_enabled: true,
            snap_angle: 15.0,
            suppress_units_display: false,
            force_inch_display: false,
            area_unit: 0,
            volume_unit: 0,
            area_precision: 3,
            volume_precision: 3,
            camera_eye: DEFAULT_CAMERA_EYE,
            camera_target: DEFAULT_CAMERA_TARGET,
            camera_up: DEFAULT_CAMERA_UP,
            camera_clip_near: DEFAULT_CAMERA_CLIP_NEAR,
            camera_clip_far: DEFAULT_CAMERA_CLIP_FAR,
            camera_perspective: DEFAULT_CAMERA_PERSPECTIVE,
            camera_fov: DEFAULT_CAMERA_FOV,
            camera_ortho_height: DEFAULT_CAMERA_ORTHO_HEIGHT,
            camera_window_params: [0.0, 0.0, 0.0],
            camera_aspect_ratio: 0.0,
            camera_fov_is_height: true,
            camera_flag: 0,
            camera_description: String::new(),
            camera_image_width: 0.0,
            camera_is_2d: false,
            camera_scale_2d: 1.0,
            camera_center_2d: [0.0, 0.0],
            layer0_color: DEFAULT_LAYER0_COLOR,
            layer0_hidden: false,
            shadow_time: DEFAULT_SHADOW_TIME_UNIX,
            daylight_savings: false,
            city: DEFAULT_CITY.to_owned(),
            country: DEFAULT_COUNTRY.to_owned(),
            longitude: DEFAULT_LONGITUDE,
            latitude: DEFAULT_LATITUDE,
            tz_offset: DEFAULT_TZ_OFFSET,
            north_angle: 0.0,
            north_dir_x: 1.0,
            north_dir_y: 0.0,
            display_north: false,
            display_on_all_faces: true,
            display_on_ground_plane: true,
            edges_cast_shadows: false,
            shadow_light: DEFAULT_SHADOW_LIGHT,
            shadow_dark: DEFAULT_SHADOW_DARK,
            use_sun_for_all_shading: false,
            dim_font_name: DEFAULT_FONT_NAME.to_owned(),
            dim_font_flags: 0,
            dim_font_point_size: DEFAULT_FONT_POINT_SIZE,
            dim_font_use_world_size: false,
            dim_font_world_size: 1.0,
            text_font_name: DEFAULT_FONT_NAME.to_owned(),
            text_font_flags: 0,
            text_font_point_size: DEFAULT_FONT_POINT_SIZE,
            text_font_use_world_size: false,
            text_font_world_size: 1.0,
            saved_style_guid: DEFAULT_SAVED_STYLE_GUID.to_owned(),
            saved_style_name: DEFAULT_STYLE_NAME.to_owned(),
            saved_style_description: DEFAULT_STYLE_DESCRIPTION.to_owned(),
            saved_style_items: HashMap::new(),
            working_style_guid: DEFAULT_WORKING_STYLE_GUID.to_owned(),
            working_style_name: DEFAULT_STYLE_NAME.to_owned(),
            working_style_description: DEFAULT_STYLE_DESCRIPTION.to_owned(),
            working_style_items: HashMap::new(),
            active_style_changed: false,
            parsed_rendering_options: false,
            display_shadows: false,
            display_instance_axes: false,
            draw_profiles_only: false,
            inactive_fade: 0.70,
            instance_fade: 0.50,
            inactive_hidden: false,
            instance_hidden: false,
            display_fog: false,
            fog_color: DEFAULT_BACKGROUND_COLOR,
            fog_use_bk_color: true,
            fog_start_dist: -1.0,
            fog_end_dist: -1.0,
            display_text: true,
            display_dims: true,
            crease_angle_rad: DEFAULT_CREASE_ANGLE_RAD,
            show_view_name: true,
            geo_reference_entries: Vec::new(),
            model_attribute_dicts: Vec::new(),
            layer0_attribute_dicts: Vec::new(),
        }
    }
}

/// Serialized empty v17 `.skp` document together with every named splice position, field offset,
/// length, and MFC store-map slot `create` needs.
#[derive(Clone, Debug)]
pub struct BlankDocument {
    pub data: Vec<u8>,
    pub model_guid_offset: usize,
    pub pid_counter_offset: usize,
    pub next_pid: u64,
    pub no_scale_mask_offset: usize,
    pub unit_option_offsets: HashMap<&'static str, usize>,
    pub attr_container_slot: i32,
    pub attribute_named_slot: i32,
    pub ccamera_slot: i32,
    pub camera_body_offset: usize,
    pub camera_body_len: usize,
    pub rendering_options_offset: usize,
    pub rendering_options_len: usize,
    pub rendering_option_fields: Vec<(i32, usize, bool)>,
    pub material_count_pos: usize,
    pub material_insert_pos: usize,
    pub material_base_slot: i32,
    pub layer_count_pos: usize,
    pub orig_layer_count: usize,
    pub layer_insert_pos: usize,
    pub layer_writer_base_slot: i32,
    pub active_layer_ref_pos: usize,
    pub def_count_pos: usize,
    pub orig_def_count: usize,
    pub root_count_pos: usize,
    pub orig_root_count: usize,
    pub tail_pos: usize,
    pub scaffold_next_slot: i32,
    pub scaffold_class_slot: HashMap<&'static str, i32>,
    pub shadow_info_tail_rel: usize,
    pub shadow_info_len: usize,
    pub page_list_tail_rel: usize,
    pub font_tail_refs: Vec<usize>,
    pub style_object_tail_rel: usize,
    pub style_tail_refs: [usize; 2],
    pub tail_ref_positions: Vec<usize>,
    pub saved_style_guid_tail_rel: usize,
    pub working_style_guid_tail_rel: usize,
    pub saved_style_items_tail_rel: usize,
    pub working_style_items_tail_rel: usize,
    pub style_item_count: usize,
    pub dim_font_name: String,
    pub dim_font_flags: u16,
    pub dim_font_point_size: u32,
    pub dim_font_use_world_size: bool,
    pub dim_font_world_size: f64,
}

enum AttrVal {
    Bool(bool),
    Int32(i32),
    Double(f64),
}

struct BlankArchiveBuilder<'a> {
    d: &'a ClassicDefaults,
    buf: Vec<u8>,
    next_slot: i32,
    class_slot: HashMap<&'static str, i32>,
}

impl<'a> BlankArchiveBuilder<'a> {
    fn new(defaults: &'a ClassicDefaults) -> Self {
        Self {
            d: defaults,
            buf: Vec::with_capacity(6144),
            next_slot: 1,
            class_slot: HashMap::new(),
        }
    }

    fn u8(&mut self, value: u8) {
        self.buf.push(value);
    }

    fn u16(&mut self, value: u16) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn u32(&mut self, value: u32) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn i32(&mut self, value: i32) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn u64(&mut self, value: u64) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn f32(&mut self, value: f32) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn f64(&mut self, value: f64) {
        self.buf.extend_from_slice(&value.to_le_bytes());
    }

    fn rgba(&mut self, c: BlankColor4) {
        self.buf.extend_from_slice(&c);
    }

    fn uuid(&mut self, canonical_guid: &str) {
        self.buf
            .extend_from_slice(&uuid_to_bytes_le(canonical_guid));
    }

    fn str(&mut self, text: &str) {
        self.buf.extend_from_slice(&encode_utf16_str(text));
    }

    fn zeros(&mut self, count: usize) {
        self.buf.resize(self.buf.len() + count, 0);
    }

    fn alloc_slot(&mut self) -> i32 {
        let slot = self.next_slot;
        self.next_slot += 1;
        slot
    }

    fn null_ref(&mut self) {
        self.u16(0);
    }

    fn backref(&mut self, slot: i32) {
        if slot < 0x7FFF {
            self.u16(slot as u16);
        } else {
            self.u16(0x7FFF);
            self.u32(slot as u32);
        }
    }

    fn new_object(&mut self, class_name: &'static str, schema: u16) -> i32 {
        if let Some(&cslot) = self.class_slot.get(class_name) {
            if cslot < 0x7FFF {
                self.u16(0x8000 | (cslot as u16));
            } else {
                self.u16(0x7FFF);
                self.u32(0x8000_0000 | (cslot as u32));
            }
            return self.alloc_slot();
        }
        self.u16(0xFFFF);
        self.u16(schema);
        self.u16(class_name.len() as u16);
        self.buf.extend_from_slice(class_name.as_bytes());
        let cslot = self.alloc_slot();
        self.class_slot.insert(class_name, cslot);
        self.alloc_slot()
    }

    fn encode_pid(&mut self, pid: u64) {
        let bytes = pid.to_le_bytes();
        let mut mask = 0u8;
        let mut payload = [0u8; 8];
        let mut plen = 0usize;
        for (bit, &b) in bytes.iter().enumerate() {
            if b != 0 {
                mask |= 1 << bit;
                payload[plen] = b;
                plen += 1;
            }
        }
        self.u8(mask);
        self.buf.extend_from_slice(&payload[..plen]);
    }

    fn entity_preamble(&mut self, pid: u64) {
        self.null_ref();
        self.encode_pid(pid);
    }

    fn write_attr_entry(&mut self, key: &str, value: AttrVal) -> usize {
        self.str(key);
        match value {
            AttrVal::Bool(v) => {
                self.u8(ATTR_BOOL);
                let off = self.buf.len();
                self.u8(u8::from(v));
                off
            }
            AttrVal::Int32(v) => {
                self.u8(ATTR_INT32);
                let off = self.buf.len();
                self.i32(v);
                off
            }
            AttrVal::Double(v) => {
                self.u8(ATTR_DOUBLE);
                let off = self.buf.len();
                self.f64(v);
                off
            }
        }
    }

    fn write_classic_attr_entry(&mut self, key: &str, value: &ClassicAttrVal) {
        self.str(key);
        match value {
            ClassicAttrVal::Bool(v) => {
                self.u8(ATTR_BOOL);
                self.u8(u8::from(*v));
            }
            ClassicAttrVal::Int32(v) => {
                self.u8(ATTR_INT32);
                self.i32(*v);
            }
            ClassicAttrVal::Time(v) => {
                self.u8(ATTR_TIME);
                self.u32(*v);
            }
            ClassicAttrVal::Double(v) => {
                self.u8(ATTR_DOUBLE);
                self.f64(*v);
            }
            ClassicAttrVal::String(v) => {
                self.u8(ATTR_STRING);
                self.str(v);
            }
        }
    }

    fn write_typed_attr_value(&mut self, value: &AttributeValue) {
        match value {
            AttributeValue::Null => {
                self.u8(ATTR_NULL);
            }
            AttributeValue::Byte(v) => {
                self.u8(ATTR_BYTE);
                self.u8(*v);
            }
            AttributeValue::Short(v) => {
                self.u8(ATTR_SHORT);
                self.buf.extend_from_slice(&v.to_le_bytes());
            }
            AttributeValue::Int32(v) => {
                self.u8(ATTR_INT32);
                self.i32(*v);
            }
            AttributeValue::Float(v) => {
                self.u8(ATTR_FLOAT);
                self.f32(*v);
            }
            AttributeValue::Double(v) => {
                self.u8(ATTR_DOUBLE);
                self.f64(*v);
            }
            AttributeValue::Bool(v) => {
                self.u8(ATTR_BOOL);
                self.u8(u8::from(*v));
            }
            AttributeValue::Color(c) => {
                self.u8(ATTR_COLOR);
                self.rgba(*c);
            }
            AttributeValue::Timestamp(v) => {
                self.u8(ATTR_TIME);
                self.u32(*v);
            }
            AttributeValue::String(v) => {
                self.u8(ATTR_STRING);
                self.str(v);
            }
            AttributeValue::Length(v) => {
                self.u8(ATTR_LENGTH);
                self.f64(*v);
            }
            AttributeValue::Point3d(v) => {
                self.u8(ATTR_POINT3D);
                self.f64(v[0]);
                self.f64(v[1]);
                self.f64(v[2]);
            }
            AttributeValue::Vector3d(v) => {
                self.u8(ATTR_VECTOR3D);
                self.f64(v[0]);
                self.f64(v[1]);
                self.f64(v[2]);
            }
            AttributeValue::Array(items) => {
                self.u8(ATTR_ARRAY);
                self.u32(items.len() as u32);
                for elem in items {
                    self.write_typed_attr_value(elem);
                }
            }
        }
    }

    fn write_typed_attr_dict(&mut self, dict: &OrderedAttributeDict) {
        self.new_object("CAttributeNamed", 1);
        self.entity_preamble(0);
        self.u32(0);
        self.str(&dict.name);
        for (k, v) in &dict.entries {
            self.str(k);
            self.write_typed_attr_value(v);
        }
        self.str("");
        self.u32(0);
    }

    // ── document sections ────────────────────────────────────────────────────

    fn write_file_header(&mut self) -> usize {
        self.str(FILE_MAGIC_TEXT);
        self.str(VERSION_STRING_V17);
        let model_guid_offset = self.buf.len();
        self.uuid(&self.d.model_guid);
        self.str(""); // saved file path string (empty in a fresh document)
        self.u32(self.d.save_timestamp);
        model_guid_offset
    }

    fn write_version_map(&mut self) {
        self.new_object("CVersionMap", 0);
        for (cls_name, schema_ver) in VERSION_MAP_V17 {
            self.str(cls_name);
            self.u32(schema_ver);
        }
        self.str(VERSION_MAP_SENTINEL);
    }

    fn write_model_preamble(&mut self) -> (usize, usize) {
        self.u32(0); // model header word 0
        self.u32(1); // model header format flag (1 in v17+)
        self.u32(UTF16LE_CODEPAGE);
        self.u32(0); // preview thumbnail status (0 = none)
        let pid_counter_offset = self.buf.len();
        self.u64(INITIAL_NEXT_PERSISTENT_ID);
        self.null_ref(); // null model preview CDib pointer
        self.u32(1); // post-thumbnail model flag
        self.zeros(7); // reserved pre-behavior model header bytes (all 0)
        let no_scale_mask_offset = self.buf.len();
        self.u32(self.d.no_scale_mask);
        self.str(&self.d.model_description);
        self.u32(3); // options-manager format version
        (pid_counter_offset, no_scale_mask_offset)
    }

    fn write_options_providers(&mut self) -> HashMap<&'static str, usize> {
        self.u32(4); // four named SUOptionsProvider tables follow

        // 1. NamedOptions (empty)
        self.str("NamedOptions");
        self.str("");

        // 2. PageOptions
        self.str("PageOptions");
        self.write_attr_entry("ShowTransition", AttrVal::Bool(self.d.show_transition));
        self.write_attr_entry("TransitionTime", AttrVal::Double(self.d.transition_time));
        self.str("");

        // 3. SlideshowOptions
        self.str("SlideshowOptions");
        self.write_attr_entry("LoopSlideshow", AttrVal::Bool(self.d.loop_slideshow));
        self.write_attr_entry("SlideTime", AttrVal::Double(self.d.slide_time));
        self.str("");

        // 4. UnitsOptions
        self.str("UnitsOptions");
        let mut unit_offsets = HashMap::new();
        unit_offsets.insert(
            "LengthPrecision",
            self.write_attr_entry("LengthPrecision", AttrVal::Int32(self.d.length_precision)),
        );
        unit_offsets.insert(
            "LengthFormat",
            self.write_attr_entry("LengthFormat", AttrVal::Int32(self.d.length_format)),
        );
        unit_offsets.insert(
            "LengthUnit",
            self.write_attr_entry("LengthUnit", AttrVal::Int32(self.d.length_unit)),
        );
        self.write_attr_entry(
            "LengthSnapEnabled",
            AttrVal::Bool(self.d.length_snap_enabled),
        );
        self.write_attr_entry(
            "LengthSnapLength",
            AttrVal::Double(self.d.length_snap_length),
        );
        self.write_attr_entry("AnglePrecision", AttrVal::Int32(self.d.angle_precision));
        self.write_attr_entry("AngleSnapEnabled", AttrVal::Bool(self.d.angle_snap_enabled));
        self.write_attr_entry("SnapAngle", AttrVal::Double(self.d.snap_angle));
        self.write_attr_entry(
            "SuppressUnitsDisplay",
            AttrVal::Bool(self.d.suppress_units_display),
        );
        self.write_attr_entry("ForceInchDisplay", AttrVal::Bool(self.d.force_inch_display));
        unit_offsets.insert(
            "AreaUnit",
            self.write_attr_entry("AreaUnit", AttrVal::Int32(self.d.area_unit)),
        );
        unit_offsets.insert(
            "VolumeUnit",
            self.write_attr_entry("VolumeUnit", AttrVal::Int32(self.d.volume_unit)),
        );
        self.write_attr_entry("AreaPrecision", AttrVal::Int32(self.d.area_precision));
        self.write_attr_entry("VolumePrecision", AttrVal::Int32(self.d.volume_precision));
        self.str("");
        unit_offsets
    }

    fn write_model_properties(&mut self) {
        self.new_object("CAttributeContainer", 0);
        self.entity_preamble(0);

        self.new_object("CAttributeNamed", 1);
        self.entity_preamble(0);
        self.u32(0); // CAttribute flags
        self.str("ModelProperties");
        self.write_attr_entry("IsClassified", AttrVal::Bool(false));
        self.write_attr_entry("IsDynamic", AttrVal::Bool(false));
        self.write_attr_entry("IsLive", AttrVal::Bool(false));
        self.str(""); // end of CAttributeNamed entries

        self.null_ref(); // end of CAttributeContainer children
        self.zeros(6); // three null u16 fields before model CCamera
    }

    fn write_model_camera(&mut self) -> (usize, usize) {
        self.new_object("CCamera", 5);
        let body_offset = self.buf.len();
        let body = pack_camera_body(&CameraBodyParams {
            eye: self.d.camera_eye,
            target: self.d.camera_target,
            up: self.d.camera_up,
            clip_near: self.d.camera_clip_near,
            clip_far: self.d.camera_clip_far,
            perspective: self.d.camera_perspective,
            fov: self.d.camera_fov,
            ortho_height: self.d.camera_ortho_height,
            window_params: self.d.camera_window_params,
            aspect_ratio: self.d.camera_aspect_ratio,
            fov_is_height: self.d.camera_fov_is_height,
            camera_flag: self.d.camera_flag,
            description: &self.d.camera_description,
            image_width: self.d.camera_image_width,
            is_2d: self.d.camera_is_2d,
            scale_2d: self.d.camera_scale_2d,
            center_2d: self.d.camera_center_2d,
        });
        let body_len = body.len();
        self.buf.extend_from_slice(&body);
        (body_offset, body_len)
    }

    fn write_rendering_options(&mut self) -> (usize, usize, Vec<(i32, usize, bool)>) {
        self.entity_preamble(0); // CRenderingOptions CEntity preamble
        let ro_start = self.buf.len();
        let mut fields: Vec<(i32, usize, bool)> = Vec::with_capacity(41);
        let overrides = &self.d.working_style_items;

        let style_u8 = |default_val: u8, id: Option<i32>| -> u8 {
            if let Some(id) = id {
                if let Some(&ov) = overrides.get(&id) {
                    return u8::from(ov != 0.0);
                }
            }
            default_val
        };
        let style_u32 = |default_val: u32, id: Option<i32>| -> u32 {
            if let Some(id) = id {
                if let Some(&ov) = overrides.get(&id) {
                    return ov as i64 as u32;
                }
            }
            default_val
        };
        let style_f64 = |default_val: f64, id: i32| -> f64 {
            overrides.get(&id).copied().unwrap_or(default_val)
        };

        macro_rules! ro_u8 {
            ($val:expr) => {
                self.u8($val);
            };
            ($val:expr, $id:expr) => {{
                fields.push(($id, self.buf.len(), true));
                self.u8(style_u8($val, Some($id)));
            }};
        }
        macro_rules! ro_u32 {
            ($val:expr) => {
                self.u32($val);
            };
            ($val:expr, $id:expr) => {{
                fields.push(($id, self.buf.len(), false));
                self.u32(style_u32($val, Some($id)));
            }};
        }
        macro_rules! ro_rgba {
            ($color:expr) => {
                self.rgba($color);
            };
            ($color:expr, $id:expr) => {{
                fields.push(($id, self.buf.len(), false));
                if let Some(&ov) = overrides.get(&$id) {
                    self.rgba(unpack_abgr(ov));
                } else {
                    self.rgba($color);
                }
            }};
        }

        ro_u32!(2, 2001); // RenderMode: ShadedWithTextures
        ro_u8!(0, 2004); // ModelTransparency (X-ray)
        ro_u8!(1, 2005); // MaterialTransparency
        ro_u8!(0, 1012); // JitterEdges
        ro_u32!(1, 1000); // EdgeDisplayMode: show edges
        ro_rgba!(DEFAULT_BACKGROUND_COLOR, 4000); // BackgroundColor
        ro_rgba!(DEFAULT_FOREGROUND_COLOR, 1014); // ForegroundColor
        ro_rgba!(DEFAULT_HIGHLIGHT_COLOR, 7000); // HighlightColor
        ro_rgba!(DEFAULT_CONSTRUCTION_COLOR, 7002); // ConstructionColor
        ro_u8!(u8::from(self.d.display_shadows)); // DisplayShadows
        ro_u8!(u8::from(self.d.display_instance_axes)); // DisplayInstanceAxes
        ro_u8!(0, 7011); // DisplayColorByLayer (Color by Tag)
        ro_u8!(1, 2007); // Texture
        ro_u32!(1, 1002); // EdgeColorMode: all same
        ro_u8!(0, 1004); // ExtendLines
        ro_u32!(4, 1005); // LineExtension: 4 px
        ro_u8!(1, 1006); // DrawSilhouettes (Profiles)
        ro_u32!(2, 1007); // SilhouetteWidth: 2 px
        ro_u8!(0, 1008); // DrawDepthQue
        ro_u32!(3, 1009); // DepthQueWidth: 3 px
        ro_u8!(0, 1010); // DrawLineEnds (Endpoints)
        ro_u32!(4, 1011); // LineEndWidth: 4 px
        ro_u8!(u8::from(self.d.draw_profiles_only)); // DrawProfilesOnly
        ro_u8!(0, 7010); // DrawHidden
        self.u32(0); // reserved rendering-options word (0)
        ro_rgba!(DEFAULT_FACE_FRONT_COLOR, 2002); // FaceFrontColor
        ro_rgba!(DEFAULT_FACE_BACK_COLOR, 2003); // FaceBackColor
        self.f64(self.d.inactive_fade); // InactiveFade
        self.f64(self.d.instance_fade); // InstanceFade
        ro_u8!(u8::from(self.d.inactive_hidden)); // InactiveHidden
        ro_u8!(u8::from(self.d.instance_hidden)); // InstanceHidden
        ro_u8!(u8::from(self.d.display_fog)); // DisplayFog
        ro_rgba!(self.d.fog_color); // FogColor
        ro_u8!(u8::from(self.d.fog_use_bk_color)); // FogUseBkColor
        self.f64(self.d.fog_start_dist); // FogStartDist (-1 = automatic)
        self.f64(self.d.fog_end_dist); // FogEndDist (-1 = automatic)
        self.u32(1); // fog / stroke mode constant (1)
        ro_u32!(0, 1001); // EdgeType: standard strokes
        ro_u8!(1, 7008); // DisplaySketchAxes
        ro_u8!(u8::from(self.d.display_text)); // DisplayText
        ro_u8!(u8::from(self.d.display_dims)); // DisplayDims
        ro_u8!(0, 7012); // HideConstructionGeometry
        ro_rgba!(DEFAULT_SKY_COLOR, 4001); // SkyColor
        ro_rgba!(DEFAULT_HORIZON_COLOR, 4007); // HorizonColor
        ro_rgba!(DEFAULT_GROUND_COLOR, 4003); // GroundColor
        ro_u8!(0, 4002); // DrawHorizon
        ro_u8!(0, 4004); // DrawGround
        ro_u8!(1, 4006); // DrawUnderground
        ro_u32!(50, 4005); // GroundTransparency: 50
        ro_rgba!(DEFAULT_SECTION_ACTIVE_COLOR, 7003); // SectionActiveColor
        ro_rgba!(DEFAULT_SECTION_INACTIVE_COLOR, 7004); // SectionInactiveColor
        ro_rgba!(DEFAULT_SECTION_CUT_COLOR, 7005); // SectionDefaultCutColor
        ro_u32!(3, 7014); // SectionCutWidth: 3 px
        self.u32(style_u32(3, Some(7013))); // SectionDisplayMode: planes (1) | cuts (2)
        ro_u32!(0, 2006); // TransparencySort: faster (0)
        self.u8(style_u8(1, Some(1016))); // edge halo flag (style item 1016)
        self.f64(self.d.crease_angle_rad); // 15 deg in radians (crease / halo angle)
        ro_u8!(u8::from(self.d.show_view_name)); // ShowViewName: true
        ro_rgba!(DEFAULT_LOCKED_COLOR, 7001); // LockedColor
        ro_u8!(0, 5000); // DisplayWatermarks: false
        self.f64(style_f64(0.5, 2008)); // transparency factor (style item 2008)
        ro_u8!(0, 1015); // DrawBackEdges
        self.u8(style_u8(1, Some(8000))); // Match Photo background image (item 8000)
        self.f64(style_f64(1.0, 8001)); // Match Photo background opacity (item 8001)
        self.u8(style_u8(0, Some(8002))); // Match Photo foreground photo (item 8002)
        self.f64(style_f64(0.5, 8003)); // Match Photo foreground opacity (item 8003)

        let ro_len = self.buf.len() - ro_start;
        fields.sort_by_key(|&(id, _, _)| id);
        (ro_start, ro_len, fields)
    }

    fn write_component_and_material_manager(&mut self) -> (usize, usize, i32) {
        self.u32(0); // post-rendering-options word 0
        self.u32(1); // post-rendering-options word 1
        if !self.d.model_attribute_dicts.is_empty() {
            self.new_object("CAttributeContainer", 0);
            self.entity_preamble(0);
            for dict in &self.d.model_attribute_dicts {
                self.write_typed_attr_dict(dict);
            }
            self.null_ref();
            self.encode_pid(0);
        } else if !self.d.geo_reference_entries.is_empty() {
            self.new_object("CAttributeContainer", 0);
            self.entity_preamble(0);
            self.new_object("CAttributeNamed", 1);
            self.entity_preamble(0);
            self.u32(0);
            self.str("GeoReference");
            for (k, v) in &self.d.geo_reference_entries {
                self.write_classic_attr_entry(k, v);
            }
            self.str("");
            self.u32(0);
            self.null_ref();
            self.encode_pid(0);
        } else {
            self.entity_preamble(0); // CSketchUpModel CEntity preamble (null model attributes)
        }
        self.zeros(3); // CComponent base header pad (offsets 0..2)
        self.u8(1); // CComponent base flag 0
        self.u8(1); // CComponent base flag 1
        self.entity_preamble(0); // CMaterialManager CEntity preamble
        self.zeros(5); // CMaterialManager header pad
        let material_count_pos = self.buf.len();
        self.u32(0); // material_count = 0
        let material_insert_pos = self.buf.len();
        let material_base_slot = self.next_slot;
        (material_count_pos, material_insert_pos, material_base_slot)
    }

    fn write_layer_manager(
        &mut self,
    ) -> (usize, usize, usize, i32, usize, HashMap<&'static str, i32>) {
        self.null_ref(); // active material ref (null = default unpainted)
        self.entity_preamble(0); // CLayerManager CEntity preamble
        let layer_count_pos = self.buf.len();
        let orig_layer_count = 1usize;
        self.u32(orig_layer_count as u32);

        // Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
        let layer0_slot = self.new_object("CLayer", 3);
        let middle_class_slot = HashMap::from([("CLayer", self.class_slot["CLayer"])]);
        if !self.d.layer0_attribute_dicts.is_empty() {
            self.new_object("CAttributeContainer", 0);
            self.entity_preamble(0);
            for dict in &self.d.layer0_attribute_dicts {
                self.write_typed_attr_dict(dict);
            }
            self.null_ref();
            self.encode_pid(LAYER0_PID);
        } else {
            self.entity_preamble(LAYER0_PID);
        }
        self.str("Layer0");
        self.u8(u8::from(self.d.layer0_hidden));
        self.u16(0); // layer flags = 0
        self.encode_pid(LAYER0_MATERIAL_PID);
        self.str("Layer_Layer0");
        self.u16(0x0100); // embedded layer-colour material flag (256)
        self.rgba(self.d.layer0_color);
        self.str(""); // empty texture path
        self.u32(0); // colorize mode = 0
        self.u32(0); // colorize flags = 0
        self.f64(0.5); // default layer material alpha/transparency
        self.u8(0); // use_opacity = False
        self.u32(0); // layer trailer word = 0

        let layer_insert_pos = self.buf.len();
        let layer_writer_base_slot = self.next_slot;
        let active_layer_ref_pos = self.buf.len();
        self.backref(layer0_slot); // active layer back-ref -> Layer0
        (
            layer_count_pos,
            orig_layer_count,
            layer_insert_pos,
            layer_writer_base_slot,
            active_layer_ref_pos,
            middle_class_slot,
        )
    }

    fn write_definition_and_root_lists(&mut self) -> (usize, usize, usize, usize, usize, i32) {
        let def_count_pos = self.buf.len();
        let orig_def_count = 0usize;
        self.u32(orig_def_count as u32);

        let root_count_pos = self.buf.len();
        let orig_root_count = 0usize;
        self.u32(orig_root_count as u32);

        let tail_pos = self.buf.len();
        let scaffold_next_slot = self.next_slot;
        (
            def_count_pos,
            orig_def_count,
            root_count_pos,
            orig_root_count,
            tail_pos,
            scaffold_next_slot,
        )
    }

    fn write_shadow_info(&mut self, tail_pos: usize) -> (usize, usize, usize) {
        self.u32(0); // root CRelationship list count = 0
        self.u16(0); // root component closing word = 0
        self.entity_preamble(0); // CShadowInfo CEntity preamble

        let shadow_start = self.buf.len();
        self.u32(self.d.shadow_time);
        self.u8(u8::from(self.d.daylight_savings));
        self.str(&self.d.city);
        self.str(&self.d.country);
        self.f64(self.d.longitude);
        self.f64(self.d.latitude);
        self.f64(self.d.tz_offset);
        self.f64(self.d.north_angle);
        self.f64(self.d.north_dir_x);
        self.f64(self.d.north_dir_y);
        self.u8(u8::from(self.d.display_north));
        self.u8(u8::from(self.d.display_on_all_faces));
        self.u8(u8::from(self.d.display_on_ground_plane));
        self.u8(u8::from(self.d.edges_cast_shadows));
        self.u32(self.d.shadow_light);
        self.u32(self.d.shadow_dark);
        let shadow_len = self.buf.len() - shadow_start;

        let page_list_tail_rel = self.buf.len() - tail_pos;
        self.u8(u8::from(self.d.use_sun_for_all_shading));
        (shadow_start - tail_pos, shadow_len, page_list_tail_rel)
    }

    fn write_page_list(&mut self) {
        self.entity_preamble(0); // CPageList CEntity preamble
        self.u32(0); // page_count = 0
        self.null_ref(); // selected_page_ref = null
    }

    fn write_model_axes(&mut self) {
        self.zeros(3); // page-list closing bytes (0)
        self.entity_preamble(0); // CSketchCS CEntity preamble
        self.u8(1); // axis flag 0
        self.u8(1); // axis flag 1
        self.zeros(5); // axis header pad
        self.f64(0.0); // origin.x
        self.f64(0.0); // origin.y
        self.f64(0.0); // origin.z
        self.f64(1.0); // x_axis.x
        self.f64(0.0); // x_axis.y
        self.f64(0.0); // x_axis.z
        self.f64(0.0); // y_axis.x
        self.f64(1.0); // y_axis.y
        self.f64(0.0); // y_axis.z
        self.f64(0.0); // z_axis.x
        self.f64(0.0); // z_axis.y
        self.f64(1.0); // z_axis.z
        self.zeros(68); // empty post-axes model tables before CDimensionStyle
    }

    fn write_skfont(
        &mut self,
        face_name: &str,
        point_size: u32,
        pid: u64,
        flags: u16,
        use_world_size: bool,
        world_size: f64,
    ) -> i32 {
        let slot = self.new_object("CSkFont", 1);
        self.entity_preamble(pid);
        self.str(face_name);
        self.u16(flags);
        self.u32(point_size);
        self.u8(u8::from(use_world_size));
        self.f64(world_size);
        slot
    }

    fn write_dimension_style(&mut self) -> i32 {
        self.entity_preamble(0); // CDimensionStyle CEntity preamble
        let dim_font_slot = self.write_skfont(
            &self.d.dim_font_name,
            self.d.dim_font_point_size,
            DIM_STYLE_FONT_PID,
            self.d.dim_font_flags,
            self.d.dim_font_use_world_size,
            self.d.dim_font_world_size,
        );
        self.u8(0); // has_3d = False
        self.u8(1); // dimension text visibility / placement flag
        self.u32(4); // extension_line_offset = 4
        self.u32(8); // extension_line_overshoot = 8
        self.u32(1); // line_weight = 1
        self.u32(3); // arrow_type = 3 (closed arrow)
        self.u32(8); // arrow_size = 8
        self.u8(0); // highlight_non_associative = False
        self.rgba(DEFAULT_LOCKED_COLOR);
        self.u8(1); // show_radial_prefix = True
        self.u8(0); // hide_out_of_plane = False
        self.f64(0.5); // hide_out_of_plane_value = 0.5
        self.u8(0); // hide_small = False
        self.f64(8.0); // hide_small_value = 8.0
        self.rgba([48, 48, 48, 255]); // dimension colour = dark charcoal
        self.u8(0); // use_text_color = False
        self.zeros(3); // text alignment / flags = 0
        self.u8(1); // show_units = True
        self.zeros(3); // dimension-style trailer pad
        dim_font_slot
    }

    fn write_text_style_and_font_manager(
        &mut self,
        tail_pos: usize,
        dim_font_slot: i32,
    ) -> Vec<usize> {
        let mut font_refs = Vec::with_capacity(4);
        self.entity_preamble(0); // CTextStyle CEntity preamble

        // Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots grow.
        font_refs.push(self.buf.len() - tail_pos);
        let text_font_slot = self.write_skfont(
            &self.d.text_font_name,
            self.d.text_font_point_size,
            TEXT_STYLE_FONT_PID,
            self.d.text_font_flags,
            self.d.text_font_use_world_size,
            self.d.text_font_world_size,
        );
        self.u32(2); // leader_type = 2 (pushpin)
        self.u32(1); // display_leader = 1
        self.u8(0); // text-style flag = 0
        self.u32(3); // arrow_type = 3 (closed arrow)
        self.u8(1); // leader visibility flag = 1
        self.rgba([32, 32, 32, 255]); // text colour = dark charcoal
        self.rgba([32, 32, 32, 255]); // leader colour = dark charcoal
        font_refs.push(self.buf.len() - tail_pos);
        self.backref(text_font_slot);

        // CFontManager: [preamble][count = 2][dim_font ref][text_font ref][closing u16 = 0]
        self.entity_preamble(0);
        self.u32(2);
        font_refs.push(self.buf.len() - tail_pos);
        self.backref(dim_font_slot);
        font_refs.push(self.buf.len() - tail_pos);
        self.backref(text_font_slot);
        self.u16(0);
        font_refs
    }

    fn write_style_properties(
        &mut self,
        properties: &[(u32, Option<u32>, f64)],
        overrides: &HashMap<i32, f64>,
    ) -> usize {
        self.u32(properties.len() as u32);
        let items_start = self.buf.len();
        for &(key_id, kind, default_val) in properties {
            self.u32(key_id);
            let Some(kind) = kind else {
                self.u32(0);
                continue;
            };
            let value = overrides
                .get(&(key_id as i32))
                .copied()
                .unwrap_or(default_val);
            self.u32(1);
            self.u32(kind);
            match kind {
                STYLE_BOOL => self.u8(u8::from(value != 0.0)),
                STYLE_UINT32 => self.u32(value as i64 as u32),
                STYLE_FLOAT32 => self.f32(value as f32),
                STYLE_FLOAT64 => self.f64(value),
                _ => panic!("unsupported style property kind {kind}"),
            }
        }
        items_start
    }

    fn write_skp_style(
        &mut self,
        name: &str,
        description: &str,
        guid: &str,
        pid: u64,
        overrides: &HashMap<i32, f64>,
    ) -> (i32, usize, usize) {
        let slot = self.new_object("CSkpStyle", 2);
        self.entity_preamble(pid);
        let guid_offset = self.buf.len();
        self.uuid(guid);
        self.str(""); // source .style path
        self.u32(3); // style format version = 3
        self.str(name);
        self.str(description);
        let items_offset = self.write_style_properties(&DEFAULT_STYLE_PROPERTIES, overrides);
        (slot, guid_offset, items_offset)
    }

    fn write_style_manager(
        &mut self,
        tail_pos: usize,
    ) -> (usize, [usize; 2], usize, usize, usize, usize, usize) {
        self.entity_preamble(0); // CSkpStyleManager CEntity preamble
        self.u32(1); // saved style count = 1

        let style_object_tail_rel = self.buf.len() - tail_pos;
        let (saved_slot, saved_guid_off, saved_items_off) = self.write_skp_style(
            &self.d.saved_style_name,
            &self.d.saved_style_description,
            &self.d.saved_style_guid,
            SAVED_STYLE_PID,
            &self.d.saved_style_items,
        );

        let selected_ref_tail_rel = self.buf.len() - tail_pos;
        self.backref(saved_slot); // selected saved style back-ref

        let working_ref_tail_rel = self.buf.len() - tail_pos;
        let (_, working_guid_off, working_items_off) = self.write_skp_style(
            &self.d.working_style_name,
            &self.d.working_style_description,
            &self.d.working_style_guid,
            0,
            &self.d.working_style_items,
        );

        self.u8(u8::from(self.d.active_style_changed));
        (
            style_object_tail_rel,
            [selected_ref_tail_rel, working_ref_tail_rel],
            saved_guid_off - tail_pos,
            working_guid_off - tail_pos,
            saved_items_off - tail_pos,
            working_items_off - tail_pos,
            DEFAULT_STYLE_PROPERTIES.len(),
        )
    }

    fn write_watermark_manager_and_trailer(&mut self) {
        let display_wm = self
            .d
            .working_style_items
            .get(&5000)
            .is_some_and(|&v| v != 0.0);
        self.entity_preamble(0); // CWatermarkManager CEntity preamble
        self.u32(0); // watermark_count = 0
        self.u32(0); // watermark flags / selection = 0
        self.u8(u8::from(display_wm));
        self.u32(0); // closing model trailer = 0
    }
}

/// Build the empty classic SketchUp 2017 (v17) document with `defaults` and return its serialized
/// bytes alongside every splice offset and slot index.
pub fn build_blank_v17_with_defaults(defaults: &ClassicDefaults) -> BlankDocument {
    let mut b = BlankArchiveBuilder::new(defaults);
    let model_guid_offset = b.write_file_header();
    b.write_version_map();
    let (pid_counter_offset, no_scale_mask_offset) = b.write_model_preamble();
    let unit_option_offsets = b.write_options_providers();
    b.write_model_properties();
    let (camera_body_offset, camera_body_len) = b.write_model_camera();
    let (ro_offset, ro_len, ro_fields) = b.write_rendering_options();
    let (mat_count_pos, mat_insert_pos, mat_base_slot) = b.write_component_and_material_manager();
    let (
        layer_count_pos,
        orig_layer_count,
        layer_insert_pos,
        layer_writer_base_slot,
        active_layer_ref_pos,
        scaffold_class_slot,
    ) = b.write_layer_manager();
    let (
        def_count_pos,
        orig_def_count,
        root_count_pos,
        orig_root_count,
        tail_pos,
        scaffold_next_slot,
    ) = b.write_definition_and_root_lists();
    let (shadow_tail_rel, shadow_len, page_list_tail_rel) = b.write_shadow_info(tail_pos);
    b.write_page_list();
    b.write_model_axes();
    let dim_font_slot = b.write_dimension_style();
    let font_tail_refs = b.write_text_style_and_font_manager(tail_pos, dim_font_slot);
    let (
        style_object_tail_rel,
        style_tail_refs,
        saved_guid_tail_rel,
        working_guid_tail_rel,
        saved_items_tail_rel,
        working_items_tail_rel,
        style_item_count,
    ) = b.write_style_manager(tail_pos);
    b.write_watermark_manager_and_trailer();

    let mut tail_ref_positions = font_tail_refs.clone();
    tail_ref_positions.extend_from_slice(&style_tail_refs);

    BlankDocument {
        data: b.buf,
        model_guid_offset,
        pid_counter_offset,
        next_pid: INITIAL_NEXT_PERSISTENT_ID,
        no_scale_mask_offset,
        unit_option_offsets,
        attr_container_slot: b.class_slot["CAttributeContainer"],
        attribute_named_slot: b.class_slot["CAttributeNamed"],
        ccamera_slot: b.class_slot["CCamera"],
        camera_body_offset,
        camera_body_len,
        rendering_options_offset: ro_offset,
        rendering_options_len: ro_len,
        rendering_option_fields: ro_fields,
        material_count_pos: mat_count_pos,
        material_insert_pos: mat_insert_pos,
        material_base_slot: mat_base_slot,
        layer_count_pos,
        orig_layer_count,
        layer_insert_pos,
        layer_writer_base_slot,
        active_layer_ref_pos,
        def_count_pos,
        orig_def_count,
        root_count_pos,
        orig_root_count,
        tail_pos,
        scaffold_next_slot,
        scaffold_class_slot,
        shadow_info_tail_rel: shadow_tail_rel,
        shadow_info_len: shadow_len,
        page_list_tail_rel,
        font_tail_refs,
        style_object_tail_rel,
        style_tail_refs,
        tail_ref_positions,
        saved_style_guid_tail_rel: saved_guid_tail_rel,
        working_style_guid_tail_rel: working_guid_tail_rel,
        saved_style_items_tail_rel: saved_items_tail_rel,
        working_style_items_tail_rel: working_items_tail_rel,
        style_item_count,
        dim_font_name: defaults.dim_font_name.clone(),
        dim_font_flags: defaults.dim_font_flags,
        dim_font_point_size: defaults.dim_font_point_size,
        dim_font_use_world_size: defaults.dim_font_use_world_size,
        dim_font_world_size: defaults.dim_font_world_size,
    }
}

/// Build the empty classic SketchUp 2017 (v17) document with OpenSKP's defaults.
pub fn build_blank_v17() -> BlankDocument {
    build_blank_v17_with_defaults(&ClassicDefaults::default())
}

// ── classic defaults extraction for open_existing() ──────────────────────────

fn read_u16_le(data: &[u8], pos: usize) -> u16 {
    u16::from_le_bytes([data[pos], data[pos + 1]])
}

fn read_u32_le(data: &[u8], pos: usize) -> u32 {
    u32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]])
}

fn read_i32_le(data: &[u8], pos: usize) -> i32 {
    i32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]])
}

fn read_f32_le(data: &[u8], pos: usize) -> f32 {
    f32::from_le_bytes([data[pos], data[pos + 1], data[pos + 2], data[pos + 3]])
}

fn read_f64_le(data: &[u8], pos: usize) -> f64 {
    f64::from_le_bytes(data[pos..pos + 8].try_into().expect("8-byte f64 slice"))
}

fn find_subslice(haystack: &[u8], needle: &[u8], start: usize, end: usize) -> Option<usize> {
    let end = end.min(haystack.len());
    if needle.is_empty() || end <= start || end - start < needle.len() {
        return None;
    }
    haystack[start..end]
        .windows(needle.len())
        .position(|w| w == needle)
        .map(|rel| start + rel)
}

fn find_class_decl(
    raw: &[u8],
    class_name: &str,
    min_schema: u16,
    max_schema: u16,
) -> Option<usize> {
    let name_bytes = class_name.as_bytes();
    let name_len = name_bytes.len();
    if raw.len() < 6 + name_len {
        return None;
    }
    let limit = raw.len() - (6 + name_len);
    for i in 0..=limit {
        if raw[i] != 0xFF || raw[i + 1] != 0xFF {
            continue;
        }
        let schema = read_u16_le(raw, i + 2);
        if !(min_schema..=max_schema).contains(&schema) {
            continue;
        }
        if usize::from(read_u16_le(raw, i + 4)) != name_len {
            continue;
        }
        if &raw[i + 6..i + 6 + name_len] == name_bytes {
            return Some(i);
        }
    }
    None
}

fn find_style_fmt_marker(raw: &[u8], start: usize) -> Option<usize> {
    if raw.len() < 7 || start > raw.len() - 7 {
        return None;
    }
    raw[start..]
        .windows(7)
        .position(|w| {
            (1..=5).contains(&w[0])
                && w[1] == 0
                && w[2] == 0
                && w[3] == 0
                && w[4] == 0xFF
                && w[5] == 0xFE
                && w[6] == 0xFF
        })
        .map(|rel| start + rel)
}

fn read_utf16_at(data: &[u8], pos: usize) -> Option<(String, usize)> {
    if pos + 4 > data.len() || data[pos..pos + 3] != UTF16_STRING_MARKER {
        return None;
    }
    let mut count = u32::from(data[pos + 3]);
    let mut p = pos + 4;
    if count == 0xFF {
        if p + 2 > data.len() {
            return None;
        }
        count = u32::from(read_u16_le(data, p));
        p += 2;
        if count == 0xFFFF {
            if p + 4 > data.len() {
                return None;
            }
            count = read_u32_le(data, p);
            p += 4;
        }
    }
    if count > 16_384 {
        return None;
    }
    let byte_len = (count as usize) * 2;
    let end = p + byte_len;
    if end > data.len() {
        return None;
    }
    let mut units = Vec::with_capacity(count as usize);
    for i in 0..(count as usize) {
        units.push(read_u16_le(data, p + i * 2));
    }
    Some((String::from_utf16_lossy(&units), end))
}

fn skip_pid_at(data: &[u8], pos: usize, has_pid: bool) -> Option<usize> {
    if !has_pid {
        return Some(pos);
    }
    let &mask = data.get(pos)?;
    let p = pos + 1 + (mask.count_ones() as usize);
    (p <= data.len()).then_some(p)
}

#[derive(Clone, Debug)]
struct ParsedSkFont {
    face_name: String,
    flags: u16,
    point_size: u32,
    use_world_size: bool,
    world_size: f64,
    end: usize,
}

fn parse_skfont_body_at(
    data: &[u8],
    pos: usize,
    has_pid: bool,
    has_preamble: bool,
) -> Option<ParsedSkFont> {
    let p0 = if has_preamble {
        if pos + 2 > data.len() || read_u16_le(data, pos) != 0 {
            return None;
        }
        skip_pid_at(data, pos + 2, has_pid)?
    } else {
        pos
    };
    let (face_name, p) = read_utf16_at(data, p0)?;
    if face_name.is_empty()
        || face_name.len() > 128
        || face_name.bytes().any(|b| b < 32)
        || p + 15 > data.len()
    {
        return None;
    }
    let flags = read_u16_le(data, p);
    let point_size = read_u32_le(data, p + 2);
    let use_world_u8 = data[p + 6];
    let world_size = read_f64_le(data, p + 7);
    if flags > 15 || !(1..=512).contains(&point_size) || use_world_u8 > 1 {
        return None;
    }
    if !world_size.is_finite() || world_size <= 0.0 || world_size > 1e6 {
        return None;
    }
    Some(ParsedSkFont {
        face_name,
        flags,
        point_size,
        use_world_size: use_world_u8 != 0,
        world_size,
        end: p + 15,
    })
}

fn parse_rendering_options_at(
    raw: &[u8],
    pos: usize,
    ver: i32,
    ro_schema: i32,
    has_pid: bool,
    defaults: &mut ClassicDefaults,
    seed_pre_style_defaults: bool,
) -> bool {
    let mut rp = if ver >= 6 {
        if pos + 2 > raw.len() || read_u16_le(raw, pos) != 0 {
            return false;
        }
        let Some(rp0) = skip_pid_at(raw, pos + 2, has_pid) else {
            return false;
        };
        rp0
    } else {
        pos
    };

    if rp + 45 > raw.len() {
        return false;
    }

    let mut style_out: HashMap<i32, f64> = HashMap::new();
    if seed_pre_style_defaults {
        style_out.insert(1008, 0.0);
        style_out.insert(1009, 4.0);
        style_out.insert(1010, 0.0);
        style_out.insert(1011, 5.0);
        style_out.insert(1001, 0.0);
        style_out.insert(7008, 1.0);
        style_out.insert(7012, 0.0);
        style_out.insert(4007, f64::from(pack_abgr([0, 0, 0, 0])));
        style_out.insert(7001, f64::from(pack_abgr([255, 0, 0, 255])));
        style_out.insert(5000, 1.0);
        style_out.insert(2008, 0.5);
        style_out.insert(1015, 0.0);
    }

    let render_mode = read_u32_le(raw, rp);
    rp += 4;
    if render_mode > 6 {
        return false;
    }
    style_out.insert(2001, f64::from(render_mode));

    let model_transp = raw[rp];
    let mat_transp = raw[rp + 1];
    rp += 2;
    if model_transp > 1 || mat_transp > 1 {
        return false;
    }
    style_out.insert(2004, f64::from(u8::from(model_transp != 0)));
    style_out.insert(2005, f64::from(u8::from(mat_transp != 0)));

    if rp >= raw.len() {
        return false;
    }
    let jitter = raw[rp];
    rp += 1;
    if jitter > 1 {
        return false;
    }
    style_out.insert(1012, f64::from(u8::from(jitter != 0)));

    if ro_schema >= 38 {
        if rp >= raw.len() || raw[rp] > 1 {
            return false;
        }
        rp += 1; // SectionCutDrawEdges (v19+)
    }

    if rp + 24 > raw.len() {
        return false;
    }
    let edge_disp = read_u32_le(raw, rp);
    rp += 4;
    if edge_disp > 4 {
        return false;
    }
    style_out.insert(1000, f64::from(edge_disp));

    for sid in [4000, 1014, 7000, 7002] {
        let c = [raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]];
        style_out.insert(sid, f64::from(pack_abgr(c)));
        rp += 4;
    }

    if rp + 18 > raw.len() {
        return false;
    }
    let disp_shadows = raw[rp];
    let disp_inst_axes = raw[rp + 1];
    let cbt = raw[rp + 2];
    let tex_flag = raw[rp + 3];
    rp += 4;
    if [disp_shadows, disp_inst_axes, cbt, tex_flag]
        .iter()
        .any(|&b| b > 1)
    {
        return false;
    }
    let edge_color_mode = read_u32_le(raw, rp);
    rp += 4;
    let extend_lines = raw[rp];
    rp += 1;
    let line_ext = read_u32_le(raw, rp);
    rp += 4;
    let draw_sil = raw[rp];
    rp += 1;
    let sil_width = read_u32_le(raw, rp);
    rp += 4;
    if extend_lines > 1 || draw_sil > 1 || edge_color_mode > 4 {
        return false;
    }

    style_out.insert(7011, f64::from(u8::from(cbt != 0)));
    style_out.insert(2007, f64::from(u8::from(tex_flag != 0)));
    style_out.insert(1002, f64::from(edge_color_mode));
    style_out.insert(1004, f64::from(u8::from(extend_lines != 0)));
    style_out.insert(1005, f64::from(line_ext));
    style_out.insert(1006, f64::from(u8::from(draw_sil != 0)));
    style_out.insert(1007, f64::from(sil_width));

    let mut draw_profiles_only = 0u8;
    if ro_schema >= 28 {
        if rp + 11 > raw.len() {
            return false;
        }
        let dq = raw[rp];
        let dq_w = read_u32_le(raw, rp + 1);
        let le = raw[rp + 5];
        let le_w = read_u32_le(raw, rp + 6);
        draw_profiles_only = raw[rp + 10];
        rp += 11;
        if dq > 1 || le > 1 || draw_profiles_only > 1 {
            return false;
        }
        style_out.insert(1008, f64::from(u8::from(dq != 0)));
        style_out.insert(1009, f64::from(dq_w));
        style_out.insert(1010, f64::from(u8::from(le != 0)));
        style_out.insert(1011, f64::from(le_w));
    }

    if rp >= raw.len() {
        return false;
    }
    let draw_hidden = raw[rp];
    rp += 1;
    if draw_hidden > 1 {
        return false;
    }
    let mut draw_hidden_obj = draw_hidden;
    if ro_schema >= 39 {
        if rp >= raw.len() || raw[rp] > 1 {
            return false;
        }
        draw_hidden_obj = raw[rp];
        rp += 1;
    }
    style_out.insert(
        7010,
        f64::from(u8::from(draw_hidden != 0 || draw_hidden_obj != 0)),
    );
    style_out.insert(7017, f64::from(u8::from(draw_hidden != 0)));
    style_out.insert(7018, f64::from(u8::from(draw_hidden_obj != 0)));

    if rp + 30 > raw.len() {
        return false;
    }
    rp += 4; // reserved u32
    style_out.insert(
        2002,
        f64::from(pack_abgr([raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]])),
    );
    rp += 4;
    style_out.insert(
        2003,
        f64::from(pack_abgr([raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]])),
    );
    rp += 4;
    let inactive_fade = read_f64_le(raw, rp);
    let instance_fade = read_f64_le(raw, rp + 8);
    rp += 16;
    let inactive_hidden = raw[rp];
    let instance_hidden = raw[rp + 1];
    rp += 2;
    if !inactive_fade.is_finite()
        || !instance_fade.is_finite()
        || inactive_hidden > 1
        || instance_hidden > 1
    {
        return false;
    }

    let mut display_fog = 0u8;
    let mut fog_color = defaults.fog_color;
    let mut fog_use_bk = 1u8;
    let mut fog_start = -1.0;
    let mut fog_end = -1.0;
    let mut display_text = 1u8;
    let mut display_dims = 1u8;
    if ro_schema >= 32 {
        if rp + 34 > raw.len() {
            return false;
        }
        display_fog = raw[rp];
        fog_color = [raw[rp + 1], raw[rp + 2], raw[rp + 3], raw[rp + 4]];
        fog_use_bk = raw[rp + 5];
        fog_start = read_f64_le(raw, rp + 6);
        fog_end = read_f64_le(raw, rp + 14);
        let edge_type = read_u32_le(raw, rp + 26);
        let disp_axes = raw[rp + 30];
        display_text = raw[rp + 31];
        display_dims = raw[rp + 32];
        let hide_cgeom = raw[rp + 33];
        rp += 34;
        if !fog_start.is_finite()
            || !fog_end.is_finite()
            || [
                display_fog,
                fog_use_bk,
                disp_axes,
                display_text,
                display_dims,
                hide_cgeom,
            ]
            .iter()
            .any(|&b| b > 1)
        {
            return false;
        }
        style_out.insert(1001, f64::from(edge_type));
        style_out.insert(7008, f64::from(u8::from(disp_axes != 0)));
        style_out.insert(7012, f64::from(u8::from(hide_cgeom != 0)));
    }

    if rp + 4 > raw.len() {
        return false;
    }
    style_out.insert(
        4001,
        f64::from(pack_abgr([raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]])),
    );
    rp += 4;
    if ro_schema >= 25 {
        if rp + 4 > raw.len() {
            return false;
        }
        style_out.insert(
            4007,
            f64::from(pack_abgr([raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]])),
        );
        rp += 4;
    }

    if rp + 31 > raw.len() {
        return false;
    }
    style_out.insert(
        4003,
        f64::from(pack_abgr([raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]])),
    );
    rp += 4;
    let draw_horizon = raw[rp];
    let draw_ground = raw[rp + 1];
    let draw_under = raw[rp + 2];
    rp += 3;
    if draw_horizon > 1 || draw_ground > 1 || draw_under > 1 {
        return false;
    }
    let ground_transp = read_u32_le(raw, rp);
    rp += 4;
    style_out.insert(4002, f64::from(u8::from(draw_horizon != 0)));
    style_out.insert(4004, f64::from(u8::from(draw_ground != 0)));
    style_out.insert(4006, f64::from(u8::from(draw_under != 0)));
    style_out.insert(4005, f64::from(ground_transp));

    for sid in [7003, 7004, 7005] {
        let c = [raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]];
        style_out.insert(sid, f64::from(pack_abgr(c)));
        rp += 4;
    }
    let sec_cut_w = read_u32_le(raw, rp);
    let sec_disp_mode = read_u32_le(raw, rp + 4);
    rp += 8;
    style_out.insert(7014, f64::from(sec_cut_w));
    style_out.insert(7013, f64::from(sec_disp_mode));

    if ro_schema >= 37 {
        if rp + 5 > raw.len() {
            return false;
        }
        let c = [raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]];
        style_out.insert(7016, f64::from(pack_abgr(c)));
        let sec_filled = raw[rp + 4];
        rp += 5;
        if sec_filled > 1 {
            return false;
        }
        style_out.insert(7015, f64::from(u8::from(sec_filled != 0)));
    }

    if rp + 14 > raw.len() {
        return false;
    }
    let transp_sort = read_u32_le(raw, rp);
    let edge_halo = raw[rp + 4];
    let crease_angle = read_f64_le(raw, rp + 5);
    let show_view_name = raw[rp + 13];
    rp += 14;
    if edge_halo > 1 || show_view_name > 1 || !crease_angle.is_finite() {
        return false;
    }
    style_out.insert(2006, f64::from(transp_sort));
    style_out.insert(1016, f64::from(u8::from(edge_halo != 0)));

    if ro_schema >= 28 {
        if rp + 4 > raw.len() {
            return false;
        }
        let c = [raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]];
        style_out.insert(7001, f64::from(pack_abgr(c)));
        rp += 4;
    }
    if ro_schema >= 32 {
        if rp >= raw.len() || raw[rp] > 1 {
            return false;
        }
        style_out.insert(5000, f64::from(u8::from(raw[rp] != 0)));
        rp += 1;
    }
    if ro_schema >= 35 {
        if rp + 8 > raw.len() {
            return false;
        }
        let tfac = read_f64_le(raw, rp);
        rp += 8;
        if !tfac.is_finite() {
            return false;
        }
        style_out.insert(2008, tfac);
    }
    if ro_schema >= 36 {
        if rp + 19 > raw.len() {
            return false;
        }
        let dbe = raw[rp];
        let mp_bg = raw[rp + 1];
        let mp_bg_op = read_f64_le(raw, rp + 2);
        let mp_fg = raw[rp + 10];
        let mp_fg_op = read_f64_le(raw, rp + 11);
        if dbe > 1 || mp_bg > 1 || mp_fg > 1 || !mp_bg_op.is_finite() || !mp_fg_op.is_finite() {
            return false;
        }
        style_out.insert(1015, f64::from(u8::from(dbe != 0)));
        style_out.insert(8000, f64::from(u8::from(mp_bg != 0)));
        style_out.insert(8001, mp_bg_op);
        style_out.insert(8002, f64::from(u8::from(mp_fg != 0)));
        style_out.insert(8003, mp_fg_op);
    }

    defaults.display_shadows = disp_shadows != 0;
    defaults.display_instance_axes = disp_inst_axes != 0;
    defaults.draw_profiles_only = draw_profiles_only != 0;
    defaults.inactive_fade = inactive_fade;
    defaults.instance_fade = instance_fade;
    defaults.inactive_hidden = inactive_hidden != 0;
    defaults.instance_hidden = instance_hidden != 0;
    defaults.display_fog = display_fog != 0;
    defaults.fog_color = fog_color;
    defaults.fog_use_bk_color = fog_use_bk != 0;
    defaults.fog_start_dist = fog_start;
    defaults.fog_end_dist = fog_end;
    defaults.display_text = display_text != 0;
    defaults.display_dims = display_dims != 0;
    defaults.crease_angle_rad = crease_angle;
    defaults.show_view_name = show_view_name != 0;

    for (sid, sval) in style_out {
        defaults.working_style_items.insert(sid, sval);
        defaults.saved_style_items.entry(sid).or_insert(sval);
    }
    true
}

/// Extract document-level classic `.skp` defaults from raw archive bytes.
pub fn extract_classic_defaults(raw: &[u8]) -> ClassicDefaults {
    let mut defaults = ClassicDefaults::default();

    let Some((magic, p0)) = read_utf16_at(raw, 0) else {
        return defaults;
    };
    if magic != FILE_MAGIC_TEXT {
        return defaults;
    }
    let Some((ver_str, p)) = read_utf16_at(raw, p0) else {
        return defaults;
    };
    let ver: i32 = ver_str
        .strip_prefix('{')
        .and_then(|s| s.split('.').next())
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let has_pid = ver >= 17;

    // 1. Header GUID, timestamp, and CVersionMap schema table.
    const VMAP_DECL: [u8; 17] = [
        0xFF, 0xFF, 0x00, 0x00, 0x0B, 0x00, b'C', b'V', b'e', b'r', b's', b'i', b'o', b'n', b'M',
        b'a', b'p',
    ];
    let mut vmap: HashMap<String, i32> = HashMap::new();
    let mut vmap_end: Option<usize> = None;
    let vmap_decl_pos = find_subslice(raw, &VMAP_DECL, p, raw.len());
    if p + 20 <= raw.len() {
        if let Some((_, note_end)) = read_utf16_at(raw, p + 16) {
            let after_ts = note_end + 4;
            if after_ts + VMAP_DECL.len() <= raw.len()
                && raw[after_ts..after_ts + VMAP_DECL.len()] == VMAP_DECL
            {
                defaults.model_guid = bytes_le_to_uuid(raw, p);
                defaults.has_model_guid = true;
                defaults.save_timestamp = read_u32_le(raw, note_end);
            }
        }
    }
    if let Some(vmap_decl_pos) = vmap_decl_pos {
        let mut vp = vmap_decl_pos + VMAP_DECL.len();
        while vp < raw.len() {
            let Some((cname, next_vp)) = read_utf16_at(raw, vp) else {
                break;
            };
            vp = next_vp;
            if cname == VERSION_MAP_SENTINEL {
                vmap_end = Some(vp);
                break;
            }
            if vp + 4 > raw.len() {
                break;
            }
            vmap.insert(cname, read_u32_le(raw, vp) as i32);
            vp += 4;
        }
    }

    // 2. Model CCamera (CCamera class declaration in v4+, or inline SU3 camera after CVersionMap).
    let cam_decl = find_class_decl(raw, "CCamera", 1, 5);
    let mut cam_end: Option<usize> = None;
    if let Some(cam_decl) = cam_decl {
        let cam_schema = read_u16_le(raw, cam_decl + 2);
        let cp = cam_decl + 6 + 7;
        if cp + 139 <= raw.len() {
            let ex = read_f64_le(raw, cp);
            let ey = read_f64_le(raw, cp + 8);
            let ez = read_f64_le(raw, cp + 16);
            let tx = read_f64_le(raw, cp + 24);
            let ty = read_f64_le(raw, cp + 32);
            let tz = read_f64_le(raw, cp + 40);
            let ux = read_f64_le(raw, cp + 48);
            let uy = read_f64_le(raw, cp + 56);
            let uz = read_f64_le(raw, cp + 64);
            let cnear = read_f64_le(raw, cp + 72);
            let cfar = read_f64_le(raw, cp + 80);
            let persp = raw[cp + 88];
            let fov = read_f64_le(raw, cp + 89);
            let ortho_h = read_f64_le(raw, cp + 97);
            let wx = read_f64_le(raw, cp + 105);
            let wy = read_f64_le(raw, cp + 113);
            let wz = read_f64_le(raw, cp + 121);
            let aspect = read_f64_le(raw, cp + 129);
            let fov_h = raw[cp + 137];
            let cflag = raw[cp + 138];
            let floats_ok = [
                ex, ey, ez, tx, ty, tz, ux, uy, uz, cnear, cfar, fov, ortho_h, wx, wy, wz, aspect,
            ]
            .iter()
            .all(|v| v.is_finite());
            if let Some((desc, cp2)) = read_utf16_at(raw, cp + 139) {
                if floats_ok && fov > 0.0 && ortho_h >= 0.0 {
                    defaults.camera_eye = [ex, ey, ez];
                    defaults.camera_target = [tx, ty, tz];
                    defaults.camera_up = [ux, uy, uz];
                    defaults.camera_clip_near = cnear;
                    defaults.camera_clip_far = cfar;
                    defaults.camera_perspective = persp != 0;
                    defaults.camera_fov = fov;
                    defaults.camera_ortho_height = ortho_h;
                    defaults.camera_window_params = [wx, wy, wz];
                    defaults.camera_aspect_ratio = aspect;
                    defaults.camera_fov_is_height = fov_h != 0;
                    defaults.camera_flag = cflag;
                    defaults.camera_description = desc;
                    let tail_cam_bytes = if ver >= 6 { 33 } else { 10 };
                    if cp2 + tail_cam_bytes <= raw.len() {
                        cam_end = Some(cp2 + tail_cam_bytes);
                        if cam_schema >= 3 && ver >= 6 {
                            let iw = read_f64_le(raw, cp2);
                            let is2d = raw[cp2 + 8];
                            let s2d = read_f64_le(raw, cp2 + 9);
                            let cx2d = read_f64_le(raw, cp2 + 17);
                            let cy2d = read_f64_le(raw, cp2 + 25);
                            if [iw, s2d, cx2d, cy2d].iter().all(|v| v.is_finite()) {
                                defaults.camera_image_width = iw;
                                defaults.camera_is_2d = is2d != 0;
                                defaults.camera_scale_2d = s2d;
                                defaults.camera_center_2d = [cx2d, cy2d];
                            }
                        }
                    }
                }
            }
        }
    } else if ver == 3 {
        if let Some(vmap_end) = vmap_end.filter(|&ve| ve + 21 <= raw.len()) {
            let mut sp3 = vmap_end + 12; // u32(0), u32(1), u32(codepage)
            let prev_ref = read_u16_le(raw, sp3);
            sp3 += 2;
            if prev_ref == 0xFFFF && sp3 + 12 <= raw.len() {
                let cname_len = usize::from(read_u16_le(raw, sp3 + 2));
                sp3 += 4 + cname_len;
                if sp3 + 8 <= raw.len() {
                    let dib_len = read_u32_le(raw, sp3 + 4) as usize;
                    sp3 = sp3.saturating_add(8).saturating_add(dib_len);
                }
            }
            if sp3 + 7 <= raw.len() {
                sp3 += 7; // u32(1) + 3 zero bytes
                if let Some((desc3, cp3)) = read_utf16_at(raw, sp3) {
                    if cp3 + 129 <= raw.len() {
                        defaults.model_description = desc3;
                        let ex = read_f64_le(raw, cp3);
                        let ey = read_f64_le(raw, cp3 + 8);
                        let ez = read_f64_le(raw, cp3 + 16);
                        let dx = read_f64_le(raw, cp3 + 24);
                        let dy = read_f64_le(raw, cp3 + 32);
                        let dz = read_f64_le(raw, cp3 + 40);
                        let ux = read_f64_le(raw, cp3 + 48);
                        let uy = read_f64_le(raw, cp3 + 56);
                        let uz = read_f64_le(raw, cp3 + 64);
                        let cnear = read_f64_le(raw, cp3 + 72);
                        let cfar = read_f64_le(raw, cp3 + 80);
                        let persp = raw[cp3 + 88];
                        let fov = read_f64_le(raw, cp3 + 89);
                        let ortho_h = read_f64_le(raw, cp3 + 97);
                        let wx = read_f64_le(raw, cp3 + 105);
                        let wy = read_f64_le(raw, cp3 + 113);
                        let wz = read_f64_le(raw, cp3 + 121);
                        let floats3_ok = [
                            ex, ey, ez, dx, dy, dz, ux, uy, uz, cnear, cfar, fov, ortho_h, wx, wy,
                            wz,
                        ]
                        .iter()
                        .all(|v| v.is_finite());
                        let dlen3 = (dx * dx + dy * dy + dz * dz).sqrt();
                        if floats3_ok && dlen3 > 1e-12 && fov > 0.0 && ortho_h >= 0.0 {
                            defaults.camera_eye = [ex, ey, ez];
                            defaults.camera_target =
                                [ex + dx / dlen3, ey + dy / dlen3, ez + dz / dlen3];
                            defaults.camera_up = [ux, uy, uz];
                            defaults.camera_clip_near = cnear;
                            defaults.camera_clip_far = cfar;
                            defaults.camera_perspective = persp != 0;
                            defaults.camera_fov = fov;
                            defaults.camera_ortho_height = ortho_h;
                            defaults.camera_window_params = [wx, wy, wz];
                            cam_end = Some(cp3 + 129);
                        }
                    }
                }
            }
        }
    }

    let prefix_end = cam_decl
        .or(cam_end)
        .unwrap_or_else(|| raw.len().min(65_536));

    // 3. OptionsProviders (in prefix before CCamera on v7+, or in document tail on v3..v6).
    let read_provider = |pname: &str| -> HashMap<String, f64> {
        let marker = encode_utf16_str(pname);
        let (idx, limit) = if let Some(i) = find_subslice(raw, &marker, 0, prefix_end) {
            (i, prefix_end)
        } else if let Some(i) = find_subslice(raw, &marker, 0, raw.len()) {
            (i, raw.len())
        } else {
            return HashMap::new();
        };
        let mut entries = HashMap::new();
        let mut op = idx + marker.len();
        while op < limit {
            let Some((key, next_op)) = read_utf16_at(raw, op) else {
                return HashMap::new();
            };
            op = next_op;
            if key.is_empty() {
                return entries;
            }
            if op >= limit {
                return HashMap::new();
            }
            let tag = raw[op];
            op += 1;
            if tag == ATTR_BOOL && op < limit {
                entries.insert(key, f64::from(u8::from(raw[op] != 0)));
                op += 1;
            } else if tag == ATTR_INT32 && op + 4 <= limit {
                entries.insert(key, f64::from(read_i32_le(raw, op)));
                op += 4;
            } else if tag == ATTR_DOUBLE && op + 8 <= limit {
                entries.insert(key, read_f64_le(raw, op));
                op += 8;
            } else {
                return HashMap::new();
            }
        }
        HashMap::new()
    };

    let page_opts = read_provider("PageOptions");
    if let Some(&v) = page_opts.get("ShowTransition") {
        defaults.show_transition = v != 0.0;
    }
    if let Some(&v) = page_opts.get("TransitionTime") {
        defaults.transition_time = v;
    }

    let slide_opts = read_provider("SlideshowOptions");
    if let Some(&v) = slide_opts.get("LoopSlideshow") {
        defaults.loop_slideshow = v != 0.0;
    }
    if let Some(&v) = slide_opts.get("SlideTime") {
        defaults.slide_time = v;
    }

    let unit_opts = read_provider("UnitsOptions");
    if let Some(&v) = unit_opts.get("LengthPrecision") {
        defaults.length_precision = v as i32;
    }
    if let Some(&v) = unit_opts.get("LengthFormat") {
        defaults.length_format = v as i32;
    }
    if let Some(&v) = unit_opts.get("LengthUnit") {
        defaults.length_unit = v as i32;
    }
    if let Some(&v) = unit_opts.get("LengthSnapEnabled") {
        defaults.length_snap_enabled = v != 0.0;
    }
    if let Some(&v) = unit_opts.get("LengthSnapLength") {
        defaults.length_snap_length = v;
    }
    if let Some(&v) = unit_opts.get("AnglePrecision") {
        defaults.angle_precision = v as i32;
    }
    if let Some(&v) = unit_opts.get("AngleSnapEnabled") {
        defaults.angle_snap_enabled = v != 0.0;
    }
    if let Some(&v) = unit_opts.get("SnapAngle") {
        defaults.snap_angle = v;
    }
    if let Some(&v) = unit_opts.get("SuppressUnitsDisplay") {
        defaults.suppress_units_display = v != 0.0;
    }
    if let Some(&v) = unit_opts.get("ForceInchDisplay") {
        defaults.force_inch_display = v != 0.0;
    }
    if !unit_opts.is_empty() {
        defaults.area_unit = unit_opts
            .get("AreaUnit")
            .map_or(defaults.length_unit, |&v| v as i32);
        defaults.volume_unit = unit_opts
            .get("VolumeUnit")
            .map_or(defaults.length_unit, |&v| v as i32);
        defaults.area_precision = unit_opts.get("AreaPrecision").map_or(2, |&v| v as i32);
        defaults.volume_precision = unit_opts.get("VolumePrecision").map_or(2, |&v| v as i32);
    }

    // 4. CSkpStyle saved + working styles (v6+), or pre-style fallback ("Style" / "") on v3..v5,
    //    followed by live CRenderingOptions (v3..v20).
    let style_decl = find_class_decl(raw, "CSkpStyle", 1, 2);
    if let Some(style_decl) = style_decl {
        let style_schema = read_u16_le(raw, style_decl + 2);
        let style_decl_end = style_decl + 6 + 9;

        #[derive(Clone)]
        struct ParsedStyle {
            guid: Option<String>,
            name: String,
            desc: String,
            items: HashMap<i32, f64>,
            end: usize,
        }

        let parse_style_body = |sp0: usize| -> Option<ParsedStyle> {
            if sp0 + 2 > raw.len() || read_u16_le(raw, sp0) != 0 {
                return None;
            }
            let mut sp = skip_pid_at(raw, sp0 + 2, has_pid)?;
            let sguid = if style_schema >= 2 || ver >= 6 {
                if sp + 16 > raw.len() {
                    return None;
                }
                let g = bytes_le_to_uuid(raw, sp);
                sp += 16;
                Some(g)
            } else {
                None
            };
            let (_, sp_after_path) = read_utf16_at(raw, sp)?;
            if sp_after_path + 4 > raw.len() {
                return None;
            }
            sp = sp_after_path;
            let fmt_ver = read_u32_le(raw, sp);
            if fmt_ver > 10 {
                return None;
            }
            sp += 4;
            let (name, sp_after_name) = read_utf16_at(raw, sp)?;
            let (desc, sp_after_desc) = read_utf16_at(raw, sp_after_name)?;
            if sp_after_desc + 4 > raw.len() {
                return None;
            }
            sp = sp_after_desc;
            let nprops = read_u32_le(raw, sp);
            if nprops > 256 {
                return None;
            }
            sp += 4;
            let mut items = HashMap::new();
            for _ in 0..nprops {
                if sp + 8 > raw.len() {
                    return None;
                }
                let prop_id = read_u32_le(raw, sp) as i32;
                let valid = read_u32_le(raw, sp + 4);
                sp += 8;
                if valid == 0 {
                    continue;
                }
                if sp + 4 > raw.len() {
                    return None;
                }
                let kind = read_u32_le(raw, sp);
                sp += 4;
                if kind == STYLE_BOOL && sp < raw.len() {
                    items.insert(prop_id, f64::from(u8::from(raw[sp] != 0)));
                    sp += 1;
                } else if kind == STYLE_INT32 && sp + 4 <= raw.len() {
                    items.insert(prop_id, f64::from(read_i32_le(raw, sp)));
                    sp += 4;
                } else if (kind == STYLE_UINT32 || kind == STYLE_COLOR) && sp + 4 <= raw.len() {
                    items.insert(prop_id, f64::from(read_u32_le(raw, sp)));
                    sp += 4;
                } else if kind == STYLE_FLOAT32 && sp + 4 <= raw.len() {
                    items.insert(prop_id, f64::from(read_f32_le(raw, sp)));
                    sp += 4;
                } else if kind == STYLE_FLOAT64 && sp + 8 <= raw.len() {
                    items.insert(prop_id, read_f64_le(raw, sp));
                    sp += 8;
                } else {
                    return None;
                }
            }
            Some(ParsedStyle {
                guid: sguid,
                name,
                desc,
                items,
                end: sp,
            })
        };

        let mut parsed_styles = Vec::new();
        if let Some(first_st) = parse_style_body(style_decl_end) {
            let first_end = first_st.end;
            parsed_styles.push(first_st);
            let mut scan_pos = first_end;
            while scan_pos + 20 < raw.len() {
                let Some(idx3) = find_style_fmt_marker(raw, scan_pos) else {
                    break;
                };
                let mut found_next = false;
                let start_cand = idx3.saturating_sub(96).max(first_end);
                let end_cand = idx3.saturating_sub(18);
                for cand_sp in start_cand..end_cand {
                    if let Some(st_next) = parse_style_body(cand_sp) {
                        if st_next.end > idx3 {
                            scan_pos = st_next.end;
                            parsed_styles.push(st_next);
                            found_next = true;
                            break;
                        }
                    }
                }
                if !found_next {
                    scan_pos = idx3 + 4;
                }
            }
        }

        if let (Some(saved), Some(working)) = (parsed_styles.first(), parsed_styles.last()) {
            if let Some(g) = saved.guid.as_deref().filter(|g| !g.is_empty()) {
                defaults.saved_style_guid = g.to_owned();
            }
            defaults.saved_style_name.clone_from(&saved.name);
            defaults.saved_style_description.clone_from(&saved.desc);
            defaults.saved_style_items.clone_from(&saved.items);

            if let Some(g) = working
                .guid
                .as_deref()
                .filter(|g| !g.is_empty())
                .or_else(|| saved.guid.as_deref().filter(|g| !g.is_empty()))
            {
                defaults.working_style_guid = g.to_owned();
            }
            defaults.working_style_name.clone_from(&working.name);
            defaults.working_style_description.clone_from(&working.desc);
            defaults.working_style_items.clone_from(&working.items);
            if working.end < raw.len() && raw[working.end] <= 1 {
                defaults.active_style_changed = raw[working.end] != 0;
            }
        }
    } else if (1..=5).contains(&ver) {
        defaults.saved_style_name = "Style".to_owned();
        defaults.saved_style_description.clear();
        defaults.working_style_name = "Style".to_owned();
        defaults.working_style_description.clear();
    }

    let default_ro_schema = match ver {
        3 => 22,
        4 => 25,
        5 => 28,
        6 => 32,
        7 => 35,
        18 => 37,
        19 => 38,
        20 => 39,
        _ => 36,
    };
    let ro_schema = vmap
        .get("CRenderingOptions")
        .copied()
        .unwrap_or(default_ro_schema);
    if let Some(cam_end) = cam_end.filter(|_| ver >= 3) {
        defaults.parsed_rendering_options = parse_rendering_options_at(
            raw,
            cam_end,
            ver,
            ro_schema,
            has_pid,
            &mut defaults,
            style_decl.is_none() && ver <= 5,
        );
    }

    // 5. Model CShadowInfo (first valid CShadowInfo after camera, immediately before CPageList).
    let mut pos = cam_end.unwrap_or(prefix_end);
    while let Some(idx) = find_subslice(raw, &UTF16_STRING_MARKER, pos, raw.len()) {
        if idx < 5 || idx + 70 > raw.len() {
            break;
        }
        let dst = raw[idx - 1];
        if dst <= 1 {
            if let Some((city, city_end)) = read_utf16_at(raw, idx) {
                if city.len() <= 128 {
                    if let Some((country, ep)) = read_utf16_at(raw, city_end) {
                        if country.len() <= 128 && ep + 63 <= raw.len() {
                            let lon = read_f64_le(raw, ep);
                            let lat = read_f64_le(raw, ep + 8);
                            let tz = read_f64_le(raw, ep + 16);
                            let na = read_f64_le(raw, ep + 24);
                            let nx = read_f64_le(raw, ep + 32);
                            let ny = read_f64_le(raw, ep + 40);
                            let f0 = raw[ep + 48];
                            let f1 = raw[ep + 49];
                            let f2 = raw[ep + 50];
                            let f3 = raw[ep + 51];
                            let light = read_u32_le(raw, ep + 52);
                            let dark = read_u32_le(raw, ep + 56);
                            let use_sun = raw[ep + 60];
                            let next_u16 = read_u16_le(raw, ep + 61);
                            let nlen = nx.hypot(ny);
                            if [lon, lat, tz, na, nx, ny].iter().all(|v| v.is_finite())
                                && (-180.5..=180.5).contains(&lon)
                                && (-90.5..=90.5).contains(&lat)
                                && (-24.5..=24.5).contains(&tz)
                                && (0.99..=1.01).contains(&nlen)
                                && [f0, f1, f2, f3, use_sun].iter().all(|&b| b <= 1)
                                && light <= 100
                                && dark <= 100
                                && next_u16 == 0
                            {
                                defaults.shadow_time = read_u32_le(raw, idx - 5);
                                defaults.daylight_savings = dst != 0;
                                defaults.city = city;
                                defaults.country = country;
                                defaults.longitude = lon;
                                defaults.latitude = lat;
                                defaults.tz_offset = tz;
                                defaults.north_angle = na;
                                defaults.north_dir_x = nx;
                                defaults.north_dir_y = ny;
                                defaults.display_north = f0 != 0;
                                defaults.display_on_all_faces = f1 != 0;
                                defaults.display_on_ground_plane = f2 != 0;
                                defaults.edges_cast_shadows = f3 != 0;
                                defaults.shadow_light = light;
                                defaults.shadow_dark = dark;
                                defaults.use_sun_for_all_shading = use_sun != 0;
                                break;
                            }
                        }
                    }
                }
            }
        }
        pos = idx + 3;
    }

    // 6. Model CAttributeNamed dictionaries (before CMaterial/CLayer/CComponentDefinition, excluding ModelProperties).
    defaults.model_attribute_dicts =
        crate::legacy::premodel_attribute_dictionaries_pair(raw, ver).1;
    let mut entity_sec_end = raw.len();
    for cls_name in ["CMaterial", "CLayer", "CComponentDefinition"] {
        if let Some(cpos) = find_class_decl(raw, cls_name, 0, u16::MAX) {
            entity_sec_end = entity_sec_end.min(cpos);
        }
    }
    let mut georef_marker = vec![0u8, 0, 0, 0];
    georef_marker.extend_from_slice(&encode_utf16_str("GeoReference"));
    if let Some(georef_idx) = find_subslice(raw, &georef_marker, 0, entity_sec_end) {
        let mut gp = georef_idx + georef_marker.len();
        let mut geo_entries = Vec::new();
        while gp < entity_sec_end {
            let Some((gkey, next_gp)) = read_utf16_at(raw, gp) else {
                break;
            };
            gp = next_gp;
            if gkey.is_empty() {
                defaults.geo_reference_entries = geo_entries;
                break;
            }
            if gp >= entity_sec_end {
                break;
            }
            let gtag = raw[gp];
            gp += 1;
            if gtag == ATTR_BOOL && gp < entity_sec_end {
                geo_entries.push((gkey, ClassicAttrVal::Bool(raw[gp] != 0)));
                gp += 1;
            } else if gtag == ATTR_INT32 && gp + 4 <= entity_sec_end {
                geo_entries.push((gkey, ClassicAttrVal::Int32(read_i32_le(raw, gp))));
                gp += 4;
            } else if gtag == ATTR_TIME && gp + 4 <= entity_sec_end {
                geo_entries.push((gkey, ClassicAttrVal::Time(read_u32_le(raw, gp))));
                gp += 4;
            } else if gtag == ATTR_DOUBLE && gp + 8 <= entity_sec_end {
                let gval = read_f64_le(raw, gp);
                if !gval.is_finite() {
                    break;
                }
                geo_entries.push((gkey, ClassicAttrVal::Double(gval)));
                gp += 8;
            } else if gtag == ATTR_STRING {
                let Some((sval, next_s)) = read_utf16_at(raw, gp) else {
                    break;
                };
                if next_s > entity_sec_end {
                    break;
                }
                geo_entries.push((gkey, ClassicAttrVal::String(sval)));
                gp = next_s;
            } else {
                break;
            }
        }
    }

    // 7. CDimensionStyle & CTextStyle CSkFont records in the tail before CSkpStyleManager.
    let font_search_end = style_decl.unwrap_or(raw.len());
    let font_search_start = font_search_end.saturating_sub(1024).max(prefix_end);
    let mut found_fonts = Vec::new();
    let mut fpos = font_search_start;
    let has_font_preamble = ver >= 4;
    while fpos + 20 <= font_search_end {
        let Some(f_idx) = find_subslice(raw, &UTF16_STRING_MARKER, fpos, font_search_end) else {
            break;
        };
        let mut parsed_font = None;
        let min_back = if has_font_preamble { 2 } else { 0 };
        let max_back = if has_font_preamble {
            if has_pid {
                10
            } else {
                2
            }
        } else {
            0
        };
        for back in min_back..=max_back {
            if let Some(cand) = f_idx.checked_sub(back) {
                if cand < font_search_start {
                    continue;
                }
                if let Some(pf) = parse_skfont_body_at(raw, cand, has_pid, has_font_preamble) {
                    if pf.end > f_idx {
                        parsed_font = Some(pf);
                        break;
                    }
                }
            }
        }
        if let Some(pf) = parsed_font {
            fpos = pf.end;
            found_fonts.push(pf);
        } else {
            fpos = f_idx + 3;
        }
    }

    if found_fonts.len() >= 2 {
        let df = &found_fonts[found_fonts.len() - 2];
        let tf = &found_fonts[found_fonts.len() - 1];
        defaults.dim_font_name.clone_from(&df.face_name);
        defaults.dim_font_flags = df.flags;
        defaults.dim_font_point_size = df.point_size;
        defaults.dim_font_use_world_size = df.use_world_size;
        defaults.dim_font_world_size = df.world_size;
        defaults.text_font_name.clone_from(&tf.face_name);
        defaults.text_font_flags = tf.flags;
        defaults.text_font_point_size = tf.point_size;
        defaults.text_font_use_world_size = tf.use_world_size;
        defaults.text_font_world_size = tf.world_size;
    } else if let Some(df) = found_fonts.first() {
        defaults.dim_font_name.clone_from(&df.face_name);
        defaults.dim_font_flags = df.flags;
        defaults.dim_font_point_size = df.point_size;
        defaults.dim_font_use_world_size = df.use_world_size;
        defaults.dim_font_world_size = df.world_size;
        defaults.text_font_name.clone_from(&df.face_name);
        defaults.text_font_flags = df.flags;
        defaults.text_font_point_size = df.point_size;
        defaults.text_font_use_world_size = df.use_world_size;
        defaults.text_font_world_size = df.world_size;
    }

    defaults
}
