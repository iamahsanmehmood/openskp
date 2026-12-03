/**
 * Construct an empty VFF-format (SketchUp 2021+) `.skp` document in code.
 *
 * Every component of the empty VFF container - the 69-byte file header,
 * `meta/meta.dat`, `materials/Layer_Layer0/material.xml`, the saved and
 * working `style.xml` entries, OpenSKP's own minimal placeholder thumbnail PNG,
 * `model.dat`'s 27 top-level TLV sections, and the deterministic ZIP archive -
 * is written field by field through named builder methods, named TLV tag
 * constants, and named `(name, type, value)` setting tables. No bundled binary
 * file, rendered SketchUp thumbnail, raw XML template string, or hex/base64
 * byte blob is read or embedded.
 */
import { zlibSync } from 'fflate';
import { ZipEntry, buildSkp, crc32Bytes } from './vff-writer/archive';
import {
  VffRecord,
  concatBytes,
  encodeRecords,
  f32,
  f64s,
  i32,
  record,
  u8,
  u16,
  u32,
  u64,
  utf8Encode,
  varint,
} from './vff-writer/tlv';

export type VffPoint3 = readonly [number, number, number];
export type VffRgba = readonly [number, number, number, number];
export type VffRgb = readonly [number, number, number];

// -- VFF header framing constants --

const UTF16_STRING_MARKER = new Uint8Array([0xff, 0xfe, 0xff]);
const VFF_TRAILER_MAGIC = utf8Encode('VFF');
const VFF_TRAILER_PAYLOAD_BYTES = 8; // u16 containerVersion + u16 modelRevision + u32 integrityWord
const VFF_CONTAINER_VERSION = 1;

const FILE_MAGIC_TEXT = 'SketchUp Model';
export const DEFAULT_VFF_VERSION_STRING = '{25.0.571}';
const DEFAULT_APP_VERSION = '25.0.571';
const DEFAULT_RELEASE_YEAR_CODE = 24;
const DEFAULT_RELEASE_CHANNEL = 0;
export const DEFAULT_VFF_MODEL_REVISION = 17;

// Deterministic RFC 4122 UUIDv5 identifiers under NAMESPACE_OID in the blank
// document (createVff() replaces the file's model GUID with a fresh UUIDv4 on
// every write unless modelGuid or guidSeed is supplied).
export const DEFAULT_VFF_MODEL_GUID = '47a410a7-cea2-539e-8be9-a61d34f0bda9';
const DEFAULT_SAVED_PATH = '';
const DEFAULT_CLIENT_APP = '';
const DEFAULT_SAVE_TIMESTAMP_UNIX = 946684800; // 2000-01-01T00:00:00Z
const DEFAULT_HISTORY_SESSION_TOKEN = 0x7d5a00a281ff1897n;
const DEFAULT_UNITS_NAME = 'Inches';

// Sequential persistent entity IDs for the 16 built-in entities (1..16 -> next = 17):
//   1 = Layer0, 2 = Layer_Layer0, 3 = Verdana font, 4 = OpenSKP Default style,
//   5..16 = 12 built-in CLineStyle records.
export const DEFAULT_VFF_LAYER_NAME = 'Layer0';
export const DEFAULT_VFF_LAYER_PID = 1;
export const DEFAULT_VFF_LAYER_MATERIAL_PID = 2;
export const DEFAULT_VFF_LAYER0_COLOR_RGB: VffRgb = [120, 120, 120];
export const DEFAULT_VFF_NEW_LAYER_COLOR_RGB: VffRgb = [120, 120, 120];

export const DEFAULT_VFF_FONT_NAME = 'Verdana';
export const DEFAULT_VFF_FONT_PID = 3;
const DEFAULT_FONT_POINT_SIZE = 10;
const DEFAULT_FONT_WORLD_SIZE = 6.0;

export const DEFAULT_VFF_STYLE_NAME = 'OpenSKP Default';
const DEFAULT_STYLE_DESCRIPTION = 'Plain white background with neutral front and back face shading.';
export const DEFAULT_VFF_STYLE_PID = 4;
const DEFAULT_STYLE_GUID = 'dbc39fea-8813-510b-84df-c2be5594bbc8';
const DEFAULT_WORKING_STYLE_GUID = '8b2a89e7-d2fd-5716-9035-4446a1d5f99d';

export const INITIAL_VFF_NEXT_PERSISTENT_ID = 17;

const MODEL_THUMBNAIL_ENTRY = 'meta/model_thumbnail.png';
const PREVIEW_THUMBNAIL_ENTRY = 'meta/preview_thumbnail.png';
const META_DAT_ENTRY = 'meta/meta.dat';
const MODEL_DAT_ENTRY = 'model.dat';
const META_IMAGE_FORMAT_PNG = 4;

// OpenSKP start camera rule (matching classic blank-document.ts):
export const DEFAULT_VFF_CAMERA_EYE: VffPoint3 = [90.0, -120.0, 80.0];
export const DEFAULT_VFF_CAMERA_TARGET: VffPoint3 = [0.0, 0.0, 0.0];
export const DEFAULT_VFF_CAMERA_UP: VffPoint3 = [-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0];
const DEFAULT_CAMERA_CLIP_NEAR = 1.0;
const DEFAULT_CAMERA_CLIP_FAR = 2000.0;
export const DEFAULT_VFF_CAMERA_PERSPECTIVE = true;
export const DEFAULT_VFF_CAMERA_FOV = 35.0;
export const DEFAULT_VFF_CAMERA_ORTHO_HEIGHT = 150.0;
const DEFAULT_CAMERA_ASPECT_RATIO = 0.0;
const DEFAULT_CAMERA_FOV_IS_HEIGHT = true;
const DEFAULT_CAMERA_IMAGE_WIDTH = 0.0;
const DEFAULT_CAMERA_IS_2D = false;
const DEFAULT_CAMERA_SCALE_2D = 1.0;
const DEFAULT_CAMERA_CENTER_2D: readonly [number, number] = [0.0, 0.0];

// OpenSKP definition thumbnail camera rule (0x1585 > 0x251C > 0x251D > 0x34BC):
export const DEFAULT_VFF_THUMBNAIL_CAMERA_EYE: VffPoint3 = [9.0, -12.0, 8.0];
export const DEFAULT_VFF_THUMBNAIL_CAMERA_TARGET: VffPoint3 = [0.0, 0.0, 0.0];
export const DEFAULT_VFF_THUMBNAIL_CAMERA_UP: VffPoint3 = [-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0];
export const DEFAULT_VFF_THUMBNAIL_CAMERA_FOV = 35.0;
export const DEFAULT_VFF_THUMBNAIL_CAMERA_ORTHO_HEIGHT = 15.0;
export const DEFAULT_VFF_THUMBNAIL_CAMERA_SCALE_2D = 1.0;

// Default unlocated shadow settings (2025 vernal equinox 14:00 UTC).
const DEFAULT_SHADOW_TIME_UNIX = 1742479200;
const DEFAULT_CITY = '';
const DEFAULT_COUNTRY = '';
const DEFAULT_LONGITUDE = 0.0;
const DEFAULT_LATITUDE = 0.0;
const DEFAULT_TZ_OFFSET = 0.0;
const DEFAULT_NORTH_VECTOR: VffPoint3 = [0.0, 1.0, 0.0];
const DEFAULT_SHADOW_LIGHT = 75;
const DEFAULT_SHADOW_DARK = 35;

// Plain OpenSKP style palette (RGBA).
const DEFAULT_BACKGROUND_COLOR: VffRgba = [255, 255, 255, 255];
const DEFAULT_FOREGROUND_COLOR: VffRgba = [0, 0, 0, 255];
const DEFAULT_FACE_FRONT_COLOR: VffRgba = [242, 242, 242, 255];
const DEFAULT_FACE_BACK_COLOR: VffRgba = [148, 166, 184, 255];
const DEFAULT_SKY_COLOR: VffRgba = [220, 232, 244, 255];
const DEFAULT_GROUND_COLOR: VffRgba = [210, 208, 202, 255];
const DEFAULT_HORIZON_COLOR: VffRgba = [255, 255, 255, 0];
const DEFAULT_HIGHLIGHT_COLOR: VffRgba = [0, 120, 215, 255];
const DEFAULT_LOCKED_COLOR: VffRgba = [200, 40, 40, 255];
const DEFAULT_CONSTRUCTION_COLOR: VffRgba = [112, 112, 112, 255];
const DEFAULT_SECTION_ACTIVE_COLOR: VffRgba = [80, 120, 160, 255];
const DEFAULT_SECTION_INACTIVE_COLOR: VffRgba = [176, 176, 176, 255];
const DEFAULT_SECTION_CUT_COLOR: VffRgba = [32, 32, 32, 255];
const DEFAULT_SECTION_FILL_COLOR: VffRgba = [48, 48, 48, 255];
const DEFAULT_TEXT_COLOR: VffRgba = [32, 32, 32, 255];
const DEFAULT_DIM_COLOR: VffRgba = [48, 48, 48, 255];
const DEFAULT_CREASE_ANGLE_RAD = 0.2617993877991494; // 15 deg = pi / 12 rad

// -- TLV Tags (16-bit little-endian integers; file order = low byte first) --

// meta/meta.dat tags
export const T_META = 0x0064;
export const T_META_GUID = 0x0066;
export const T_META_MODEL_THUMBNAIL = 0x0067;
export const T_META_PREVIEW_THUMBNAIL = 0x0068;
export const T_META_HAS_THUMBNAIL = 0x0069;
export const T_META_MODEL_NAME = 0x006a;
export const T_META_MODEL_DESC = 0x006b;
export const T_META_AUTHOR = 0x006c;
export const T_META_UNITS = 0x006d;
export const T_META_SOURCE = 0x006e;
export const T_META_SAVED_PATH = 0x006f;
export const T_META_SHOW_UNITS = 0x0070;
export const T_META_GEOREFERENCED = 0x0071;
export const T_META_DYNAMIC_FLAG = 0x0072;
export const T_META_CONTAINER_VER = 0x0073;
export const T_META_MODEL_REVISION = 0x0074;
export const T_META_APP_VERSION = 0x0075;
export const T_META_RELEASE_YEAR = 0x0076;
export const T_META_RELEASE_CHANNEL = 0x0077;
export const T_META_HISTORY = 0x0078;
export const T_META_CLASSIFIED = 0x0079;
export const T_META_HISTORY_INNER = 0x00c8;
export const T_META_HISTORY_ENTRY = 0x00c9;
export const T_META_HISTORY_ITEM = 0x00ca;
export const T_META_HISTORY_APP = 0x00cb;
export const T_META_HISTORY_TIME = 0x00cc;
export const T_META_HISTORY_TOKEN = 0x00cd;
export const T_META_FILE_REF = 0x2328;
export const T_META_FILE_FORMAT = 0x2329;
export const T_META_FILE_PATH = 0x232a;

// model.dat top-level & shared structural tags
export const T_DOC_ZERO_WORD = 0x0063;
export const T_DOCUMENT = 0x01f4;
export const T_NEXT_ID = 0x01f5;
export const T_ENTITIES = 0x01f6;
export const T_MATERIALS = 0x01f7;
export const T_LAYERS = 0x01f8;
export const T_DEFINITIONS = 0x01f9;
export const T_CAMERA_MODEL = 0x01fa;
export const T_RENDERING = 0x01fb;
export const T_AXES = 0x01fc;
export const T_FONTS = 0x01fd;
export const T_TEXT_STYLE = 0x01fe;
export const T_DIMENSION_STYLE = 0x01ff;
export const T_OPTIONS_MODEL = 0x0200;
export const T_PREVIEW_DIB = 0x0201;
export const T_CLASSIFICATIONS = 0x0203;
export const T_SHADOWS = 0x0204;
export const T_WATERMARKS = 0x0205;
export const T_STYLES = 0x0206;
export const T_PAGES_MODEL = 0x0207;
export const T_LINE_STYLES = 0x0208;
export const T_MODEL_PROPS = 0x0209;
export const T_META_PATH = 0x020a;
export const T_MODEL_FLAG_BYTE = 0x020c;
export const T_MODEL_FEATURE_MASK = 0x020d;
export const T_MODEL_BEHAVIOUR = 0x020e;
export const T_MODEL_TRAILER = 0x020f;
export const T_OVERLAYS = 0x0210;

export const T_NEXT_ID_WRAP = 0x03e8;
export const T_NEXT_ID_VAL = 0x03e9;

export const T_ENTITY_BASE = 0x05dc;
export const T_ATTR_BLOCK = 0x05dd;
export const T_ENTITY_ID = 0x05de;
export const T_DRAWING = 0x07d0;
export const T_FLAGS = 0x07d3;

export const T_DEFINITION_CONTAINER = 0x1388;
export const T_RELATIONSHIPS = 0x139b;
export const T_EMPTY = 0x139e;
export const T_FLAGS_CONTAINER = 0x139f;
export const T_DEFINITION_SECTION = 0x1770;
export const T_DEFINITION_LIST = 0x1771;
export const T_DEFINITION_BEHAVIOUR = 0x1b58;
export const T_BEHAVIOUR_SNAP_TO = 0x1b59;
export const T_BEHAVIOUR_NO_SCALE = 0x1b5a;
export const T_BEHAVIOUR_CUTS_OPENING = 0x1b5b;
export const T_BEHAVIOUR_IS_2D = 0x1b5c;
export const T_DEFINITION_ALWAYS_FACE_CAMERA = 0x1b5d;
export const T_DEFINITION_SHADOWS_FACE_SUN = 0x1b5e;

export const T_SCHEMA_MGR = 0x2cec;
export const T_SCHEMA_LIST = 0x2ced;
export const T_SCHEMA_FLAGS = 0x2cee;

export const T_MATERIAL_SECTION = 0x30d4;
export const T_MATERIAL_LIST = 0x30d5;
export const T_MATERIAL = 0x32c8;
export const T_MATERIAL_OWNER = 0x32ca;
export const T_MATERIAL_EMPTY = 0x32cb;
export const T_MATERIAL_NAME = 0x32cc;

export const T_LAYER_SECTION = 0x3a98;
export const T_LAYER_LIST = 0x3a99;
export const T_LAYER_ACTIVE = 0x3a9a;
export const T_LAYER_FOLDERS = 0x3a9b;
export const T_LAYER = 0x3c8c;
export const T_LAYER_NAME = 0x3c8d;
export const T_LAYER_HIDDEN = 0x3c8e;
export const T_LAYER_MATERIAL = 0x3c8f;
export const T_LAYER_TAIL = 0x3c90;
export const T_LAYER_FOLDER_ROOT = 0x3e80;
export const T_LAYER_FOLDER_NAME = 0x3e81;
export const T_LAYER_FOLDER_VIS = 0x3e82;
export const T_LAYER_FOLDER_SUBS = 0x3e83;
export const T_LAYER_FOLDER_ITEMS = 0x3e84;
export const T_LAYER_FOLDER_TAIL = 0x3e85;

export const T_ATTR_EMPTY = 0x36b0;
export const T_ATTR_LIST = 0x36b1;
export const T_ATTR_SET = 0x36b2;
export const T_ATTR_DICT = 0x36b3;
export const T_ATTR_NAME = 0x36b4;
export const T_ATTR_ENTRIES = 0x36b5;
export const T_ATTR_KEY = 0x36b6;
export const T_ATTR_TRAILER = 0x36b7;

export const T_VALUE = 0x38a4;
export const T_VALUE_INT = 0x38a7;
export const T_VALUE_DOUBLE = 0x38a9;
export const T_VALUE_BOOL = 0x38aa;
export const T_VALUE_STRING = 0x38ad;

export const T_OPTIONS_MGR = 0x61a8;
export const T_OPTIONS_PROVIDERS = 0x61a9;
export const T_OPTIONS_PROVIDER = 0x61aa;
export const T_OPTIONS_PROV_NAME = 0x61ab;
export const T_OPTIONS_PROV_ENTRIES = 0x61ac;
export const T_OPTIONS_KEY = 0x61ad;

// Camera (0x34BC)
export const T_CAMERA = 0x34bc;
export const T_CAMERA_EYE = 0x34bd;
export const T_CAMERA_TARGET = 0x34be;
export const T_CAMERA_UP = 0x34bf;
export const T_CAMERA_CLIP_NEAR = 0x34c0;
export const T_CAMERA_CLIP_FAR = 0x34c1;
export const T_CAMERA_PERSPECTIVE = 0x34c2;
export const T_CAMERA_HEIGHT = 0x34c3;
export const T_CAMERA_FOV = 0x34c4;
export const T_CAMERA_ASPECT_RATIO = 0x34c5;
export const T_CAMERA_FOV_IS_HEIGHT = 0x34c6;
export const T_CAMERA_WINDOW_FLAG = 0x34c7;
export const T_CAMERA_DESCRIPTION = 0x34c8;
export const T_CAMERA_IMAGE_WIDTH = 0x34c9;
export const T_CAMERA_IS_2D = 0x34ca;
export const T_CAMERA_SCALE_2D = 0x34cb;
export const T_CAMERA_CENTER_2D_X = 0x34cc;
export const T_CAMERA_CENTER_2D_Y = 0x34cd;
export const T_CAMERA_TAIL_FLAG = 0x34ce;

// RenderingOptions (0x733C)
export const T_RO_CONTAINER = 0x733c;
export const T_RO_RENDER_MODE = 0x733d;
export const T_RO_MODEL_TRANSPARENCY = 0x733e;
export const T_RO_MATERIAL_TRANSPARENCY = 0x733f;
export const T_RO_TEXTURE = 0x7340;
export const T_RO_EDGE_DISPLAY_MODE = 0x7341;
export const T_RO_EDGE_TYPE = 0x7342;
export const T_RO_DISPLAY_SKETCH_AXES = 0x7343;
export const T_RO_DISPLAY_TEXT = 0x7344;
export const T_RO_DISPLAY_DIMS = 0x7345;
export const T_RO_HIDE_CONSTRUCTION = 0x7346;
export const T_RO_DISPLAY_COLOR_BY_LAYER = 0x7347;
export const T_RO_EDGE_COLOR_MODE = 0x7348;
export const T_RO_DISPLAY_INSTANCE_AXES = 0x7349;
export const T_RO_JITTER_EDGES = 0x734b;
export const T_RO_EDGE_HALO_FLAG = 0x734c;
export const T_RO_EXTEND_LINES = 0x734d;
export const T_RO_LINE_EXTENSION = 0x734e;
export const T_RO_DRAW_SILHOUETTES = 0x734f;
export const T_RO_SILHOUETTE_WIDTH = 0x7350;
export const T_RO_DRAW_DEPTH_QUE = 0x7351;
export const T_RO_DEPTH_QUE_WIDTH = 0x7352;
export const T_RO_DRAW_LINE_ENDS = 0x7353;
export const T_RO_LINE_END_WIDTH = 0x7354;
export const T_RO_DRAW_PROFILES_ONLY = 0x7355;
export const T_RO_DRAW_BACK_EDGES = 0x7356;
export const T_RO_BACKGROUND_COLOR = 0x7357;
export const T_RO_FOREGROUND_COLOR = 0x7358;
export const T_RO_HIGHLIGHT_COLOR = 0x7359;
export const T_RO_LOCKED_COLOR = 0x735a;
export const T_RO_CONSTRUCTION_COLOR = 0x735b;
export const T_RO_FACE_FRONT_COLOR = 0x735c;
export const T_RO_FACE_BACK_COLOR = 0x735d;
export const T_RO_DISPLAY_WATERMARKS = 0x735e;
export const T_RO_DISPLAY_FOG = 0x735f;
export const T_RO_FOG_COLOR = 0x7360;
export const T_RO_FOG_USE_BK_COLOR = 0x7361;
export const T_RO_FOG_START_DIST = 0x7362;
export const T_RO_FOG_END_DIST = 0x7363;
export const T_RO_STROKE_MODE = 0x7364;
export const T_RO_SKY_COLOR = 0x7365;
export const T_RO_HORIZON_COLOR = 0x7366;
export const T_RO_GROUND_COLOR = 0x7367;
export const T_RO_DRAW_HORIZON = 0x7368;
export const T_RO_DRAW_GROUND = 0x7369;
export const T_RO_DRAW_UNDERGROUND = 0x736a;
export const T_RO_GROUND_TRANSPARENCY = 0x736b;
export const T_RO_INACTIVE_FADE = 0x736c;
export const T_RO_INSTANCE_FADE = 0x736d;
export const T_RO_INACTIVE_HIDDEN = 0x736e;
export const T_RO_INSTANCE_HIDDEN = 0x736f;
export const T_RO_SECTION_ACTIVE_COLOR = 0x7370;
export const T_RO_SECTION_INACTIVE_COLOR = 0x7371;
export const T_RO_SECTION_DEFAULT_CUT_COLOR = 0x7372;
export const T_RO_SECTION_DEFAULT_FILL_COLOR = 0x7373;
export const T_RO_SECTION_CUT_WIDTH = 0x7374;
export const T_RO_SECTION_DISPLAY_MODE = 0x7375;
export const T_RO_SECTION_CUT_FILLED = 0x7376;
export const T_RO_TRANSPARENCY_SORT = 0x7377;
export const T_RO_TRANSPARENCY_FACTOR = 0x7378;
export const T_RO_SECTION_CUT_DRAW_EDGES = 0x7379;
export const T_RO_CREASE_ANGLE_RAD = 0x737a;
export const T_RO_SHOW_VIEW_NAME = 0x737b;
export const T_RO_MATCH_PHOTO_BG_ENABLE = 0x737c;
export const T_RO_MATCH_PHOTO_BG_OPACITY = 0x737d;
export const T_RO_MATCH_PHOTO_FG_ENABLE = 0x737e;
export const T_RO_MATCH_PHOTO_FG_OPACITY = 0x737f;
export const T_RO_DRAW_HIDDEN_GEOMETRY = 0x7380;
export const T_RO_DRAW_HIDDEN_OBJECTS = 0x7381;
export const T_RO_AO_AUTO_DISTANCE = 0x7382;
export const T_RO_AMBIENT_OCCLUSION = 0x7383;
export const T_RO_AO_DISTANCE = 0x7385;
export const T_RO_AO_INTENSITY = 0x7386;

// ShadowInfo (0x6590)
export const T_SHADOW_CONTAINER = 0x6590;
export const T_SHADOW_TIME = 0x6591;
export const T_SHADOW_DAYLIGHT_SAVINGS = 0x6592;
export const T_SHADOW_CITY = 0x6593;
export const T_SHADOW_COUNTRY = 0x6594;
export const T_SHADOW_LONGITUDE = 0x6595;
export const T_SHADOW_LATITUDE = 0x6596;
export const T_SHADOW_TZ_OFFSET = 0x6597;
export const T_SHADOW_NORTH_VEC = 0x6598;
export const T_SHADOW_DISPLAY_SHADOWS = 0x6599;
export const T_SHADOW_DISPLAY_NORTH = 0x659a;
export const T_SHADOW_ON_ALL_FACES = 0x659b;
export const T_SHADOW_ON_GROUND = 0x659c;
export const T_SHADOW_EDGES_CAST = 0x659d;
export const T_SHADOW_LIGHT = 0x659e;
export const T_SHADOW_DARK = 0x659f;
export const T_SHADOW_SUN_SHADING = 0x65a0;

// Axes (0x4650)
export const T_AXES_CONTAINER = 0x4650;
export const T_AXES_ORIGIN = 0x4651;
export const T_AXES_X = 0x4652;
export const T_AXES_Y = 0x4653;
export const T_AXES_Z = 0x4654;

// LineStyles (0x4074)
export const T_LINESTYLE_MGR = 0x4074;
export const T_LINESTYLE_LIST = 0x4075;
export const T_LINESTYLE = 0x4076;
export const T_LINESTYLE_NAME = 0x4077;
export const T_LINESTYLE_PATTERN = 0x4078;
export const T_LINESTYLE_WIDTH_SCALE = 0x4079;
export const T_LINESTYLE_LENGTH_SCALE = 0x407a;
export const T_LINESTYLE_TYPE = 0x407b;
export const T_LINESTYLE_USER_FLAG = 0x407c;

// Fonts (0x4E20), TextStyle (0x57E4), DimensionStyle (0x5FB4)
export const T_FONT_MGR = 0x4e20;
export const T_FONT_LIST = 0x4e21;
export const T_FONT = 0x5014;
export const T_FONT_NAME = 0x5015;
export const T_FONT_ITALIC = 0x5016;
export const T_FONT_BOLD = 0x5017;
export const T_FONT_POINT_SIZE = 0x5018;
export const T_FONT_USE_WORLD_SIZE = 0x5019;
export const T_FONT_WORLD_SIZE = 0x501a;

export const T_TEXT_STYLE_CONTAINER = 0x57e4;
export const T_TEXT_STYLE_FONT_A = 0x57e5;
export const T_TEXT_STYLE_FONT_B = 0x57e6;
export const T_TEXT_STYLE_ARROW = 0x57e7;
export const T_TEXT_STYLE_ALIGN = 0x57e8;
export const T_TEXT_STYLE_FLAG = 0x57e9;
export const T_TEXT_STYLE_LEADER_TYPE = 0x57ea;
export const T_TEXT_STYLE_DISPLAY_LEADER = 0x57eb;
export const T_TEXT_STYLE_COLOR = 0x57ec;
export const T_TEXT_STYLE_LEADER_COLOR = 0x57ed;

export const T_DIM_STYLE_CONTAINER = 0x5fb4;
export const T_DIM_STYLE_FONT = 0x5fb5;
export const T_DIM_STYLE_HAS_3D = 0x5fb6;
export const T_DIM_STYLE_SHOW_UNITS = 0x5fb7;
export const T_DIM_STYLE_EXT_OFFSET = 0x5fb8;
export const T_DIM_STYLE_EXT_OVERSHOOT = 0x5fb9;
export const T_DIM_STYLE_LINE_WEIGHT = 0x5fba;
export const T_DIM_STYLE_ARROW_TYPE = 0x5fbb;
export const T_DIM_STYLE_ARROW_SIZE = 0x5fbc;
export const T_DIM_STYLE_HL_NONASSOC = 0x5fbd;
export const T_DIM_STYLE_HL_COLOR = 0x5fbe;
export const T_DIM_STYLE_RADIAL_PREFIX = 0x5fbf;
export const T_DIM_STYLE_HIDE_OUT_OF_PLANE = 0x5fc0;
export const T_DIM_STYLE_HIDE_OOP_VAL = 0x5fc1;
export const T_DIM_STYLE_HIDE_SMALL = 0x5fc2;
export const T_DIM_STYLE_HIDE_SMALL_VAL = 0x5fc3;
export const T_DIM_STYLE_COLOR = 0x5fc4;
export const T_DIM_STYLE_TEXT_COLOR = 0x5fc5;
export const T_DIM_STYLE_ALIGN_MODE = 0x5fc6;

export const T_RELATIONSHIP_GROUP = 0x639f;
export const T_RELATIONSHIP_LIST = 0x63a0;

export const T_SCHEMA_ENTRY = 0x6784;
export const T_SCHEMA_SOURCE_DIR = 0x6785;
export const T_SCHEMA_NAME = 0x6786;
export const T_SCHEMA_ARCHIVE_PATH = 0x6787;

export const T_STYLE_MGR = 0x6978;
export const T_STYLE_LIST = 0x6979;
export const T_STYLE_SELECTED = 0x697a;
export const T_STYLE_WORKING = 0x697b;
export const T_STYLE_CHANGED = 0x697c;
export const T_STYLE = 0x6b6c;
export const T_STYLE_GUID = 0x6b6d;
export const T_STYLE_PATH = 0x6b6e;
export const T_STYLE_NAME = 0x6b6f;
export const T_STYLE_DESC = 0x6b70;

export const T_PAGE_LIST = 0x6d60;
export const T_PAGE_ITEMS = 0x6d61;

export const T_OVERLAY_MGR = 0x7918;
export const T_OVERLAY_LIST = 0x7919;

// -- Primitive encoders --

const WIN_GUID_ORDER = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15] as const;

export function uuidToBytesLe(uuidStr: string): Uint8Array {
  const hex = uuidStr.replace(/-/g, '');
  if (hex.length !== 32 || !/^[0-9a-fA-F]{32}$/.test(hex)) {
    throw new Error(`invalid UUID string: ${uuidStr}`);
  }
  const be = new Uint8Array(16);
  for (let i = 0; i < 16; i++) {
    be[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  const le = new Uint8Array(16);
  for (let i = 0; i < 16; i++) {
    le[i] = be[WIN_GUID_ORDER[i]];
  }
  return le;
}

function encodeUtf16Str(text: string): Uint8Array {
  const codeUnits = text.length;
  const raw = new Uint8Array(codeUnits * 2);
  for (let i = 0; i < codeUnits; i++) {
    const code = text.charCodeAt(i);
    raw[i * 2] = code & 0xff;
    raw[i * 2 + 1] = (code >>> 8) & 0xff;
  }
  if (codeUnits < 0xff) {
    return concatBytes([UTF16_STRING_MARKER, u8(codeUnits), raw]);
  }
  if (codeUnits < 0xffff) {
    return concatBytes([UTF16_STRING_MARKER, new Uint8Array([0xff]), u16(codeUnits), raw]);
  }
  return concatBytes([
    UTF16_STRING_MARKER,
    new Uint8Array([0xff, 0xff, 0xff]),
    u32(codeUnits),
    raw,
  ]);
}

export function packRgbaU32(r: number, g: number, b: number, a = 255): number {
  return (((r & 0xff) | ((g & 0xff) << 8) | ((b & 0xff) << 16) | ((a & 0xff) << 24)) >>> 0);
}

export function packRgbaI32(r: number, g: number, b: number, a = 255): number {
  return packRgbaU32(r, g, b, a) | 0;
}

function packRgbaBytes(rgba: VffRgba): Uint8Array {
  return u32(packRgbaU32(rgba[0], rgba[1], rgba[2], rgba[3]));
}

export function escapeXmlAttr(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function sanitizeArchiveFolder(name: string): string {
  let cleaned = '';
  for (const ch of name) {
    cleaned += '*<>:|?/\\"\t\n\r'.includes(ch) ? '_' : ch;
  }
  return cleaned || '_';
}

function pngChunk(chunkType: string, body: Uint8Array): Uint8Array {
  const typeBytes = utf8Encode(chunkType);
  const typeAndBody = concatBytes([typeBytes, body]);
  const crc = crc32Bytes(typeAndBody);
  const out = new Uint8Array(4 + typeAndBody.length + 4);
  const view = new DataView(out.buffer);
  view.setUint32(0, body.length >>> 0, false);
  out.set(typeAndBody, 4);
  view.setUint32(4 + typeAndBody.length, crc >>> 0, false);
  return out;
}

/**
 * Build OpenSKP's minimal valid RGBA PNG image in code via `DataView` and `fflate`.
 * 1x1 transparent pixel by default - zero bytes come from any SketchUp-rendered thumbnail.
 */
export function buildPlainPng(
  width = 1,
  height = 1,
  rgba: VffRgba = [255, 255, 255, 0]
): Uint8Array {
  const ihdr = new Uint8Array(13);
  const iv = new DataView(ihdr.buffer);
  iv.setUint32(0, width >>> 0, false);
  iv.setUint32(4, height >>> 0, false);
  ihdr[8] = 8;
  ihdr[9] = 6;
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const rowStride = 1 + width * 4;
  const scanlines = new Uint8Array(rowStride * height);
  for (let y = 0; y < height; y++) {
    const base = y * rowStride;
    scanlines[base] = 0;
    for (let x = 0; x < width; x++) {
      const px = base + 1 + x * 4;
      scanlines[px] = rgba[0] & 0xff;
      scanlines[px + 1] = rgba[1] & 0xff;
      scanlines[px + 2] = rgba[2] & 0xff;
      scanlines[px + 3] = rgba[3] & 0xff;
    }
  }
  const idat = zlibSync(scanlines, { level: 9 });
  const sig = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return concatBytes([
    sig,
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', idat),
    pngChunk('IEND', new Uint8Array(0)),
  ]);
}

// -- Named setting tables --

export type SettingValueType = 'bool' | 'i32' | 'u32' | 'f32' | 'f64' | 'str' | 'rgba';

const VAL_BOOL: SettingValueType = 'bool';
const VAL_INT32: SettingValueType = 'i32';
const VAL_UINT32: SettingValueType = 'u32';
const VAL_FLOAT32: SettingValueType = 'f32';
const VAL_FLOAT64: SettingValueType = 'f64';
const VAL_STRING: SettingValueType = 'str';
const VAL_RGBA: SettingValueType = 'rgba';

export type NamedSettingEntry = readonly [string, SettingValueType, unknown];

const DEFAULT_MODEL_PROPERTIES: readonly NamedSettingEntry[] = [
  ['Description', VAL_STRING, ''],
  ['IsClassified', VAL_BOOL, false],
  ['IsDynamic', VAL_BOOL, false],
  ['IsLive', VAL_BOOL, false],
  ['Name', VAL_STRING, ''],
];

const DEFAULT_OPTIONS_PROVIDERS: ReadonlyArray<readonly [string, readonly NamedSettingEntry[]]> = [
  [
    'UnitsOptions',
    [
      ['LengthPrecision', VAL_INT32, 3],
      ['LengthFormat', VAL_INT32, 0],
      ['LengthUnit', VAL_INT32, 0],
      ['LengthSnapEnabled', VAL_BOOL, false],
      ['LengthSnapLength', VAL_FLOAT64, 0.1],
      ['AnglePrecision', VAL_INT32, 1],
      ['AngleSnapEnabled', VAL_BOOL, true],
      ['SnapAngle', VAL_FLOAT64, 15.0],
      ['SuppressUnitsDisplay', VAL_BOOL, false],
      ['ForceInchDisplay', VAL_BOOL, false],
      ['AreaUnit', VAL_INT32, 0],
      ['VolumeUnit', VAL_INT32, 0],
      ['AreaPrecision', VAL_INT32, 3],
      ['VolumePrecision', VAL_INT32, 3],
    ],
  ],
  [
    'PageOptions',
    [
      ['ShowTransition', VAL_BOOL, true],
      ['TransitionTime', VAL_FLOAT64, 1.0],
    ],
  ],
  [
    'SlideshowOptions',
    [
      ['LoopSlideshow', VAL_BOOL, true],
      ['SlideTime', VAL_FLOAT64, 2.0],
    ],
  ],
  ['NamedOptions', []],
  ['PrintOptions', []],
];

const DEFAULT_RENDERING_OPTIONS: ReadonlyArray<readonly [number, string, SettingValueType, unknown]> = [
  [T_RO_RENDER_MODE, 'RenderMode', VAL_UINT32, 2],
  [T_RO_MODEL_TRANSPARENCY, 'ModelTransparency', VAL_BOOL, false],
  [T_RO_MATERIAL_TRANSPARENCY, 'MaterialTransparency', VAL_BOOL, true],
  [T_RO_TEXTURE, 'Texture', VAL_BOOL, true],
  [T_RO_EDGE_DISPLAY_MODE, 'EdgeDisplayMode', VAL_UINT32, 1],
  [T_RO_EDGE_TYPE, 'EdgeType', VAL_UINT32, 0],
  [T_RO_DISPLAY_SKETCH_AXES, 'DisplaySketchAxes', VAL_BOOL, true],
  [T_RO_DISPLAY_TEXT, 'DisplayText', VAL_BOOL, true],
  [T_RO_DISPLAY_DIMS, 'DisplayDims', VAL_BOOL, true],
  [T_RO_HIDE_CONSTRUCTION, 'HideConstructionGeometry', VAL_BOOL, false],
  [T_RO_DISPLAY_COLOR_BY_LAYER, 'DisplayColorByLayer', VAL_BOOL, false],
  [T_RO_EDGE_COLOR_MODE, 'EdgeColorMode', VAL_UINT32, 1],
  [T_RO_DISPLAY_INSTANCE_AXES, 'DisplayInstanceAxes', VAL_BOOL, false],
  [T_RO_DRAW_HIDDEN_GEOMETRY, 'DrawHiddenGeometry', VAL_BOOL, false],
  [T_RO_DRAW_HIDDEN_OBJECTS, 'DrawHiddenObjects', VAL_BOOL, false],
  [T_RO_JITTER_EDGES, 'JitterEdges', VAL_BOOL, false],
  [T_RO_EDGE_HALO_FLAG, 'EdgeHaloFlag', VAL_BOOL, true],
  [T_RO_EXTEND_LINES, 'ExtendLines', VAL_BOOL, false],
  [T_RO_LINE_EXTENSION, 'LineExtension', VAL_UINT32, 4],
  [T_RO_DRAW_SILHOUETTES, 'DrawSilhouettes', VAL_BOOL, true],
  [T_RO_SILHOUETTE_WIDTH, 'SilhouetteWidth', VAL_UINT32, 2],
  [T_RO_DRAW_DEPTH_QUE, 'DrawDepthQue', VAL_BOOL, false],
  [T_RO_DEPTH_QUE_WIDTH, 'DepthQueWidth', VAL_UINT32, 3],
  [T_RO_DRAW_LINE_ENDS, 'DrawLineEnds', VAL_BOOL, false],
  [T_RO_LINE_END_WIDTH, 'LineEndWidth', VAL_UINT32, 4],
  [T_RO_DRAW_PROFILES_ONLY, 'DrawProfilesOnly', VAL_BOOL, false],
  [T_RO_DRAW_BACK_EDGES, 'DrawBackEdges', VAL_BOOL, false],
  [T_RO_BACKGROUND_COLOR, 'BackgroundColor', VAL_RGBA, DEFAULT_BACKGROUND_COLOR],
  [T_RO_FOREGROUND_COLOR, 'ForegroundColor', VAL_RGBA, DEFAULT_FOREGROUND_COLOR],
  [T_RO_HIGHLIGHT_COLOR, 'HighlightColor', VAL_RGBA, DEFAULT_HIGHLIGHT_COLOR],
  [T_RO_LOCKED_COLOR, 'LockedColor', VAL_RGBA, DEFAULT_LOCKED_COLOR],
  [T_RO_CONSTRUCTION_COLOR, 'ConstructionColor', VAL_RGBA, DEFAULT_CONSTRUCTION_COLOR],
  [T_RO_FACE_FRONT_COLOR, 'FaceFrontColor', VAL_RGBA, DEFAULT_FACE_FRONT_COLOR],
  [T_RO_FACE_BACK_COLOR, 'FaceBackColor', VAL_RGBA, DEFAULT_FACE_BACK_COLOR],
  [T_RO_DISPLAY_WATERMARKS, 'DisplayWatermarks', VAL_BOOL, false],
  [T_RO_DISPLAY_FOG, 'DisplayFog', VAL_BOOL, false],
  [T_RO_FOG_COLOR, 'FogColor', VAL_RGBA, DEFAULT_BACKGROUND_COLOR],
  [T_RO_FOG_USE_BK_COLOR, 'FogUseBkColor', VAL_BOOL, true],
  [T_RO_FOG_START_DIST, 'FogStartDist', VAL_FLOAT64, -1.0],
  [T_RO_FOG_END_DIST, 'FogEndDist', VAL_FLOAT64, -1.0],
  [T_RO_STROKE_MODE, 'StrokeMode', VAL_UINT32, 1],
  [T_RO_SKY_COLOR, 'SkyColor', VAL_RGBA, DEFAULT_SKY_COLOR],
  [T_RO_HORIZON_COLOR, 'HorizonColor', VAL_RGBA, DEFAULT_HORIZON_COLOR],
  [T_RO_GROUND_COLOR, 'GroundColor', VAL_RGBA, DEFAULT_GROUND_COLOR],
  [T_RO_DRAW_HORIZON, 'DrawHorizon', VAL_BOOL, false],
  [T_RO_DRAW_GROUND, 'DrawGround', VAL_BOOL, false],
  [T_RO_DRAW_UNDERGROUND, 'DrawUnderground', VAL_BOOL, true],
  [T_RO_GROUND_TRANSPARENCY, 'GroundTransparency', VAL_UINT32, 50],
  [T_RO_INACTIVE_FADE, 'InactiveFade', VAL_FLOAT64, 0.7],
  [T_RO_INSTANCE_FADE, 'InstanceFade', VAL_FLOAT64, 0.5],
  [T_RO_INACTIVE_HIDDEN, 'InactiveHidden', VAL_BOOL, false],
  [T_RO_INSTANCE_HIDDEN, 'InstanceHidden', VAL_BOOL, false],
  [T_RO_SECTION_ACTIVE_COLOR, 'SectionActiveColor', VAL_RGBA, DEFAULT_SECTION_ACTIVE_COLOR],
  [T_RO_SECTION_INACTIVE_COLOR, 'SectionInactiveColor', VAL_RGBA, DEFAULT_SECTION_INACTIVE_COLOR],
  [T_RO_SECTION_DEFAULT_CUT_COLOR, 'SectionDefaultCutColor', VAL_RGBA, DEFAULT_SECTION_CUT_COLOR],
  [T_RO_SECTION_DEFAULT_FILL_COLOR, 'SectionDefaultFillColor', VAL_RGBA, DEFAULT_SECTION_FILL_COLOR],
  [T_RO_SECTION_CUT_WIDTH, 'SectionCutWidth', VAL_UINT32, 3],
  [T_RO_SECTION_DISPLAY_MODE, 'SectionDisplayMode', VAL_UINT32, 3],
  [T_RO_SECTION_CUT_FILLED, 'SectionCutFilled', VAL_BOOL, false],
  [T_RO_TRANSPARENCY_SORT, 'TransparencySort', VAL_UINT32, 0],
  [T_RO_TRANSPARENCY_FACTOR, 'TransparencyFactor', VAL_FLOAT64, 0.5],
  [T_RO_SECTION_CUT_DRAW_EDGES, 'SectionCutDrawEdges', VAL_BOOL, true],
  [T_RO_CREASE_ANGLE_RAD, 'CreaseAngleRad', VAL_FLOAT64, DEFAULT_CREASE_ANGLE_RAD],
  [T_RO_SHOW_VIEW_NAME, 'ShowViewName', VAL_BOOL, true],
  [T_RO_MATCH_PHOTO_BG_ENABLE, 'MatchPhotoBackgroundEnable', VAL_BOOL, true],
  [T_RO_MATCH_PHOTO_BG_OPACITY, 'MatchPhotoBackgroundOpacity', VAL_FLOAT64, 1.0],
  [T_RO_MATCH_PHOTO_FG_ENABLE, 'MatchPhotoForegroundEnable', VAL_BOOL, false],
  [T_RO_MATCH_PHOTO_FG_OPACITY, 'MatchPhotoForegroundOpacity', VAL_FLOAT64, 0.5],
  [T_RO_AO_AUTO_DISTANCE, 'AmbientOcclusionAutoDistanceOff', VAL_BOOL, false],
  [T_RO_AMBIENT_OCCLUSION, 'AmbientOcclusion', VAL_BOOL, false],
  [T_RO_AO_DISTANCE, 'AmbientOcclusionDistance', VAL_FLOAT32, 10.0],
  [T_RO_AO_INTENSITY, 'AmbientOcclusionIntensity', VAL_FLOAT32, 0.0],
];

const DEFAULT_LINE_STYLES: ReadonlyArray<readonly [number, string, string]> = [
  [5, 'Solid Basic', '16.0'],
  [6, 'Short dash', '6.0, -6.0'],
  [7, 'Dash', '12.0, -6.0'],
  [8, 'Dot', '1.0, -6.0'],
  [9, 'Dash dot', '12.0, -6.0, 1.0, -6.0'],
  [10, 'Dash double-dot', '12.0, -6.0, 1.0, -6.0, 1.0, -6.0'],
  [11, 'Dash triple-dot', '12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0'],
  [12, 'Double-dash dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0'],
  [13, 'Double-dash double-dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0'],
  [14, 'Double-dash triple-dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0'],
  [15, 'Long-dash dash', '36.0, -10.0, 12.0, -10.0'],
  [16, 'Long-dash double-dash', '36.0, -10.0, 12.0, -10.0, 12.0, -10.0'],
];

const MATERIAL_NAMESPACE = 'http://sketchup.google.com/schemas/sketchup/1.0/material';

export const DEFAULT_LAYER0_MATERIAL_SETTINGS: readonly NamedSettingEntry[] = [
  ['type', VAL_INT32, 0],
  ['workflow', VAL_INT32, 0],
  ['colorRed', VAL_INT32, DEFAULT_VFF_LAYER0_COLOR_RGB[0]],
  ['colorGreen', VAL_INT32, DEFAULT_VFF_LAYER0_COLOR_RGB[1]],
  ['colorBlue', VAL_INT32, DEFAULT_VFF_LAYER0_COLOR_RGB[2]],
  ['colorizeType', VAL_INT32, 0],
  ['trans', VAL_FLOAT64, 1.0],
  ['useTrans', VAL_BOOL, false],
  ['pbrPromoState', VAL_INT32, 0],
  ['hasTexture', VAL_BOOL, false],
];

export const DEFAULT_MATERIAL_PBR_ATTRS: readonly NamedSettingEntry[] = [
  ['xScale', VAL_FLOAT64, 1.0],
  ['yScale', VAL_FLOAT64, 1.0],
];

export const DEFAULT_MATERIAL_PBR_SETTINGS: readonly NamedSettingEntry[] = [
  ['enable_metalness', VAL_BOOL, false],
  ['enable_roughness', VAL_BOOL, false],
  ['enable_normal', VAL_BOOL, false],
  ['enable_occlusion', VAL_BOOL, false],
  ['metallicFactor', VAL_FLOAT64, 1.0],
  ['roughnessFactor', VAL_FLOAT64, 1.0],
  ['normalMapStyle', VAL_INT32, 1],
  ['normalScale', VAL_FLOAT64, 1.0],
  ['occlusionStrength', VAL_FLOAT64, 1.0],
  ['baseColorFactor', VAL_UINT32, packRgbaU32(255, 255, 255, 255)],
];

const STYLE_NAMESPACE = 'http://sketchup.google.com/schemas/sketchup/1.0/style';
const TYPES_NAMESPACE = 'http://sketchup.google.com/schemas/1.0/types';
const WMLIST_NAMESPACE = 'http://sketchup.google.com/schemas/sketchup/1.0/wmlist';

export const STYLE_VAR_BOOL = 1;
export const STYLE_VAR_INT32 = 4;
export const STYLE_VAR_FLOAT32 = 6;
export const STYLE_VAR_FLOAT64 = 7;
export const STYLE_VAR_WMLIST = 13;

export type StyleXmlSettingEntry = readonly [number, string, number, unknown];

export const DEFAULT_STYLE_XML_SETTINGS: readonly StyleXmlSettingEntry[] = [
  [1000, 'EdgeDisplayMode', STYLE_VAR_INT32, 1],
  [1001, 'EdgeType', STYLE_VAR_INT32, 0],
  [1002, 'EdgeColorMode', STYLE_VAR_INT32, 1],
  [1004, 'ExtendLines', STYLE_VAR_BOOL, false],
  [1005, 'LineExtension', STYLE_VAR_INT32, 4],
  [1006, 'DrawSilhouettes', STYLE_VAR_BOOL, true],
  [1007, 'SilhouetteWidth', STYLE_VAR_INT32, 2],
  [1008, 'DrawDepthQue', STYLE_VAR_BOOL, false],
  [1009, 'DepthQueWidth', STYLE_VAR_INT32, 3],
  [1010, 'DrawLineEnds', STYLE_VAR_BOOL, false],
  [1011, 'LineEndWidth', STYLE_VAR_INT32, 4],
  [1012, 'JitterEdges', STYLE_VAR_BOOL, false],
  [1014, 'ForegroundColor', STYLE_VAR_INT32, DEFAULT_FOREGROUND_COLOR],
  [1015, 'DrawBackEdges', STYLE_VAR_BOOL, false],
  [1016, 'EdgeHaloFlag', STYLE_VAR_BOOL, true],
  [2001, 'RenderMode', STYLE_VAR_INT32, 2],
  [2002, 'FaceFrontColor', STYLE_VAR_INT32, DEFAULT_FACE_FRONT_COLOR],
  [2003, 'FaceBackColor', STYLE_VAR_INT32, DEFAULT_FACE_BACK_COLOR],
  [2004, 'ModelTransparency', STYLE_VAR_BOOL, false],
  [2005, 'MaterialTransparency', STYLE_VAR_BOOL, true],
  [2006, 'TransparencySort', STYLE_VAR_INT32, 0],
  [2007, 'Texture', STYLE_VAR_BOOL, true],
  [2008, 'TransparencyFactor', STYLE_VAR_FLOAT64, 0.5],
  [4000, 'BackgroundColor', STYLE_VAR_INT32, DEFAULT_BACKGROUND_COLOR],
  [4001, 'SkyColor', STYLE_VAR_INT32, DEFAULT_SKY_COLOR],
  [4002, 'DrawHorizon', STYLE_VAR_BOOL, false],
  [4003, 'GroundColor', STYLE_VAR_INT32, DEFAULT_GROUND_COLOR],
  [4004, 'DrawGround', STYLE_VAR_BOOL, false],
  [4005, 'GroundTransparency', STYLE_VAR_INT32, 50],
  [4006, 'DrawUnderground', STYLE_VAR_BOOL, true],
  [4007, 'HorizonColor', STYLE_VAR_INT32, DEFAULT_HORIZON_COLOR],
  [5000, 'DisplayWatermarks', STYLE_VAR_BOOL, false],
  [5001, 'WatermarksList', STYLE_VAR_WMLIST, 0],
  [7000, 'HighlightColor', STYLE_VAR_INT32, DEFAULT_HIGHLIGHT_COLOR],
  [7001, 'LockedColor', STYLE_VAR_INT32, DEFAULT_LOCKED_COLOR],
  [7002, 'ConstructionColor', STYLE_VAR_INT32, DEFAULT_CONSTRUCTION_COLOR],
  [7003, 'SectionActiveColor', STYLE_VAR_INT32, DEFAULT_SECTION_ACTIVE_COLOR],
  [7004, 'SectionInactiveColor', STYLE_VAR_INT32, DEFAULT_SECTION_INACTIVE_COLOR],
  [7005, 'SectionDefaultCutColor', STYLE_VAR_INT32, DEFAULT_SECTION_CUT_COLOR],
  [7008, 'DisplaySketchAxes', STYLE_VAR_BOOL, true],
  [7010, 'DrawHidden', STYLE_VAR_BOOL, false],
  [7011, 'DisplayColorByLayer', STYLE_VAR_BOOL, false],
  [7012, 'HideConstructionGeometry', STYLE_VAR_BOOL, false],
  [7013, 'SectionDisplayMode', STYLE_VAR_INT32, 3],
  [7014, 'SectionCutWidth', STYLE_VAR_INT32, 3],
  [7015, 'SectionCutFilled', STYLE_VAR_BOOL, false],
  [7016, 'SectionDefaultFillColor', STYLE_VAR_INT32, DEFAULT_SECTION_FILL_COLOR],
  [7017, 'DrawHiddenGeometry', STYLE_VAR_BOOL, false],
  [7018, 'DrawHiddenObjects', STYLE_VAR_BOOL, false],
  [8000, 'MatchPhotoBackgroundEnable', STYLE_VAR_BOOL, true],
  [8001, 'MatchPhotoBackgroundOpacity', STYLE_VAR_FLOAT64, 1.0],
  [8002, 'MatchPhotoForegroundEnable', STYLE_VAR_BOOL, false],
  [8003, 'MatchPhotoForegroundOpacity', STYLE_VAR_FLOAT64, 0.5],
  [8100, 'AmbientOcclusion', STYLE_VAR_BOOL, false],
  [8101, 'AmbientOcclusionAutoDistance', STYLE_VAR_BOOL, true],
  [8102, 'AmbientOcclusionDistance', STYLE_VAR_FLOAT32, 10.0],
  [8103, 'AmbientOcclusionIntensity', STYLE_VAR_FLOAT32, 0.0],
];

// -- XML table serializers --

function formatGeneralFloat(value: number, precision: number): string {
  if (Object.is(value, -0)) return '-0';
  if (value === 0) return '0';
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  const [mantissa, expStr] = abs.toExponential(precision - 1).split('e');
  const exp = parseInt(expStr, 10);
  const digits = mantissa.replace('.', '');
  if (exp < -4 || exp >= precision) {
    const frac = digits.slice(1).replace(/0+$/, '');
    const eSign = exp >= 0 ? '+' : '-';
    const eDigits = String(Math.abs(exp)).padStart(2, '0');
    return `${sign}${digits[0]}${frac ? '.' + frac : ''}e${eSign}${eDigits}`;
  }
  if (exp >= 0) {
    const intLen = exp + 1;
    const intPart = digits.slice(0, intLen).padEnd(intLen, '0');
    const frac = digits.slice(intLen).replace(/0+$/, '');
    return `${sign}${intPart}${frac ? '.' + frac : ''}`;
  }
  const zeros = '0'.repeat(-exp - 1);
  const frac = (zeros + digits).replace(/0+$/, '');
  return `${sign}0.${frac}`;
}

function formatXmlSettingValue(valueType: SettingValueType, value: unknown): string {
  if (valueType === VAL_BOOL) {
    return value ? '1' : '0';
  }
  if (valueType === VAL_INT32 || valueType === VAL_UINT32) {
    return String(Math.trunc(Number(value)));
  }
  if (valueType === VAL_FLOAT32 || valueType === VAL_FLOAT64) {
    const text = Number(value).toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
    return text || '0';
  }
  if (valueType === VAL_STRING) {
    return escapeXmlAttr(String(value));
  }
  throw new Error(`unknown XML setting type: ${valueType}`);
}

export function serializeMaterialXmlFromTable(
  materialName: string,
  materialSettings: readonly NamedSettingEntry[] = DEFAULT_LAYER0_MATERIAL_SETTINGS,
  pbrAttrs: readonly NamedSettingEntry[] = DEFAULT_MATERIAL_PBR_ATTRS,
  pbrSettings: readonly NamedSettingEntry[] = DEFAULT_MATERIAL_PBR_SETTINGS
): Uint8Array {
  const matAttrParts = [`name="${escapeXmlAttr(materialName)}"`];
  for (const [name, vtype, val] of materialSettings) {
    matAttrParts.push(`${name}="${formatXmlSettingValue(vtype, val)}"`);
  }
  const pbrAttrParts = pbrAttrs.map(
    ([name, vtype, val]) => `${name}="${formatXmlSettingValue(vtype, val)}"`
  );
  const lines = [
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
    `<materialDocument xmlns="${MATERIAL_NAMESPACE}" xmlns:mat="${MATERIAL_NAMESPACE}">`,
    `  <mat:material ${matAttrParts.join(' ')}>`,
    `    <mat:pbrMR ${pbrAttrParts.join(' ')}>`,
  ];
  for (const [name, vtype, val] of pbrSettings) {
    lines.push(`      <mat:${name}>${formatXmlSettingValue(vtype, val)}</mat:${name}>`);
  }
  lines.push('    </mat:pbrMR>', '  </mat:material>', '</materialDocument>', '');
  return utf8Encode(lines.join('\n'));
}

export function serializeStyleXmlFromTable(
  styleName = DEFAULT_VFF_STYLE_NAME,
  styleDescription = DEFAULT_STYLE_DESCRIPTION,
  settings: readonly StyleXmlSettingEntry[] = DEFAULT_STYLE_XML_SETTINGS
): Uint8Array {
  const lines = [
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
    `<styleDocument xmlns="${STYLE_NAMESPACE}" xmlns:sty="${STYLE_NAMESPACE}">`,
    `  <sty:style xmlns:t="${TYPES_NAMESPACE}" name="${escapeXmlAttr(styleName)}" desc="${escapeXmlAttr(styleDescription)}">`,
  ];
  for (const [itemId, _settingName, varType, value] of settings) {
    lines.push(`    <sty:item id="${itemId}">`);
    if (varType === STYLE_VAR_WMLIST) {
      lines.push(`      <t:variant type="${varType}" xmlns:n0="${WMLIST_NAMESPACE}">`);
      lines.push(`        <n0:wmlist count="${Math.trunc(Number(value))}"/>`);
      lines.push('      </t:variant>');
    } else {
      let formatted: string;
      if (varType === STYLE_VAR_BOOL) {
        formatted = value ? '1' : '0';
      } else if (varType === STYLE_VAR_INT32) {
        if (Array.isArray(value)) {
          const rgba = value as unknown as VffRgba;
          formatted = String(packRgbaI32(rgba[0], rgba[1], rgba[2], rgba[3] ?? 255));
        } else {
          formatted = String(Math.trunc(Number(value)));
        }
      } else if (varType === STYLE_VAR_FLOAT32) {
        formatted = formatGeneralFloat(Number(value), 9);
      } else if (varType === STYLE_VAR_FLOAT64) {
        formatted = formatGeneralFloat(Number(value), 17);
      } else {
        throw new Error(`unknown style.xml variant type: ${varType}`);
      }
      lines.push(`      <t:variant type="${varType}">${formatted}</t:variant>`);
    }
    lines.push('    </sty:item>');
  }
  lines.push('  </sty:style>', '</styleDocument>', '');
  return utf8Encode(lines.join('\n'));
}

// -- Output structure --

export interface BlankDocumentVff {
  readonly data: Uint8Array;
  readonly header: Uint8Array;
  readonly headerVffOffset: number;
  readonly integrityWordOffset: number;
  readonly zipOffset: number;
  readonly versionString: string;
  readonly modelRevision: number;
  readonly initialNextId: number;
  readonly defaultLayerName: string;
  readonly defaultLayerId: number;
  readonly defaultLayerMaterialId: number;
  readonly defaultLayerMaterialFolder: string;
  readonly defaultNewLayerRgb: readonly [number, number, number];
  readonly defaultFontName: string;
  readonly defaultFontId: number;
  readonly defaultStyleName: string;
  readonly defaultStyleId: number;
  readonly savedStyleFolder: string;
  readonly workingStyleFolder: string;
  readonly lineStyleIds: ReadonlyArray<readonly [string, number]>;
  readonly defaultCameraEye: readonly [number, number, number];
  readonly defaultCameraTarget: readonly [number, number, number];
  readonly defaultCameraUp: readonly [number, number, number];
  readonly defaultCameraPerspective: boolean;
  readonly defaultCameraFov: number;
  readonly defaultCameraOrthoHeight: number;
  readonly metaDat: Uint8Array;
  readonly layer0MaterialXml: Uint8Array;
  readonly styleXml: Uint8Array;
  readonly thumbnailPng: Uint8Array;
  readonly modelDat: Uint8Array;
  readonly entries: readonly ZipEntry[];
}

// -- Builder implementation --

function encodeTypedValue(valueType: SettingValueType, value: unknown): VffRecord {
  let child: VffRecord;
  if (valueType === VAL_BOOL) {
    child = record(T_VALUE_BOOL, u8(value ? 1 : 0));
  } else if (valueType === VAL_INT32) {
    child = record(T_VALUE_INT, i32(Number(value)));
  } else if (valueType === VAL_FLOAT64) {
    child = record(T_VALUE_DOUBLE, f64s([Number(value)]));
  } else if (valueType === VAL_STRING) {
    child = record(T_VALUE_STRING, utf8Encode(String(value)));
  } else {
    throw new Error(`unsupported typed value kind: ${valueType}`);
  }
  return new VffRecord(T_VALUE, new Uint8Array(0), [child]);
}

function encodeAttrDict(
  name: string,
  entries: readonly NamedSettingEntry[],
  trailer = 0
): VffRecord {
  const pairRecords: VffRecord[] = [];
  for (const [key, vtype, val] of entries) {
    pairRecords.push(record(T_ATTR_KEY, utf8Encode(key)));
    pairRecords.push(encodeTypedValue(vtype, val));
  }
  return new VffRecord(T_ATTR_DICT, new Uint8Array(0), [
    record(T_ATTR_EMPTY, new Uint8Array(0)),
    record(T_ATTR_NAME, utf8Encode(name)),
    new VffRecord(T_ATTR_ENTRIES, new Uint8Array(0), pairRecords),
    record(T_ATTR_TRAILER, u32(trailer)),
  ]);
}

function entityIdRecord(entityId: number): VffRecord {
  return new VffRecord(T_ENTITY_BASE, new Uint8Array(0), [record(T_ENTITY_ID, varint(entityId))]);
}

function writeHeader(
  versionString = DEFAULT_VFF_VERSION_STRING,
  modelRevision = DEFAULT_VFF_MODEL_REVISION,
  integrityWordValue = 0
): [Uint8Array, number, number] {
  const prefix = concatBytes([encodeUtf16Str(FILE_MAGIC_TEXT), encodeUtf16Str(versionString)]);
  const vffOffset = prefix.length;
  const integrityOffset = vffOffset + 9;
  const trailerTail = new Uint8Array(10);
  const tv = new DataView(trailerTail.buffer);
  tv.setUint16(0, VFF_TRAILER_PAYLOAD_BYTES, true);
  tv.setUint16(2, VFF_CONTAINER_VERSION, true);
  tv.setUint16(4, modelRevision, true);
  tv.setUint32(6, integrityWordValue >>> 0, true);
  return [concatBytes([prefix, VFF_TRAILER_MAGIC, trailerTail]), vffOffset, integrityOffset];
}

function thumbnailRefRecord(outerTag: number, archivePath: string): VffRecord {
  return new VffRecord(outerTag, new Uint8Array(0), [
    new VffRecord(T_META_FILE_REF, new Uint8Array(0), [
      record(T_META_FILE_FORMAT, u32(META_IMAGE_FORMAT_PNG)),
      record(T_META_FILE_PATH, utf8Encode(archivePath)),
    ]),
  ]);
}

function writeMetaDat(): Uint8Array {
  const historyItem = new VffRecord(T_META_HISTORY_ITEM, new Uint8Array(0), [
    record(T_META_HISTORY_APP, utf8Encode(DEFAULT_CLIENT_APP)),
    record(T_META_HISTORY_TIME, u32(DEFAULT_SAVE_TIMESTAMP_UNIX)),
    record(T_META_HISTORY_TOKEN, u64(DEFAULT_HISTORY_SESSION_TOKEN)),
  ]);
  const root = new VffRecord(T_META, new Uint8Array(0), [
    record(T_META_APP_VERSION, utf8Encode(DEFAULT_APP_VERSION)),
    record(T_META_RELEASE_YEAR, u16(DEFAULT_RELEASE_YEAR_CODE)),
    record(T_META_RELEASE_CHANNEL, u16(DEFAULT_RELEASE_CHANNEL)),
    record(T_META_CONTAINER_VER, u16(VFF_CONTAINER_VERSION)),
    record(T_META_MODEL_REVISION, u16(DEFAULT_VFF_MODEL_REVISION)),
    record(T_META_GUID, uuidToBytesLe(DEFAULT_VFF_MODEL_GUID)),
    thumbnailRefRecord(T_META_MODEL_THUMBNAIL, MODEL_THUMBNAIL_ENTRY),
    thumbnailRefRecord(T_META_PREVIEW_THUMBNAIL, PREVIEW_THUMBNAIL_ENTRY),
    record(T_META_HAS_THUMBNAIL, u8(1)),
    record(T_META_MODEL_NAME, new Uint8Array(0)),
    record(T_META_MODEL_DESC, new Uint8Array(0)),
    record(T_META_AUTHOR, new Uint8Array(0)),
    record(T_META_SOURCE, new Uint8Array(0)),
    record(T_META_GEOREFERENCED, u8(0)),
    record(T_META_CLASSIFIED, u8(0)),
    record(T_META_DYNAMIC_FLAG, u8(0)),
    record(T_META_UNITS, utf8Encode(DEFAULT_UNITS_NAME)),
    record(T_META_SHOW_UNITS, u8(1)),
    record(T_META_SAVED_PATH, utf8Encode(DEFAULT_SAVED_PATH)),
    new VffRecord(T_META_HISTORY, new Uint8Array(0), [
      new VffRecord(T_META_HISTORY_INNER, new Uint8Array(0), [
        new VffRecord(T_META_HISTORY_ENTRY, new Uint8Array(0), [historyItem]),
      ]),
    ]),
  ]);
  return encodeRecords([root]);
}

function writeModelDat(
  layerMaterialFolder: string,
  savedStyleFolder: string,
  workingStyleFolder: string
): Uint8Array {
  const children: VffRecord[] = [];

  // 1-2. Preamble & meta path
  children.push(
    record(T_DOC_ZERO_WORD, u32(0)),
    record(T_META_PATH, utf8Encode(META_DAT_ENTRY))
  );

  // 3. ModelProperties (0x0209)
  const propDict = encodeAttrDict('ModelProperties', DEFAULT_MODEL_PROPERTIES, 0);
  children.push(
    new VffRecord(T_MODEL_PROPS, new Uint8Array(0), [
      new VffRecord(T_ATTR_LIST, new Uint8Array(0), [
        new VffRecord(T_ATTR_SET, new Uint8Array(0), [propDict]),
      ]),
    ])
  );

  // 4. OptionsManager (0x0200)
  const providerRecords: VffRecord[] = [];
  for (const [provName, provEntries] of DEFAULT_OPTIONS_PROVIDERS) {
    const entryChildren: VffRecord[] = [];
    for (const [key, vtype, val] of provEntries) {
      entryChildren.push(record(T_OPTIONS_KEY, utf8Encode(key)));
      entryChildren.push(encodeTypedValue(vtype, val));
    }
    providerRecords.push(
      new VffRecord(T_OPTIONS_PROVIDER, new Uint8Array(0), [
        record(T_OPTIONS_PROV_NAME, utf8Encode(provName)),
        new VffRecord(T_OPTIONS_PROV_ENTRIES, new Uint8Array(0), entryChildren),
      ])
    );
  }
  children.push(
    new VffRecord(T_OPTIONS_MODEL, new Uint8Array(0), [
      new VffRecord(T_OPTIONS_MGR, new Uint8Array(0), [
        new VffRecord(T_OPTIONS_PROVIDERS, new Uint8Array(0), providerRecords),
      ]),
    ])
  );

  // 5. Next persistent ID (0x01F5)
  children.push(
    new VffRecord(T_NEXT_ID, new Uint8Array(0), [
      new VffRecord(T_NEXT_ID_WRAP, new Uint8Array(0), [
        record(T_NEXT_ID_VAL, varint(INITIAL_VFF_NEXT_PERSISTENT_ID)),
      ]),
    ])
  );

  // 6. Model camera (0x01FA)
  const cam = new VffRecord(T_CAMERA, new Uint8Array(0), [
    record(T_CAMERA_EYE, f64s(DEFAULT_VFF_CAMERA_EYE)),
    record(T_CAMERA_TARGET, f64s(DEFAULT_VFF_CAMERA_TARGET)),
    record(T_CAMERA_UP, f64s(DEFAULT_VFF_CAMERA_UP)),
    record(T_CAMERA_CLIP_NEAR, f64s([DEFAULT_CAMERA_CLIP_NEAR])),
    record(T_CAMERA_CLIP_FAR, f64s([DEFAULT_CAMERA_CLIP_FAR])),
    record(T_CAMERA_PERSPECTIVE, u8(DEFAULT_VFF_CAMERA_PERSPECTIVE ? 1 : 0)),
    record(T_CAMERA_FOV, f64s([DEFAULT_VFF_CAMERA_FOV])),
    record(T_CAMERA_HEIGHT, f64s([DEFAULT_VFF_CAMERA_ORTHO_HEIGHT])),
    record(T_CAMERA_ASPECT_RATIO, f64s([DEFAULT_CAMERA_ASPECT_RATIO])),
    record(T_CAMERA_FOV_IS_HEIGHT, u8(DEFAULT_CAMERA_FOV_IS_HEIGHT ? 1 : 0)),
    record(T_CAMERA_WINDOW_FLAG, u8(0)),
    record(T_CAMERA_DESCRIPTION, new Uint8Array(0)),
    record(T_CAMERA_IMAGE_WIDTH, f64s([DEFAULT_CAMERA_IMAGE_WIDTH])),
    record(T_CAMERA_IS_2D, u8(DEFAULT_CAMERA_IS_2D ? 1 : 0)),
    record(T_CAMERA_SCALE_2D, f64s([DEFAULT_CAMERA_SCALE_2D])),
    record(T_CAMERA_CENTER_2D_X, f64s([DEFAULT_CAMERA_CENTER_2D[0]])),
    record(T_CAMERA_CENTER_2D_Y, f64s([DEFAULT_CAMERA_CENTER_2D[1]])),
    record(T_CAMERA_TAIL_FLAG, u8(0)),
  ]);
  children.push(new VffRecord(T_CAMERA_MODEL, new Uint8Array(0), [cam]));

  // 7. RenderingOptions (0x01FB)
  const roChildren: VffRecord[] = [];
  for (const [tag, _name, vtype, val] of DEFAULT_RENDERING_OPTIONS) {
    let payload: Uint8Array;
    if (vtype === VAL_BOOL) {
      payload = u8(val ? 1 : 0);
    } else if (vtype === VAL_UINT32) {
      payload = u32(Number(val));
    } else if (vtype === VAL_FLOAT32) {
      payload = f32(Number(val));
    } else if (vtype === VAL_FLOAT64) {
      payload = f64s([Number(val)]);
    } else if (vtype === VAL_RGBA) {
      payload = packRgbaBytes(val as VffRgba);
    } else {
      throw new Error(`unsupported rendering option type: ${vtype}`);
    }
    roChildren.push(record(tag, payload));
  }
  children.push(
    new VffRecord(T_RENDERING, new Uint8Array(0), [
      new VffRecord(T_RO_CONTAINER, new Uint8Array(0), roChildren),
    ])
  );

  // 8. ShadowInfo (0x0204)
  children.push(
    new VffRecord(T_SHADOWS, new Uint8Array(0), [
      new VffRecord(T_SHADOW_CONTAINER, new Uint8Array(0), [
        record(T_SHADOW_TIME, u32(DEFAULT_SHADOW_TIME_UNIX)),
        record(T_SHADOW_DAYLIGHT_SAVINGS, u8(0)),
        record(T_SHADOW_CITY, utf8Encode(DEFAULT_CITY)),
        record(T_SHADOW_COUNTRY, utf8Encode(DEFAULT_COUNTRY)),
        record(T_SHADOW_LONGITUDE, f64s([DEFAULT_LONGITUDE])),
        record(T_SHADOW_LATITUDE, f64s([DEFAULT_LATITUDE])),
        record(T_SHADOW_TZ_OFFSET, f64s([DEFAULT_TZ_OFFSET])),
        record(T_SHADOW_NORTH_VEC, f64s(DEFAULT_NORTH_VECTOR)),
        record(T_SHADOW_DISPLAY_SHADOWS, u8(0)),
        record(T_SHADOW_DISPLAY_NORTH, u8(0)),
        record(T_SHADOW_ON_ALL_FACES, u8(1)),
        record(T_SHADOW_ON_GROUND, u8(1)),
        record(T_SHADOW_EDGES_CAST, u8(0)),
        record(T_SHADOW_LIGHT, u32(DEFAULT_SHADOW_LIGHT)),
        record(T_SHADOW_DARK, u32(DEFAULT_SHADOW_DARK)),
        record(T_SHADOW_SUN_SHADING, u8(0)),
      ]),
    ])
  );

  // 9. Axes (0x01FC)
  children.push(
    new VffRecord(T_AXES, new Uint8Array(0), [
      new VffRecord(T_AXES_CONTAINER, new Uint8Array(0), [
        new VffRecord(T_DRAWING, new Uint8Array(0), [record(T_FLAGS, u8(0x06))]),
        record(T_AXES_ORIGIN, f64s([0.0, 0.0, 0.0])),
        record(T_AXES_X, f64s([1.0, 0.0, 0.0])),
        record(T_AXES_Y, f64s([0.0, 1.0, 0.0])),
        record(T_AXES_Z, f64s([0.0, 0.0, 1.0])),
      ]),
    ])
  );

  // 10. LineStyles (0x0208)
  const lineStyleItems = DEFAULT_LINE_STYLES.map(
    ([lsId, lsName, lsPattern]) =>
      new VffRecord(T_LINESTYLE, new Uint8Array(0), [
        entityIdRecord(lsId),
        record(T_LINESTYLE_NAME, utf8Encode(lsName)),
        record(T_LINESTYLE_PATTERN, utf8Encode(lsPattern)),
        record(T_LINESTYLE_LENGTH_SCALE, f64s([1.0])),
        record(T_LINESTYLE_WIDTH_SCALE, f64s([1.0])),
        record(T_LINESTYLE_TYPE, u32(0)),
        record(T_LINESTYLE_USER_FLAG, u8(0)),
      ])
  );
  children.push(
    new VffRecord(T_LINE_STYLES, new Uint8Array(0), [
      new VffRecord(T_LINESTYLE_MGR, new Uint8Array(0), [
        new VffRecord(T_LINESTYLE_LIST, new Uint8Array(0), lineStyleItems),
      ]),
    ])
  );

  // 11. Materials (0x01F7)
  children.push(
    new VffRecord(T_MATERIALS, new Uint8Array(0), [
      new VffRecord(T_MATERIAL_SECTION, new Uint8Array(0), [
        new VffRecord(T_MATERIAL_LIST, new Uint8Array(0), []),
      ]),
    ])
  );

  // 12. Layers (0x01F8)
  const layer0Mat = new VffRecord(T_MATERIAL, new Uint8Array(0), [
    entityIdRecord(DEFAULT_VFF_LAYER_MATERIAL_PID),
    record(T_MATERIAL_NAME, utf8Encode(layerMaterialFolder)),
    record(T_MATERIAL_OWNER, u8(1)),
    record(T_MATERIAL_EMPTY, new Uint8Array(0)),
  ]);
  const layer0 = new VffRecord(T_LAYER, new Uint8Array(0), [
    entityIdRecord(DEFAULT_VFF_LAYER_PID),
    record(T_LAYER_NAME, utf8Encode(DEFAULT_VFF_LAYER_NAME)),
    record(T_LAYER_HIDDEN, u8(0)),
    new VffRecord(T_LAYER_MATERIAL, new Uint8Array(0), [layer0Mat]),
    record(T_LAYER_TAIL, u32(0)),
  ]);
  const folderRoot = new VffRecord(T_LAYER_FOLDER_ROOT, new Uint8Array(0), [
    record(T_LAYER_FOLDER_NAME, new Uint8Array(0)),
    record(T_LAYER_FOLDER_SUBS, new Uint8Array(0)),
    record(T_LAYER_FOLDER_ITEMS, new Uint8Array(0)),
    record(T_LAYER_FOLDER_VIS, u8(0)),
    record(T_LAYER_FOLDER_TAIL, u8(0)),
  ]);
  children.push(
    new VffRecord(T_LAYERS, new Uint8Array(0), [
      new VffRecord(T_LAYER_SECTION, new Uint8Array(0), [
        new VffRecord(T_LAYER_LIST, new Uint8Array(0), [layer0]),
        record(T_LAYER_ACTIVE, varint(DEFAULT_VFF_LAYER_PID)),
        new VffRecord(T_LAYER_FOLDERS, new Uint8Array(0), [folderRoot]),
      ]),
    ])
  );

  // 13. Fonts (0x01FD)
  const font = new VffRecord(T_FONT, new Uint8Array(0), [
    entityIdRecord(DEFAULT_VFF_FONT_PID),
    record(T_FONT_NAME, utf8Encode(DEFAULT_VFF_FONT_NAME)),
    record(T_FONT_ITALIC, u8(0)),
    record(T_FONT_BOLD, u8(0)),
    record(T_FONT_POINT_SIZE, u32(DEFAULT_FONT_POINT_SIZE)),
    record(T_FONT_USE_WORLD_SIZE, u8(0)),
    record(T_FONT_WORLD_SIZE, f64s([DEFAULT_FONT_WORLD_SIZE])),
  ]);
  children.push(
    new VffRecord(T_FONTS, new Uint8Array(0), [
      new VffRecord(T_FONT_MGR, new Uint8Array(0), [
        new VffRecord(T_FONT_LIST, new Uint8Array(0), [font]),
      ]),
    ])
  );

  // 14. TextStyle (0x01FE)
  children.push(
    new VffRecord(T_TEXT_STYLE, new Uint8Array(0), [
      new VffRecord(T_TEXT_STYLE_CONTAINER, new Uint8Array(0), [
        record(T_TEXT_STYLE_FONT_A, varint(DEFAULT_VFF_FONT_PID)),
        record(T_TEXT_STYLE_FONT_B, varint(DEFAULT_VFF_FONT_PID)),
        record(T_TEXT_STYLE_ARROW, u32(3)),
        record(T_TEXT_STYLE_ALIGN, u32(1)),
        record(T_TEXT_STYLE_FLAG, u8(0)),
        record(T_TEXT_STYLE_LEADER_TYPE, u32(2)),
        record(T_TEXT_STYLE_DISPLAY_LEADER, u8(1)),
        record(T_TEXT_STYLE_COLOR, packRgbaBytes(DEFAULT_TEXT_COLOR)),
        record(T_TEXT_STYLE_LEADER_COLOR, packRgbaBytes(DEFAULT_TEXT_COLOR)),
      ]),
    ])
  );

  // 15. DimensionStyle (0x01FF)
  children.push(
    new VffRecord(T_DIMENSION_STYLE, new Uint8Array(0), [
      new VffRecord(T_DIM_STYLE_CONTAINER, new Uint8Array(0), [
        record(T_DIM_STYLE_FONT, varint(DEFAULT_VFF_FONT_PID)),
        record(T_DIM_STYLE_HAS_3D, u8(0)),
        record(T_DIM_STYLE_SHOW_UNITS, u8(1)),
        record(T_DIM_STYLE_EXT_OFFSET, u32(4)),
        record(T_DIM_STYLE_EXT_OVERSHOOT, u32(8)),
        record(T_DIM_STYLE_LINE_WEIGHT, u32(1)),
        record(T_DIM_STYLE_ARROW_TYPE, u32(3)),
        record(T_DIM_STYLE_ARROW_SIZE, u32(8)),
        record(T_DIM_STYLE_HL_NONASSOC, u8(0)),
        record(T_DIM_STYLE_HL_COLOR, packRgbaBytes(DEFAULT_LOCKED_COLOR)),
        record(T_DIM_STYLE_RADIAL_PREFIX, u8(1)),
        record(T_DIM_STYLE_HIDE_OUT_OF_PLANE, u8(0)),
        record(T_DIM_STYLE_HIDE_OOP_VAL, f64s([0.5])),
        record(T_DIM_STYLE_HIDE_SMALL, u8(0)),
        record(T_DIM_STYLE_HIDE_SMALL_VAL, f64s([8.0])),
        record(T_DIM_STYLE_COLOR, packRgbaBytes(DEFAULT_DIM_COLOR)),
        record(T_DIM_STYLE_TEXT_COLOR, packRgbaBytes(DEFAULT_TEXT_COLOR)),
        record(T_DIM_STYLE_ALIGN_MODE, u32(3)),
      ]),
    ])
  );

  // 16-18. Preview DIB, Classifications, Definitions
  children.push(
    record(T_PREVIEW_DIB, new Uint8Array(0)),
    new VffRecord(T_CLASSIFICATIONS, new Uint8Array(0), [
      new VffRecord(T_SCHEMA_MGR, new Uint8Array(0), [
        record(T_SCHEMA_LIST, new Uint8Array(0)),
        record(T_SCHEMA_FLAGS, u32(0)),
      ]),
    ]),
    new VffRecord(T_DEFINITIONS, new Uint8Array(0), [
      record(T_DOC_ZERO_WORD, u32(0)),
      new VffRecord(T_DEFINITION_SECTION, new Uint8Array(0), [
        record(T_DOC_ZERO_WORD, u32(0)),
        new VffRecord(T_DEFINITION_LIST, new Uint8Array(0), [record(T_DOC_ZERO_WORD, u32(0))]),
      ]),
    ])
  );

  // 19. Root entities (0x01F6)
  const drawing = new VffRecord(T_DRAWING, new Uint8Array(0), [
    new VffRecord(T_ENTITY_BASE, new Uint8Array(0), []),
    record(T_FLAGS, u8(0x06)),
  ]);
  const relationships = new VffRecord(T_RELATIONSHIPS, new Uint8Array(0), [
    new VffRecord(T_RELATIONSHIP_GROUP, new Uint8Array(0), [
      record(T_RELATIONSHIP_LIST, new Uint8Array(0)),
    ]),
  ]);
  const rootContainer = new VffRecord(T_DEFINITION_CONTAINER, new Uint8Array(0), [
    drawing,
    record(T_EMPTY, new Uint8Array(0)),
    relationships,
    record(T_FLAGS_CONTAINER, u8(0)),
  ]);
  children.push(new VffRecord(T_ENTITIES, new Uint8Array(0), [rootContainer]));

  // 20-22. Model flags & Styles (0x0206)
  const savedStyle = new VffRecord(T_STYLE, new Uint8Array(0), [
    entityIdRecord(DEFAULT_VFF_STYLE_PID),
    record(T_STYLE_GUID, uuidToBytesLe(DEFAULT_STYLE_GUID)),
    record(T_STYLE_PATH, new Uint8Array(0)),
    record(T_STYLE_NAME, utf8Encode(savedStyleFolder)),
    record(T_STYLE_DESC, new Uint8Array(0)),
  ]);
  const workingStyle = new VffRecord(T_STYLE, new Uint8Array(0), [
    record(T_STYLE_GUID, uuidToBytesLe(DEFAULT_WORKING_STYLE_GUID)),
    record(T_STYLE_PATH, new Uint8Array(0)),
    record(T_STYLE_NAME, utf8Encode(workingStyleFolder)),
  ]);
  children.push(
    record(T_MODEL_FLAG_BYTE, u8(1)),
    record(T_MODEL_FEATURE_MASK, u32(1)),
    new VffRecord(T_STYLES, new Uint8Array(0), [
      new VffRecord(T_STYLE_MGR, new Uint8Array(0), [
        new VffRecord(T_STYLE_LIST, new Uint8Array(0), [savedStyle]),
        record(T_STYLE_SELECTED, varint(DEFAULT_VFF_STYLE_PID)),
        new VffRecord(T_STYLE_WORKING, new Uint8Array(0), [workingStyle]),
        record(T_STYLE_CHANGED, u8(0)),
      ]),
    ])
  );

  // 23-25. Overlays, Pages, Watermarks
  children.push(
    new VffRecord(T_OVERLAYS, new Uint8Array(0), [
      new VffRecord(T_OVERLAY_MGR, new Uint8Array(0), [
        record(T_OVERLAY_LIST, new Uint8Array(0)),
      ]),
    ]),
    new VffRecord(T_PAGES_MODEL, new Uint8Array(0), [
      new VffRecord(T_PAGE_LIST, new Uint8Array(0), [
        record(T_PAGE_ITEMS, new Uint8Array(0)),
      ]),
    ]),
    record(T_WATERMARKS, new Uint8Array(0))
  );

  // 26-27. Model behaviour & trailer
  children.push(
    new VffRecord(T_MODEL_BEHAVIOUR, new Uint8Array(0), [
      new VffRecord(T_DEFINITION_BEHAVIOUR, new Uint8Array(0), [
        record(T_BEHAVIOUR_SNAP_TO, u32(0)),
        record(T_BEHAVIOUR_NO_SCALE, u32(0)),
        record(T_BEHAVIOUR_CUTS_OPENING, u8(0)),
        record(T_BEHAVIOUR_IS_2D, u8(0)),
        record(T_DEFINITION_ALWAYS_FACE_CAMERA, u8(0)),
        record(T_DEFINITION_SHADOWS_FACE_SUN, u8(0)),
      ]),
    ]),
    record(T_MODEL_TRAILER, u32(0))
  );

  return new VffRecord(T_DOCUMENT, new Uint8Array(0), children).encode();
}

/**
 * Construct and return OpenSKP's complete empty 2021+ VFF `.skp` document in code.
 */
export function buildBlankVff(): BlankDocumentVff {
  const layerMaterialName = `Layer_${DEFAULT_VFF_LAYER_NAME}`;
  const layerMaterialFolder = sanitizeArchiveFolder(layerMaterialName);
  const savedStyleFolder = sanitizeArchiveFolder(DEFAULT_VFF_STYLE_NAME);
  const workingStyleFolder = `${savedStyleFolder}_1`;

  const metaDat = writeMetaDat();
  const layer0MaterialXml = serializeMaterialXmlFromTable(layerMaterialName);
  const styleXml = serializeStyleXmlFromTable(
    DEFAULT_VFF_STYLE_NAME,
    DEFAULT_STYLE_DESCRIPTION,
    DEFAULT_STYLE_XML_SETTINGS
  );
  const thumbnailPng = buildPlainPng();
  const modelDat = writeModelDat(layerMaterialFolder, savedStyleFolder, workingStyleFolder);

  const entries: readonly ZipEntry[] = [
    new ZipEntry(MODEL_THUMBNAIL_ENTRY, thumbnailPng, 0x0000),
    new ZipEntry(PREVIEW_THUMBNAIL_ENTRY, thumbnailPng, 0x0000),
    new ZipEntry(META_DAT_ENTRY, metaDat, 0x0006),
    new ZipEntry(`materials/${layerMaterialFolder}/material.xml`, layer0MaterialXml, 0x0006),
    new ZipEntry(`styles/${savedStyleFolder}/style.xml`, styleXml, 0x0006),
    new ZipEntry(`styles/${workingStyleFolder}/style.xml`, styleXml, 0x0006),
    new ZipEntry(MODEL_DAT_ENTRY, modelDat, 0x0006),
  ];

  const [rawHeader, vffOffset, integrityOffset] = writeHeader();
  const fullSkp = buildSkp(rawHeader, entries);
  const zipOffset = rawHeader.length;
  const finalHeader = fullSkp.slice(0, zipOffset);

  return {
    data: fullSkp,
    header: finalHeader,
    headerVffOffset: vffOffset,
    integrityWordOffset: integrityOffset,
    zipOffset,
    versionString: DEFAULT_VFF_VERSION_STRING,
    modelRevision: DEFAULT_VFF_MODEL_REVISION,
    initialNextId: INITIAL_VFF_NEXT_PERSISTENT_ID,
    defaultLayerName: DEFAULT_VFF_LAYER_NAME,
    defaultLayerId: DEFAULT_VFF_LAYER_PID,
    defaultLayerMaterialId: DEFAULT_VFF_LAYER_MATERIAL_PID,
    defaultLayerMaterialFolder: layerMaterialFolder,
    defaultNewLayerRgb: [
      DEFAULT_VFF_NEW_LAYER_COLOR_RGB[0],
      DEFAULT_VFF_NEW_LAYER_COLOR_RGB[1],
      DEFAULT_VFF_NEW_LAYER_COLOR_RGB[2],
    ],
    defaultFontName: DEFAULT_VFF_FONT_NAME,
    defaultFontId: DEFAULT_VFF_FONT_PID,
    defaultStyleName: DEFAULT_VFF_STYLE_NAME,
    defaultStyleId: DEFAULT_VFF_STYLE_PID,
    savedStyleFolder,
    workingStyleFolder,
    lineStyleIds: DEFAULT_LINE_STYLES.map(([lsId, lsName]) => [lsName, lsId] as const),
    defaultCameraEye: [
      DEFAULT_VFF_CAMERA_EYE[0],
      DEFAULT_VFF_CAMERA_EYE[1],
      DEFAULT_VFF_CAMERA_EYE[2],
    ],
    defaultCameraTarget: [
      DEFAULT_VFF_CAMERA_TARGET[0],
      DEFAULT_VFF_CAMERA_TARGET[1],
      DEFAULT_VFF_CAMERA_TARGET[2],
    ],
    defaultCameraUp: [
      DEFAULT_VFF_CAMERA_UP[0],
      DEFAULT_VFF_CAMERA_UP[1],
      DEFAULT_VFF_CAMERA_UP[2],
    ],
    defaultCameraPerspective: DEFAULT_VFF_CAMERA_PERSPECTIVE,
    defaultCameraFov: DEFAULT_VFF_CAMERA_FOV,
    defaultCameraOrthoHeight: DEFAULT_VFF_CAMERA_ORTHO_HEIGHT,
    metaDat,
    layer0MaterialXml,
    styleXml,
    thumbnailPng,
    modelDat,
    entries,
  };
}
