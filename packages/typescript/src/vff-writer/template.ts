/**
 * Template document model for the VFF writer.
 *
 * Parses `model.dat` into a `VffRecord` tree, edits the sections it owns
 * (materials, layers, definitions, root entity container, scenes, camera, and
 * next-id counter), and re-encodes the tree without hard-coded byte offsets.
 */
import { isTypedAttributeValue, type TypedAttributeValue } from '../blank-document';
import {
  type BlankDocumentVff,
  DEFAULT_VFF_CAMERA_EYE,
  DEFAULT_VFF_CAMERA_FOV,
  DEFAULT_VFF_CAMERA_ORTHO_HEIGHT,
  DEFAULT_VFF_CAMERA_PERSPECTIVE,
  DEFAULT_VFF_CAMERA_TARGET,
  DEFAULT_VFF_CAMERA_UP,
  DEFAULT_VFF_NEW_LAYER_COLOR_RGB,
  DEFAULT_VFF_THUMBNAIL_CAMERA_EYE,
  DEFAULT_VFF_THUMBNAIL_CAMERA_FOV,
  DEFAULT_VFF_THUMBNAIL_CAMERA_ORTHO_HEIGHT,
  DEFAULT_VFF_THUMBNAIL_CAMERA_SCALE_2D,
  DEFAULT_VFF_THUMBNAIL_CAMERA_TARGET,
  DEFAULT_VFF_THUMBNAIL_CAMERA_UP,
  buildPlainPng,
  escapeXmlAttr,
} from '../blank-document-vff';
import { SkpWriteError } from '../create';
import { parseMaterialXml } from '../geometry';
import { ZIP_LOCAL, ZipEntry, buildSkp, entriesOf, findSubarray, headerOffset } from './archive';
import {
  VffRecord,
  concatBytes,
  encodeRecords,
  f32,
  f64s,
  hypot3,
  i32,
  idList,
  newellNormal,
  parseRecords,
  readVarint,
  record,
  sum3,
  u8,
  u16,
  u32,
  unitNormal,
  utf8Decode,
  utf8Encode,
  varint,
} from './tlv';
import { type VffUvPin, uvAttribute, uvMatrixFromPins } from './uv';

declare const crypto: any;

// -- Tags (16-bit values stored little-endian in the file) --

export const T_DOCUMENT = 0x01f4;
export const T_NEXT_ID = 0x01f5;
export const T_ENTITIES = 0x01f6;
export const T_MATERIALS = 0x01f7;
export const T_LAYERS = 0x01f8;
export const T_DEFINITIONS = 0x01f9;

export const T_ENTITY_BASE = 0x05dc;
export const T_ENTITY_ID = 0x05de;
export const T_DRAWING = 0x07d0;
export const T_FRONT_MATERIAL = 0x07d1;
export const T_LAYER_REF = 0x07d2;
export const T_FLAGS = 0x07d3;

export const T_VERTICES = 0x1389;
export const T_EDGES = 0x138a;
export const T_FACES = 0x138b;
export const T_COMPONENTS = 0x138c;
export const T_CURVES = 0x1396;
export const T_ARC_CURVES = 0x1397;
export const T_TEXTS = 0x1398;
export const T_DIMENSIONS = 0x1399;
export const T_SECTION_PLANES = 0x1393;
export const T_GUIDE_LINES = 0x1391;
export const T_GUIDE_POINTS = 0x1392;
export const T_ACTIVE_SECTION = 0x1394;
export const T_ORDER = 0x138e;
export const T_RELATIONSHIPS = 0x139b;
export const T_FLAGS_CONTAINER = 0x139f;
export const T_BOUNDS = 0x13a0;
export const T_EMPTY = 0x139e;

export const T_VERTEX = 0x09c4;
export const T_POINT = 0x09c5;
export const T_EDGE = 0x0bb8;
export const T_EDGE_START = 0x0bb9;
export const T_EDGE_END = 0x0bba;
export const T_EDGE_CURVE = 0x0bbb;
export const T_FACE = 0x0dac;
export const T_PLANE = 0x0dad;
export const T_LOOPS = 0x0dae;
export const T_BACK_MATERIAL = 0x0daf;
export const T_LOOP = 0x1194;
export const T_LOOP_EDGES = 0x1195;
export const T_EDGE_USE = 0x0fa0;
export const T_EDGE_USE_ID = 0x0fa1;
export const T_EDGE_USE_FORWARD = 0x0fa2;

export const T_MATERIAL = 0x32c8;
export const T_MATERIAL_OWNER = 0x32ca;
export const T_MATERIAL_EMPTY = 0x32cb;
export const T_MATERIAL_NAME = 0x32cc;
export const T_MATERIAL_LIST = 0x30d5;
export const T_MATERIAL_SECTION = 0x30d4;

export const T_LAYER = 0x3c8c;
export const T_LAYER_NAME = 0x3c8d;
export const T_LAYER_HIDDEN = 0x3c8e;
export const T_LAYER_MATERIAL = 0x3c8f;
export const T_LAYER_TAIL = 0x3c90;
export const T_LAYER_LIST = 0x3a99;
export const T_LAYER_SECTION = 0x3a98;

export const T_GROUPS = 0x138d;
export const T_GROUP = 0x1d4c;

export const T_CURVE = 0x4a38;
export const T_CURVE_COUNT = 0x4a39;
export const T_CURVE_FLAG = 0x4a3a;
export const T_CURVE_FIRST = 0x4a3b;
export const T_CURVE_LAST = 0x4a3c;
export const T_ARC_CURVE = 0x4c2c;
export const T_ARC_FRAME = 0x4c2d;

export const T_TEXT = 0x55f0;
export const T_TEXT_STRING = 0x55f1;
export const T_TEXT_EMPTY = 0x55ff;
export const T_TEXT_ZERO_A = 0x55f2;
export const T_TEXT_ZERO_B = 0x55f3;
export const T_TEXT_ANCHOR = 0x55f4;
export const T_TEXT_VECTOR = 0x55f5;
export const T_TEXT_ONE = 0x55f6;
export const T_TEXT_UP = 0x55f7;
export const T_TEXT_ZERO = 0x55f8;
export const T_TEXT_FONT = 0x55f9;
export const T_TEXT_ARROW = 0x55fa;
export const T_TEXT_LEADER_FLAG_A = 0x55fb;
export const T_TEXT_LEADER_FLAG = 0x55fc;
export const T_TEXT_LEADER_TYPE = 0x55fd;
export const T_TEXT_SCREEN = 0x55fe;

export const T_DIMENSION = 0x5bcc;
export const T_DIMENSION_HEAD = 0x59d8;
export const T_DIMENSION_HEAD_EMPTY = 0x59d9;
export const T_DIMENSION_FONT = 0x59da;
export const T_DIMENSION_HEAD_FLAG = 0x59db;
export const T_DIMENSION_HEAD_ARROW = 0x59dc;
export const T_DIM_START = 0x5bcd;
export const T_DIM_END = 0x5bce;
export const T_DIM_NORMAL = 0x5bcf;
export const T_DIM_XAXIS = 0x5bd0;
export const T_DIM_AXIS = 0x5bd1;
export const T_DIM_OFFSET = 0x5bd2;
export const T_DIM_ZERO = 0x5bd3;
export const T_DIM_ARROW = 0x5bd4;
export const T_CONNECTION = 0x5208;
export const T_CONNECTION_TYPE = 0x5209;
export const T_CONNECTION_POINT = 0x520a;
export const T_CONNECTION_REF_A = 0x520b;
export const T_CONNECTION_REF_B = 0x520c;
export const T_CONNECTION_REF = 0x53fc;
export const T_CONNECTION_VERTEX = 0x53fd;
export const T_CONNECTION_PATH = 0x53fe;

export const T_SECTION = 0x445c;
export const T_SECTION_PLANE = 0x445d;
export const T_SECTION_NAME = 0x445e;
export const T_SECTION_SYMBOL = 0x445f;

export const T_ANNOTATION_BASE = 0x4268;
export const T_GUIDE_LINE = 0x4269;
export const T_GUIDE_BODY = 0x426a;
export const T_GUIDE_STIPPLE = 0x426b;
export const T_GUIDE_POINT = 0x426c;
export const T_GUIDE_POSITION = 0x426d;
export const T_GUIDE_ANCHOR = 0x426e;
export const T_GUIDE_TAIL = 0x426f;

export const T_RENDERING = 0x01fb;
export const T_SHADOWS = 0x0204;
export const T_AXES = 0x01fc;
export const T_STYLES = 0x0206;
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
export const T_PAGE_SELECTED = 0x6d62;
export const T_PAGE_NAME = 0x6f55;
export const T_PAGE_PROPERTIES = 0x7149;
export const T_PAGE_CAMERA = 0x714a;
export const T_PAGE_STYLE = 0x714c;
export const T_PAGE_RENDERING = 0x714d;
export const T_PAGE_SHADOWS = 0x714e;
export const T_PAGE_AXES = 0x714f;
export const T_PAGE_HIDDEN_LAYERS = 0x7150;
export const T_PAGE_ANIMATION = 0x7152;
export const T_PAGE_DISPLAY_NAME = 0x7153;
export const T_PAGE_TRANSITION = 0x7154;
export const T_PAGE_DELAY = 0x7155;
export const T_PAGE_THUMBNAIL_FLAG = 0x7157;
export const T_PAGE_FLAGS_EMPTY = 0x714b;
export const T_PAGE_STYLE_FLAGS = 0x715b;
export const T_PAGE_EMPTY_A = 0x7159;
export const T_PAGE_EMPTY_B = 0x7151;
export const T_PAGE_ENV_IBL = 0x7b0f;
export const T_PAGE_ENV_DRAW = 0x7b10;
export const T_PAGE_ENV_ROTATION = 0x7b11;
export const T_PAGE_ENV_REFLECTION = 0x7b12;
export const T_PAGE_ENV_SKY_EXPOSURE = 0x7b13;
export const T_PAGE_ENV_AO_ENABLE = 0x7b14;
export const T_PAGE_ENV_AO_DISTANCE = 0x7b15;
export const T_PAGE_ENV_AO_INTENSITY = 0x7b16;

export const T_ATTR_LIST = 0x36b1;
export const T_ATTR_SET = 0x36b2;
export const T_ATTR_DICT = 0x36b3;
export const T_ATTR_EMPTY = 0x36b0;
export const T_ATTR_NAME = 0x36b4;
export const T_ATTR_ENTRIES = 0x36b5;
export const T_ATTR_KEY = 0x36b6;
export const T_ATTR_TRAILER = 0x36b7;

export const T_VALUE = 0x38a4;
export const T_VALUE_INT = 0x38a7;
export const T_VALUE_DOUBLE = 0x38a9;
export const T_VALUE_BOOL = 0x38aa;
export const T_VALUE_TIME = 0x38ac;
export const T_VALUE_STRING = 0x38ad;
export const T_VALUE_ARRAY = 0x38ae;
export const T_VALUE_LENGTH = 0x38af;
export const T_VALUE_POINT3D = 0x38b4;
export const T_VALUE_VECTOR3D = 0x38b5;

export const T_CAMERA_MODEL = 0x01fa;
export const T_PAGES_MODEL = 0x0207;
export const T_CAMERA = 0x34bc;
export const T_PAGE_LIST = 0x6d60;
export const T_PAGE_ITEMS = 0x6d61;
export const T_PAGE = 0x7148;
export const T_PAGE_BASE = 0x6f54;

export const T_DEFINITION = 0x157c;
export const T_DEFINITION_CONTAINER = 0x1388;
export const T_DEFINITION_GUID = 0x157d;
export const T_DEFINITION_NAME = 0x157e;
export const T_DEFINITION_DESCRIPTION = 0x157f;
export const T_DEFINITION_SOURCE = 0x1580;
export const T_DEFINITION_TIMESTAMP = 0x1581;
export const T_DEFINITION_FLAG = 0x1582;
export const T_DEFINITION_KIND = 0x1583;
export const T_DEFINITION_THUMBNAIL = 0x1585;
export const T_DEFINITION_BEHAVIOUR = 0x1b58;
export const T_DEFINITION_ALWAYS_FACE_CAMERA = 0x1b5d;
export const T_DEFINITION_SHADOWS_FACE_SUN = 0x1b5e;
export const T_DEFINITION_LIST = 0x1771;
export const T_DEFINITION_SECTION = 0x1770;

export const T_THUMBNAIL = 0x251c;
export const T_THUMBNAIL_CAMERA = 0x251d;
export const T_THUMBNAIL_IMAGE = 0x251e;
export const T_FILE_REF = 0x2328;
export const T_FILE_REF_FORMAT = 0x2329;
export const T_FILE_REF_PATH = 0x232a;
export const T_FILE_REF_QUALITY = 0x232c;

export const T_INSTANCE = 0x1964;
export const T_INSTANCE_NAME = 0x1965;
export const T_INSTANCE_TRANSFORM = 0x1966;
export const T_INSTANCE_DEFINITION = 0x1967;
export const T_INSTANCE_GUID = 0x1968;

export const T_RELATIONSHIP_GROUP = 0x639f;
export const T_RELATIONSHIP_LIST = 0x63a0;

export const T_META = 0x0064;
export const T_META_GUID = 0x0066;
export const T_META_HISTORY = 0x0078;
export const T_META_HISTORY_INNER = 0x00c8;
export const T_META_HISTORY_ENTRY = 0x00c9;
export const T_META_HISTORY_ITEM = 0x00ca;
export const T_META_HISTORY_TIME = 0x00cc;

export const MODEL_CONTAINERS: ReadonlySet<number> = new Set<number>([
  T_DOCUMENT,
  T_NEXT_ID,
  0x03e8,
  T_ENTITIES,
  T_MATERIALS,
  T_MATERIAL_SECTION,
  T_MATERIAL_LIST,
  T_MATERIAL,
  T_ENTITY_BASE,
  T_LAYERS,
  T_LAYER_SECTION,
  T_LAYER_LIST,
  T_LAYER,
  T_DEFINITIONS,
  T_DEFINITION_SECTION,
  T_DEFINITION_LIST,
  T_DEFINITION_CONTAINER,
  T_CAMERA_MODEL,
  T_CAMERA,
  T_PAGES_MODEL,
  T_PAGE_LIST,
  T_PAGE_ITEMS,
  T_PAGE,
  T_PAGE_BASE,
  T_VERTICES,
  T_EDGES,
  T_FACES,
  T_COMPONENTS,
  T_GROUPS,
  T_CURVES,
  T_ARC_CURVES,
  T_TEXTS,
  T_DIMENSIONS,
  T_SECTION_PLANES,
  T_GUIDE_LINES,
  T_GUIDE_POINTS,
  T_RELATIONSHIPS,
]);

export const META_CONTAINERS: ReadonlySet<number> = new Set<number>([
  T_META,
  T_META_HISTORY,
  T_META_HISTORY_INNER,
  T_META_HISTORY_ENTRY,
  T_META_HISTORY_ITEM,
]);

const POOL_TAGS = [
  T_VERTICES,
  T_CURVES,
  T_ARC_CURVES,
  T_EDGES,
  T_FACES,
  T_COMPONENTS,
  T_GROUPS,
  T_GUIDE_LINES,
  T_GUIDE_POINTS,
  T_SECTION_PLANES,
  T_TEXTS,
  T_DIMENSIONS,
] as const;

const POOL_TAG_SET: ReadonlySet<number> = new Set<number>(POOL_TAGS);

export type VffAttributeInput =
  | string
  | number
  | boolean
  | null
  | TypedAttributeValue
  | readonly VffAttributeInput[];

export type VffAttributeDict = Record<string, VffAttributeInput>;
export type VffAttributeEntryList = ReadonlyArray<readonly [string, VffAttributeDict]>;

export interface VffTemplateInternalOptions {
  guidSeed?: number;
  saveTime?: number;
  definitionTime?: number;
  modelGuid?: Uint8Array | string;
}

export interface ExistingDefinitionInfo {
  id: number | null;
  name: string;
  isGroup: boolean;
  bounds: number[] | null;
}

export interface VffCameraState {
  eye: [number, number, number];
  target: [number, number, number];
  up: [number, number, number];
  perspective: boolean;
  fov: number;
  orthoHeight: number;
}

export interface VffSceneState extends VffCameraState {
  name: string;
  hiddenLayers: number[];
}

// -- Small record constructors --

function entityBase(entityId: number | null, attributes?: VffRecord | null): VffRecord {
  const children: VffRecord[] = [];
  if (entityId !== null) {
    children.push(record(T_ENTITY_ID, varint(entityId)));
  }
  if (attributes != null) {
    children.push(attributes);
  }
  return new VffRecord(T_ENTITY_BASE, new Uint8Array(0), children);
}

function drawingRecord(
  entityId: number | null,
  material?: number | null,
  layer?: number | null,
  flags = 0x06,
  attributes?: VffRecord | null
): VffRecord {
  const children: VffRecord[] = [entityBase(entityId, attributes)];
  if (material) {
    children.push(record(T_FRONT_MATERIAL, varint(material)));
  }
  if (layer) {
    children.push(record(T_LAYER_REF, varint(layer)));
  }
  if (flags) {
    children.push(record(T_FLAGS, u8(flags)));
  }
  return new VffRecord(T_DRAWING, new Uint8Array(0), children);
}

function materialRecord(
  entityId: number,
  name: string,
  owner: number,
  attributes?: VffRecord | null
): VffRecord {
  return new VffRecord(T_MATERIAL, new Uint8Array(0), [
    entityBase(entityId, attributes),
    record(T_MATERIAL_NAME, utf8Encode(name)),
    record(T_MATERIAL_OWNER, u8(owner)),
    record(T_MATERIAL_EMPTY, new Uint8Array(0)),
  ]);
}

function definitionThumbnail(): VffRecord {
  const camera = new VffRecord(T_CAMERA, new Uint8Array(0), [
    record(T_CAMERA_EYE, f64s(DEFAULT_VFF_THUMBNAIL_CAMERA_EYE)),
    record(T_CAMERA_TARGET, f64s(DEFAULT_VFF_THUMBNAIL_CAMERA_TARGET)),
    record(T_CAMERA_UP, f64s(DEFAULT_VFF_THUMBNAIL_CAMERA_UP)),
    record(T_CAMERA_CLIP_NEAR, f64s([0.0])),
    record(T_CAMERA_CLIP_FAR, f64s([0.0])),
    record(T_CAMERA_PERSPECTIVE, u8(1)),
    record(T_CAMERA_FOV, f64s([DEFAULT_VFF_THUMBNAIL_CAMERA_FOV])),
    record(T_CAMERA_HEIGHT, f64s([DEFAULT_VFF_THUMBNAIL_CAMERA_ORTHO_HEIGHT])),
    record(T_CAMERA_ASPECT_RATIO, f64s([0.0])),
    record(T_CAMERA_FOV_IS_HEIGHT, u8(1)),
    record(T_CAMERA_WINDOW_FLAG, u8(0)),
    record(T_CAMERA_DESCRIPTION, new Uint8Array(0)),
    record(T_CAMERA_IMAGE_WIDTH, f64s([0.0])),
    record(T_CAMERA_IS_2D, u8(0)),
    record(T_CAMERA_SCALE_2D, f64s([DEFAULT_VFF_THUMBNAIL_CAMERA_SCALE_2D])),
    record(T_CAMERA_CENTER_2D_X, f64s([0.0])),
    record(T_CAMERA_CENTER_2D_Y, f64s([0.0])),
    record(T_CAMERA_TAIL_FLAG, u8(0)),
  ]);
  return new VffRecord(T_DEFINITION_THUMBNAIL, new Uint8Array(0), [
    new VffRecord(T_THUMBNAIL, new Uint8Array(0), [
      new VffRecord(T_THUMBNAIL_CAMERA, new Uint8Array(0), [camera]),
    ]),
  ]);
}

function definitionRecord(
  container: VffRecord,
  name: string,
  guid: Uint8Array,
  timestamp: number,
  kind = 0,
  alwaysFacesCamera = false,
  shadowsFaceSun = false
): VffRecord {
  const behaviour = new VffRecord(T_DEFINITION_BEHAVIOUR, new Uint8Array(0), [
    record(0x1b59, u32(0)),
    record(0x1b5a, u32(0)),
    record(0x1b5b, u8(0)),
    record(0x1b5c, u8(0)),
    record(T_DEFINITION_ALWAYS_FACE_CAMERA, u8(alwaysFacesCamera ? 1 : 0)),
    record(T_DEFINITION_SHADOWS_FACE_SUN, u8(shadowsFaceSun ? 1 : 0)),
  ]);
  return new VffRecord(T_DEFINITION, new Uint8Array(0), [
    container,
    record(T_DEFINITION_GUID, guid),
    record(T_DEFINITION_NAME, utf8Encode(name)),
    record(T_DEFINITION_DESCRIPTION, new Uint8Array(0)),
    record(T_DEFINITION_SOURCE, new Uint8Array(0)),
    record(T_DEFINITION_FLAG, u8(0)),
    record(T_DEFINITION_KIND, u32(kind)),
    record(T_DEFINITION_TIMESTAMP, u32(timestamp)),
    behaviour,
    definitionThumbnail(),
  ]);
}

function emptyRelationships(): VffRecord {
  return new VffRecord(T_RELATIONSHIPS, new Uint8Array(0), [
    new VffRecord(T_RELATIONSHIP_GROUP, new Uint8Array(0), [
      record(T_RELATIONSHIP_LIST, new Uint8Array(0)),
    ]),
  ]);
}

function newIdListTag(ids: Iterable<number>): VffRecord {
  return record(T_ORDER, idList(ids));
}

function decodeIdList(payload: Uint8Array): number[] {
  const ids: number[] = [];
  let pos = 0;
  while (pos < payload.length) {
    const width = payload[pos];
    if (width < 1 || width > 8 || pos + 1 + width > payload.length) {
      throw new Error('malformed entity order list');
    }
    ids.push(readVarint(payload.subarray(pos + 1, pos + 1 + width)));
    pos += 1 + width;
  }
  return ids;
}

function identityOf(rec: VffRecord): number | null {
  if (rec.tag !== T_ENTITY_BASE) return null;
  const identifier = rec.child(T_ENTITY_ID);
  return identifier === null ? null : readVarint(identifier.payload);
}

function findEntityId(rec: VffRecord): number | null {
  if (rec.children === null) return null;
  for (const child of rec.children) {
    const id = identityOf(child);
    if (id !== null) return id;
  }
  return null;
}

// -- Attribute dictionaries --

function encodeStringChecked(text: string, context: string): Uint8Array {
  try {
    return utf8Encode(text);
  } catch {
    throw new SkpWriteError(`${context} contains an unpaired UTF-16 surrogate`);
  }
}

function attributeValueRecord(value: unknown, depth = 0): VffRecord {
  if (depth > 64) {
    throw new SkpWriteError('attribute array nesting exceeds maximum depth');
  }
  const children: VffRecord[] = [];
  if (value === null) {
    // Empty 0x38A4 container represents null.
  } else if (typeof value === 'boolean') {
    children.push(record(T_VALUE_BOOL, u8(value ? 1 : 0)));
  } else if (typeof value === 'string') {
    children.push(record(T_VALUE_STRING, encodeStringChecked(value, 'attribute string')));
  } else if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new SkpWriteError('attribute Float values must be finite');
    }
    if (Number.isInteger(value) && value >= -(2 ** 31) && value < 2 ** 31) {
      children.push(record(T_VALUE_INT, i32(value)));
    } else {
      children.push(record(T_VALUE_DOUBLE, f64s([value])));
    }
  } else if (isTypedAttributeValue(value)) {
    switch (value.kind) {
      case 'null':
        break;
      case 'bool':
        children.push(record(T_VALUE_BOOL, u8(value.value ? 1 : 0)));
        break;
      case 'int32':
        if (!Number.isInteger(value.value) || value.value < -(2 ** 31) || value.value >= 2 ** 31) {
          throw new SkpWriteError('attribute integers must fit a signed 32-bit value');
        }
        children.push(record(T_VALUE_INT, i32(value.value)));
        break;
      case 'double':
        if (!Number.isFinite(value.value)) {
          throw new SkpWriteError('attribute Float values must be finite');
        }
        children.push(record(T_VALUE_DOUBLE, f64s([value.value])));
        break;
      case 'time':
        if (!Number.isInteger(value.value) || value.value < 0 || value.value >= 2 ** 32) {
          throw new SkpWriteError('Timestamp must be in [0, 2**32)');
        }
        children.push(record(T_VALUE_TIME, u32(value.value)));
        break;
      case 'length':
        if (!Number.isFinite(value.value)) {
          throw new SkpWriteError('attribute Length values must be finite');
        }
        children.push(record(T_VALUE_LENGTH, f64s([value.value])));
        break;
      case 'string':
        children.push(record(T_VALUE_STRING, encodeStringChecked(value.value, 'attribute string')));
        break;
      case 'point3d': {
        const coords = value.value.map(Number);
        if (coords.length !== 3 || !coords.every(Number.isFinite)) {
          throw new SkpWriteError('attribute Point3d values must be finite');
        }
        children.push(record(T_VALUE_POINT3D, f64s(coords)));
        break;
      }
      case 'vector3d': {
        const coords = value.value.map(Number);
        if (coords.length !== 3 || !coords.every(Number.isFinite)) {
          throw new SkpWriteError('attribute Vector3d values must be finite');
        }
        children.push(record(T_VALUE_VECTOR3D, f64s(coords)));
        break;
      }
      case 'array':
        children.push(
          new VffRecord(
            T_VALUE_ARRAY,
            new Uint8Array(0),
            (value.items as readonly unknown[]).map((el) => attributeValueRecord(el, depth + 1))
          )
        );
        break;
      default:
        throw new SkpWriteError(`unsupported attribute value type: ${value.kind}`);
    }
  } else if (Array.isArray(value)) {
    children.push(
      new VffRecord(
        T_VALUE_ARRAY,
        new Uint8Array(0),
        value.map((el) => attributeValueRecord(el, depth + 1))
      )
    );
  } else {
    throw new SkpWriteError(`unsupported attribute value type: ${typeof value}`);
  }
  return new VffRecord(T_VALUE, new Uint8Array(0), children);
}

function attributeDictionaryRecord(name: string, entries: VffAttributeDict): VffRecord {
  const pairs: VffRecord[] = [];
  for (const [key, val] of Object.entries(entries)) {
    pairs.push(record(T_ATTR_KEY, encodeStringChecked(String(key), 'attribute key')));
    pairs.push(attributeValueRecord(val, 0));
  }
  return new VffRecord(T_ATTR_DICT, new Uint8Array(0), [
    record(T_ATTR_EMPTY, new Uint8Array(0)),
    record(T_ATTR_NAME, encodeStringChecked(name, 'attribute dictionary name')),
    new VffRecord(T_ATTR_ENTRIES, new Uint8Array(0), pairs),
    record(T_ATTR_TRAILER, u32(0)),
  ]);
}

function attributeContainerRecord(
  attributeDicts?: VffAttributeEntryList | null,
  uv?: VffRecord | null
): VffRecord | null {
  const dicts = attributeDicts ?? [];
  if (uv == null && dicts.length === 0) return null;
  const children: VffRecord[] = dicts.map(([name, entries]) => attributeDictionaryRecord(name, entries));
  if (uv != null) {
    children.push(uv);
  }
  return new VffRecord(0x05dd, new Uint8Array(0), [
    new VffRecord(T_ATTR_LIST, new Uint8Array(0), [
      new VffRecord(T_ATTR_SET, new Uint8Array(0), children),
    ]),
  ]);
}

// -- Material XML & archive folder naming --

function xmlNumber(value: number): string {
  const text = value.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
  return text || '0';
}

function pbrBlock(xScale: number, yScale: number): string {
  return (
    `    <mat:pbrMR xScale="${xmlNumber(xScale)}" yScale="${xmlNumber(yScale)}">\n` +
    '      <mat:enable_metalness>0</mat:enable_metalness>\n' +
    '      <mat:enable_roughness>0</mat:enable_roughness>\n' +
    '      <mat:enable_normal>0</mat:enable_normal>\n' +
    '      <mat:enable_occlusion>0</mat:enable_occlusion>\n' +
    '      <mat:metallicFactor>1</mat:metallicFactor>\n' +
    '      <mat:roughnessFactor>1</mat:roughnessFactor>\n' +
    '      <mat:normalMapStyle>1</mat:normalMapStyle>\n' +
    '      <mat:normalScale>1</mat:normalScale>\n' +
    '      <mat:occlusionStrength>1</mat:occlusionStrength>\n' +
    '      <mat:baseColorFactor>4294967295</mat:baseColorFactor>\n' +
    '    </mat:pbrMR>\n'
  );
}

export function validateXmlName(name: string, kind: string): void {
  for (let i = 0; i < name.length; i++) {
    const code = name.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= name.length || name.charCodeAt(i + 1) < 0xdc00 || name.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError(`${kind} name contains a character XML cannot hold: unpaired surrogate`);
      }
      i++;
      continue;
    }
    if (code >= 0xdc00 && code <= 0xdfff) {
      throw new SkpWriteError(`${kind} name contains a character XML cannot hold: unpaired surrogate`);
    }
    const ch = name[i];
    if (
      (code < 0x20 && ch !== '\t' && ch !== '\n' && ch !== '\r') ||
      code === 0xfffe ||
      code === 0xffff
    ) {
      throw new SkpWriteError(`${kind} name contains a character XML cannot hold: ${JSON.stringify(ch)}`);
    }
  }
}

function packedAverage(rgb: readonly [number, number, number]): number {
  const [red, green, blue] = rgb;
  return (((0xff << 24) | ((blue & 0xff) << 16) | ((green & 0xff) << 8) | (red & 0xff)) >>> 0);
}

export interface MaterialXmlTextureSpec {
  width: number;
  height: number;
  filename: string;
  basename: string;
}

function xmlDouble(value: number): string {
  const num = Number(value);
  if (num === 0) return '0';
  const sign = num < 0 ? '-' : '';
  const text = String(Math.abs(num));
  let mant = text;
  let exp10 = 0;
  const eIdx = text.indexOf('e');
  if (eIdx >= 0) {
    mant = text.slice(0, eIdx);
    exp10 = parseInt(text.slice(eIdx + 1), 10);
  }
  const dotIdx = mant.indexOf('.');
  let digits: string;
  if (dotIdx >= 0) {
    digits = mant.slice(0, dotIdx) + mant.slice(dotIdx + 1);
    exp10 += dotIdx - 1;
  } else {
    digits = mant;
    exp10 += mant.length - 1;
  }
  let leading = 0;
  while (leading < digits.length && digits[leading] === '0') leading++;
  digits = digits.slice(leading).replace(/0+$/, '');
  exp10 -= leading;
  if (!digits) return '0';
  if (exp10 >= -4 && exp10 < 16) {
    if (exp10 < 0) return `${sign}0.${'0'.repeat(-exp10 - 1)}${digits}`;
    const pos = exp10 + 1;
    if (pos >= digits.length) return `${sign}${digits}${'0'.repeat(pos - digits.length)}`;
    return `${sign}${digits.slice(0, pos)}.${digits.slice(pos)}`;
  }
  const eSign = exp10 >= 0 ? '+' : '-';
  const eAbs = Math.abs(exp10);
  if (digits.length === 1) return `${sign}${digits}e${eSign}${eAbs}`;
  return `${sign}${digits[0]}.${digits.slice(1)}e${eSign}${eAbs}`;
}

function xmlCdata(value: string): string {
  return `<![CDATA[${value.replace(/\]\]>/g, ']]]]><![CDATA[>')}]]>`;
}

function xmlAttrValueLine(
  value: unknown,
  tag: string,
  keyAttr: string,
  indent: string,
  depth = 0
): string {
  if (depth > 64) {
    throw new SkpWriteError('attribute array nesting exceeds maximum depth');
  }
  if (value === null) {
    return `${indent}<${tag}${keyAttr} type="0"/>\n`;
  }
  if (typeof value === 'boolean') {
    return `${indent}<${tag}${keyAttr} type="7">${value ? 1 : 0}</${tag}>\n`;
  }
  if (typeof value === 'string') {
    validateXmlName(value, 'attribute string');
    return `${indent}<${tag}${keyAttr} type="10">${xmlCdata(value)}</${tag}>\n`;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new SkpWriteError('attribute Float values must be finite');
    }
    if (Number.isInteger(value) && value >= -(2 ** 31) && value < 2 ** 31) {
      return `${indent}<${tag}${keyAttr} type="4">${value === 0 ? 0 : value}</${tag}>\n`;
    }
    return `${indent}<${tag}${keyAttr} type="6">${xmlDouble(value)}</${tag}>\n`;
  }
  if (isTypedAttributeValue(value)) {
    switch (value.kind) {
      case 'null':
        return `${indent}<${tag}${keyAttr} type="0"/>\n`;
      case 'bool':
        return `${indent}<${tag}${keyAttr} type="7">${value.value ? 1 : 0}</${tag}>\n`;
      case 'int32':
        if (!Number.isInteger(value.value) || value.value < -(2 ** 31) || value.value >= 2 ** 31) {
          throw new SkpWriteError('attribute integers must fit a signed 32-bit value');
        }
        return `${indent}<${tag}${keyAttr} type="4">${value.value === 0 ? 0 : value.value}</${tag}>\n`;
      case 'double':
        if (!Number.isFinite(value.value)) {
          throw new SkpWriteError('attribute Float values must be finite');
        }
        return `${indent}<${tag}${keyAttr} type="6">${xmlDouble(value.value)}</${tag}>\n`;
      case 'time':
        if (!Number.isInteger(value.value) || value.value < 0 || value.value >= 2 ** 32) {
          throw new SkpWriteError('Timestamp must be in [0, 2**32)');
        }
        return `${indent}<${tag}${keyAttr} type="9">${value.value}</${tag}>\n`;
      case 'length':
        if (!Number.isFinite(value.value)) {
          throw new SkpWriteError('attribute Length values must be finite');
        }
        return `${indent}<${tag}${keyAttr} type="12">${xmlDouble(value.value)}</${tag}>\n`;
      case 'string':
        validateXmlName(value.value, 'attribute string');
        return `${indent}<${tag}${keyAttr} type="10">${xmlCdata(value.value)}</${tag}>\n`;
      case 'point3d': {
        const coords = value.value.map(Number);
        if (coords.length !== 3 || !coords.every(Number.isFinite)) {
          throw new SkpWriteError('attribute Point3d values must be finite');
        }
        return (
          `${indent}<${tag}${keyAttr} type="17">\n` +
          `${indent}  <point x="${xmlDouble(coords[0])}" y="${xmlDouble(coords[1])}" z="${xmlDouble(coords[2])}"/>\n` +
          `${indent}</${tag}>\n`
        );
      }
      case 'vector3d': {
        const coords = value.value.map(Number);
        if (coords.length !== 3 || !coords.every(Number.isFinite)) {
          throw new SkpWriteError('attribute Vector3d values must be finite');
        }
        return (
          `${indent}<${tag}${keyAttr} type="18">\n` +
          `${indent}  <vector x="${xmlDouble(coords[0])}" y="${xmlDouble(coords[1])}" z="${xmlDouble(coords[2])}"/>\n` +
          `${indent}</${tag}>\n`
        );
      }
      case 'array': {
        const items = value.items as readonly unknown[];
        if (items.length === 0) {
          return `${indent}<${tag}${keyAttr} type="11" count="0"/>\n`;
        }
        let out = `${indent}<${tag}${keyAttr} type="11" count="${items.length}">\n`;
        for (const el of items) {
          out += xmlAttrValueLine(el, 'value', '', `${indent}  `, depth + 1);
        }
        out += `${indent}</${tag}>\n`;
        return out;
      }
      default:
        throw new SkpWriteError(`unsupported attribute value type: ${value.kind}`);
    }
  }
  if (Array.isArray(value)) {
    if (value.length === 0) {
      return `${indent}<${tag}${keyAttr} type="11" count="0"/>\n`;
    }
    let out = `${indent}<${tag}${keyAttr} type="11" count="${value.length}">\n`;
    for (const el of value) {
      out += xmlAttrValueLine(el, 'value', '', `${indent}  `, depth + 1);
    }
    out += `${indent}</${tag}>\n`;
    return out;
  }
  throw new SkpWriteError(`unsupported attribute value type: ${typeof value}`);
}

function materialAttributeDictionariesXml(attributeDicts?: VffAttributeEntryList): string {
  const dicts = attributeDicts ?? [];
  if (dicts.length === 0) return '';
  let out = `    <n0:AttributeDictionaries count="${dicts.length}">\n`;
  for (const [dictName, entries] of dicts) {
    validateXmlName(dictName, 'attribute dictionary');
    const pairs = Object.entries(entries);
    if (pairs.length === 0) {
      out += `      <n0:AttributeDictionary name="${escapeXmlAttr(dictName)}" count="0"/>\n`;
      continue;
    }
    out += `      <n0:AttributeDictionary name="${escapeXmlAttr(dictName)}" count="${pairs.length}">\n`;
    for (const [key, val] of pairs) {
      const keyStr = String(key);
      validateXmlName(keyStr, 'attribute key');
      out += xmlAttrValueLine(val, 'n0:Attribute', ` key="${escapeXmlAttr(keyStr)}"`, '        ', 0);
    }
    out += '      </n0:AttributeDictionary>\n';
  }
  out += '    </n0:AttributeDictionaries>\n';
  return out;
}

export function materialXml(
  name: string,
  rgb: readonly [number, number, number] = [255, 255, 255],
  options: {
    layerColor?: boolean;
    opacity?: number;
    texture?: MaterialXmlTextureSpec | null;
    attributeDicts?: VffAttributeEntryList;
  } = {}
): Uint8Array {
  validateXmlName(name, 'material');
  const red = Math.max(0, Math.min(255, Math.trunc(rgb[0])));
  const green = Math.max(0, Math.min(255, Math.trunc(rgb[1])));
  const blue = Math.max(0, Math.min(255, Math.trunc(rgb[2])));
  const promo = options.layerColor ? '0' : '2';
  const clampedOpacity = Math.min(Math.max(Number(options.opacity ?? 1.0), 0.0), 1.0);
  const [transAttr, useTrans] =
    clampedOpacity >= 1.0 ? ['0.5', '0'] : [xmlNumber(1.0 - clampedOpacity), '1'];

  let typeAttr: string;
  let hasTexture: string;
  let block: string;
  if (!options.texture) {
    typeAttr = '0';
    hasTexture = '0';
    block = pbrBlock(1.0, 1.0);
  } else {
    const width = Number(options.texture.width);
    const height = Number(options.texture.height);
    const filename = String(options.texture.filename);
    const basename = String(options.texture.basename);
    validateXmlName(filename, 'texture file');
    validateXmlName(basename, 'texture file');
    const packed = packedAverage([red, green, blue]);
    typeAttr = '1';
    hasTexture = '1';
    block =
      `    <mat:texture textureFilename="${escapeXmlAttr(filename)}" ` +
      `xScale="${xmlNumber(width)}" yScale="${xmlNumber(height)}" ` +
      `avgColor="${packed}">\n` +
      '      <mat:images>\n' +
      `        <mat:image id="1" path="./${escapeXmlAttr(basename)}" ` +
      `file_name="${escapeXmlAttr(basename)}"/>\n` +
      '      </mat:images>\n' +
      '    </mat:texture>\n' +
      pbrBlock(width, height);
  }

  const attrsBlock = materialAttributeDictionariesXml(options.attributeDicts);
  const typesNs = attrsBlock ? ' xmlns:n0="http://sketchup.google.com/schemas/1.0/types"' : '';

  const text =
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>\n' +
    '<materialDocument xmlns="http://sketchup.google.com/schemas/sketchup/1.0/material" ' +
    'xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">\n' +
    `  <mat:material name="${escapeXmlAttr(name)}" type="${typeAttr}" workflow="0" ` +
    `colorRed="${red}" colorGreen="${green}" colorBlue="${blue}" ` +
    `colorizeType="0" trans="${transAttr}" useTrans="${useTrans}" ` +
    `pbrPromoState="${promo}" hasTexture="${hasTexture}"${typesNs}>\n` +
    block +
    attrsBlock +
    '  </mat:material>\n' +
    '</materialDocument>\n';
  return utf8Encode(text);
}

const FOLDER_MAX_LENGTH = 80;
const FOLDER_UNSAFE_CHARS = '*<>:|?/\\"\t\n\r';

export function sanitizeFolder(name: string): string {
  const chars = Array.from(name);
  const mapped = chars.map((ch) => (FOLDER_UNSAFE_CHARS.includes(ch) ? '_' : ch)).join('');
  return mapped || '_';
}

function truncateFolder(folder: string): string {
  let chars = Array.from(folder);
  while (chars.length > FOLDER_MAX_LENGTH) {
    chars = chars.slice(0, Math.floor((2 * chars.length) / 3));
    if (chars.length === FOLDER_MAX_LENGTH) {
      chars = chars.slice(0, Math.floor((2 * chars.length) / 3));
    }
  }
  return chars.join('') || '_';
}

function materialFolderFor(name: string, taken: ReadonlySet<string>): string {
  const base = truncateFolder(sanitizeFolder(name));
  if (!taken.has(base.toLowerCase())) {
    return base;
  }
  const stripped = name.replace(/^[A-Za-z]:/, '');
  const fallback = truncateFolder(sanitizeFolder(stripped));
  let counter = 1;
  while (taken.has(`${fallback}_${counter}`.toLowerCase())) {
    counter += 1;
  }
  return `${fallback}_${counter}`;
}

function isBlankDocumentVff(val: unknown): val is BlankDocumentVff {
  return (
    typeof val === 'object' &&
    val !== null &&
    !(val instanceof Uint8Array) &&
    'modelDat' in val &&
    'metaDat' in val &&
    'entries' in val
  );
}

// -- Template --

export class Template {
  options: VffTemplateInternalOptions;
  private guidCounter = 0;

  header!: Uint8Array;
  headerOffset!: number;
  entries!: ZipEntry[];
  private byName = new Map<string, ZipEntry>();
  document!: VffRecord;
  sections = new Map<number, VffRecord>();
  nextId!: number;

  layers = new Map<string, number>();
  layerIds = new Map<number, string>();
  private layerNames = new Map<string, string>();

  materials = new Map<string, number>();
  materialIds = new Map<number, string>();
  private materialNames = new Map<string, string>();
  textureSizes = new Map<number, [number, number]>();
  materialFolders: string[] = [];
  private materialFolderKeys = new Set<string>();

  defaultLayerId: number | null = null;
  private defaultLayerColor: [number, number, number] = [
    DEFAULT_VFF_NEW_LAYER_COLOR_RGB[0],
    DEFAULT_VFF_NEW_LAYER_COLOR_RGB[1],
    DEFAULT_VFF_NEW_LAYER_COLOR_RGB[2],
  ];
  private thumbnailPng: Uint8Array | null = null;
  fontId: number | null = null;
  styleId: number | null = null;
  scenes: VffSceneState[] = [];
  camera: VffCameraState | null = null;
  definitions: ExistingDefinitionInfo[] = [];
  newEntries: ZipEntry[] = [];
  private entryNames = new Set<string>();

  constructor(source: Uint8Array | BlankDocumentVff, options?: VffTemplateInternalOptions) {
    this.options = { ...(options ?? {}) };
    if (isBlankDocumentVff(source)) {
      this.initFromBlankDocument(source);
      return;
    }
    const zipOffset = findSubarray(source, ZIP_LOCAL);
    if (zipOffset < 0) {
      throw new Error('not a VFF file: no embedded ZIP archive');
    }
    const hOffset = headerOffset(source);
    this.header = source.slice(0, zipOffset);
    this.entries = entriesOf(source);
    for (const entry of this.entries) {
      this.byName.set(entry.name, entry);
    }
    const modelEntry = this.byName.get('model.dat');
    if (!modelEntry) {
      throw new Error('template has no model.dat');
    }
    const top = parseRecords(modelEntry.data, MODEL_CONTAINERS);
    if (top.length !== 1 || top[0].tag !== T_DOCUMENT) {
      throw new Error('template model.dat is not a single 0x01f4 document');
    }
    this.document = top[0];
    for (const child of this.document.children ?? []) {
      if (!this.sections.has(child.tag)) {
        this.sections.set(child.tag, child);
      }
    }
    for (const required of [T_NEXT_ID, T_ENTITIES, T_MATERIALS, T_LAYERS, T_DEFINITIONS]) {
      if (!this.sections.has(required)) {
        throw new Error(
          `template is missing the 0x${required.toString(16).padStart(4, '0')} section this writer edits`
        );
      }
    }
    this.headerOffset = hOffset;
    this.nextId = this.readNextId();
    for (const entry of this.entries) {
      if (entry.name.startsWith('materials/') && entry.name.endsWith('/material.xml')) {
        const folder = entry.name.split('/')[1];
        this.materialFolders.push(folder);
        this.materialFolderKeys.add(folder.toLowerCase());
      }
    }
    this.readLayers();
    this.readMaterials();
    const firstLayer = this.layers.values().next();
    this.defaultLayerId = firstLayer.done ? null : firstLayer.value;
    this.fontId = this.readFontId();
    this.styleId = this.readStyleId();
    this.definitions = this.readDefinitions();
    this.entryNames = new Set(this.byName.keys());
  }

  private initFromBlankDocument(doc: BlankDocumentVff): void {
    this.header = doc.header.slice();
    this.headerOffset = doc.headerVffOffset;
    this.entries = [...doc.entries];
    for (const entry of this.entries) {
      this.byName.set(entry.name, entry);
    }
    const top = parseRecords(doc.modelDat, MODEL_CONTAINERS);
    this.document = top[0];
    for (const child of this.document.children ?? []) {
      if (!this.sections.has(child.tag)) {
        this.sections.set(child.tag, child);
      }
    }
    this.nextId = doc.initialNextId;
    this.layers.set(doc.defaultLayerName, doc.defaultLayerId);
    this.layerIds.set(doc.defaultLayerId, doc.defaultLayerName);
    this.layerNames.set(doc.defaultLayerName.toLowerCase(), doc.defaultLayerName);
    this.materialFolders = [doc.defaultLayerMaterialFolder];
    this.materialFolderKeys = new Set([doc.defaultLayerMaterialFolder.toLowerCase()]);
    this.defaultLayerId = doc.defaultLayerId;
    this.defaultLayerColor = [
      doc.defaultNewLayerRgb[0],
      doc.defaultNewLayerRgb[1],
      doc.defaultNewLayerRgb[2],
    ];
    this.thumbnailPng = doc.thumbnailPng;
    this.fontId = doc.defaultFontId;
    this.styleId = doc.defaultStyleId;
    this.entryNames = new Set(this.byName.keys());
  }

  static fromBlankDocument(doc: BlankDocumentVff, options?: VffTemplateInternalOptions): Template {
    return new Template(doc, options);
  }

  guidBytes(): Uint8Array {
    const seed = this.options.guidSeed;
    if (seed === undefined) {
      const bytes = new Uint8Array(16);
      if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
        crypto.getRandomValues(bytes);
      } else {
        for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
      }
      // RFC 4122 v4 in Windows bytes_le order:
      bytes[7] = (bytes[7] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      return bytes;
    }
    let state = ((Math.trunc(seed) >>> 0) ^ (Math.imul(this.guidCounter, 0x9e3779b9) >>> 0)) >>> 0;
    this.guidCounter += 1;
    const out = new Uint8Array(16);
    const view = new DataView(out.buffer);
    for (let i = 0; i < 4; i++) {
      state = (state ^ ((state << 13) >>> 0)) >>> 0;
      state = (state ^ (state >>> 17)) >>> 0;
      state = (state ^ ((state << 5) >>> 0)) >>> 0;
      view.setUint32(i * 4, state >>> 0, true);
    }
    return out;
  }

  modelGuidBytes(): Uint8Array {
    const supplied = this.options.modelGuid;
    if (supplied !== undefined) {
      if (typeof supplied === 'string') {
        const hex = supplied.replace(/-/g, '');
        if (hex.length !== 32 || !/^[0-9a-fA-F]{32}$/.test(hex)) {
          throw new Error('invalid modelGuid hex string');
        }
        const out = new Uint8Array(16);
        for (let i = 0; i < 16; i++) {
          out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
        }
        return out;
      }
      return supplied.slice();
    }
    return this.guidBytes();
  }

  saveTime(): number {
    return this.options.saveTime !== undefined
      ? Math.trunc(this.options.saveTime)
      : Math.floor(Date.now() / 1000);
  }

  definitionTime(): number {
    return this.options.definitionTime !== undefined
      ? Math.trunc(this.options.definitionTime)
      : Math.floor(Date.now() / 1000);
  }

  private readDefinitions(): ExistingDefinitionInfo[] {
    const section = this.sections.get(T_DEFINITIONS);
    if (!section) return [];
    const wrapper = section.child(T_DEFINITION_SECTION);
    const listing = wrapper?.child(T_DEFINITION_LIST) ?? null;
    if (!listing || listing.children === null) return [];
    const out: ExistingDefinitionInfo[] = [];
    for (const def of listing.children) {
      if (def.tag !== T_DEFINITION) continue;
      let parts: VffRecord[];
      try {
        parts = parseRecords(def.payload, [T_DEFINITION_CONTAINER, T_DRAWING, T_ENTITY_BASE]);
      } catch {
        continue;
      }
      const container = parts.find((p) => p.tag === T_DEFINITION_CONTAINER) ?? null;
      const drawing = container && container.children !== null ? container.child(T_DRAWING) : null;
      const id = drawing ? findEntityId(drawing) : null;
      const nameNode = parts.find((p) => p.tag === T_DEFINITION_NAME) ?? null;
      const kindNode = parts.find((p) => p.tag === T_DEFINITION_KIND) ?? null;
      const boundsNode = container && container.children !== null ? container.child(T_BOUNDS) : null;
      let bounds: number[] | null = null;
      if (boundsNode && boundsNode.payload.length === 48) {
        const bv = new DataView(
          boundsNode.payload.buffer,
          boundsNode.payload.byteOffset,
          boundsNode.payload.byteLength
        );
        bounds = [];
        for (let i = 0; i < 6; i++) bounds.push(bv.getFloat64(i * 8, true));
      }
      out.push({
        id,
        name: nameNode ? utf8Decode(nameNode.payload) : '',
        isGroup: kindNode !== null && readVarint(kindNode.payload) === 1,
        bounds,
      });
    }
    return out;
  }

  allocId(): number {
    const value = this.nextId;
    this.nextId += 1;
    return value;
  }

  private readNextId(): number {
    const section = this.sections.get(T_NEXT_ID)!;
    const wrapper = section.child(0x03e8);
    if (!wrapper) throw new Error('template has no next-id record');
    const value = wrapper.child(0x03e9);
    if (!value) throw new Error('template has an empty next-id record');
    return readVarint(value.payload);
  }

  private materialList(): VffRecord {
    const section = this.sections.get(T_MATERIALS)!;
    const wrapper = section.child(T_MATERIAL_SECTION);
    if (!wrapper || wrapper.children === null) {
      throw new Error('template materials section is malformed');
    }
    let entries = wrapper.child(T_MATERIAL_LIST);
    if (!entries) {
      entries = new VffRecord(T_MATERIAL_LIST, new Uint8Array(0), []);
      wrapper.children.push(entries);
    }
    if (entries.children === null) {
      entries.children = [];
    }
    return entries;
  }

  private layerList(): VffRecord {
    const section = this.sections.get(T_LAYERS)!;
    const wrapper = section.child(T_LAYER_SECTION);
    if (!wrapper || wrapper.children === null) {
      throw new Error('template layers section is malformed');
    }
    let entries = wrapper.child(T_LAYER_LIST);
    if (!entries) {
      entries = new VffRecord(T_LAYER_LIST, new Uint8Array(0), []);
      wrapper.children.push(entries);
    }
    if (entries.children === null) {
      entries.children = [];
    }
    return entries;
  }

  private definitionList(): VffRecord {
    const section = this.sections.get(T_DEFINITIONS)!;
    const wrapper = section.child(T_DEFINITION_SECTION);
    if (!wrapper || wrapper.children === null) {
      throw new Error('template definitions section is malformed');
    }
    let entries = wrapper.child(T_DEFINITION_LIST);
    if (!entries) {
      entries = new VffRecord(T_DEFINITION_LIST, new Uint8Array(0), []);
      wrapper.children.push(entries);
    }
    if (entries.children === null) {
      entries.children = [];
    }
    return entries;
  }

  private readLayers(): void {
    for (const layer of this.layerList().children ?? []) {
      if (layer.tag !== T_LAYER) continue;
      const id = findEntityId(layer);
      const nameNode = layer.child(T_LAYER_NAME);
      if (id === null || nameNode === null) continue;
      const name = utf8Decode(nameNode.payload);
      if (!this.layers.has(name)) {
        this.layers.set(name, id);
      }
      this.layerIds.set(id, name);
      if (!this.layerNames.has(name.toLowerCase())) {
        this.layerNames.set(name.toLowerCase(), name);
      }
    }
  }

  private materialXmlName(folder: string): string {
    const entry = this.byName.get(`materials/${folder}/material.xml`);
    if (!entry) return folder;
    try {
      const xmlText = utf8Decode(entry.data, true);
      const parsed = parseMaterialXml(xmlText);
      if (parsed && parsed.name && parsed.name !== 'unknown') {
        return parsed.name;
      }
    } catch {
      // Fall back to folder name on malformed XML.
    }
    return folder;
  }

  private readMaterials(): void {
    for (const mat of this.materialList().children ?? []) {
      if (mat.tag !== T_MATERIAL) continue;
      const id = findEntityId(mat);
      const folderNode = mat.child(T_MATERIAL_NAME);
      if (id === null || folderNode === null) continue;
      const folder = utf8Decode(folderNode.payload);
      const name = this.materialXmlName(folder);
      this.materialIds.set(id, name);
      this.materials.set(name, id);
      if (!this.materialNames.has(name.toLowerCase())) {
        this.materialNames.set(name.toLowerCase(), name);
      }
    }
  }

  private uniqueMaterialName(name: string): string {
    if (this.materials.has(name)) return name;
    if (this.materialNames.has(name.toLowerCase())) {
      let counter = 1;
      while (this.materialNames.has(`${name}${counter}`.toLowerCase())) {
        counter += 1;
      }
      return `${name}${counter}`;
    }
    return name;
  }

  addMaterial(
    name: string,
    rgb: readonly [number, number, number],
    opacity = 1.0,
    attributeDicts: VffAttributeEntryList = []
  ): number {
    validateXmlName(name, 'material');
    const existing = this.materials.get(name);
    if (existing !== undefined) return existing;
    const uniqueName = this.uniqueMaterialName(name);
    const xml = materialXml(uniqueName, rgb, { opacity, attributeDicts });
    const folder = materialFolderFor(uniqueName, this.materialFolderKeys);
    const id = this.allocId();
    this.materialList().children!.push(materialRecord(id, folder, 0));
    this.materialIds.set(id, uniqueName);
    this.materialFolders.push(folder);
    this.materialFolderKeys.add(folder.toLowerCase());
    this.materials.set(uniqueName, id);
    this.materialNames.set(uniqueName.toLowerCase(), uniqueName);
    this.addEntry(`materials/${folder}/material.xml`, xml);
    return id;
  }

  addTextureMaterial(
    name: string,
    image: Uint8Array,
    imageName: string,
    width: number,
    height: number,
    opacity: number,
    averageRgb: readonly [number, number, number],
    textureFilename: string,
    attributeDicts: VffAttributeEntryList = []
  ): number {
    validateXmlName(name, 'material');
    const existing = this.materials.get(name);
    if (existing !== undefined) return existing;
    if (width <= 0 || height <= 0) {
      throw new SkpWriteError("a texture's applied size must be positive");
    }
    const uniqueName = this.uniqueMaterialName(name);
    const xml = materialXml(uniqueName, averageRgb, {
      opacity,
      texture: {
        width: Number(width),
        height: Number(height),
        filename: textureFilename,
        basename: imageName,
      },
      attributeDicts,
    });
    const folder = materialFolderFor(uniqueName, this.materialFolderKeys);
    const id = this.allocId();
    this.materialList().children!.push(materialRecord(id, folder, 0));
    this.materialIds.set(id, uniqueName);
    this.materialFolders.push(folder);
    this.materialFolderKeys.add(folder.toLowerCase());
    this.materials.set(uniqueName, id);
    this.materialNames.set(uniqueName.toLowerCase(), uniqueName);
    this.textureSizes.set(id, [Number(width), Number(height)]);
    this.addEntry(`materials/${folder}/${imageName}`, image, 0x0000);
    this.addEntry(`materials/${folder}/material.xml`, xml);
    return id;
  }

  addLayer(
    name: string,
    color?: readonly [number, number, number] | null,
    hidden = false,
    attributeDicts: VffAttributeEntryList = []
  ): number {
    validateXmlName(name, 'tag');
    const exact = this.layers.get(name);
    if (exact !== undefined) return exact;
    const ciCanonical = this.layerNames.get(name.toLowerCase());
    if (ciCanonical !== undefined) {
      return this.layers.get(ciCanonical)!;
    }
    const attrRec = attributeContainerRecord(attributeDicts);
    const colour = color ?? this.defaultLayerColor;
    const xml = materialXml(`Layer_${name}`, colour, { layerColor: true });
    const id = this.allocId();
    const materialId = this.allocId();
    const folder = materialFolderFor(`Layer_${name}`, this.materialFolderKeys);
    this.materialFolders.push(folder);
    this.materialFolderKeys.add(folder.toLowerCase());
    const layer = new VffRecord(T_LAYER, new Uint8Array(0), [
      entityBase(id, attrRec),
      record(T_LAYER_NAME, utf8Encode(name)),
      record(T_LAYER_HIDDEN, u8(hidden ? 1 : 0)),
      new VffRecord(T_LAYER_MATERIAL, new Uint8Array(0), [materialRecord(materialId, folder, 1)]),
      record(T_LAYER_TAIL, u32(0)),
    ]);
    this.layerList().children!.push(layer);
    this.layers.set(name, id);
    this.layerIds.set(id, name);
    this.layerNames.set(name.toLowerCase(), name);
    this.addEntry(`materials/${folder}/material.xml`, xml);
    return id;
  }

  addDefinition(
    container: VffRecord,
    name: string,
    containerId: number,
    kind = 0,
    options: {
      guid?: Uint8Array | null;
      alwaysFacesCamera?: boolean;
      shadowsFaceSun?: boolean;
    } = {}
  ): number {
    const def = definitionRecord(
      container,
      name,
      options.guid ?? this.guidBytes(),
      this.definitionTime(),
      kind,
      Boolean(options.alwaysFacesCamera),
      Boolean(options.shadowsFaceSun)
    );
    this.definitionList().children!.push(def);
    return containerId;
  }

  private addEntry(name: string, data: Uint8Array, flag = 0x0006): void {
    if (this.entryNames.has(name)) {
      throw new Error(`archive entry already exists: ${name}`);
    }
    this.entryNames.add(name);
    this.newEntries.push(new ZipEntry(name, data, flag));
  }

  private metaBytes(): Uint8Array {
    const metaEntry = this.byName.get('meta/meta.dat');
    if (!metaEntry) {
      throw new Error('template has no meta/meta.dat');
    }
    const records = parseRecords(metaEntry.data, META_CONTAINERS);
    if (records.length !== 1 || records[0].tag !== T_META) {
      throw new Error('template meta.dat is not a single 0x0064 record');
    }
    const root = records[0];
    const guid = root.child(T_META_GUID);
    if (!guid) {
      throw new Error('template meta.dat has no model GUID');
    }
    guid.payload = this.modelGuidBytes();

    const history = root.child(T_META_HISTORY);
    if (history) {
      const wrappers = history.child(T_META_HISTORY_INNER);
      const entries = wrappers ? wrappers.child(T_META_HISTORY_ENTRY) : null;
      const items = entries ? entries.childrenWith(T_META_HISTORY_ITEM) : [];
      if (items.length > 0) {
        const stamp = items[items.length - 1].child(T_META_HISTORY_TIME);
        if (stamp) {
          stamp.payload = u32(this.saveTime() >>> 0);
        }
      }
    }
    return encodeRecords(records);
  }

  get rootContainer(): VffRecord {
    const section = this.sections.get(T_ENTITIES)!;
    const container = section.child(T_DEFINITION_CONTAINER);
    if (!container || container.children === null) {
      throw new Error('template model has no root entity container');
    }
    return container;
  }

  private readFontId(): number | null {
    const section = this.sections.get(0x01fd);
    if (!section) return null;
    let nodes: VffRecord[];
    try {
      nodes = parseRecords(section.payload, [0x4e20, 0x4e21, 0x5014, T_ENTITY_BASE]);
    } catch {
      return null;
    }
    for (const wrapper of nodes) {
      if (wrapper.tag !== 0x4e20 || wrapper.children === null) continue;
      for (const pool of wrapper.children) {
        if (pool.tag !== 0x4e21 || pool.children === null) continue;
        for (const font of pool.children) {
          if (font.tag === 0x5014) {
            const id = findEntityId(font);
            if (id !== null) return id;
          }
        }
      }
    }
    return null;
  }

  private readStyleId(): number | null {
    const section = this.sections.get(T_STYLES);
    if (!section) return null;
    let nodes: VffRecord[];
    try {
      nodes = parseRecords(section.payload, [0x6978, 0x6979, 0x6b6c, T_ENTITY_BASE]);
    } catch {
      return null;
    }
    for (const wrapper of nodes) {
      if (wrapper.tag !== 0x6978 || wrapper.children === null) continue;
      for (const pool of wrapper.children) {
        if (pool.tag !== 0x6979 || pool.children === null) continue;
        for (const style of pool.children) {
          if (style.tag === 0x6b6c) {
            return findEntityId(style);
          }
        }
      }
    }
    return null;
  }

  static orthogonalUp(up: readonly number[], direction: readonly number[]): [number, number, number] {
    const length = hypot3(direction[0], direction[1], direction[2]);
    if (!Number.isFinite(length)) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    if (length === 0) {
      throw new SkpWriteError('scene camera eye and target coincide');
    }
    const d = [direction[0] / length, direction[1] / length, direction[2] / length];
    const dot = sum3(up[0] * d[0], up[1] * d[1], up[2] * d[2]);
    const projected = [up[0] - dot * d[0], up[1] - dot * d[1], up[2] - dot * d[2]];
    const plen = hypot3(projected[0], projected[1], projected[2]);
    if (!Number.isFinite(plen)) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    if (plen < 1e-9) {
      throw new SkpWriteError('scene up vector is zero or parallel to the view direction');
    }
    return [projected[0] / plen, projected[1] / plen, projected[2] / plen];
  }

  static defaultUp(eye: readonly number[], target: readonly number[]): [number, number, number] {
    const direction = [target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]];
    const length = hypot3(direction[0], direction[1], direction[2]);
    if (!Number.isFinite(length) || length === 0) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    const d = [direction[0] / length, direction[1] / length, direction[2] / length];
    const up = Math.abs(d[2]) > 0.999 ? [0.0, 1.0, 0.0] : [0.0, 0.0, 1.0];
    return Template.orthogonalUp(up, direction);
  }

  addScene(
    name: string,
    eye: readonly number[],
    target: readonly number[],
    up: readonly number[] | null | undefined,
    options: {
      perspective: boolean;
      fov: number;
      orthoHeight: number;
      hiddenLayers: readonly number[];
    }
  ): void {
    if (!name) {
      throw new SkpWriteError('a scene needs a name');
    }
    if (this.scenes.some((s) => s.name === name)) {
      throw new SkpWriteError(`a scene named ${JSON.stringify(name)} already exists`);
    }
    if (!(options.fov > 0 && options.fov < 180)) {
      throw new SkpWriteError('scene field of view must be between 0 and 180 degrees');
    }
    if (options.orthoHeight <= 0) {
      throw new SkpWriteError('scene ortho_height must be positive');
    }
    for (const id of options.hiddenLayers) {
      if (!this.layerIds.has(id)) {
        throw new SkpWriteError(`unknown layer handle: ${id}`);
      }
    }
    const e: [number, number, number] = [Number(eye[0]), Number(eye[1]), Number(eye[2])];
    const t: [number, number, number] = [Number(target[0]), Number(target[1]), Number(target[2])];
    const direction = [t[0] - e[0], t[1] - e[1], t[2] - e[2]];
    if (direction[0] === 0 && direction[1] === 0 && direction[2] === 0) {
      throw new SkpWriteError('scene camera eye and target coincide');
    }
    const corrected =
      up == null
        ? Template.defaultUp(e, t)
        : Template.orthogonalUp([Number(up[0]), Number(up[1]), Number(up[2])], direction);
    const dedupHidden = Array.from(new Set(options.hiddenLayers));
    this.scenes.push({
      name,
      eye: e,
      target: t,
      up: corrected,
      perspective: Boolean(options.perspective),
      fov: Number(options.fov),
      orthoHeight: Number(options.orthoHeight),
      hiddenLayers: dedupHidden,
    });
  }

  setCamera(
    eye: readonly number[],
    target: readonly number[],
    up: readonly number[] | null | undefined,
    options: {
      perspective?: boolean;
      fov?: number;
      orthoHeight?: number;
    } = {}
  ): void {
    const e: [number, number, number] = [Number(eye[0]), Number(eye[1]), Number(eye[2])];
    const t: [number, number, number] = [Number(target[0]), Number(target[1]), Number(target[2])];
    const direction = [t[0] - e[0], t[1] - e[1], t[2] - e[2]];
    const corrected =
      up == null
        ? Template.defaultUp(e, t)
        : Template.orthogonalUp([Number(up[0]), Number(up[1]), Number(up[2])], direction);
    this.camera = {
      eye: e,
      target: t,
      up: corrected,
      perspective: Boolean(options.perspective ?? true),
      fov: Number(options.fov ?? 35.0),
      orthoHeight: Number(options.orthoHeight ?? 200.0),
    };
  }

  private cameraTemplate(): VffRecord {
    const section = this.sections.get(T_CAMERA_MODEL);
    if (!section) {
      throw new SkpWriteError('the template has no camera section');
    }
    let camera = section.child(T_CAMERA);
    if (!camera && section.payload.length > 0) {
      try {
        const nodes = parseRecords(section.payload, [T_CAMERA]);
        camera = nodes.find((n) => n.tag === T_CAMERA) ?? null;
      } catch {
        camera = null;
      }
    }
    if (!camera || camera.children === null) {
      throw new SkpWriteError('the template camera record is malformed');
    }
    return camera;
  }

  private cameraRecord(camera: VffCameraState): VffRecord {
    const tmpl = this.cameraTemplate();
    const replacements = new Map<number, Uint8Array>([
      [T_CAMERA_EYE, f64s(camera.eye)],
      [T_CAMERA_TARGET, f64s(camera.target)],
      [T_CAMERA_UP, f64s(camera.up)],
      [T_CAMERA_PERSPECTIVE, u8(camera.perspective ? 1 : 0)],
      [T_CAMERA_FOV, f64s([camera.fov])],
      [T_CAMERA_HEIGHT, f64s([camera.orthoHeight])],
    ]);
    const children = (tmpl.children ?? []).map((child) => {
      const repl = replacements.get(child.tag);
      return new VffRecord(child.tag, repl ?? child.payload);
    });
    return new VffRecord(T_CAMERA, new Uint8Array(0), children);
  }

  private buildPages(): VffRecord | null {
    if (this.scenes.length === 0) return null;
    const section = this.sections.get(T_PAGES_MODEL);
    if (!section) return null;
    if (section.children === null) {
      try {
        section.children = parseRecords(section.payload, [
          T_PAGE_LIST,
          T_PAGE_ITEMS,
          T_PAGE,
          T_PAGE_BASE,
        ]);
      } catch {
        section.children = [];
      }
      section.payload = new Uint8Array(0);
    }
    let listRecord = section.child(T_PAGE_LIST);
    if (!listRecord) {
      listRecord = new VffRecord(T_PAGE_LIST, new Uint8Array(0), [
        new VffRecord(T_PAGE_ITEMS, new Uint8Array(0), []),
      ]);
      section.children.push(listRecord);
    }
    if (listRecord.children === null) {
      listRecord.children = [];
    }
    let items = listRecord.child(T_PAGE_ITEMS);
    if (!items) {
      items = new VffRecord(T_PAGE_ITEMS, new Uint8Array(0), []);
      listRecord.children.push(items);
    }
    if (items.children === null) {
      items.children = [];
    }

    const pageIds: number[] = [];
    for (const existing of items.children) {
      const base = existing.child(T_PAGE_BASE);
      const id = base ? findEntityId(base) : null;
      if (id !== null) pageIds.push(id);
    }

    const stylePayload = this.styleId !== null ? varint(this.styleId) : new Uint8Array(0);
    const renderingPayload = this.sections.get(T_RENDERING)!.value();
    const shadowsPayload = this.sections.get(T_SHADOWS)!.value();
    const axesPayload = this.sections.get(T_AXES)!.value();

    for (const scene of this.scenes) {
      const pageId = this.allocId();
      const hiddenParts: Uint8Array[] = [];
      for (const layer of scene.hiddenLayers) {
        const v = varint(layer);
        const run = new Uint8Array(1 + v.length);
        run[0] = v.length;
        run.set(v, 1);
        hiddenParts.push(run);
      }
      const hiddenPayload = concatBytes(hiddenParts);

      const page = new VffRecord(T_PAGE, new Uint8Array(0), [
        new VffRecord(T_PAGE_BASE, new Uint8Array(0), [
          entityBase(pageId),
          record(T_PAGE_NAME, utf8Encode(scene.name)),
        ]),
        record(T_PAGE_PROPERTIES, u32(1 | 2 | 4 | 8 | 32)),
        new VffRecord(T_PAGE_CAMERA, new Uint8Array(0), [this.cameraRecord(scene)]),
        record(T_PAGE_FLAGS_EMPTY, new Uint8Array(0)),
        record(T_PAGE_STYLE, stylePayload),
        record(T_PAGE_RENDERING, renderingPayload),
        record(T_PAGE_SHADOWS, shadowsPayload),
        new VffRecord(T_PAGE_STYLE_FLAGS, new Uint8Array(0), [
          record(T_PAGE_ENV_IBL, u8(0)),
          record(T_PAGE_ENV_DRAW, u8(0)),
          record(T_PAGE_ENV_ROTATION, f32(0.0)),
          record(T_PAGE_ENV_REFLECTION, f32(1.0)),
          record(T_PAGE_ENV_SKY_EXPOSURE, f32(1.0)),
          record(T_PAGE_ENV_AO_ENABLE, u8(0)),
          record(T_PAGE_ENV_AO_DISTANCE, f32(0.0)),
          record(T_PAGE_ENV_AO_INTENSITY, f32(0.0)),
        ]),
        record(T_PAGE_AXES, axesPayload),
        record(T_PAGE_HIDDEN_LAYERS, hiddenPayload),
        record(T_PAGE_EMPTY_A, new Uint8Array(0)),
        record(T_PAGE_EMPTY_B, new Uint8Array(0)),
        record(T_PAGE_ANIMATION, u8(1)),
        record(T_PAGE_DISPLAY_NAME, utf8Encode(scene.name)),
        record(T_PAGE_TRANSITION, f64s([-1.0])),
        record(T_PAGE_DELAY, f64s([-1.0])),
        record(T_PAGE_THUMBNAIL_FLAG, u8(1)),
      ]);
      items.children.push(page);
      pageIds.push(pageId);
    }

    if (pageIds.length > 0) {
      const selected = listRecord.child(T_PAGE_SELECTED);
      if (!selected) {
        listRecord.children.push(record(T_PAGE_SELECTED, varint(pageIds[0])));
      } else {
        selected.payload = varint(pageIds[0]);
      }
    }
    return section;
  }

  private patchModelCamera(): void {
    const cam: VffCameraState = this.camera ?? {
      eye: [DEFAULT_VFF_CAMERA_EYE[0], DEFAULT_VFF_CAMERA_EYE[1], DEFAULT_VFF_CAMERA_EYE[2]],
      target: [
        DEFAULT_VFF_CAMERA_TARGET[0],
        DEFAULT_VFF_CAMERA_TARGET[1],
        DEFAULT_VFF_CAMERA_TARGET[2],
      ],
      up: [DEFAULT_VFF_CAMERA_UP[0], DEFAULT_VFF_CAMERA_UP[1], DEFAULT_VFF_CAMERA_UP[2]],
      perspective: DEFAULT_VFF_CAMERA_PERSPECTIVE,
      fov: DEFAULT_VFF_CAMERA_FOV,
      orthoHeight: DEFAULT_VFF_CAMERA_ORTHO_HEIGHT,
    };
    const section = this.sections.get(T_CAMERA_MODEL);
    if (!section) return;
    section.children = [this.cameraRecord(cam)];
    section.payload = new Uint8Array(0);
  }

  build(): Uint8Array {
    this.buildPages();
    if (this.camera !== null) {
      this.patchModelCamera();
    }
    const nextSection = this.sections.get(T_NEXT_ID)!;
    nextSection.children = [
      new VffRecord(0x03e8, new Uint8Array(0), [record(0x03e9, varint(this.nextId))]),
    ];
    const modelDat = this.document.encode();
    if (modelDat.length > 0xffffffff) {
      throw new Error('model.dat is too large to write');
    }
    const meta = this.metaBytes();

    const entries: ZipEntry[] = [];
    let thumbnails: ZipEntry[] = [];
    const materials: ZipEntry[] = [];
    const others: ZipEntry[] = [];
    for (const entry of this.entries) {
      if (entry.name === 'model.dat' || entry.name === 'meta/meta.dat') continue;
      if (entry.name === 'meta/model_thumbnail.png' || entry.name === 'meta/preview_thumbnail.png') {
        thumbnails.push(new ZipEntry(entry.name, entry.data, 0x0000));
      } else if (entry.name.startsWith('materials/')) {
        materials.push(entry);
      } else {
        others.push(entry);
      }
    }

    if (thumbnails.length < 2) {
      const fallbackPng = this.thumbnailPng ?? buildPlainPng();
      const existing = new Set(thumbnails.map((e) => e.name));
      for (const fallback of ['meta/model_thumbnail.png', 'meta/preview_thumbnail.png']) {
        if (!existing.has(fallback)) {
          thumbnails.push(new ZipEntry(fallback, fallbackPng, 0x0000));
        }
      }
    }
    thumbnails = [
      thumbnails.find((e) => e.name === 'meta/model_thumbnail.png')!,
      thumbnails.find((e) => e.name === 'meta/preview_thumbnail.png')!,
    ];

    entries.push(...thumbnails);
    entries.push(new ZipEntry('meta/meta.dat', meta, 0x0006));
    entries.push(...materials);
    entries.push(...this.newEntries);
    entries.push(...others);
    entries.push(new ZipEntry('model.dat', modelDat, 0x0006));
    return buildSkp(this.header, entries);
  }
}

// -- Entity containers --

function vertexMapKey(point: readonly [number, number, number]): string {
  return `${point[0] + 0}|${point[1] + 0}|${point[2] + 0}`;
}

function edgeMapKey(a: number, b: number): string {
  return a <= b ? `${a}_${b}` : `${b}_${a}`;
}

function boxCorners(bounds: readonly number[]): Array<[number, number, number]> {
  const [minX, minY, minZ, maxX, maxY, maxZ] = bounds;
  const out: Array<[number, number, number]> = [];
  for (const x of [minX, maxX]) {
    for (const y of [minY, maxY]) {
      for (const z of [minZ, maxZ]) {
        out.push([x, y, z]);
      }
    }
  }
  return out;
}

function transformPoint13(
  point: readonly [number, number, number],
  matrix13: readonly number[]
): [number, number, number] {
  const [x, y, z] = point;
  return [
    matrix13[0] * x + matrix13[1] * y + matrix13[2] * z + matrix13[9],
    matrix13[3] * x + matrix13[4] * y + matrix13[5] * z + matrix13[10],
    matrix13[6] * x + matrix13[7] * y + matrix13[8] * z + matrix13[11],
  ];
}

export class EntityEditor {
  readonly template: Template;
  readonly fresh: boolean;
  readonly container: VffRecord;
  readonly containerId: number | null;

  vertices = new Map<string, number>();
  edges = new Map<string, [number, number]>();
  order: number[] = [];
  bounds: number[] | null = null;
  activeSection: number | null = null;
  readonly pools = new Map<number, VffRecord>();
  private existingOrderList: number[];
  private existingOrderSet: Set<number>;

  constructor(
    template: Template,
    options: {
      container?: VffRecord | null;
      containerId?: number | null;
      attributes?: VffAttributeEntryList | null;
    } = {}
  ) {
    this.template = template;
    this.fresh = options.container == null;
    this.containerId = options.containerId ?? null;
    this.container =
      options.container ??
      EntityEditor.blankContainer(this.containerId, attributeContainerRecord(options.attributes));
    for (const child of this.container.children ?? []) {
      if (POOL_TAG_SET.has(child.tag) && child.children !== null) {
        this.pools.set(child.tag, child);
      }
    }
    this.existingOrderList = this.readOrder();
    this.existingOrderSet = new Set(this.existingOrderList);
  }

  private static blankContainer(containerId: number | null, attributes: VffRecord | null): VffRecord {
    return new VffRecord(T_DEFINITION_CONTAINER, new Uint8Array(0), [
      drawingRecord(containerId, null, null, 0x06, attributes),
      new VffRecord(T_EMPTY, new Uint8Array(0), []),
      emptyRelationships(),
      record(T_FLAGS_CONTAINER, u8(0)),
    ]);
  }

  private readOrder(): number[] {
    const order = this.container.child(T_ORDER);
    if (!order || order.children !== null) return [];
    try {
      return decodeIdList(order.payload);
    } catch {
      return [];
    }
  }

  private pool(tag: number): VffRecord {
    let p = this.pools.get(tag);
    if (!p) {
      p = new VffRecord(tag, new Uint8Array(0), []);
      this.pools.set(tag, p);
    }
    return p;
  }

  private extendBounds(point: readonly [number, number, number]): void {
    if (this.bounds === null) {
      this.bounds = [point[0], point[1], point[2], point[0], point[1], point[2]];
      return;
    }
    const b = this.bounds;
    if (point[0] < b[0]) b[0] = point[0];
    if (point[1] < b[1]) b[1] = point[1];
    if (point[2] < b[2]) b[2] = point[2];
    if (point[0] > b[3]) b[3] = point[0];
    if (point[1] > b[4]) b[4] = point[1];
    if (point[2] > b[5]) b[5] = point[2];
  }

  addVertex(point: readonly number[]): number {
    const coords: [number, number, number] = [Number(point[0]), Number(point[1]), Number(point[2])];
    const key = vertexMapKey(coords);
    const existing = this.vertices.get(key);
    if (existing !== undefined) return existing;
    const id = this.template.allocId();
    const vertex = new VffRecord(T_VERTEX, new Uint8Array(0), [
      entityBase(id),
      record(T_POINT, f64s(coords)),
    ]);
    this.pool(T_VERTICES).children!.push(vertex);
    this.vertices.set(key, id);
    this.extendBounds(coords);
    return id;
  }

  addEdge(
    start: number,
    end: number,
    layer?: number | null,
    options: { flags?: number; curve?: number | null } = {}
  ): [number, boolean] {
    const key = edgeMapKey(start, end);
    const existing = this.edges.get(key);
    if (existing !== undefined) {
      const [id, storedStart] = existing;
      return [id, storedStart === start];
    }
    const id = this.template.allocId();
    const children: VffRecord[] = [
      drawingRecord(id, null, layer ?? null, options.flags ?? 0x06),
      record(T_EDGE_START, varint(start)),
      record(T_EDGE_END, varint(end)),
    ];
    if (options.curve != null) {
      children.push(record(T_EDGE_CURVE, varint(options.curve)));
    }
    this.pool(T_EDGES).children!.push(new VffRecord(T_EDGE, new Uint8Array(0), children));
    this.edges.set(key, [id, start]);
    this.order.push(id);
    return [id, true];
  }

  private uvPlacement(
    pins: readonly VffUvPin[],
    material: number | null | undefined,
    normal: readonly number[]
  ): number[] {
    const size = material != null ? this.template.textureSizes.get(material) : undefined;
    const [tileWidth, tileHeight] = size ?? [1.0, 1.0];
    try {
      return uvMatrixFromPins(pins, normal, tileWidth, tileHeight);
    } catch (err) {
      throw new SkpWriteError((err as Error).message);
    }
  }

  private faceAttributeBlock(
    attributes: VffAttributeEntryList | null | undefined,
    frontUv: readonly VffUvPin[] | null | undefined,
    backUv: readonly VffUvPin[] | null | undefined,
    material: number | null | undefined,
    backMaterial: number | null | undefined,
    normal: readonly number[]
  ): VffRecord | null {
    let uvCoords: VffRecord | null = null;
    if (frontUv != null || backUv != null) {
      const frontMatrix = frontUv == null ? null : this.uvPlacement(frontUv, material, normal);
      const backMatrix = backUv == null ? null : this.uvPlacement(backUv, backMaterial, normal);
      uvCoords = uvAttribute(frontMatrix, backMatrix);
    }
    return attributeContainerRecord(attributes, uvCoords);
  }

  validateFaceAttributes(
    attributes: VffAttributeEntryList | null | undefined,
    frontUv: readonly VffUvPin[] | null | undefined,
    backUv: readonly VffUvPin[] | null | undefined,
    material: number | null | undefined,
    backMaterial: number | null | undefined,
    normal: readonly number[]
  ): void {
    this.faceAttributeBlock(attributes, frontUv, backUv, material, backMaterial, normal);
  }

  addFace(
    points: ReadonlyArray<readonly number[]>,
    options: {
      material?: number | null;
      layer?: number | null;
      backMaterial?: number | null;
      hidden?: boolean;
      holes?: ReadonlyArray<ReadonlyArray<readonly number[]>>;
      edgeFlags?: number;
      frontUv?: readonly VffUvPin[] | null;
      backUv?: readonly VffUvPin[] | null;
      attributes?: VffAttributeEntryList | null;
    } = {}
  ): number {
    const outer: Array<[number, number, number]> = points.map((p) => [
      Number(p[0]),
      Number(p[1]),
      Number(p[2]),
    ]);
    if (outer.length < 3) {
      throw new Error('a face needs at least three points');
    }
    const normal = unitNormal(newellNormal(outer));
    const planeD = -(
      normal[0] * outer[0][0] +
      normal[1] * outer[0][1] +
      normal[2] * outer[0][2]
    );
    const rings: Array<Array<[number, number, number]>> = [outer];
    for (const hole of options.holes ?? []) {
      let ring: Array<[number, number, number]> = hole.map((p) => [
        Number(p[0]),
        Number(p[1]),
        Number(p[2]),
      ]);
      if (ring.length < 3) {
        throw new Error('a hole needs at least three points');
      }
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i];
        const b = ring[(i + 1) % ring.length];
        if (a[0] === b[0] && a[1] === b[1] && a[2] === b[2]) {
          throw new Error('a face ring has a repeated adjacent point');
        }
      }
      const holeNormal = newellNormal(ring);
      if (
        holeNormal[0] * normal[0] + holeNormal[1] * normal[1] + holeNormal[2] * normal[2] >
        0
      ) {
        ring = [...ring].reverse();
      }
      rings.push(ring);
    }
    for (let i = 0; i < outer.length; i++) {
      const a = outer[i];
      const b = outer[(i + 1) % outer.length];
      if (a[0] === b[0] && a[1] === b[1] && a[2] === b[2]) {
        throw new Error('a face ring has a repeated adjacent point');
      }
    }

    const attributeBlock = this.faceAttributeBlock(
      options.attributes,
      options.frontUv,
      options.backUv,
      options.material,
      options.backMaterial,
      normal
    );

    const edgeFlags = options.edgeFlags ?? 0x06;
    const loops: VffRecord[] = [];
    for (const ring of rings) {
      const uses: VffRecord[] = [];
      for (let i = 0; i < ring.length; i++) {
        const start = this.addVertex(ring[i]);
        const end = this.addVertex(ring[(i + 1) % ring.length]);
        const [edgeId, forward] = this.addEdge(start, end, options.layer ?? null, {
          flags: edgeFlags,
        });
        uses.push(
          new VffRecord(T_EDGE_USE, new Uint8Array(0), [
            record(T_EDGE_USE_ID, varint(edgeId)),
            record(T_EDGE_USE_FORWARD, u8(forward ? 0 : 1)),
          ])
        );
      }
      loops.push(
        new VffRecord(T_LOOP, new Uint8Array(0), [
          new VffRecord(T_LOOP_EDGES, new Uint8Array(0), uses),
        ])
      );
    }

    const id = this.template.allocId();
    const flags = 0x06 | (options.hidden ? 0x01 : 0);
    const children: VffRecord[] = [
      drawingRecord(id, options.material ?? null, options.layer ?? null, flags, attributeBlock),
      record(T_PLANE, f64s([...normal, planeD])),
      new VffRecord(T_LOOPS, new Uint8Array(0), loops),
    ];
    if (options.backMaterial) {
      children.push(record(T_BACK_MATERIAL, varint(options.backMaterial)));
    }
    this.pool(T_FACES).children!.push(new VffRecord(T_FACE, new Uint8Array(0), children));
    this.order.push(id);
    return id;
  }

  addInstance(
    definitionContainerId: number,
    matrix13: readonly number[],
    options: {
      definitionBounds?: readonly number[] | null;
      name?: string;
      material?: number | null;
      layer?: number | null;
      hidden?: boolean;
      attributes?: VffAttributeEntryList | null;
    } = {}
  ): number {
    const attrRec = attributeContainerRecord(options.attributes);
    const nameBytes = encodeStringChecked(options.name ?? '', 'instance name');
    const id = this.template.allocId();
    const flags = 0x06 | (options.hidden ? 0x01 : 0);
    const instance = new VffRecord(T_INSTANCE, new Uint8Array(0), [
      drawingRecord(id, options.material ?? null, options.layer ?? null, flags, attrRec),
      record(T_INSTANCE_NAME, nameBytes),
      record(T_INSTANCE_TRANSFORM, f64s(matrix13)),
      record(T_INSTANCE_DEFINITION, varint(definitionContainerId)),
      record(T_INSTANCE_GUID, this.template.guidBytes()),
    ]);
    this.pool(T_COMPONENTS).children!.push(instance);
    this.order.push(id);
    if (options.definitionBounds != null) {
      for (const corner of boxCorners(options.definitionBounds)) {
        this.extendBounds(transformPoint13(corner, matrix13));
      }
    }
    return id;
  }

  addGroup(
    definitionContainerId: number,
    matrix13: readonly number[],
    options: {
      definitionBounds?: readonly number[] | null;
      name?: string;
      material?: number | null;
      layer?: number | null;
      hidden?: boolean;
      attributes?: VffAttributeEntryList | null;
    } = {}
  ): number {
    const attrRec = attributeContainerRecord(options.attributes);
    const nameBytes = encodeStringChecked(options.name ?? '', 'group name');
    const id = this.template.allocId();
    const flags = 0x06 | (options.hidden ? 0x01 : 0);
    const instance = new VffRecord(T_INSTANCE, new Uint8Array(0), [
      drawingRecord(id, options.material ?? null, options.layer ?? null, flags, attrRec),
      record(T_INSTANCE_NAME, nameBytes),
      record(T_INSTANCE_TRANSFORM, f64s(matrix13)),
      record(T_INSTANCE_DEFINITION, varint(definitionContainerId)),
      record(T_INSTANCE_GUID, this.template.guidBytes()),
    ]);
    this.pool(T_GROUPS).children!.push(new VffRecord(T_GROUP, new Uint8Array(0), [instance]));
    this.order.push(id);
    if (options.definitionBounds != null) {
      for (const corner of boxCorners(options.definitionBounds)) {
        this.extendBounds(transformPoint13(corner, matrix13));
      }
    }
    return id;
  }

  private fontIdOrThrow(): number {
    if (this.template.fontId === null) {
      throw new SkpWriteError('the template has no font record to reference');
    }
    return this.template.fontId;
  }

  private static connectionRecord(
    point?: readonly number[] | null,
    vertexId?: number | null
  ): VffRecord {
    if (vertexId == null) {
      if (point == null) {
        throw new Error('a free connection needs a point');
      }
      return new VffRecord(T_CONNECTION, new Uint8Array(0), [
        record(T_CONNECTION_TYPE, u32(1)),
        record(T_CONNECTION_POINT, f64s([Number(point[0]), Number(point[1]), Number(point[2])])),
        new VffRecord(T_CONNECTION_REF_A, new Uint8Array(0), [
          new VffRecord(T_CONNECTION_REF, new Uint8Array(0), [
            record(T_CONNECTION_PATH, new Uint8Array(0)),
          ]),
        ]),
        new VffRecord(T_CONNECTION_REF_B, new Uint8Array(0), [
          new VffRecord(T_CONNECTION_REF, new Uint8Array(0), [
            record(T_CONNECTION_PATH, new Uint8Array(0)),
          ]),
        ]),
      ]);
    }
    const ref = new VffRecord(T_CONNECTION_REF, new Uint8Array(0), [
      record(T_CONNECTION_VERTEX, varint(vertexId)),
      record(T_CONNECTION_PATH, new Uint8Array(0)),
    ]);
    return new VffRecord(T_CONNECTION, new Uint8Array(0), [
      record(T_CONNECTION_TYPE, u32(2)),
      record(T_CONNECTION_POINT, f64s([0.0, 0.0, 0.0])),
      new VffRecord(T_CONNECTION_REF_A, new Uint8Array(0), [ref]),
      new VffRecord(T_CONNECTION_REF_B, new Uint8Array(0), [
        new VffRecord(T_CONNECTION_REF, new Uint8Array(0), [
          record(T_CONNECTION_PATH, new Uint8Array(0)),
        ]),
      ]),
    ]);
  }

  addText(
    text: string,
    point: readonly number[],
    labelPoint: readonly number[],
    options: {
      leaderType?: number;
      arrowType?: number;
      screenPosition?: readonly [number, number] | null;
      displayLeader?: boolean;
      layer?: number | null;
      hidden?: boolean;
    } = {}
  ): number {
    const fontId = this.fontIdOrThrow();
    const textBytes = encodeStringChecked(text, 'addText');
    const id = this.template.allocId();
    const anchor = [Number(point[0]), Number(point[1]), Number(point[2])];
    const label = [Number(labelPoint[0]), Number(labelPoint[1]), Number(labelPoint[2])];
    const [sx, sy] = options.screenPosition ?? [0.0, 0.0];
    const item = new VffRecord(T_TEXT, new Uint8Array(0), [
      drawingRecord(id, null, options.layer ?? null, 0x06 | (options.hidden ? 0x01 : 0)),
      record(T_TEXT_STRING, textBytes),
      record(T_TEXT_EMPTY, new Uint8Array(0)),
      record(T_TEXT_ZERO_A, f64s([Number(sx)])),
      record(T_TEXT_ZERO_B, f64s([Number(sy)])),
      new VffRecord(T_TEXT_ANCHOR, new Uint8Array(0), [EntityEditor.connectionRecord(anchor)]),
      record(T_TEXT_VECTOR, f64s(label)),
      record(T_TEXT_ONE, u8(1)),
      record(T_TEXT_UP, f64s([0.0, 0.0, 1.0])),
      record(T_TEXT_ZERO, u8(0)),
      record(T_TEXT_FONT, varint(fontId)),
      record(T_TEXT_ARROW, u32(options.arrowType ?? 3)),
      record(T_TEXT_LEADER_FLAG_A, u32(1)),
      record(T_TEXT_LEADER_FLAG, u8((options.displayLeader ?? true) ? 1 : 0)),
      record(T_TEXT_LEADER_TYPE, u32(options.leaderType ?? 2)),
      record(T_TEXT_SCREEN, u32(options.screenPosition != null ? 1 : 0)),
    ]);
    this.pool(T_TEXTS).children!.push(item);
    this.order.push(id);
    return id;
  }

  addDimension(
    p1: readonly number[],
    p2: readonly number[],
    normal: readonly number[],
    xaxis: readonly number[],
    offset: number,
    axis: number,
    options: {
      layer?: number | null;
      hidden?: boolean;
      text?: string;
    } = {}
  ): number {
    const fontId = this.fontIdOrThrow();
    const textBytes = encodeStringChecked(options.text ?? '', 'addDimension');
    const id = this.template.allocId();
    const item = new VffRecord(T_DIMENSION, new Uint8Array(0), [
      new VffRecord(T_DIMENSION_HEAD, new Uint8Array(0), [
        drawingRecord(id, null, options.layer ?? null, 0x06 | (options.hidden ? 0x01 : 0)),
        record(T_DIMENSION_HEAD_EMPTY, textBytes),
        record(T_DIMENSION_FONT, varint(fontId)),
        record(T_DIMENSION_HEAD_FLAG, u8(0)),
        record(T_DIMENSION_HEAD_ARROW, u32(3)),
      ]),
      new VffRecord(T_DIM_START, new Uint8Array(0), [EntityEditor.connectionRecord(p1)]),
      new VffRecord(T_DIM_END, new Uint8Array(0), [EntityEditor.connectionRecord(p2)]),
      record(T_DIM_NORMAL, f64s([Number(normal[0]), Number(normal[1]), Number(normal[2])])),
      record(T_DIM_XAXIS, f64s([Number(xaxis[0]), Number(xaxis[1]), Number(xaxis[2])])),
      record(T_DIM_AXIS, u32(axis)),
      record(T_DIM_ZERO, f64s([0.0])),
      record(T_DIM_OFFSET, f64s([Number(offset)])),
      record(T_DIM_ARROW, u32(3)),
    ]);
    this.pool(T_DIMENSIONS).children!.push(item);
    this.order.push(id);
    return id;
  }

  addGuideLine(
    point: readonly number[],
    direction: readonly number[],
    startParam: number,
    endParam: number,
    options: { layer?: number | null; hidden?: boolean } = {}
  ): number {
    const p = [Number(point[0]), Number(point[1]), Number(point[2])];
    const d = [Number(direction[0]), Number(direction[1]), Number(direction[2])];
    const id = this.template.allocId();
    const item = new VffRecord(T_GUIDE_LINE, new Uint8Array(0), [
      new VffRecord(T_ANNOTATION_BASE, new Uint8Array(0), [
        drawingRecord(id, null, options.layer ?? null, 0x06 | (options.hidden ? 0x01 : 0)),
      ]),
      record(T_GUIDE_BODY, f64s([...p, ...d, Number(startParam), Number(endParam)])),
      record(T_GUIDE_STIPPLE, u16(0xffff)),
    ]);
    this.pool(T_GUIDE_LINES).children!.push(item);
    this.order.push(id);
    return id;
  }

  addGuidePoint(
    position: readonly number[],
    options: { layer?: number | null; hidden?: boolean } = {}
  ): number {
    const p: [number, number, number] = [
      Number(position[0]),
      Number(position[1]),
      Number(position[2]),
    ];
    const id = this.template.allocId();
    const item = new VffRecord(T_GUIDE_POINT, new Uint8Array(0), [
      new VffRecord(T_ANNOTATION_BASE, new Uint8Array(0), [
        drawingRecord(id, null, options.layer ?? null, 0x06 | (options.hidden ? 0x01 : 0)),
      ]),
      record(T_GUIDE_POSITION, f64s(p)),
      record(T_GUIDE_ANCHOR, f64s([0.0, 0.0, 0.0])),
      record(T_GUIDE_TAIL, u8(0)),
    ]);
    this.pool(T_GUIDE_POINTS).children!.push(item);
    this.order.push(id);
    this.extendBounds(p);
    return id;
  }

  addSectionPlane(
    point: readonly number[],
    normal: readonly number[],
    options: {
      name?: string;
      symbol?: string;
      active?: boolean;
      layer?: number | null;
      hidden?: boolean;
      locked?: boolean;
    } = {}
  ): number {
    const p = [Number(point[0]), Number(point[1]), Number(point[2])];
    const n = [Number(normal[0]), Number(normal[1]), Number(normal[2])];
    const nlen = hypot3(n[0], n[1], n[2]);
    if (nlen === 0.0) {
      throw new SkpWriteError('addSectionPlane: normal must be nonzero');
    }
    const a = n[0] / nlen;
    const b = n[1] / nlen;
    const c = n[2] / nlen;
    const d = -(a * p[0] + b * p[1] + c * p[2]);
    if (!Number.isFinite(d)) {
      throw new SkpWriteError('addSectionPlane: section plane offset must be finite');
    }
    const nameBytes = encodeStringChecked(options.name ?? '', 'addSectionPlane name');
    const symbolBytes = encodeStringChecked(options.symbol ?? '', 'addSectionPlane symbol');
    const id = this.template.allocId();
    const flags = 0x06 | (options.hidden ? 0x01 : 0) | (options.locked ? 0x20 : 0);
    const item = new VffRecord(T_SECTION, new Uint8Array(0), [
      drawingRecord(id, null, options.layer ?? null, flags),
      record(T_SECTION_PLANE, f64s([a, b, c, d])),
      record(T_SECTION_NAME, nameBytes),
      record(T_SECTION_SYMBOL, symbolBytes),
    ]);
    this.pool(T_SECTION_PLANES).children!.push(item);
    this.order.push(id);
    if (options.active) {
      this.activeSection = id;
    }
    return id;
  }

  addCurveEdges(
    points: ReadonlyArray<readonly number[]>,
    options: {
      closed?: boolean;
      arcFrame?: readonly number[] | null;
      layer?: number | null;
      flags?: number;
    } = {}
  ): [number, number[]] {
    if (points.length < 2) {
      throw new Error('a curve needs at least two points');
    }
    const closed = Boolean(options.closed);
    const coordinates: Array<[number, number, number]> = points.map((p) => [
      Number(p[0]),
      Number(p[1]),
      Number(p[2]),
    ]);
    const count = closed ? coordinates.length : coordinates.length - 1;
    if (count === 1) {
      const startPt = coordinates[0];
      const endPt = coordinates[1];
      if (startPt[0] === endPt[0] && startPt[1] === endPt[1] && startPt[2] === endPt[2]) {
        throw new Error('a curve has a repeated adjacent point');
      }
      const start = this.addVertex(startPt);
      const end = this.addVertex(endPt);
      const [edgeId] = this.addEdge(start, end, options.layer ?? null, {
        flags: options.flags ?? 0x06,
        curve: null,
      });
      return [0, [edgeId]];
    }
    const tempIds = new Map<string, number>();
    let nextTemp = -1;

    const vertexId = (point: readonly [number, number, number]): number => {
      const k = vertexMapKey(point);
      const existing = this.vertices.get(k);
      if (existing !== undefined) return existing;
      let tmp = tempIds.get(k);
      if (tmp === undefined) {
        tmp = nextTemp;
        nextTemp -= 1;
        tempIds.set(k, tmp);
      }
      return tmp;
    };

    const added = new Set<string>();
    const segNew: boolean[] = [];
    for (let i = 0; i < count; i++) {
      const start = coordinates[i % coordinates.length];
      const end = coordinates[(i + 1) % coordinates.length];
      if (start[0] === end[0] && start[1] === end[1] && start[2] === end[2]) {
        throw new Error('a curve has a repeated adjacent point');
      }
      const key = edgeMapKey(vertexId(start), vertexId(end));
      if (this.edges.has(key) || added.has(key)) {
        segNew.push(false);
      } else {
        added.add(key);
        segNew.push(true);
      }
    }

    let runs: number[][] = [];
    let current: number[] = [];
    for (let i = 0; i < segNew.length; i++) {
      if (segNew[i]) {
        current.push(i);
      } else if (current.length > 0) {
        runs.push(current);
        current = [];
      }
    }
    if (current.length > 0) runs.push(current);
    if (
      closed &&
      runs.length >= 2 &&
      runs[0][0] === 0 &&
      runs[runs.length - 1][runs[runs.length - 1].length - 1] === count - 1
    ) {
      runs = [[...runs[runs.length - 1], ...runs[0]], ...runs.slice(1, -1)];
    }
    runs = runs.filter((r) => r.length >= 2);

    const curveForSeg = new Map<number, number>();
    const runCurves: Array<[number, number[], number[] | null]> = [];
    for (const run of runs) {
      const curveId = this.template.allocId();
      let frame: number[] | null = options.arcFrame ? [...options.arcFrame] : null;
      if (frame !== null && !(run.length === count && run[0] === 0)) {
        const center = frame.slice(0, 3);
        const normal = frame.slice(3, 6);
        const offset = frame[6];
        const xAxis = frame.slice(7, 10);
        const yAxis = frame.slice(10, 13);
        const radius = frame[13];
        const startAngle = frame[14];
        const endAngle = frame[15];
        const sweep = endAngle - startAngle;
        const first = run[0];
        let a0 = startAngle + sweep * (first / count);
        let a1 = startAngle + sweep * ((first + run.length) / count);
        if (closed && first + run.length > count) {
          a0 -= 2.0 * Math.PI;
          a1 -= 2.0 * Math.PI;
        }
        frame = [...center, ...normal, offset, ...xAxis, ...yAxis, radius, a0, a1];
      }
      runCurves.push([curveId, run, frame]);
      for (const idx of run) {
        curveForSeg.set(idx, curveId);
      }
    }

    const edges: number[] = [];
    const runEdges = new Map<number, number[]>();
    for (const [curveId] of runCurves) {
      runEdges.set(curveId, []);
    }
    const flags = options.flags ?? 0x06;
    for (let i = 0; i < count; i++) {
      const start = this.addVertex(coordinates[i % coordinates.length]);
      const end = this.addVertex(coordinates[(i + 1) % coordinates.length]);
      const curveId = curveForSeg.get(i) ?? null;
      const [edgeId] = this.addEdge(start, end, options.layer ?? null, { flags, curve: curveId });
      edges.push(edgeId);
      if (curveId !== null) {
        runEdges.get(curveId)!.push(edgeId);
      }
    }

    const firstCurve = runCurves.length > 0 ? runCurves[0][0] : 0;
    for (const [curveId, _run, frame] of runCurves) {
      const curveEdges = runEdges.get(curveId)!;
      const curveRecord = new VffRecord(T_CURVE, new Uint8Array(0), [
        entityBase(curveId),
        record(T_CURVE_COUNT, u32(curveEdges.length)),
        record(T_CURVE_FLAG, u8(0)),
        record(T_CURVE_FIRST, varint(curveEdges[0])),
        record(T_CURVE_LAST, varint(curveEdges[curveEdges.length - 1])),
      ]);
      if (frame !== null) {
        this.pool(T_ARC_CURVES).children!.push(
          new VffRecord(T_ARC_CURVE, new Uint8Array(0), [
            curveRecord,
            record(T_ARC_FRAME, f64s(frame)),
          ])
        );
      } else {
        this.pool(T_CURVES).children!.push(curveRecord);
      }
    }
    return [firstCurve, edges];
  }

  addModelAttributes(attributeDicts: VffAttributeEntryList): void {
    if (attributeDicts.length === 0) return;
    const drawing = (this.container.children ?? []).find((c) => c.tag === T_DRAWING) ?? null;
    if (!drawing) {
      throw new Error('the model container has no drawing element');
    }
    const entityRecords = parseRecords(drawing.value(), [
      T_ENTITY_BASE,
      0x05dd,
      T_ATTR_LIST,
      T_ATTR_SET,
      T_ATTR_DICT,
    ]);
    const entity = entityRecords.find((c) => c.tag === T_ENTITY_BASE) ?? null;
    if (!entity) {
      throw new Error('the model drawing element is malformed');
    }
    if (entity.children === null) {
      entity.children = [];
    }
    const existing = entity.child(0x05dd);
    if (!existing) {
      const created = attributeContainerRecord(attributeDicts);
      if (created) entity.children.push(created);
      drawing.children = entityRecords;
      drawing.payload = new Uint8Array(0);
      return;
    }

    let attributeSet: VffRecord | null = null;
    for (const candidate of existing.children ?? []) {
      if (candidate.tag === T_ATTR_LIST) {
        attributeSet = candidate.child(T_ATTR_SET);
        if (attributeSet !== null) break;
      }
    }
    if (attributeSet === null) {
      attributeSet = new VffRecord(T_ATTR_SET, new Uint8Array(0), []);
      existing.children = [
        new VffRecord(T_ATTR_LIST, new Uint8Array(0), [attributeSet]),
        ...(existing.children ?? []),
      ];
    }
    const children = attributeSet.children ?? [];
    for (const [name, entries] of attributeDicts) {
      const replacement = attributeDictionaryRecord(name, entries);
      const targetName = utf8Encode(name);
      let replaced = false;
      for (let i = 0; i < children.length; i++) {
        const current = children[i];
        if (current.tag !== T_ATTR_DICT) continue;
        const nameNode = current.child(T_ATTR_NAME);
        if (
          nameNode !== null &&
          nameNode.payload.length === targetName.length &&
          nameNode.payload.every((b, idx) => b === targetName[idx])
        ) {
          children[i] = replacement;
          replaced = true;
          break;
        }
      }
      if (!replaced) {
        children.push(replacement);
      }
    }
    attributeSet.children = children;
    drawing.children = entityRecords;
    drawing.payload = new Uint8Array(0);
  }

  finalize(): VffRecord {
    const children: VffRecord[] = [];
    const existing = this.container.children ?? [];
    let drawing = existing.find((c) => c.tag === T_DRAWING) ?? null;
    if (!drawing) {
      drawing = drawingRecord(this.containerId);
    }
    children.push(drawing);
    for (const tag of POOL_TAGS) {
      const pool = this.pools.get(tag);
      if (pool) children.push(pool);
    }
    const ahead: VffRecord[] = [];
    const trailing: VffRecord[] = [];
    let existingActive: VffRecord | null = null;
    for (const child of existing) {
      if (
        POOL_TAG_SET.has(child.tag) ||
        child.tag === T_DRAWING ||
        child.tag === T_ORDER ||
        child.tag === T_FLAGS_CONTAINER ||
        child.tag === T_BOUNDS ||
        child.tag === T_ACTIVE_SECTION
      ) {
        if (child.tag === T_ACTIVE_SECTION) {
          existingActive = child;
        }
        continue;
      }
      if (child.tag === T_RELATIONSHIPS) {
        trailing.push(child);
      } else {
        ahead.push(child);
      }
    }
    children.push(...ahead);
    const mergedOrder = [
      ...this.existingOrderList,
      ...this.order.filter((id) => !this.existingOrderSet.has(id)),
    ];
    if (mergedOrder.length > 0) {
      children.push(newIdListTag(mergedOrder));
    }
    if (this.activeSection !== null) {
      children.push(record(T_ACTIVE_SECTION, varint(this.activeSection)));
    } else if (existingActive !== null) {
      children.push(existingActive);
    }
    children.push(...trailing);

    const flagsRecord = this.container.child(T_FLAGS_CONTAINER);
    if (this.fresh) {
      children.push(record(T_FLAGS_CONTAINER, u8(1)));
    } else if (flagsRecord !== null) {
      children.push(flagsRecord);
    }

    const oldBounds = this.container.child(T_BOUNDS);
    if (this.fresh || oldBounds !== null) {
      let bounds = this.bounds;
      if (oldBounds !== null && oldBounds.payload.length === 48) {
        const bv = new DataView(
          oldBounds.payload.buffer,
          oldBounds.payload.byteOffset,
          oldBounds.payload.byteLength
        );
        const values: number[] = [];
        for (let i = 0; i < 6; i++) values.push(bv.getFloat64(i * 8, true));
        if (bounds === null) {
          bounds = values;
        } else {
          bounds = [
            Math.min(values[0], bounds[0]),
            Math.min(values[1], bounds[1]),
            Math.min(values[2], bounds[2]),
            Math.max(values[3], bounds[3]),
            Math.max(values[4], bounds[4]),
            Math.max(values[5], bounds[5]),
          ];
        }
      }
      if (bounds === null) {
        bounds = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0];
      }
      children.push(record(T_BOUNDS, f64s(bounds)));
    }
    this.container.children = children;
    return this.container;
  }
}
