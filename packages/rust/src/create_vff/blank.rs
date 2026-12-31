//! Construct an empty VFF-format (SketchUp 2021+) `.skp` document in code.
//!
//! Every component of the empty VFF container - the 69-byte file header,
//! `meta/meta.dat`, `materials/Layer_Layer0/material.xml`, the saved and
//! working `style.xml` entries, OpenSKP's own minimal placeholder thumbnail
//! PNG, `model.dat`'s top-level TLV sections, and the deterministic ZIP
//! archive - is written field by field through named builder methods, named
//! TLV tag constants and named setting tables. No bundled binary file,
//! rendered SketchUp thumbnail, raw XML template string, or hex/base64 blob is
//! read or embedded.

use super::archive::{build_skp, ZipEntry};
use super::tlv::{encode_records, f64s, u32_bytes, varint, Record};
use crate::create::SkpWriteError;
use crate::deflate::zlib_compress;
use crate::model::ShadowInfo;
use crate::zip::crc32;

pub type Point3 = [f64; 3];
pub type Rgba = (u8, u8, u8, u8);

// ── VFF header framing constants ─────────────────────────────────────────

const UTF16_STRING_MARKER: &[u8] = b"\xff\xfe\xff";
const VFF_TRAILER_MAGIC: &[u8] = b"VFF";
const VFF_TRAILER_PAYLOAD_BYTES: u16 = 8;
const VFF_CONTAINER_VERSION: u16 = 1;
const FILE_MAGIC_TEXT: &str = "SketchUp Model";
pub const DEFAULT_VERSION_STRING: &str = "{25.0.571}";
const DEFAULT_APP_VERSION: &str = "25.0.571";
const DEFAULT_RELEASE_YEAR_CODE: u16 = 24;
const DEFAULT_RELEASE_CHANNEL: u16 = 0;
pub const DEFAULT_MODEL_REVISION: u16 = 17;

// ── OpenSKP default identifiers, names and timestamps ────────────────────

const DEFAULT_MODEL_GUID: &str = "47a410a7-cea2-539e-8be9-a61d34f0bda9";
const DEFAULT_SAVED_PATH: &str = "";
const DEFAULT_CLIENT_APP: &str = "";
const DEFAULT_SAVE_TIMESTAMP_UNIX: u32 = 946_684_800;
const DEFAULT_HISTORY_SESSION_TOKEN: u64 = 0x7D5A_00A2_81FF_1897;
const DEFAULT_UNITS_NAME: &str = "Inches";

pub const DEFAULT_LAYER_NAME: &str = "Layer0";
pub const DEFAULT_LAYER_PID: u32 = 1;
pub const DEFAULT_LAYER_MATERIAL_PID: u32 = 2;
const DEFAULT_LAYER0_COLOR_RGB: (u8, u8, u8) = (120, 120, 120);
pub const DEFAULT_NEW_LAYER_COLOR_RGB: (u8, u8, u8) = (120, 120, 120);

pub const DEFAULT_FONT_NAME: &str = "Verdana";
pub const DEFAULT_FONT_PID: u32 = 3;
const DEFAULT_FONT_POINT_SIZE: u32 = 10;
const DEFAULT_FONT_WORLD_SIZE: f64 = 6.0;

pub const DEFAULT_STYLE_NAME: &str = "OpenSKP Default";
const DEFAULT_STYLE_DESCRIPTION: &str =
    "Plain white background with neutral front and back face shading.";
pub const DEFAULT_STYLE_PID: u32 = 4;
const DEFAULT_STYLE_GUID: &str = "dbc39fea-8813-510b-84df-c2be5594bbc8";
const DEFAULT_WORKING_STYLE_GUID: &str = "8b2a89e7-d2fd-5716-9035-4446a1d5f99d";

pub const INITIAL_NEXT_PERSISTENT_ID: u32 = 17;

const MODEL_THUMBNAIL_ENTRY: &str = "meta/model_thumbnail.png";
const PREVIEW_THUMBNAIL_ENTRY: &str = "meta/preview_thumbnail.png";
const META_DAT_ENTRY: &str = "meta/meta.dat";
pub const MODEL_DAT_ENTRY: &str = "model.dat";
const META_IMAGE_FORMAT_PNG: u32 = 4;

pub const DEFAULT_CAMERA_EYE: Point3 = [90.0, -120.0, 80.0];
pub const DEFAULT_CAMERA_TARGET: Point3 = [0.0, 0.0, 0.0];
pub const DEFAULT_CAMERA_UP: Point3 = [-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0];
const DEFAULT_CAMERA_CLIP_NEAR: f64 = 1.0;
const DEFAULT_CAMERA_CLIP_FAR: f64 = 2000.0;
pub(crate) const DEFAULT_CAMERA_PERSPECTIVE: bool = true;
pub const DEFAULT_CAMERA_FOV: f64 = 35.0;
pub const DEFAULT_CAMERA_ORTHO_HEIGHT: f64 = 150.0;
const DEFAULT_CAMERA_ASPECT_RATIO: f64 = 0.0;
const DEFAULT_CAMERA_FOV_IS_HEIGHT: bool = true;
const DEFAULT_CAMERA_IMAGE_WIDTH: f64 = 0.0;
const DEFAULT_CAMERA_IS_2D: bool = false;
const DEFAULT_CAMERA_SCALE_2D: f64 = 1.0;
const DEFAULT_CAMERA_CENTER_2D: [f64; 2] = [0.0, 0.0];

const DEFAULT_SHADOW_TIME_UNIX: u32 = 1_742_479_200;
const DEFAULT_SHADOW_LIGHT: u32 = 75;
const DEFAULT_SHADOW_DARK: u32 = 35;

// Plain OpenSKP style palette (RGBA).
const DEFAULT_BACKGROUND_COLOR: Rgba = (255, 255, 255, 255);
const DEFAULT_FOREGROUND_COLOR: Rgba = (0, 0, 0, 255);
const DEFAULT_FACE_FRONT_COLOR: Rgba = (242, 242, 242, 255);
const DEFAULT_FACE_BACK_COLOR: Rgba = (148, 166, 184, 255);
const DEFAULT_SKY_COLOR: Rgba = (220, 232, 244, 255);
const DEFAULT_GROUND_COLOR: Rgba = (210, 208, 202, 255);
const DEFAULT_HORIZON_COLOR: Rgba = (255, 255, 255, 0);
const DEFAULT_HIGHLIGHT_COLOR: Rgba = (0, 120, 215, 255);
const DEFAULT_LOCKED_COLOR: Rgba = (200, 40, 40, 255);
const DEFAULT_CONSTRUCTION_COLOR: Rgba = (112, 112, 112, 255);
const DEFAULT_SECTION_ACTIVE_COLOR: Rgba = (80, 120, 160, 255);
const DEFAULT_SECTION_INACTIVE_COLOR: Rgba = (176, 176, 176, 255);
const DEFAULT_SECTION_CUT_COLOR: Rgba = (32, 32, 32, 255);
const DEFAULT_SECTION_FILL_COLOR: Rgba = (48, 48, 48, 255);
const DEFAULT_TEXT_COLOR: Rgba = (32, 32, 32, 255);
const DEFAULT_DIM_COLOR: Rgba = (48, 48, 48, 255);
const DEFAULT_CREASE_ANGLE_RAD: f64 = 0.261_799_387_799_149_4;

// ── TLV tags ─────────────────────────────────────────────────────────────

pub const T_META: u16 = 0x0064;
pub const T_META_GUID: u16 = 0x0066;
pub const T_META_MODEL_THUMBNAIL: u16 = 0x0067;
pub const T_META_PREVIEW_THUMBNAIL: u16 = 0x0068;
pub const T_META_HAS_THUMBNAIL: u16 = 0x0069;
pub const T_META_MODEL_NAME: u16 = 0x006A;
pub const T_META_MODEL_DESC: u16 = 0x006B;
pub const T_META_AUTHOR: u16 = 0x006C;
pub const T_META_UNITS: u16 = 0x006D;
pub const T_META_SOURCE: u16 = 0x006E;
pub const T_META_SAVED_PATH: u16 = 0x006F;
pub const T_META_SHOW_UNITS: u16 = 0x0070;
pub const T_META_GEOREFERENCED: u16 = 0x0071;
pub const T_META_DYNAMIC_FLAG: u16 = 0x0072;
pub const T_META_CONTAINER_VER: u16 = 0x0073;
pub const T_META_MODEL_REVISION: u16 = 0x0074;
pub const T_META_APP_VERSION: u16 = 0x0075;
pub const T_META_RELEASE_YEAR: u16 = 0x0076;
pub const T_META_RELEASE_CHANNEL: u16 = 0x0077;
pub const T_META_HISTORY: u16 = 0x0078;
pub const T_META_CLASSIFIED: u16 = 0x0079;
pub const T_META_HISTORY_INNER: u16 = 0x00C8;
pub const T_META_HISTORY_ENTRY: u16 = 0x00C9;
pub const T_META_HISTORY_ITEM: u16 = 0x00CA;
pub const T_META_HISTORY_APP: u16 = 0x00CB;
pub const T_META_HISTORY_TIME: u16 = 0x00CC;
pub const T_META_HISTORY_TOKEN: u16 = 0x00CD;
pub const T_META_FILE_REF: u16 = 0x2328;
pub const T_META_FILE_FORMAT: u16 = 0x2329;
pub const T_META_FILE_PATH: u16 = 0x232A;

pub const T_DOC_ZERO_WORD: u16 = 0x0063;
pub const T_DOCUMENT: u16 = 0x01F4;
pub const T_NEXT_ID: u16 = 0x01F5;
pub const T_ENTITIES: u16 = 0x01F6;
pub const T_MATERIALS: u16 = 0x01F7;
pub const T_LAYERS: u16 = 0x01F8;
pub const T_DEFINITIONS: u16 = 0x01F9;
pub const T_CAMERA_MODEL: u16 = 0x01FA;
pub const T_RENDERING: u16 = 0x01FB;
pub const T_AXES: u16 = 0x01FC;
pub const T_FONTS: u16 = 0x01FD;
pub const T_TEXT_STYLE: u16 = 0x01FE;
pub const T_DIMENSION_STYLE: u16 = 0x01FF;
pub const T_OPTIONS_MODEL: u16 = 0x0200;
pub const T_PREVIEW_DIB: u16 = 0x0201;
pub const T_CLASSIFICATIONS: u16 = 0x0203;
pub const T_SHADOWS: u16 = 0x0204;
pub const T_WATERMARKS: u16 = 0x0205;
pub const T_STYLES: u16 = 0x0206;
pub const T_PAGES_MODEL: u16 = 0x0207;
pub const T_LINE_STYLES: u16 = 0x0208;
pub const T_MODEL_PROPS: u16 = 0x0209;
pub const T_META_PATH: u16 = 0x020A;
pub const T_MODEL_FLAG_BYTE: u16 = 0x020C;
pub const T_MODEL_FEATURE_MASK: u16 = 0x020D;
pub const T_MODEL_BEHAVIOUR: u16 = 0x020E;
pub const T_MODEL_TRAILER: u16 = 0x020F;
pub const T_OVERLAYS: u16 = 0x0210;

pub const T_NEXT_ID_WRAP: u16 = 0x03E8;
pub const T_NEXT_ID_VAL: u16 = 0x03E9;

pub const T_ENTITY_BASE: u16 = 0x05DC;
pub const T_ENTITY_ID: u16 = 0x05DE;
pub const T_DRAWING: u16 = 0x07D0;
pub const T_FLAGS: u16 = 0x07D3;

pub const T_DEFINITION_CONTAINER: u16 = 0x1388;
pub const T_RELATIONSHIPS: u16 = 0x139B;
pub const T_EMPTY: u16 = 0x139E;
pub const T_FLAGS_CONTAINER: u16 = 0x139F;
pub const T_DEFINITION_SECTION: u16 = 0x1770;
pub const T_DEFINITION_LIST: u16 = 0x1771;
pub const T_DEFINITION_BEHAVIOUR: u16 = 0x1B58;
pub const T_BEHAVIOUR_SNAP_TO: u16 = 0x1B59;
pub const T_BEHAVIOUR_NO_SCALE: u16 = 0x1B5A;
pub const T_BEHAVIOUR_CUTS_OPENING: u16 = 0x1B5B;
pub const T_BEHAVIOUR_IS_2D: u16 = 0x1B5C;
pub const T_DEFINITION_ALWAYS_FACE_CAMERA: u16 = 0x1B5D;
pub const T_DEFINITION_SHADOWS_FACE_SUN: u16 = 0x1B5E;

pub const T_SCHEMA_MGR: u16 = 0x2CEC;
pub const T_SCHEMA_LIST: u16 = 0x2CED;
pub const T_SCHEMA_FLAGS: u16 = 0x2CEE;

pub const T_MATERIAL_SECTION: u16 = 0x30D4;
pub const T_MATERIAL_LIST: u16 = 0x30D5;
pub const T_MATERIAL: u16 = 0x32C8;
pub const T_MATERIAL_OWNER: u16 = 0x32CA;
pub const T_MATERIAL_EMPTY: u16 = 0x32CB;
pub const T_MATERIAL_NAME: u16 = 0x32CC;

pub const T_LAYER_SECTION: u16 = 0x3A98;
pub const T_LAYER_LIST: u16 = 0x3A99;
pub const T_LAYER_ACTIVE: u16 = 0x3A9A;
pub const T_LAYER_FOLDERS: u16 = 0x3A9B;
pub const T_LAYER: u16 = 0x3C8C;
pub const T_LAYER_NAME: u16 = 0x3C8D;
pub const T_LAYER_HIDDEN: u16 = 0x3C8E;
pub const T_LAYER_MATERIAL: u16 = 0x3C8F;
pub const T_LAYER_TAIL: u16 = 0x3C90;
pub const T_LAYER_FOLDER_ROOT: u16 = 0x3E80;
pub const T_LAYER_FOLDER_NAME: u16 = 0x3E81;
pub const T_LAYER_FOLDER_VIS: u16 = 0x3E82;
pub const T_LAYER_FOLDER_SUBS: u16 = 0x3E83;
pub const T_LAYER_FOLDER_ITEMS: u16 = 0x3E84;
pub const T_LAYER_FOLDER_TAIL: u16 = 0x3E85;

pub const T_ATTR_EMPTY: u16 = 0x36B0;
pub const T_ATTR_LIST: u16 = 0x36B1;
pub const T_ATTR_SET: u16 = 0x36B2;
pub const T_ATTR_DICT: u16 = 0x36B3;
pub const T_ATTR_NAME: u16 = 0x36B4;
pub const T_ATTR_ENTRIES: u16 = 0x36B5;
pub const T_ATTR_KEY: u16 = 0x36B6;
pub const T_ATTR_TRAILER: u16 = 0x36B7;

pub const T_VALUE: u16 = 0x38A4;
pub const T_VALUE_INT: u16 = 0x38A7;
pub const T_VALUE_DOUBLE: u16 = 0x38A9;
pub const T_VALUE_BOOL: u16 = 0x38AA;
pub const T_VALUE_STRING: u16 = 0x38AD;

pub const T_OPTIONS_MGR: u16 = 0x61A8;
pub const T_OPTIONS_PROVIDERS: u16 = 0x61A9;
pub const T_OPTIONS_PROVIDER: u16 = 0x61AA;
pub const T_OPTIONS_PROV_NAME: u16 = 0x61AB;
pub const T_OPTIONS_PROV_ENTRIES: u16 = 0x61AC;
pub const T_OPTIONS_KEY: u16 = 0x61AD;

pub const T_CAMERA: u16 = 0x34BC;
pub const T_CAMERA_EYE: u16 = 0x34BD;
pub const T_CAMERA_TARGET: u16 = 0x34BE;
pub const T_CAMERA_UP: u16 = 0x34BF;
pub const T_CAMERA_CLIP_NEAR: u16 = 0x34C0;
pub const T_CAMERA_CLIP_FAR: u16 = 0x34C1;
pub const T_CAMERA_PERSPECTIVE: u16 = 0x34C2;
pub const T_CAMERA_HEIGHT: u16 = 0x34C3;
pub const T_CAMERA_FOV: u16 = 0x34C4;
pub const T_CAMERA_ASPECT_RATIO: u16 = 0x34C5;
pub const T_CAMERA_FOV_IS_HEIGHT: u16 = 0x34C6;
pub const T_CAMERA_WINDOW_FLAG: u16 = 0x34C7;
pub const T_CAMERA_DESCRIPTION: u16 = 0x34C8;
pub const T_CAMERA_IMAGE_WIDTH: u16 = 0x34C9;
pub const T_CAMERA_IS_2D: u16 = 0x34CA;
pub const T_CAMERA_SCALE_2D: u16 = 0x34CB;
pub const T_CAMERA_CENTER_2D_X: u16 = 0x34CC;
pub const T_CAMERA_CENTER_2D_Y: u16 = 0x34CD;
pub const T_CAMERA_TAIL_FLAG: u16 = 0x34CE;

pub const T_RO_CONTAINER: u16 = 0x733C;
pub const T_RO_RENDER_MODE: u16 = 0x733D;
pub const T_RO_MODEL_TRANSPARENCY: u16 = 0x733E;
pub const T_RO_MATERIAL_TRANSPARENCY: u16 = 0x733F;
pub const T_RO_TEXTURE: u16 = 0x7340;
pub const T_RO_EDGE_DISPLAY_MODE: u16 = 0x7341;
pub const T_RO_EDGE_TYPE: u16 = 0x7342;
pub const T_RO_DISPLAY_SKETCH_AXES: u16 = 0x7343;
pub const T_RO_DISPLAY_TEXT: u16 = 0x7344;
pub const T_RO_DISPLAY_DIMS: u16 = 0x7345;
pub const T_RO_HIDE_CONSTRUCTION: u16 = 0x7346;
pub const T_RO_DISPLAY_COLOR_BY_LAYER: u16 = 0x7347;
pub const T_RO_EDGE_COLOR_MODE: u16 = 0x7348;
pub const T_RO_DISPLAY_INSTANCE_AXES: u16 = 0x7349;
pub const T_RO_JITTER_EDGES: u16 = 0x734B;
pub const T_RO_EDGE_HALO_FLAG: u16 = 0x734C;
pub const T_RO_EXTEND_LINES: u16 = 0x734D;
pub const T_RO_LINE_EXTENSION: u16 = 0x734E;
pub const T_RO_DRAW_SILHOUETTES: u16 = 0x734F;
pub const T_RO_SILHOUETTE_WIDTH: u16 = 0x7350;
pub const T_RO_DRAW_DEPTH_QUE: u16 = 0x7351;
pub const T_RO_DEPTH_QUE_WIDTH: u16 = 0x7352;
pub const T_RO_DRAW_LINE_ENDS: u16 = 0x7353;
pub const T_RO_LINE_END_WIDTH: u16 = 0x7354;
pub const T_RO_DRAW_PROFILES_ONLY: u16 = 0x7355;
pub const T_RO_DRAW_BACK_EDGES: u16 = 0x7356;
pub const T_RO_BACKGROUND_COLOR: u16 = 0x7357;
pub const T_RO_FOREGROUND_COLOR: u16 = 0x7358;
pub const T_RO_HIGHLIGHT_COLOR: u16 = 0x7359;
pub const T_RO_LOCKED_COLOR: u16 = 0x735A;
pub const T_RO_CONSTRUCTION_COLOR: u16 = 0x735B;
pub const T_RO_FACE_FRONT_COLOR: u16 = 0x735C;
pub const T_RO_FACE_BACK_COLOR: u16 = 0x735D;
pub const T_RO_DISPLAY_WATERMARKS: u16 = 0x735E;
pub const T_RO_DISPLAY_FOG: u16 = 0x735F;
pub const T_RO_FOG_COLOR: u16 = 0x7360;
pub const T_RO_FOG_USE_BK_COLOR: u16 = 0x7361;
pub const T_RO_FOG_START_DIST: u16 = 0x7362;
pub const T_RO_FOG_END_DIST: u16 = 0x7363;
pub const T_RO_STROKE_MODE: u16 = 0x7364;
pub const T_RO_SKY_COLOR: u16 = 0x7365;
pub const T_RO_HORIZON_COLOR: u16 = 0x7366;
pub const T_RO_GROUND_COLOR: u16 = 0x7367;
pub const T_RO_DRAW_HORIZON: u16 = 0x7368;
pub const T_RO_DRAW_GROUND: u16 = 0x7369;
pub const T_RO_DRAW_UNDERGROUND: u16 = 0x736A;
pub const T_RO_GROUND_TRANSPARENCY: u16 = 0x736B;
pub const T_RO_INACTIVE_FADE: u16 = 0x736C;
pub const T_RO_INSTANCE_FADE: u16 = 0x736D;
pub const T_RO_INACTIVE_HIDDEN: u16 = 0x736E;
pub const T_RO_INSTANCE_HIDDEN: u16 = 0x736F;
pub const T_RO_SECTION_ACTIVE_COLOR: u16 = 0x7370;
pub const T_RO_SECTION_INACTIVE_COLOR: u16 = 0x7371;
pub const T_RO_SECTION_DEFAULT_CUT_COLOR: u16 = 0x7372;
pub const T_RO_SECTION_DEFAULT_FILL_COLOR: u16 = 0x7373;
pub const T_RO_SECTION_CUT_WIDTH: u16 = 0x7374;
pub const T_RO_SECTION_DISPLAY_MODE: u16 = 0x7375;
pub const T_RO_SECTION_CUT_FILLED: u16 = 0x7376;
pub const T_RO_TRANSPARENCY_SORT: u16 = 0x7377;
pub const T_RO_TRANSPARENCY_FACTOR: u16 = 0x7378;
pub const T_RO_SECTION_CUT_DRAW_EDGES: u16 = 0x7379;
pub const T_RO_CREASE_ANGLE_RAD: u16 = 0x737A;
pub const T_RO_SHOW_VIEW_NAME: u16 = 0x737B;
pub const T_RO_MATCH_PHOTO_BG_ENABLE: u16 = 0x737C;
pub const T_RO_MATCH_PHOTO_BG_OPACITY: u16 = 0x737D;
pub const T_RO_MATCH_PHOTO_FG_ENABLE: u16 = 0x737E;
pub const T_RO_MATCH_PHOTO_FG_OPACITY: u16 = 0x737F;
pub const T_RO_DRAW_HIDDEN_GEOMETRY: u16 = 0x7380;
pub const T_RO_DRAW_HIDDEN_OBJECTS: u16 = 0x7381;
pub const T_RO_AO_AUTO_DISTANCE: u16 = 0x7382;
pub const T_RO_AMBIENT_OCCLUSION: u16 = 0x7383;
pub const T_RO_AO_DISTANCE: u16 = 0x7385;
pub const T_RO_AO_INTENSITY: u16 = 0x7386;

pub const T_SHADOW_CONTAINER: u16 = 0x6590;
pub const T_SHADOW_TIME: u16 = 0x6591;
pub const T_SHADOW_DAYLIGHT_SAVINGS: u16 = 0x6592;
pub const T_SHADOW_CITY: u16 = 0x6593;
pub const T_SHADOW_COUNTRY: u16 = 0x6594;
pub const T_SHADOW_LONGITUDE: u16 = 0x6595;
pub const T_SHADOW_LATITUDE: u16 = 0x6596;
pub const T_SHADOW_TZ_OFFSET: u16 = 0x6597;
pub const T_SHADOW_NORTH_VEC: u16 = 0x6598;
pub const T_SHADOW_DISPLAY_SHADOWS: u16 = 0x6599;
pub const T_SHADOW_DISPLAY_NORTH: u16 = 0x659A;
pub const T_SHADOW_ON_ALL_FACES: u16 = 0x659B;
pub const T_SHADOW_ON_GROUND: u16 = 0x659C;
pub const T_SHADOW_EDGES_CAST: u16 = 0x659D;
pub const T_SHADOW_LIGHT: u16 = 0x659E;
pub const T_SHADOW_DARK: u16 = 0x659F;
pub const T_SHADOW_SUN_SHADING: u16 = 0x65A0;

pub const T_AXES_CONTAINER: u16 = 0x4650;
pub const T_AXES_ORIGIN: u16 = 0x4651;
pub const T_AXES_X: u16 = 0x4652;
pub const T_AXES_Y: u16 = 0x4653;
pub const T_AXES_Z: u16 = 0x4654;

pub const T_LINESTYLE_MGR: u16 = 0x4074;
pub const T_LINESTYLE_LIST: u16 = 0x4075;
pub const T_LINESTYLE: u16 = 0x4076;
pub const T_LINESTYLE_NAME: u16 = 0x4077;
pub const T_LINESTYLE_PATTERN: u16 = 0x4078;
pub const T_LINESTYLE_WIDTH_SCALE: u16 = 0x4079;
pub const T_LINESTYLE_LENGTH_SCALE: u16 = 0x407A;
pub const T_LINESTYLE_TYPE: u16 = 0x407B;
pub const T_LINESTYLE_USER_FLAG: u16 = 0x407C;

pub const T_FONT_MGR: u16 = 0x4E20;
pub const T_FONT_LIST: u16 = 0x4E21;
pub const T_FONT: u16 = 0x5014;
pub const T_FONT_NAME: u16 = 0x5015;
pub const T_FONT_ITALIC: u16 = 0x5016;
pub const T_FONT_BOLD: u16 = 0x5017;
pub const T_FONT_POINT_SIZE: u16 = 0x5018;
pub const T_FONT_USE_WORLD_SIZE: u16 = 0x5019;
pub const T_FONT_WORLD_SIZE: u16 = 0x501A;

pub const T_TEXT_STYLE_CONTAINER: u16 = 0x57E4;
pub const T_TEXT_STYLE_FONT_A: u16 = 0x57E5;
pub const T_TEXT_STYLE_FONT_B: u16 = 0x57E6;
pub const T_TEXT_STYLE_ARROW: u16 = 0x57E7;
pub const T_TEXT_STYLE_ALIGN: u16 = 0x57E8;
pub const T_TEXT_STYLE_FLAG: u16 = 0x57E9;
pub const T_TEXT_STYLE_LEADER_TYPE: u16 = 0x57EA;
pub const T_TEXT_STYLE_DISPLAY_LEADER: u16 = 0x57EB;
pub const T_TEXT_STYLE_COLOR: u16 = 0x57EC;
pub const T_TEXT_STYLE_LEADER_COLOR: u16 = 0x57ED;

pub const T_DIM_STYLE_CONTAINER: u16 = 0x5FB4;
pub const T_DIM_STYLE_FONT: u16 = 0x5FB5;
pub const T_DIM_STYLE_HAS_3D: u16 = 0x5FB6;
pub const T_DIM_STYLE_SHOW_UNITS: u16 = 0x5FB7;
pub const T_DIM_STYLE_EXT_OFFSET: u16 = 0x5FB8;
pub const T_DIM_STYLE_EXT_OVERSHOOT: u16 = 0x5FB9;
pub const T_DIM_STYLE_LINE_WEIGHT: u16 = 0x5FBA;
pub const T_DIM_STYLE_ARROW_TYPE: u16 = 0x5FBB;
pub const T_DIM_STYLE_ARROW_SIZE: u16 = 0x5FBC;
pub const T_DIM_STYLE_HL_NONASSOC: u16 = 0x5FBD;
pub const T_DIM_STYLE_HL_COLOR: u16 = 0x5FBE;
pub const T_DIM_STYLE_RADIAL_PREFIX: u16 = 0x5FBF;
pub const T_DIM_STYLE_HIDE_OUT_OF_PLANE: u16 = 0x5FC0;
pub const T_DIM_STYLE_HIDE_OOP_VAL: u16 = 0x5FC1;
pub const T_DIM_STYLE_HIDE_SMALL: u16 = 0x5FC2;
pub const T_DIM_STYLE_HIDE_SMALL_VAL: u16 = 0x5FC3;
pub const T_DIM_STYLE_COLOR: u16 = 0x5FC4;
pub const T_DIM_STYLE_TEXT_COLOR: u16 = 0x5FC5;
pub const T_DIM_STYLE_ALIGN_MODE: u16 = 0x5FC6;

pub const T_RELATIONSHIP_GROUP: u16 = 0x639F;
pub const T_RELATIONSHIP_LIST: u16 = 0x63A0;

pub const T_STYLE_MGR: u16 = 0x6978;
pub const T_STYLE_LIST: u16 = 0x6979;
pub const T_STYLE_SELECTED: u16 = 0x697A;
pub const T_STYLE_WORKING: u16 = 0x697B;
pub const T_STYLE_CHANGED: u16 = 0x697C;
pub const T_STYLE: u16 = 0x6B6C;
pub const T_STYLE_GUID: u16 = 0x6B6D;
pub const T_STYLE_PATH: u16 = 0x6B6E;
pub const T_STYLE_NAME: u16 = 0x6B6F;
pub const T_STYLE_DESC: u16 = 0x6B70;

pub const T_PAGE_LIST: u16 = 0x6D60;
pub const T_PAGE_ITEMS: u16 = 0x6D61;

pub const T_OVERLAY_MGR: u16 = 0x7918;
pub const T_OVERLAY_LIST: u16 = 0x7919;

// ── Primitive encoders ───────────────────────────────────────────────────

/// Encode `text` with SketchUp's `FF FE FF` UTF-16LE header framing.
pub(crate) fn encode_utf16_str(text: &str) -> Vec<u8> {
    let raw: Vec<u8> = text
        .encode_utf16()
        .flat_map(|unit| unit.to_le_bytes())
        .collect();
    let code_units = raw.len() / 2;
    let mut out = UTF16_STRING_MARKER.to_vec();
    if code_units < 0xFF {
        out.push(code_units as u8);
    } else if code_units < 0xFFFF {
        out.push(0xFF);
        out.extend_from_slice(&(code_units as u16).to_le_bytes());
    } else {
        out.extend_from_slice(&[0xFF, 0xFF, 0xFF]);
        out.extend_from_slice(&(code_units as u32).to_le_bytes());
    }
    out.extend_from_slice(&raw);
    out
}

/// Pack `(r, g, b, a)` into an unsigned 32-bit ABGR word `0xAABBGGRR`.
pub(crate) const fn pack_rgba_u32(r: u8, g: u8, b: u8, a: u8) -> u32 {
    (r as u32) | ((g as u32) << 8) | ((b as u32) << 16) | ((a as u32) << 24)
}

/// Pack `(r, g, b, a)` into the signed 32-bit ABGR integer `style.xml` stores.
pub(crate) fn pack_rgba_i32(rgba: Rgba) -> i32 {
    pack_rgba_u32(rgba.0, rgba.1, rgba.2, rgba.3) as i32
}

pub(crate) fn pack_rgba_bytes(rgba: Rgba) -> Vec<u8> {
    pack_rgba_u32(rgba.0, rgba.1, rgba.2, rgba.3)
        .to_le_bytes()
        .to_vec()
}

pub(crate) fn f32_bytes(value: f32) -> Vec<u8> {
    value.to_le_bytes().to_vec()
}

pub(crate) fn u16_bytes(value: u16) -> Vec<u8> {
    value.to_le_bytes().to_vec()
}

pub(crate) fn u64_bytes(value: u64) -> Vec<u8> {
    value.to_le_bytes().to_vec()
}

pub(crate) fn xml_attr(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for ch in value.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            other => out.push(other),
        }
    }
    out
}

pub(crate) fn sanitize_archive_folder(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|ch| {
            if matches!(
                ch,
                '*' | '<' | '>' | ':' | '|' | '?' | '/' | '\\' | '"' | '\t' | '\n' | '\r'
            ) {
                '_'
            } else {
                ch
            }
        })
        .collect();
    if cleaned.is_empty() {
        "_".to_owned()
    } else {
        cleaned
    }
}

/// Build OpenSKP's own minimal valid RGBA PNG image in code.
pub fn build_plain_png(width: u32, height: u32, rgba: Rgba) -> Vec<u8> {
    fn png_chunk(chunk_type: &[u8; 4], body: &[u8]) -> Vec<u8> {
        let mut hashed = chunk_type.to_vec();
        hashed.extend_from_slice(body);
        let crc = crc32(&hashed);
        let mut out = Vec::with_capacity(12 + body.len());
        out.extend_from_slice(&(body.len() as u32).to_be_bytes());
        out.extend_from_slice(chunk_type);
        out.extend_from_slice(body);
        out.extend_from_slice(&crc.to_be_bytes());
        out
    }

    let mut ihdr = Vec::with_capacity(13);
    ihdr.extend_from_slice(&width.to_be_bytes());
    ihdr.extend_from_slice(&height.to_be_bytes());
    ihdr.extend_from_slice(&[8, 6, 0, 0, 0]);

    let mut scanline = vec![0u8];
    for _ in 0..width {
        scanline.extend_from_slice(&[rgba.0, rgba.1, rgba.2, rgba.3]);
    }
    let mut pixels = Vec::with_capacity(scanline.len() * height as usize);
    for _ in 0..height {
        pixels.extend_from_slice(&scanline);
    }
    let idat = zlib_compress(&pixels, 9);

    let mut out = b"\x89PNG\r\n\x1a\n".to_vec();
    out.extend_from_slice(&png_chunk(b"IHDR", &ihdr));
    out.extend_from_slice(&png_chunk(b"IDAT", &idat));
    out.extend_from_slice(&png_chunk(b"IEND", b""));
    out
}

// ── Named setting tables ─────────────────────────────────────────────────

#[derive(Clone, Copy, Debug)]
pub(crate) enum Val {
    Bool(bool),
    I32(i32),
    U32(u32),
    F32(f32),
    F64(f64),
    Str(&'static str),
    Rgba(Rgba),
}

pub(crate) struct Setting {
    pub name: &'static str,
    pub value: Val,
}

pub(crate) struct TaggedSetting {
    pub tag: u16,
    pub value: Val,
}

pub(crate) struct StyleSetting {
    pub id: u16,
    pub var_type: u8,
    pub value: Val,
}

const DEFAULT_MODEL_PROPERTIES: &[Setting] = &[
    Setting {
        name: "Description",
        value: Val::Str(""),
    },
    Setting {
        name: "IsClassified",
        value: Val::Bool(false),
    },
    Setting {
        name: "IsDynamic",
        value: Val::Bool(false),
    },
    Setting {
        name: "IsLive",
        value: Val::Bool(false),
    },
    Setting {
        name: "Name",
        value: Val::Str(""),
    },
];

pub(crate) struct Provider {
    pub name: &'static str,
    pub entries: &'static [Setting],
}

const UNITS_OPTIONS: &[Setting] = &[
    Setting {
        name: "LengthPrecision",
        value: Val::I32(3),
    },
    Setting {
        name: "LengthFormat",
        value: Val::I32(0),
    },
    Setting {
        name: "LengthUnit",
        value: Val::I32(0),
    },
    Setting {
        name: "LengthSnapEnabled",
        value: Val::Bool(false),
    },
    Setting {
        name: "LengthSnapLength",
        value: Val::F64(0.1),
    },
    Setting {
        name: "AnglePrecision",
        value: Val::I32(1),
    },
    Setting {
        name: "AngleSnapEnabled",
        value: Val::Bool(true),
    },
    Setting {
        name: "SnapAngle",
        value: Val::F64(15.0),
    },
    Setting {
        name: "SuppressUnitsDisplay",
        value: Val::Bool(false),
    },
    Setting {
        name: "ForceInchDisplay",
        value: Val::Bool(false),
    },
    Setting {
        name: "AreaUnit",
        value: Val::I32(0),
    },
    Setting {
        name: "VolumeUnit",
        value: Val::I32(0),
    },
    Setting {
        name: "AreaPrecision",
        value: Val::I32(3),
    },
    Setting {
        name: "VolumePrecision",
        value: Val::I32(3),
    },
];

const PAGE_OPTIONS: &[Setting] = &[
    Setting {
        name: "ShowTransition",
        value: Val::Bool(true),
    },
    Setting {
        name: "TransitionTime",
        value: Val::F64(1.0),
    },
];

const SLIDESHOW_OPTIONS: &[Setting] = &[
    Setting {
        name: "LoopSlideshow",
        value: Val::Bool(true),
    },
    Setting {
        name: "SlideTime",
        value: Val::F64(2.0),
    },
];

const DEFAULT_OPTIONS_PROVIDERS: &[Provider] = &[
    Provider {
        name: "UnitsOptions",
        entries: UNITS_OPTIONS,
    },
    Provider {
        name: "PageOptions",
        entries: PAGE_OPTIONS,
    },
    Provider {
        name: "SlideshowOptions",
        entries: SLIDESHOW_OPTIONS,
    },
    Provider {
        name: "NamedOptions",
        entries: &[],
    },
    Provider {
        name: "PrintOptions",
        entries: &[],
    },
];

const DEFAULT_RENDERING_OPTIONS: &[TaggedSetting] = &[
    TaggedSetting {
        tag: T_RO_RENDER_MODE,
        value: Val::U32(2),
    }, // "RenderMode"
    TaggedSetting {
        tag: T_RO_MODEL_TRANSPARENCY,
        value: Val::Bool(false),
    }, // "ModelTransparency"
    TaggedSetting {
        tag: T_RO_MATERIAL_TRANSPARENCY,
        value: Val::Bool(true),
    }, // "MaterialTransparency"
    TaggedSetting {
        tag: T_RO_TEXTURE,
        value: Val::Bool(true),
    }, // "Texture"
    TaggedSetting {
        tag: T_RO_EDGE_DISPLAY_MODE,
        value: Val::U32(1),
    }, // "EdgeDisplayMode"
    TaggedSetting {
        tag: T_RO_EDGE_TYPE,
        value: Val::U32(0),
    }, // "EdgeType"
    TaggedSetting {
        tag: T_RO_DISPLAY_SKETCH_AXES,
        value: Val::Bool(true),
    }, // "DisplaySketchAxes"
    TaggedSetting {
        tag: T_RO_DISPLAY_TEXT,
        value: Val::Bool(true),
    }, // "DisplayText"
    TaggedSetting {
        tag: T_RO_DISPLAY_DIMS,
        value: Val::Bool(true),
    }, // "DisplayDims"
    TaggedSetting {
        tag: T_RO_HIDE_CONSTRUCTION,
        value: Val::Bool(false),
    }, // "HideConstructionGeometry"
    TaggedSetting {
        tag: T_RO_DISPLAY_COLOR_BY_LAYER,
        value: Val::Bool(false),
    }, // "DisplayColorByLayer"
    TaggedSetting {
        tag: T_RO_EDGE_COLOR_MODE,
        value: Val::U32(1),
    }, // "EdgeColorMode"
    TaggedSetting {
        tag: T_RO_DISPLAY_INSTANCE_AXES,
        value: Val::Bool(false),
    }, // "DisplayInstanceAxes"
    TaggedSetting {
        tag: T_RO_DRAW_HIDDEN_GEOMETRY,
        value: Val::Bool(false),
    }, // "DrawHiddenGeometry"
    TaggedSetting {
        tag: T_RO_DRAW_HIDDEN_OBJECTS,
        value: Val::Bool(false),
    }, // "DrawHiddenObjects"
    TaggedSetting {
        tag: T_RO_JITTER_EDGES,
        value: Val::Bool(false),
    }, // "JitterEdges"
    TaggedSetting {
        tag: T_RO_EDGE_HALO_FLAG,
        value: Val::Bool(true),
    }, // "EdgeHaloFlag"
    TaggedSetting {
        tag: T_RO_EXTEND_LINES,
        value: Val::Bool(false),
    }, // "ExtendLines"
    TaggedSetting {
        tag: T_RO_LINE_EXTENSION,
        value: Val::U32(4),
    }, // "LineExtension"
    TaggedSetting {
        tag: T_RO_DRAW_SILHOUETTES,
        value: Val::Bool(true),
    }, // "DrawSilhouettes"
    TaggedSetting {
        tag: T_RO_SILHOUETTE_WIDTH,
        value: Val::U32(2),
    }, // "SilhouetteWidth"
    TaggedSetting {
        tag: T_RO_DRAW_DEPTH_QUE,
        value: Val::Bool(false),
    }, // "DrawDepthQue"
    TaggedSetting {
        tag: T_RO_DEPTH_QUE_WIDTH,
        value: Val::U32(3),
    }, // "DepthQueWidth"
    TaggedSetting {
        tag: T_RO_DRAW_LINE_ENDS,
        value: Val::Bool(false),
    }, // "DrawLineEnds"
    TaggedSetting {
        tag: T_RO_LINE_END_WIDTH,
        value: Val::U32(4),
    }, // "LineEndWidth"
    TaggedSetting {
        tag: T_RO_DRAW_PROFILES_ONLY,
        value: Val::Bool(false),
    }, // "DrawProfilesOnly"
    TaggedSetting {
        tag: T_RO_DRAW_BACK_EDGES,
        value: Val::Bool(false),
    }, // "DrawBackEdges"
    TaggedSetting {
        tag: T_RO_BACKGROUND_COLOR,
        value: Val::Rgba(DEFAULT_BACKGROUND_COLOR),
    }, // "BackgroundColor"
    TaggedSetting {
        tag: T_RO_FOREGROUND_COLOR,
        value: Val::Rgba(DEFAULT_FOREGROUND_COLOR),
    }, // "ForegroundColor"
    TaggedSetting {
        tag: T_RO_HIGHLIGHT_COLOR,
        value: Val::Rgba(DEFAULT_HIGHLIGHT_COLOR),
    }, // "HighlightColor"
    TaggedSetting {
        tag: T_RO_LOCKED_COLOR,
        value: Val::Rgba(DEFAULT_LOCKED_COLOR),
    }, // "LockedColor"
    TaggedSetting {
        tag: T_RO_CONSTRUCTION_COLOR,
        value: Val::Rgba(DEFAULT_CONSTRUCTION_COLOR),
    }, // "ConstructionColor"
    TaggedSetting {
        tag: T_RO_FACE_FRONT_COLOR,
        value: Val::Rgba(DEFAULT_FACE_FRONT_COLOR),
    }, // "FaceFrontColor"
    TaggedSetting {
        tag: T_RO_FACE_BACK_COLOR,
        value: Val::Rgba(DEFAULT_FACE_BACK_COLOR),
    }, // "FaceBackColor"
    TaggedSetting {
        tag: T_RO_DISPLAY_WATERMARKS,
        value: Val::Bool(false),
    }, // "DisplayWatermarks"
    TaggedSetting {
        tag: T_RO_DISPLAY_FOG,
        value: Val::Bool(false),
    }, // "DisplayFog"
    TaggedSetting {
        tag: T_RO_FOG_COLOR,
        value: Val::Rgba(DEFAULT_BACKGROUND_COLOR),
    }, // "FogColor"
    TaggedSetting {
        tag: T_RO_FOG_USE_BK_COLOR,
        value: Val::Bool(true),
    }, // "FogUseBkColor"
    TaggedSetting {
        tag: T_RO_FOG_START_DIST,
        value: Val::F64(-1.0),
    }, // "FogStartDist"
    TaggedSetting {
        tag: T_RO_FOG_END_DIST,
        value: Val::F64(-1.0),
    }, // "FogEndDist"
    TaggedSetting {
        tag: T_RO_STROKE_MODE,
        value: Val::U32(1),
    }, // "StrokeMode"
    TaggedSetting {
        tag: T_RO_SKY_COLOR,
        value: Val::Rgba(DEFAULT_SKY_COLOR),
    }, // "SkyColor"
    TaggedSetting {
        tag: T_RO_HORIZON_COLOR,
        value: Val::Rgba(DEFAULT_HORIZON_COLOR),
    }, // "HorizonColor"
    TaggedSetting {
        tag: T_RO_GROUND_COLOR,
        value: Val::Rgba(DEFAULT_GROUND_COLOR),
    }, // "GroundColor"
    TaggedSetting {
        tag: T_RO_DRAW_HORIZON,
        value: Val::Bool(false),
    }, // "DrawHorizon"
    TaggedSetting {
        tag: T_RO_DRAW_GROUND,
        value: Val::Bool(false),
    }, // "DrawGround"
    TaggedSetting {
        tag: T_RO_DRAW_UNDERGROUND,
        value: Val::Bool(true),
    }, // "DrawUnderground"
    TaggedSetting {
        tag: T_RO_GROUND_TRANSPARENCY,
        value: Val::U32(50),
    }, // "GroundTransparency"
    TaggedSetting {
        tag: T_RO_INACTIVE_FADE,
        value: Val::F64(0.70),
    }, // "InactiveFade"
    TaggedSetting {
        tag: T_RO_INSTANCE_FADE,
        value: Val::F64(0.50),
    }, // "InstanceFade"
    TaggedSetting {
        tag: T_RO_INACTIVE_HIDDEN,
        value: Val::Bool(false),
    }, // "InactiveHidden"
    TaggedSetting {
        tag: T_RO_INSTANCE_HIDDEN,
        value: Val::Bool(false),
    }, // "InstanceHidden"
    TaggedSetting {
        tag: T_RO_SECTION_ACTIVE_COLOR,
        value: Val::Rgba(DEFAULT_SECTION_ACTIVE_COLOR),
    }, // "SectionActiveColor"
    TaggedSetting {
        tag: T_RO_SECTION_INACTIVE_COLOR,
        value: Val::Rgba(DEFAULT_SECTION_INACTIVE_COLOR),
    }, // "SectionInactiveColor"
    TaggedSetting {
        tag: T_RO_SECTION_DEFAULT_CUT_COLOR,
        value: Val::Rgba(DEFAULT_SECTION_CUT_COLOR),
    }, // "SectionDefaultCutColor"
    TaggedSetting {
        tag: T_RO_SECTION_DEFAULT_FILL_COLOR,
        value: Val::Rgba(DEFAULT_SECTION_FILL_COLOR),
    }, // "SectionDefaultFillColor"
    TaggedSetting {
        tag: T_RO_SECTION_CUT_WIDTH,
        value: Val::U32(3),
    }, // "SectionCutWidth"
    TaggedSetting {
        tag: T_RO_SECTION_DISPLAY_MODE,
        value: Val::U32(3),
    }, // "SectionDisplayMode"
    TaggedSetting {
        tag: T_RO_SECTION_CUT_FILLED,
        value: Val::Bool(false),
    }, // "SectionCutFilled"
    TaggedSetting {
        tag: T_RO_TRANSPARENCY_SORT,
        value: Val::U32(0),
    }, // "TransparencySort"
    TaggedSetting {
        tag: T_RO_TRANSPARENCY_FACTOR,
        value: Val::F64(0.5),
    }, // "TransparencyFactor"
    TaggedSetting {
        tag: T_RO_SECTION_CUT_DRAW_EDGES,
        value: Val::Bool(true),
    }, // "SectionCutDrawEdges"
    TaggedSetting {
        tag: T_RO_CREASE_ANGLE_RAD,
        value: Val::F64(DEFAULT_CREASE_ANGLE_RAD),
    }, // "CreaseAngleRad"
    TaggedSetting {
        tag: T_RO_SHOW_VIEW_NAME,
        value: Val::Bool(true),
    }, // "ShowViewName"
    TaggedSetting {
        tag: T_RO_MATCH_PHOTO_BG_ENABLE,
        value: Val::Bool(true),
    }, // "MatchPhotoBackgroundEnable"
    TaggedSetting {
        tag: T_RO_MATCH_PHOTO_BG_OPACITY,
        value: Val::F64(1.0),
    }, // "MatchPhotoBackgroundOpacity"
    TaggedSetting {
        tag: T_RO_MATCH_PHOTO_FG_ENABLE,
        value: Val::Bool(false),
    }, // "MatchPhotoForegroundEnable"
    TaggedSetting {
        tag: T_RO_MATCH_PHOTO_FG_OPACITY,
        value: Val::F64(0.5),
    }, // "MatchPhotoForegroundOpacity"
    TaggedSetting {
        tag: T_RO_AO_AUTO_DISTANCE,
        value: Val::Bool(false),
    }, // "AmbientOcclusionAutoDistanceOff"
    TaggedSetting {
        tag: T_RO_AMBIENT_OCCLUSION,
        value: Val::Bool(false),
    }, // "AmbientOcclusion"
    TaggedSetting {
        tag: T_RO_AO_DISTANCE,
        value: Val::F32(10.0),
    }, // "AmbientOcclusionDistance"
    TaggedSetting {
        tag: T_RO_AO_INTENSITY,
        value: Val::F32(0.0),
    }, // "AmbientOcclusionIntensity"
];

pub(crate) const DEFAULT_LINE_STYLES: &[(u32, &str, &str)] = &[
    (5, "Solid Basic", "16.0"),
    (6, "Short dash", "6.0, -6.0"),
    (7, "Dash", "12.0, -6.0"),
    (8, "Dot", "1.0, -6.0"),
    (9, "Dash dot", "12.0, -6.0, 1.0, -6.0"),
    (10, "Dash double-dot", "12.0, -6.0, 1.0, -6.0, 1.0, -6.0"),
    (
        11,
        "Dash triple-dot",
        "12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0",
    ),
    (12, "Double-dash dot", "12.0, -6.0, 12.0, -6.0, 1.0, -6.0"),
    (
        13,
        "Double-dash double-dot",
        "12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0",
    ),
    (
        14,
        "Double-dash triple-dot",
        "12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0",
    ),
    (15, "Long-dash dash", "36.0, -10.0, 12.0, -10.0"),
    (
        16,
        "Long-dash double-dash",
        "36.0, -10.0, 12.0, -10.0, 12.0, -10.0",
    ),
];

const MATERIAL_NAMESPACE: &str = "http://sketchup.google.com/schemas/sketchup/1.0/material";
const STYLE_NAMESPACE: &str = "http://sketchup.google.com/schemas/sketchup/1.0/style";
const TYPES_NAMESPACE: &str = "http://sketchup.google.com/schemas/1.0/types";
const WMLIST_NAMESPACE: &str = "http://sketchup.google.com/schemas/sketchup/1.0/wmlist";

const LAYER0_MATERIAL_SETTINGS: &[Setting] = &[
    Setting {
        name: "type",
        value: Val::I32(0),
    },
    Setting {
        name: "workflow",
        value: Val::I32(0),
    },
    Setting {
        name: "colorRed",
        value: Val::I32(DEFAULT_LAYER0_COLOR_RGB.0 as i32),
    },
    Setting {
        name: "colorGreen",
        value: Val::I32(DEFAULT_LAYER0_COLOR_RGB.1 as i32),
    },
    Setting {
        name: "colorBlue",
        value: Val::I32(DEFAULT_LAYER0_COLOR_RGB.2 as i32),
    },
    Setting {
        name: "colorizeType",
        value: Val::I32(0),
    },
    Setting {
        name: "trans",
        value: Val::F64(1.0),
    },
    Setting {
        name: "useTrans",
        value: Val::Bool(false),
    },
    Setting {
        name: "pbrPromoState",
        value: Val::I32(0),
    },
    Setting {
        name: "hasTexture",
        value: Val::Bool(false),
    },
];

const MATERIAL_PBR_ATTRS: &[Setting] = &[
    Setting {
        name: "xScale",
        value: Val::F64(1.0),
    },
    Setting {
        name: "yScale",
        value: Val::F64(1.0),
    },
];

const MATERIAL_PBR_SETTINGS: &[Setting] = &[
    Setting {
        name: "enable_metalness",
        value: Val::Bool(false),
    },
    Setting {
        name: "enable_roughness",
        value: Val::Bool(false),
    },
    Setting {
        name: "enable_normal",
        value: Val::Bool(false),
    },
    Setting {
        name: "enable_occlusion",
        value: Val::Bool(false),
    },
    Setting {
        name: "metallicFactor",
        value: Val::F64(1.0),
    },
    Setting {
        name: "roughnessFactor",
        value: Val::F64(1.0),
    },
    Setting {
        name: "normalMapStyle",
        value: Val::I32(1),
    },
    Setting {
        name: "normalScale",
        value: Val::F64(1.0),
    },
    Setting {
        name: "occlusionStrength",
        value: Val::F64(1.0),
    },
    Setting {
        name: "baseColorFactor",
        value: Val::U32(pack_rgba_u32(255, 255, 255, 255)),
    },
];

const STYLE_VAR_BOOL: u8 = 1;
const STYLE_VAR_INT32: u8 = 4;
const STYLE_VAR_FLOAT32: u8 = 6;
const STYLE_VAR_FLOAT64: u8 = 7;
const STYLE_VAR_WMLIST: u8 = 13;

const DEFAULT_STYLE_XML_SETTINGS: &[StyleSetting] = &[
    StyleSetting {
        id: 1000,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(1),
    }, // "EdgeDisplayMode"
    StyleSetting {
        id: 1001,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(0),
    }, // "EdgeType"
    StyleSetting {
        id: 1002,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(1),
    }, // "EdgeColorMode"
    StyleSetting {
        id: 1004,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "ExtendLines"
    StyleSetting {
        id: 1005,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(4),
    }, // "LineExtension"
    StyleSetting {
        id: 1006,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "DrawSilhouettes"
    StyleSetting {
        id: 1007,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(2),
    }, // "SilhouetteWidth"
    StyleSetting {
        id: 1008,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawDepthQue"
    StyleSetting {
        id: 1009,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(3),
    }, // "DepthQueWidth"
    StyleSetting {
        id: 1010,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawLineEnds"
    StyleSetting {
        id: 1011,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(4),
    }, // "LineEndWidth"
    StyleSetting {
        id: 1012,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "JitterEdges"
    StyleSetting {
        id: 1014,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_FOREGROUND_COLOR),
    }, // "ForegroundColor"
    StyleSetting {
        id: 1015,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawBackEdges"
    StyleSetting {
        id: 1016,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "EdgeHaloFlag"
    StyleSetting {
        id: 2001,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(2),
    }, // "RenderMode"
    StyleSetting {
        id: 2002,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_FACE_FRONT_COLOR),
    }, // "FaceFrontColor"
    StyleSetting {
        id: 2003,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_FACE_BACK_COLOR),
    }, // "FaceBackColor"
    StyleSetting {
        id: 2004,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "ModelTransparency"
    StyleSetting {
        id: 2005,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "MaterialTransparency"
    StyleSetting {
        id: 2006,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(0),
    }, // "TransparencySort"
    StyleSetting {
        id: 2007,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "Texture"
    StyleSetting {
        id: 2008,
        var_type: STYLE_VAR_FLOAT64,
        value: Val::F64(0.5),
    }, // "TransparencyFactor"
    StyleSetting {
        id: 4000,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_BACKGROUND_COLOR),
    }, // "BackgroundColor"
    StyleSetting {
        id: 4001,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_SKY_COLOR),
    }, // "SkyColor"
    StyleSetting {
        id: 4002,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawHorizon"
    StyleSetting {
        id: 4003,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_GROUND_COLOR),
    }, // "GroundColor"
    StyleSetting {
        id: 4004,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawGround"
    StyleSetting {
        id: 4005,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(50),
    }, // "GroundTransparency"
    StyleSetting {
        id: 4006,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "DrawUnderground"
    StyleSetting {
        id: 4007,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_HORIZON_COLOR),
    }, // "HorizonColor"
    StyleSetting {
        id: 5000,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DisplayWatermarks"
    StyleSetting {
        id: 5001,
        var_type: STYLE_VAR_WMLIST,
        value: Val::I32(0),
    }, // "WatermarksList"
    StyleSetting {
        id: 7000,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_HIGHLIGHT_COLOR),
    }, // "HighlightColor"
    StyleSetting {
        id: 7001,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_LOCKED_COLOR),
    }, // "LockedColor"
    StyleSetting {
        id: 7002,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_CONSTRUCTION_COLOR),
    }, // "ConstructionColor"
    StyleSetting {
        id: 7003,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_SECTION_ACTIVE_COLOR),
    }, // "SectionActiveColor"
    StyleSetting {
        id: 7004,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_SECTION_INACTIVE_COLOR),
    }, // "SectionInactiveColor"
    StyleSetting {
        id: 7005,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_SECTION_CUT_COLOR),
    }, // "SectionDefaultCutColor"
    StyleSetting {
        id: 7008,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "DisplaySketchAxes"
    StyleSetting {
        id: 7010,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawHidden"
    StyleSetting {
        id: 7011,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DisplayColorByLayer"
    StyleSetting {
        id: 7012,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "HideConstructionGeometry"
    StyleSetting {
        id: 7013,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(3),
    }, // "SectionDisplayMode"
    StyleSetting {
        id: 7014,
        var_type: STYLE_VAR_INT32,
        value: Val::I32(3),
    }, // "SectionCutWidth"
    StyleSetting {
        id: 7015,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "SectionCutFilled"
    StyleSetting {
        id: 7016,
        var_type: STYLE_VAR_INT32,
        value: Val::Rgba(DEFAULT_SECTION_FILL_COLOR),
    }, // "SectionDefaultFillColor"
    StyleSetting {
        id: 7017,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawHiddenGeometry"
    StyleSetting {
        id: 7018,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "DrawHiddenObjects"
    StyleSetting {
        id: 8000,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "MatchPhotoBackgroundEnable"
    StyleSetting {
        id: 8001,
        var_type: STYLE_VAR_FLOAT64,
        value: Val::F64(1.0),
    }, // "MatchPhotoBackgroundOpacity"
    StyleSetting {
        id: 8002,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "MatchPhotoForegroundEnable"
    StyleSetting {
        id: 8003,
        var_type: STYLE_VAR_FLOAT64,
        value: Val::F64(0.5),
    }, // "MatchPhotoForegroundOpacity"
    StyleSetting {
        id: 8100,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(false),
    }, // "AmbientOcclusion"
    StyleSetting {
        id: 8101,
        var_type: STYLE_VAR_BOOL,
        value: Val::Bool(true),
    }, // "AmbientOcclusionAutoDistance"
    StyleSetting {
        id: 8102,
        var_type: STYLE_VAR_FLOAT32,
        value: Val::F32(10.0),
    }, // "AmbientOcclusionDistance"
    StyleSetting {
        id: 8103,
        var_type: STYLE_VAR_FLOAT32,
        value: Val::F32(0.0),
    }, // "AmbientOcclusionIntensity"
];

fn format_xml_setting_value(value: &Val) -> String {
    match value {
        Val::Bool(value) => {
            if *value {
                "1".to_owned()
            } else {
                "0".to_owned()
            }
        }
        Val::I32(value) => value.to_string(),
        Val::U32(value) => value.to_string(),
        Val::F32(value) => trim_float(format!("{:.6}", f64::from(*value))),
        Val::F64(value) => trim_float(format!("{value:.6}")),
        Val::Str(value) => xml_attr(value),
        Val::Rgba(_) => String::new(),
    }
}

fn trim_float(mut text: String) -> String {
    while text.ends_with('0') {
        text.pop();
    }
    if text.ends_with('.') {
        text.pop();
    }
    if text.is_empty() || text == "-" {
        "0".to_owned()
    } else {
        text
    }
}

/// Python `%.*g` formatting: `precision` significant digits, fixed or
/// scientific notation, trailing zeros removed.
pub(crate) fn format_g(value: f64, precision: usize) -> String {
    if value == 0.0 {
        return "0".to_owned();
    }
    let abs = value.abs();
    let exponent = abs.log10().floor() as i32;
    if exponent < -4 || exponent >= precision as i32 {
        let mut text = format!("{:.*e}", precision.saturating_sub(1), value);
        if let Some(pos) = text.find('e') {
            let mantissa = trim_float(text[..pos].to_owned());
            let exp: i32 = text[pos + 1..].parse().unwrap_or(0);
            text = format!(
                "{mantissa}e{}{:02}",
                if exp < 0 { '-' } else { '+' },
                exp.abs()
            );
        }
        text
    } else {
        let decimals = (precision as i32 - 1 - exponent).max(0) as usize;
        trim_float(format!("{value:.decimals$}"))
    }
}

/// Serialize `material.xml` from named setting tables.
pub fn serialize_material_xml_from_table(material_name: &str) -> Vec<u8> {
    let mut mat_attrs = vec![format!("name=\"{}\"", xml_attr(material_name))];
    for setting in LAYER0_MATERIAL_SETTINGS {
        mat_attrs.push(format!(
            "{}=\"{}\"",
            setting.name,
            format_xml_setting_value(&setting.value)
        ));
    }
    let pbr_attrs: Vec<String> = MATERIAL_PBR_ATTRS
        .iter()
        .map(|setting| {
            format!(
                "{}=\"{}\"",
                setting.name,
                format_xml_setting_value(&setting.value)
            )
        })
        .collect();
    let mut lines = vec![
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>".to_owned(),
        format!(
            "<materialDocument xmlns=\"{MATERIAL_NAMESPACE}\" xmlns:mat=\"{MATERIAL_NAMESPACE}\">"
        ),
        format!("  <mat:material {}>", mat_attrs.join(" ")),
        format!("    <mat:pbrMR {}>", pbr_attrs.join(" ")),
    ];
    for setting in MATERIAL_PBR_SETTINGS {
        lines.push(format!(
            "      <mat:{}>{}</mat:{}>",
            setting.name,
            format_xml_setting_value(&setting.value),
            setting.name
        ));
    }
    lines.extend([
        "    </mat:pbrMR>".to_owned(),
        "  </mat:material>".to_owned(),
        "</materialDocument>".to_owned(),
        String::new(),
    ]);
    lines.join("\n").into_bytes()
}

/// Serialize `style.xml` from a named setting table.
pub fn serialize_style_xml_from_table(style_name: &str, style_description: &str) -> Vec<u8> {
    let mut lines = vec![
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>".to_owned(),
        format!("<styleDocument xmlns=\"{STYLE_NAMESPACE}\" xmlns:sty=\"{STYLE_NAMESPACE}\">"),
        format!(
            "  <sty:style xmlns:t=\"{TYPES_NAMESPACE}\" name=\"{}\" desc=\"{}\">",
            xml_attr(style_name),
            xml_attr(style_description)
        ),
    ];
    for setting in DEFAULT_STYLE_XML_SETTINGS {
        lines.push(format!("    <sty:item id=\"{}\">", setting.id));
        if setting.var_type == STYLE_VAR_WMLIST {
            let count = match setting.value {
                Val::I32(value) => value,
                _ => 0,
            };
            lines.push(format!(
                "      <t:variant type=\"{}\" xmlns:n0=\"{WMLIST_NAMESPACE}\">",
                setting.var_type
            ));
            lines.push(format!("        <n0:wmlist count=\"{count}\"/>"));
            lines.push("      </t:variant>".to_owned());
        } else {
            let formatted = match setting.var_type {
                STYLE_VAR_BOOL => match setting.value {
                    Val::Bool(value) => {
                        if value {
                            "1".to_owned()
                        } else {
                            "0".to_owned()
                        }
                    }
                    _ => "0".to_owned(),
                },
                STYLE_VAR_INT32 => match setting.value {
                    Val::Rgba(rgba) => pack_rgba_i32(rgba).to_string(),
                    Val::I32(value) => value.to_string(),
                    Val::U32(value) => value.to_string(),
                    _ => "0".to_owned(),
                },
                STYLE_VAR_FLOAT32 => match setting.value {
                    Val::F32(value) => format_g(f64::from(value), 9),
                    Val::F64(value) => format_g(value, 9),
                    _ => "0".to_owned(),
                },
                STYLE_VAR_FLOAT64 => match setting.value {
                    Val::F64(value) => format_g(value, 17),
                    Val::F32(value) => format_g(f64::from(value), 17),
                    _ => "0".to_owned(),
                },
                _ => String::new(),
            };
            lines.push(format!(
                "      <t:variant type=\"{}\">{formatted}</t:variant>",
                setting.var_type
            ));
        }
        lines.push("    </sty:item>".to_owned());
    }
    lines.extend([
        "  </sty:style>".to_owned(),
        "</styleDocument>".to_owned(),
        String::new(),
    ]);
    lines.join("\n").into_bytes()
}

// ── UUID helpers ─────────────────────────────────────────────────────────

fn hex_value(ch: u8) -> Option<u8> {
    match ch {
        b'0'..=b'9' => Some(ch - b'0'),
        b'a'..=b'f' => Some(ch - b'a' + 10),
        b'A'..=b'F' => Some(ch - b'A' + 10),
        _ => None,
    }
}

/// Decode a canonical UUID into the little-endian 16-byte layout VFF stores.
pub(crate) fn uuid_bytes_le(text: &str) -> Result<[u8; 16], String> {
    let hex: Vec<u8> = text.bytes().filter(|byte| *byte != b'-').collect();
    if hex.len() != 32 {
        return Err(format!("invalid UUID: {text}"));
    }
    let mut be = [0u8; 16];
    for index in 0..16 {
        let high = hex_value(hex[index * 2]).ok_or_else(|| format!("invalid UUID: {text}"))?;
        let low = hex_value(hex[index * 2 + 1]).ok_or_else(|| format!("invalid UUID: {text}"))?;
        be[index] = (high << 4) | low;
    }
    let mut le = [0u8; 16];
    le[0..4].copy_from_slice(&[be[3], be[2], be[1], be[0]]);
    le[4..6].copy_from_slice(&[be[5], be[4]]);
    le[6..8].copy_from_slice(&[be[7], be[6]]);
    le[8..16].copy_from_slice(&be[8..16]);
    Ok(le)
}

// ── Output document ──────────────────────────────────────────────────────

/// The serialized empty 2021+ VFF `.skp` document and everything
/// [`super::VffBuilder`] needs from it.
#[derive(Clone, Debug)]
pub struct BlankDocumentVff {
    pub data: Vec<u8>,
    pub header: Vec<u8>,
    pub header_vff_offset: usize,
    pub integrity_word_offset: usize,
    pub zip_offset: usize,
    pub version_string: String,
    pub model_revision: u16,
    pub initial_next_id: u32,
    pub default_layer_name: String,
    pub default_layer_id: u32,
    pub default_layer_material_id: u32,
    pub default_layer_material_folder: String,
    pub default_new_layer_rgb: (u8, u8, u8),
    pub default_font_name: String,
    pub default_font_id: u32,
    pub default_style_name: String,
    pub default_style_id: u32,
    pub saved_style_folder: String,
    pub working_style_folder: String,
    pub line_style_ids: Vec<(String, u32)>,
    pub default_camera_eye: Point3,
    pub default_camera_target: Point3,
    pub default_camera_up: Point3,
    pub default_camera_perspective: bool,
    pub default_camera_fov: f64,
    pub default_camera_ortho_height: f64,
    pub meta_dat: Vec<u8>,
    pub layer0_material_xml: Vec<u8>,
    pub style_xml: Vec<u8>,
    pub thumbnail_png: Vec<u8>,
    pub model_dat: Vec<u8>,
    pub entries: Vec<ZipEntry>,
}

// ── Builder implementation ───────────────────────────────────────────────

struct BlankWriter;

/// The `9065` record of shadow settings, as the model (in [`T_SHADOWS`]) and scenes store it.
pub(super) fn shadow_record(shadow: &ShadowInfo) -> Record {
    let flag = |tag, value| Record::leaf(tag, vec![u8::from(value)]);
    Record::container(
        T_SHADOW_CONTAINER,
        vec![
            Record::leaf(T_SHADOW_TIME, u32_bytes(shadow.shadow_time)),
            flag(T_SHADOW_DAYLIGHT_SAVINGS, shadow.daylight_savings),
            Record::leaf(T_SHADOW_CITY, shadow.city.as_bytes().to_vec()),
            Record::leaf(T_SHADOW_COUNTRY, shadow.country.as_bytes().to_vec()),
            Record::leaf(T_SHADOW_LONGITUDE, f64s(&[shadow.longitude])),
            Record::leaf(T_SHADOW_LATITUDE, f64s(&[shadow.latitude])),
            Record::leaf(T_SHADOW_TZ_OFFSET, f64s(&[shadow.tz_offset])),
            Record::leaf(T_SHADOW_NORTH_VEC, f64s(&shadow.north_vector())),
            flag(T_SHADOW_DISPLAY_SHADOWS, shadow.display_shadows),
            flag(T_SHADOW_DISPLAY_NORTH, shadow.display_north),
            flag(T_SHADOW_ON_ALL_FACES, shadow.display_on_all_faces),
            flag(T_SHADOW_ON_GROUND, shadow.display_on_ground_plane),
            flag(T_SHADOW_EDGES_CAST, shadow.edges_cast_shadows),
            Record::leaf(T_SHADOW_LIGHT, u32_bytes(shadow.light)),
            Record::leaf(T_SHADOW_DARK, u32_bytes(shadow.dark)),
            flag(T_SHADOW_SUN_SHADING, shadow.use_sun_for_all_shading),
        ],
    )
}

impl BlankWriter {
    fn encode_typed_value(&self, value: &Val) -> Record {
        let child = match value {
            Val::Bool(value) => Record::leaf(T_VALUE_BOOL, vec![u8::from(*value)]),
            Val::I32(value) => Record::leaf(T_VALUE_INT, value.to_le_bytes().to_vec()),
            Val::F64(value) => Record::leaf(T_VALUE_DOUBLE, f64s(&[*value])),
            Val::Str(value) => Record::leaf(T_VALUE_STRING, value.as_bytes().to_vec()),
            _ => Record::leaf(T_VALUE_INT, 0i32.to_le_bytes().to_vec()),
        };
        Record::container(T_VALUE, vec![child])
    }

    fn encode_attr_dict(&self, name: &str, entries: &[Setting], trailer: u32) -> Record {
        let mut pairs = Vec::new();
        for entry in entries {
            pairs.push(Record::leaf(T_ATTR_KEY, entry.name.as_bytes().to_vec()));
            pairs.push(self.encode_typed_value(&entry.value));
        }
        Record::container(
            T_ATTR_DICT,
            vec![
                Record::leaf(T_ATTR_EMPTY, Vec::new()),
                Record::leaf(T_ATTR_NAME, name.as_bytes().to_vec()),
                Record::container(T_ATTR_ENTRIES, pairs),
                Record::leaf(T_ATTR_TRAILER, u32_bytes(trailer)),
            ],
        )
    }

    fn entity_id_record(&self, entity_id: u32) -> Record {
        Record::container(
            T_ENTITY_BASE,
            vec![Record::leaf(T_ENTITY_ID, varint(u64::from(entity_id)))],
        )
    }

    fn write_header(
        &self,
        version_string: &str,
        model_revision: u16,
        integrity_word_value: u32,
    ) -> (Vec<u8>, usize, usize) {
        let mut prefix = encode_utf16_str(FILE_MAGIC_TEXT);
        prefix.extend_from_slice(&encode_utf16_str(version_string));
        let vff_offset = prefix.len();
        let integrity_offset = vff_offset + 9;
        let mut trailer = VFF_TRAILER_MAGIC.to_vec();
        trailer.extend_from_slice(&VFF_TRAILER_PAYLOAD_BYTES.to_le_bytes());
        trailer.extend_from_slice(&VFF_CONTAINER_VERSION.to_le_bytes());
        trailer.extend_from_slice(&model_revision.to_le_bytes());
        trailer.extend_from_slice(&integrity_word_value.to_le_bytes());
        prefix.extend_from_slice(&trailer);
        (prefix, vff_offset, integrity_offset)
    }

    fn thumbnail_ref_record(&self, outer_tag: u16, archive_path: &str) -> Record {
        Record::container(
            outer_tag,
            vec![Record::container(
                T_META_FILE_REF,
                vec![
                    Record::leaf(T_META_FILE_FORMAT, u32_bytes(META_IMAGE_FORMAT_PNG)),
                    Record::leaf(T_META_FILE_PATH, archive_path.as_bytes().to_vec()),
                ],
            )],
        )
    }

    fn write_meta_dat(&self) -> Vec<u8> {
        let history_item = Record::container(
            T_META_HISTORY_ITEM,
            vec![
                Record::leaf(T_META_HISTORY_APP, DEFAULT_CLIENT_APP.as_bytes().to_vec()),
                Record::leaf(T_META_HISTORY_TIME, u32_bytes(DEFAULT_SAVE_TIMESTAMP_UNIX)),
                Record::leaf(
                    T_META_HISTORY_TOKEN,
                    u64_bytes(DEFAULT_HISTORY_SESSION_TOKEN),
                ),
            ],
        );
        let root = Record::container(
            T_META,
            vec![
                Record::leaf(T_META_APP_VERSION, DEFAULT_APP_VERSION.as_bytes().to_vec()),
                Record::leaf(T_META_RELEASE_YEAR, u16_bytes(DEFAULT_RELEASE_YEAR_CODE)),
                Record::leaf(T_META_RELEASE_CHANNEL, u16_bytes(DEFAULT_RELEASE_CHANNEL)),
                Record::leaf(T_META_CONTAINER_VER, u16_bytes(VFF_CONTAINER_VERSION)),
                Record::leaf(T_META_MODEL_REVISION, u16_bytes(DEFAULT_MODEL_REVISION)),
                Record::leaf(
                    T_META_GUID,
                    uuid_bytes_le(DEFAULT_MODEL_GUID)
                        .unwrap_or([0; 16])
                        .to_vec(),
                ),
                self.thumbnail_ref_record(T_META_MODEL_THUMBNAIL, MODEL_THUMBNAIL_ENTRY),
                self.thumbnail_ref_record(T_META_PREVIEW_THUMBNAIL, PREVIEW_THUMBNAIL_ENTRY),
                Record::leaf(T_META_HAS_THUMBNAIL, vec![1]),
                Record::leaf(T_META_MODEL_NAME, Vec::new()),
                Record::leaf(T_META_MODEL_DESC, Vec::new()),
                Record::leaf(T_META_AUTHOR, Vec::new()),
                Record::leaf(T_META_SOURCE, Vec::new()),
                Record::leaf(T_META_GEOREFERENCED, vec![0]),
                Record::leaf(T_META_CLASSIFIED, vec![0]),
                Record::leaf(T_META_DYNAMIC_FLAG, vec![0]),
                Record::leaf(T_META_UNITS, DEFAULT_UNITS_NAME.as_bytes().to_vec()),
                Record::leaf(T_META_SHOW_UNITS, vec![1]),
                Record::leaf(T_META_SAVED_PATH, DEFAULT_SAVED_PATH.as_bytes().to_vec()),
                Record::container(
                    T_META_HISTORY,
                    vec![Record::container(
                        T_META_HISTORY_INNER,
                        vec![Record::container(T_META_HISTORY_ENTRY, vec![history_item])],
                    )],
                ),
            ],
        );
        encode_records(&[root])
    }

    fn record_model_properties(&self) -> Record {
        let prop_dict = self.encode_attr_dict("ModelProperties", DEFAULT_MODEL_PROPERTIES, 0);
        Record::container(
            T_MODEL_PROPS,
            vec![Record::container(
                T_ATTR_LIST,
                vec![Record::container(T_ATTR_SET, vec![prop_dict])],
            )],
        )
    }

    fn record_options_manager(&self) -> Record {
        let mut providers = Vec::new();
        for provider in DEFAULT_OPTIONS_PROVIDERS {
            let mut entries = Vec::new();
            for entry in provider.entries {
                entries.push(Record::leaf(T_OPTIONS_KEY, entry.name.as_bytes().to_vec()));
                entries.push(self.encode_typed_value(&entry.value));
            }
            providers.push(Record::container(
                T_OPTIONS_PROVIDER,
                vec![
                    Record::leaf(T_OPTIONS_PROV_NAME, provider.name.as_bytes().to_vec()),
                    Record::container(T_OPTIONS_PROV_ENTRIES, entries),
                ],
            ));
        }
        Record::container(
            T_OPTIONS_MODEL,
            vec![Record::container(
                T_OPTIONS_MGR,
                vec![Record::container(T_OPTIONS_PROVIDERS, providers)],
            )],
        )
    }

    fn record_next_id(&self) -> Record {
        Record::container(
            T_NEXT_ID,
            vec![Record::container(
                T_NEXT_ID_WRAP,
                vec![Record::leaf(
                    T_NEXT_ID_VAL,
                    varint(u64::from(INITIAL_NEXT_PERSISTENT_ID)),
                )],
            )],
        )
    }

    fn record_model_camera(&self) -> Record {
        let cam = Record::container(
            T_CAMERA,
            vec![
                Record::leaf(T_CAMERA_EYE, f64s(&DEFAULT_CAMERA_EYE)),
                Record::leaf(T_CAMERA_TARGET, f64s(&DEFAULT_CAMERA_TARGET)),
                Record::leaf(T_CAMERA_UP, f64s(&DEFAULT_CAMERA_UP)),
                Record::leaf(T_CAMERA_CLIP_NEAR, f64s(&[DEFAULT_CAMERA_CLIP_NEAR])),
                Record::leaf(T_CAMERA_CLIP_FAR, f64s(&[DEFAULT_CAMERA_CLIP_FAR])),
                Record::leaf(
                    T_CAMERA_PERSPECTIVE,
                    vec![u8::from(DEFAULT_CAMERA_PERSPECTIVE)],
                ),
                Record::leaf(T_CAMERA_FOV, f64s(&[DEFAULT_CAMERA_FOV])),
                Record::leaf(T_CAMERA_HEIGHT, f64s(&[DEFAULT_CAMERA_ORTHO_HEIGHT])),
                Record::leaf(T_CAMERA_ASPECT_RATIO, f64s(&[DEFAULT_CAMERA_ASPECT_RATIO])),
                Record::leaf(
                    T_CAMERA_FOV_IS_HEIGHT,
                    vec![u8::from(DEFAULT_CAMERA_FOV_IS_HEIGHT)],
                ),
                Record::leaf(T_CAMERA_WINDOW_FLAG, vec![0]),
                Record::leaf(T_CAMERA_DESCRIPTION, Vec::new()),
                Record::leaf(T_CAMERA_IMAGE_WIDTH, f64s(&[DEFAULT_CAMERA_IMAGE_WIDTH])),
                Record::leaf(T_CAMERA_IS_2D, vec![u8::from(DEFAULT_CAMERA_IS_2D)]),
                Record::leaf(T_CAMERA_SCALE_2D, f64s(&[DEFAULT_CAMERA_SCALE_2D])),
                Record::leaf(T_CAMERA_CENTER_2D_X, f64s(&[DEFAULT_CAMERA_CENTER_2D[0]])),
                Record::leaf(T_CAMERA_CENTER_2D_Y, f64s(&[DEFAULT_CAMERA_CENTER_2D[1]])),
                Record::leaf(T_CAMERA_TAIL_FLAG, vec![0]),
            ],
        );
        Record::container(T_CAMERA_MODEL, vec![cam])
    }

    fn record_rendering_options(&self) -> Record {
        let mut children = Vec::new();
        for setting in DEFAULT_RENDERING_OPTIONS {
            let payload = match setting.value {
                Val::Bool(value) => vec![u8::from(value)],
                Val::U32(value) => u32_bytes(value),
                Val::F32(value) => f32_bytes(value),
                Val::F64(value) => f64s(&[value]),
                Val::Rgba(rgba) => pack_rgba_bytes(rgba),
                _ => Vec::new(),
            };
            children.push(Record::leaf(setting.tag, payload));
        }
        Record::container(
            T_RENDERING,
            vec![Record::container(T_RO_CONTAINER, children)],
        )
    }

    fn record_shadow_info(&self) -> Record {
        let shadow = shadow_record(&ShadowInfo {
            shadow_time: DEFAULT_SHADOW_TIME_UNIX,
            light: DEFAULT_SHADOW_LIGHT,
            dark: DEFAULT_SHADOW_DARK,
            ..Default::default()
        });
        Record::container(T_SHADOWS, vec![shadow])
    }

    fn record_axes(&self) -> Record {
        let axes = Record::container(
            T_AXES_CONTAINER,
            vec![
                Record::container(T_DRAWING, vec![Record::leaf(T_FLAGS, vec![0x06])]),
                Record::leaf(T_AXES_ORIGIN, f64s(&[0.0, 0.0, 0.0])),
                Record::leaf(T_AXES_X, f64s(&[1.0, 0.0, 0.0])),
                Record::leaf(T_AXES_Y, f64s(&[0.0, 1.0, 0.0])),
                Record::leaf(T_AXES_Z, f64s(&[0.0, 0.0, 1.0])),
            ],
        );
        Record::container(T_AXES, vec![axes])
    }

    fn record_line_styles(&self) -> Record {
        let mut items = Vec::new();
        for (ls_id, ls_name, ls_pattern) in DEFAULT_LINE_STYLES {
            items.push(Record::container(
                T_LINESTYLE,
                vec![
                    self.entity_id_record(*ls_id),
                    Record::leaf(T_LINESTYLE_NAME, ls_name.as_bytes().to_vec()),
                    Record::leaf(T_LINESTYLE_PATTERN, ls_pattern.as_bytes().to_vec()),
                    Record::leaf(T_LINESTYLE_LENGTH_SCALE, f64s(&[1.0])),
                    Record::leaf(T_LINESTYLE_WIDTH_SCALE, f64s(&[1.0])),
                    Record::leaf(T_LINESTYLE_TYPE, u32_bytes(0)),
                    Record::leaf(T_LINESTYLE_USER_FLAG, vec![0]),
                ],
            ));
        }
        Record::container(
            T_LINE_STYLES,
            vec![Record::container(
                T_LINESTYLE_MGR,
                vec![Record::container(T_LINESTYLE_LIST, items)],
            )],
        )
    }

    fn record_materials_section(&self) -> Record {
        Record::container(
            T_MATERIALS,
            vec![Record::container(
                T_MATERIAL_SECTION,
                vec![Record::container(T_MATERIAL_LIST, Vec::new())],
            )],
        )
    }

    fn record_layers_section(&self, layer_material_folder: &str) -> Record {
        let layer0_mat = Record::container(
            T_MATERIAL,
            vec![
                self.entity_id_record(DEFAULT_LAYER_MATERIAL_PID),
                Record::leaf(T_MATERIAL_NAME, layer_material_folder.as_bytes().to_vec()),
                Record::leaf(T_MATERIAL_OWNER, vec![1]),
                Record::leaf(T_MATERIAL_EMPTY, Vec::new()),
            ],
        );
        let layer0 = Record::container(
            T_LAYER,
            vec![
                self.entity_id_record(DEFAULT_LAYER_PID),
                Record::leaf(T_LAYER_NAME, DEFAULT_LAYER_NAME.as_bytes().to_vec()),
                Record::leaf(T_LAYER_HIDDEN, vec![0]),
                Record::container(T_LAYER_MATERIAL, vec![layer0_mat]),
                Record::leaf(T_LAYER_TAIL, u32_bytes(0)),
            ],
        );
        let folder_root = Record::container(
            T_LAYER_FOLDER_ROOT,
            vec![
                Record::leaf(T_LAYER_FOLDER_NAME, Vec::new()),
                Record::leaf(T_LAYER_FOLDER_SUBS, Vec::new()),
                Record::leaf(T_LAYER_FOLDER_ITEMS, Vec::new()),
                Record::leaf(T_LAYER_FOLDER_VIS, vec![0]),
                Record::leaf(T_LAYER_FOLDER_TAIL, vec![0]),
            ],
        );
        Record::container(
            T_LAYERS,
            vec![Record::container(
                T_LAYER_SECTION,
                vec![
                    Record::container(T_LAYER_LIST, vec![layer0]),
                    Record::leaf(T_LAYER_ACTIVE, varint(u64::from(DEFAULT_LAYER_PID))),
                    Record::container(T_LAYER_FOLDERS, vec![folder_root]),
                ],
            )],
        )
    }

    fn record_fonts_section(&self) -> Record {
        let font = Record::container(
            T_FONT,
            vec![
                self.entity_id_record(DEFAULT_FONT_PID),
                Record::leaf(T_FONT_NAME, DEFAULT_FONT_NAME.as_bytes().to_vec()),
                Record::leaf(T_FONT_ITALIC, vec![0]),
                Record::leaf(T_FONT_BOLD, vec![0]),
                Record::leaf(T_FONT_POINT_SIZE, u32_bytes(DEFAULT_FONT_POINT_SIZE)),
                Record::leaf(T_FONT_USE_WORLD_SIZE, vec![0]),
                Record::leaf(T_FONT_WORLD_SIZE, f64s(&[DEFAULT_FONT_WORLD_SIZE])),
            ],
        );
        Record::container(
            T_FONTS,
            vec![Record::container(
                T_FONT_MGR,
                vec![Record::container(T_FONT_LIST, vec![font])],
            )],
        )
    }

    fn record_text_style(&self) -> Record {
        let style = Record::container(
            T_TEXT_STYLE_CONTAINER,
            vec![
                Record::leaf(T_TEXT_STYLE_FONT_A, varint(u64::from(DEFAULT_FONT_PID))),
                Record::leaf(T_TEXT_STYLE_FONT_B, varint(u64::from(DEFAULT_FONT_PID))),
                Record::leaf(T_TEXT_STYLE_ARROW, u32_bytes(3)),
                Record::leaf(T_TEXT_STYLE_ALIGN, u32_bytes(1)),
                Record::leaf(T_TEXT_STYLE_FLAG, vec![0]),
                Record::leaf(T_TEXT_STYLE_LEADER_TYPE, u32_bytes(2)),
                Record::leaf(T_TEXT_STYLE_DISPLAY_LEADER, vec![1]),
                Record::leaf(T_TEXT_STYLE_COLOR, pack_rgba_bytes(DEFAULT_TEXT_COLOR)),
                Record::leaf(
                    T_TEXT_STYLE_LEADER_COLOR,
                    pack_rgba_bytes(DEFAULT_TEXT_COLOR),
                ),
            ],
        );
        Record::container(T_TEXT_STYLE, vec![style])
    }

    fn record_dimension_style(&self) -> Record {
        let style = Record::container(
            T_DIM_STYLE_CONTAINER,
            vec![
                Record::leaf(T_DIM_STYLE_FONT, varint(u64::from(DEFAULT_FONT_PID))),
                Record::leaf(T_DIM_STYLE_HAS_3D, vec![0]),
                Record::leaf(T_DIM_STYLE_SHOW_UNITS, vec![1]),
                Record::leaf(T_DIM_STYLE_EXT_OFFSET, u32_bytes(4)),
                Record::leaf(T_DIM_STYLE_EXT_OVERSHOOT, u32_bytes(8)),
                Record::leaf(T_DIM_STYLE_LINE_WEIGHT, u32_bytes(1)),
                Record::leaf(T_DIM_STYLE_ARROW_TYPE, u32_bytes(3)),
                Record::leaf(T_DIM_STYLE_ARROW_SIZE, u32_bytes(8)),
                Record::leaf(T_DIM_STYLE_HL_NONASSOC, vec![0]),
                Record::leaf(T_DIM_STYLE_HL_COLOR, pack_rgba_bytes(DEFAULT_LOCKED_COLOR)),
                Record::leaf(T_DIM_STYLE_RADIAL_PREFIX, vec![1]),
                Record::leaf(T_DIM_STYLE_HIDE_OUT_OF_PLANE, vec![0]),
                Record::leaf(T_DIM_STYLE_HIDE_OOP_VAL, f64s(&[0.5])),
                Record::leaf(T_DIM_STYLE_HIDE_SMALL, vec![0]),
                Record::leaf(T_DIM_STYLE_HIDE_SMALL_VAL, f64s(&[8.0])),
                Record::leaf(T_DIM_STYLE_COLOR, pack_rgba_bytes(DEFAULT_DIM_COLOR)),
                Record::leaf(T_DIM_STYLE_TEXT_COLOR, pack_rgba_bytes(DEFAULT_TEXT_COLOR)),
                Record::leaf(T_DIM_STYLE_ALIGN_MODE, u32_bytes(3)),
            ],
        );
        Record::container(T_DIMENSION_STYLE, vec![style])
    }

    fn records_classifications_and_definitions(&self) -> Vec<Record> {
        let preview_dib = Record::leaf(T_PREVIEW_DIB, Vec::new());
        let classifications = Record::container(
            T_CLASSIFICATIONS,
            vec![Record::container(
                T_SCHEMA_MGR,
                vec![
                    Record::leaf(T_SCHEMA_LIST, Vec::new()),
                    Record::leaf(T_SCHEMA_FLAGS, u32_bytes(0)),
                ],
            )],
        );
        let definitions = Record::container(
            T_DEFINITIONS,
            vec![
                Record::leaf(T_DOC_ZERO_WORD, u32_bytes(0)),
                Record::container(
                    T_DEFINITION_SECTION,
                    vec![
                        Record::leaf(T_DOC_ZERO_WORD, u32_bytes(0)),
                        Record::container(
                            T_DEFINITION_LIST,
                            vec![Record::leaf(T_DOC_ZERO_WORD, u32_bytes(0))],
                        ),
                    ],
                ),
            ],
        );
        vec![preview_dib, classifications, definitions]
    }

    fn record_root_entities(&self) -> Record {
        let drawing = Record::container(
            T_DRAWING,
            vec![
                Record::container(T_ENTITY_BASE, Vec::new()),
                Record::leaf(T_FLAGS, vec![0x06]),
            ],
        );
        let relationships = Record::container(
            T_RELATIONSHIPS,
            vec![Record::container(
                T_RELATIONSHIP_GROUP,
                vec![Record::leaf(T_RELATIONSHIP_LIST, Vec::new())],
            )],
        );
        let container = Record::container(
            T_DEFINITION_CONTAINER,
            vec![
                drawing,
                Record::leaf(T_EMPTY, Vec::new()),
                relationships,
                Record::leaf(T_FLAGS_CONTAINER, vec![0]),
            ],
        );
        Record::container(T_ENTITIES, vec![container])
    }

    fn records_styles_section(
        &self,
        saved_style_folder: &str,
        working_style_folder: &str,
    ) -> Vec<Record> {
        let saved_style = Record::container(
            T_STYLE,
            vec![
                self.entity_id_record(DEFAULT_STYLE_PID),
                Record::leaf(
                    T_STYLE_GUID,
                    uuid_bytes_le(DEFAULT_STYLE_GUID)
                        .unwrap_or([0; 16])
                        .to_vec(),
                ),
                Record::leaf(T_STYLE_PATH, Vec::new()),
                Record::leaf(T_STYLE_NAME, saved_style_folder.as_bytes().to_vec()),
                Record::leaf(T_STYLE_DESC, Vec::new()),
            ],
        );
        let working_style = Record::container(
            T_STYLE,
            vec![
                Record::leaf(
                    T_STYLE_GUID,
                    uuid_bytes_le(DEFAULT_WORKING_STYLE_GUID)
                        .unwrap_or([0; 16])
                        .to_vec(),
                ),
                Record::leaf(T_STYLE_PATH, Vec::new()),
                Record::leaf(T_STYLE_NAME, working_style_folder.as_bytes().to_vec()),
            ],
        );
        let styles_mgr = Record::container(
            T_STYLES,
            vec![Record::container(
                T_STYLE_MGR,
                vec![
                    Record::container(T_STYLE_LIST, vec![saved_style]),
                    Record::leaf(T_STYLE_SELECTED, varint(u64::from(DEFAULT_STYLE_PID))),
                    Record::container(T_STYLE_WORKING, vec![working_style]),
                    Record::leaf(T_STYLE_CHANGED, vec![0]),
                ],
            )],
        );
        vec![
            Record::leaf(T_MODEL_FLAG_BYTE, vec![1]),
            Record::leaf(T_MODEL_FEATURE_MASK, u32_bytes(1)),
            styles_mgr,
        ]
    }

    fn records_overlays_pages_watermarks(&self) -> Vec<Record> {
        let overlays = Record::container(
            T_OVERLAYS,
            vec![Record::container(
                T_OVERLAY_MGR,
                vec![Record::leaf(T_OVERLAY_LIST, Vec::new())],
            )],
        );
        let pages = Record::container(
            T_PAGES_MODEL,
            vec![Record::container(
                T_PAGE_LIST,
                vec![Record::leaf(T_PAGE_ITEMS, Vec::new())],
            )],
        );
        let watermarks = Record::leaf(T_WATERMARKS, Vec::new());
        vec![overlays, pages, watermarks]
    }

    fn records_root_behaviour_and_trailer(&self) -> Vec<Record> {
        let behaviour = Record::container(
            T_MODEL_BEHAVIOUR,
            vec![Record::container(
                T_DEFINITION_BEHAVIOUR,
                vec![
                    Record::leaf(T_BEHAVIOUR_SNAP_TO, u32_bytes(0)),
                    Record::leaf(T_BEHAVIOUR_NO_SCALE, u32_bytes(0)),
                    Record::leaf(T_BEHAVIOUR_CUTS_OPENING, vec![0]),
                    Record::leaf(T_BEHAVIOUR_IS_2D, vec![0]),
                    Record::leaf(T_DEFINITION_ALWAYS_FACE_CAMERA, vec![0]),
                    Record::leaf(T_DEFINITION_SHADOWS_FACE_SUN, vec![0]),
                ],
            )],
        );
        vec![behaviour, Record::leaf(T_MODEL_TRAILER, u32_bytes(0))]
    }

    fn write_model_dat(
        &self,
        layer_material_folder: &str,
        saved_style_folder: &str,
        working_style_folder: &str,
    ) -> Vec<u8> {
        let mut children = Vec::new();
        children.extend([
            Record::leaf(T_DOC_ZERO_WORD, u32_bytes(0)),
            Record::leaf(T_META_PATH, META_DAT_ENTRY.as_bytes().to_vec()),
        ]);
        children.push(self.record_model_properties());
        children.push(self.record_options_manager());
        children.push(self.record_next_id());
        children.push(self.record_model_camera());
        children.push(self.record_rendering_options());
        children.push(self.record_shadow_info());
        children.push(self.record_axes());
        children.push(self.record_line_styles());
        children.push(self.record_materials_section());
        children.push(self.record_layers_section(layer_material_folder));
        children.push(self.record_fonts_section());
        children.push(self.record_text_style());
        children.push(self.record_dimension_style());
        children.extend(self.records_classifications_and_definitions());
        children.push(self.record_root_entities());
        children.extend(self.records_styles_section(saved_style_folder, working_style_folder));
        children.extend(self.records_overlays_pages_watermarks());
        children.extend(self.records_root_behaviour_and_trailer());
        Record::container(T_DOCUMENT, children).encode()
    }

    fn build(&self) -> Result<BlankDocumentVff, String> {
        let layer_material_name = format!("Layer_{DEFAULT_LAYER_NAME}");
        let layer_material_folder = sanitize_archive_folder(&layer_material_name);
        let saved_style_folder = sanitize_archive_folder(DEFAULT_STYLE_NAME);
        let working_style_folder = format!("{saved_style_folder}_1");

        let meta_dat = self.write_meta_dat();
        let layer0_xml = serialize_material_xml_from_table(&layer_material_name);
        let style_xml =
            serialize_style_xml_from_table(DEFAULT_STYLE_NAME, DEFAULT_STYLE_DESCRIPTION);
        let thumb_png = build_plain_png(1, 1, (255, 255, 255, 0));
        let model_dat = self.write_model_dat(
            &layer_material_folder,
            &saved_style_folder,
            &working_style_folder,
        );

        let entries = vec![
            ZipEntry::new(MODEL_THUMBNAIL_ENTRY, thumb_png.clone(), 0x0000),
            ZipEntry::new(PREVIEW_THUMBNAIL_ENTRY, thumb_png.clone(), 0x0000),
            ZipEntry::new(META_DAT_ENTRY, meta_dat.clone(), 0x0006),
            ZipEntry::new(
                format!("materials/{layer_material_folder}/material.xml"),
                layer0_xml.clone(),
                0x0006,
            ),
            ZipEntry::new(
                format!("styles/{saved_style_folder}/style.xml"),
                style_xml.clone(),
                0x0006,
            ),
            ZipEntry::new(
                format!("styles/{working_style_folder}/style.xml"),
                style_xml.clone(),
                0x0006,
            ),
            ZipEntry::new(MODEL_DAT_ENTRY, model_dat.clone(), 0x0006),
        ];

        let (raw_header, vff_offset, integrity_offset) =
            self.write_header(DEFAULT_VERSION_STRING, DEFAULT_MODEL_REVISION, 0);
        let full_skp = build_skp(&raw_header, &entries)?;
        let zip_offset = raw_header.len();
        let final_header = full_skp[..zip_offset].to_vec();

        Ok(BlankDocumentVff {
            data: full_skp,
            header: final_header,
            header_vff_offset: vff_offset,
            integrity_word_offset: integrity_offset,
            zip_offset,
            version_string: DEFAULT_VERSION_STRING.to_owned(),
            model_revision: DEFAULT_MODEL_REVISION,
            initial_next_id: INITIAL_NEXT_PERSISTENT_ID,
            default_layer_name: DEFAULT_LAYER_NAME.to_owned(),
            default_layer_id: DEFAULT_LAYER_PID,
            default_layer_material_id: DEFAULT_LAYER_MATERIAL_PID,
            default_layer_material_folder: layer_material_folder,
            default_new_layer_rgb: DEFAULT_NEW_LAYER_COLOR_RGB,
            default_font_name: DEFAULT_FONT_NAME.to_owned(),
            default_font_id: DEFAULT_FONT_PID,
            default_style_name: DEFAULT_STYLE_NAME.to_owned(),
            default_style_id: DEFAULT_STYLE_PID,
            saved_style_folder,
            working_style_folder,
            line_style_ids: DEFAULT_LINE_STYLES
                .iter()
                .map(|(id, name, _)| ((*name).to_owned(), *id))
                .collect(),
            default_camera_eye: DEFAULT_CAMERA_EYE,
            default_camera_target: DEFAULT_CAMERA_TARGET,
            default_camera_up: DEFAULT_CAMERA_UP,
            default_camera_perspective: DEFAULT_CAMERA_PERSPECTIVE,
            default_camera_fov: DEFAULT_CAMERA_FOV,
            default_camera_ortho_height: DEFAULT_CAMERA_ORTHO_HEIGHT,
            meta_dat,
            layer0_material_xml: layer0_xml,
            style_xml,
            thumbnail_png: thumb_png,
            model_dat,
            entries,
        })
    }
}

/// Construct the empty 2021+ VFF `.skp` document and return its bytes and metadata.
///
/// # Errors
///
/// Returns [`SkpWriteError`] when a generated section cannot be encoded.
pub fn build_blank_vff() -> Result<BlankDocumentVff, SkpWriteError> {
    BlankWriter.build().map_err(SkpWriteError::new)
}
