/**
 * Construct an empty classic-format (SketchUp 2017, v17) `.skp` document in code.
 *
 * Every record of the empty MFC `CArchive` document is written field by field
 * through named builder methods and named OpenSKP defaults — no bundled binary
 * file, hex blob, or SDK-written template is read or embedded. As each section
 * is emitted, the builder tracks the 1-based MFC store-map slots and byte
 * offsets that `create.ts` splices into or patches when writing geometry,
 * materials, layers, component definitions, and document options.
 *
 * When `edit.ts` opens an existing classic `.skp` file, `extractClassicDefaults`
 * reads that file's units, start camera, `Layer0` colour and visibility,
 * geo-location and shadow settings, annotation fonts, and style settings so
 * `buildBlankV17` preserves the opened file's own defaults instead of
 * substituting OpenSKP's.
 */

export type BlankPoint3 = readonly [number, number, number];
export type BlankRgba4 = readonly [number, number, number, number];

export const SCAFFOLD_SHA256 = '2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5';

// MFC CArchive UTF-16LE string prefix marker.
const UTF16_STRING_MARKER = [0xff, 0xfe, 0xff] as const;

// CAttributeNamed value-type tags used in OptionsManager providers, ModelProperties, and GeoReference.
const ATTR_INT32 = 0x04;
const ATTR_DOUBLE = 0x06;
const ATTR_BOOL = 0x07;
const ATTR_TIME = 0x09;
const ATTR_STRING = 0x0a;

// CSkpStyle typed-property value tags.
const STYLE_BOOL = 1;
const STYLE_INT32 = 3;
const STYLE_UINT32 = 4;
const STYLE_COLOR = 5;
const STYLE_FLOAT32 = 6;
const STYLE_FLOAT64 = 7;

// File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
const FILE_MAGIC_TEXT = 'SketchUp Model';
const VERSION_STRING_V17 = '{17.0.1}';
const DEFAULT_MODEL_GUID = '76774bbc-1cde-5fba-b9ba-6914fe7e4bda';
const DEFAULT_SAVE_TIMESTAMP_UNIX = 946684800; // 2000-01-01T00:00:00Z (time_t)
const UTF16LE_CODEPAGE = 1200; // Windows UTF-16LE code page (0x04B0)
const INITIAL_NEXT_PERSISTENT_ID = 6;

// Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
const SAVED_STYLE_PID = 1;
const DIM_STYLE_FONT_PID = 2;
const TEXT_STYLE_FONT_PID = 3;
const LAYER0_PID = 4;
const LAYER0_MATERIAL_PID = 5;

// Saved and working CSkpStyle GUIDs (deterministic OpenSKP UUIDv5 under OID namespace).
const DEFAULT_SAVED_STYLE_GUID = 'd2957f00-13db-5621-8993-cee60bbb9f03';
const DEFAULT_WORKING_STYLE_GUID = '9cc8082f-1730-5af9-a42a-02571a0803bb';
const DEFAULT_STYLE_NAME = 'OpenSKP Default';
const DEFAULT_STYLE_DESCRIPTION = 'Plain white background with neutral front and back face shading.';

// OpenSKP start camera rule:
//   - target at world origin (0, 0, 0);
//   - eye at (90, -120, 80) inches in (+X, -Y, +Z): hypot(90, -120) = 150, hypot(150, 80) = 170;
//   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17) -> (-24/85, 32/85, 15/17);
//   - 35 deg vertical FOV in 3D perspective, 150 in parallel height, near/far clip 1 in / 2000 in.
const DEFAULT_CAMERA_EYE: BlankPoint3 = [90.0, -120.0, 80.0];
const DEFAULT_CAMERA_TARGET: BlankPoint3 = [0.0, 0.0, 0.0];
const DEFAULT_CAMERA_UP: BlankPoint3 = [-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0];
const DEFAULT_CAMERA_CLIP_NEAR = 1.0;
const DEFAULT_CAMERA_CLIP_FAR = 2000.0;
const DEFAULT_CAMERA_PERSPECTIVE = true;
const DEFAULT_CAMERA_FOV = 35.0;
const DEFAULT_CAMERA_ORTHO_HEIGHT = 150.0;

// Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
const DEFAULT_SHADOW_TIME_UNIX = 1742479200; // 2025-03-20T14:00:00Z
const DEFAULT_CITY = '';
const DEFAULT_COUNTRY = '';
const DEFAULT_LONGITUDE = 0.0;
const DEFAULT_LATITUDE = 0.0;
const DEFAULT_TZ_OFFSET = 0.0;
const DEFAULT_SHADOW_LIGHT = 75;
const DEFAULT_SHADOW_DARK = 35;

// Cross-platform annotation font available on both Windows and macOS.
const DEFAULT_FONT_NAME = 'Verdana';
const DEFAULT_FONT_POINT_SIZE = 10;

// Plain OpenSKP style and default layer colours (RGBA).
const DEFAULT_BACKGROUND_COLOR: BlankRgba4 = [255, 255, 255, 255];
const DEFAULT_FOREGROUND_COLOR: BlankRgba4 = [0, 0, 0, 255];
const DEFAULT_FACE_FRONT_COLOR: BlankRgba4 = [242, 242, 242, 255];
const DEFAULT_FACE_BACK_COLOR: BlankRgba4 = [148, 166, 184, 255];
const DEFAULT_SKY_COLOR: BlankRgba4 = [220, 232, 244, 255];
const DEFAULT_GROUND_COLOR: BlankRgba4 = [210, 208, 202, 255];
const DEFAULT_HORIZON_COLOR: BlankRgba4 = [255, 255, 255, 0];
const DEFAULT_HIGHLIGHT_COLOR: BlankRgba4 = [0, 120, 215, 255];
const DEFAULT_LOCKED_COLOR: BlankRgba4 = [200, 40, 40, 255];
const DEFAULT_CONSTRUCTION_COLOR: BlankRgba4 = [112, 112, 112, 255];
const DEFAULT_SECTION_ACTIVE_COLOR: BlankRgba4 = [80, 120, 160, 255];
const DEFAULT_SECTION_INACTIVE_COLOR: BlankRgba4 = [176, 176, 176, 255];
const DEFAULT_SECTION_CUT_COLOR: BlankRgba4 = [32, 32, 32, 255];
const DEFAULT_SECTION_FILL_COLOR: BlankRgba4 = [48, 48, 48, 255];
const DEFAULT_LAYER0_COLOR: BlankRgba4 = [120, 120, 120, 255];
const DEFAULT_CREASE_ANGLE_RAD = 0.2617993877991494; // 15 deg = pi / 12 rad

/** SketchUp 2017 `CVersionMap` schema table (alphabetical class name -> schema version). */
export const VERSION_MAP_V17: ReadonlyArray<readonly [string, number]> = [
  ['CArcCurve', 3],
  ['CAttribute', 0],
  ['CAttributeContainer', 0],
  ['CAttributeNamed', 1],
  ['CBackgroundImage', 10],
  ['CCamera', 5],
  ['CComponent', 11],
  ['CComponentBehavior', 5],
  ['CComponentDefinition', 10],
  ['CComponentInstance', 5],
  ['CConstructionGeometry', 0],
  ['CConstructionLine', 1],
  ['CConstructionPoint', 0],
  ['CCurve', 4],
  ['CDefinitionList', 0],
  ['CDib', 3],
  ['CDimension', 1],
  ['CDimensionLinear', 6],
  ['CDimensionRadial', 2],
  ['CDimensionStyle', 4],
  ['CDrawingElement', 9],
  ['CEdge', 2],
  ['CEdgeUse', 1],
  ['CEntity', 5],
  ['CFace', 3],
  ['CFaceTextureCoords', 4],
  ['CFontManager', 0],
  ['CGroup', 1],
  ['CImage', 1],
  ['CLayer', 2],
  ['CLayerManager', 4],
  ['CLoop', 1],
  ['CMaterial', 12],
  ['CMaterialManager', 4],
  ['CPageList', 1],
  ['CPolyline3d', 0],
  ['CRelationship', 0],
  ['CRelationshipMap', 0],
  ['CRenderingOptions', 36],
  ['CSchemaFile', 1],
  ['CSchemaFilterFile', 0],
  ['CSchemaZipFile', 1],
  ['CSectionPlane', 2],
  ['CShadowInfo', 7],
  ['CSkFont', 1],
  ['CSketchCS', 0],
  ['CSketchUpModel', 26],
  ['CSketchUpPage', 1],
  ['CSkpStyle', 1],
  ['CSkpStyleManager', 2],
  ['CText', 9],
  ['CTextStyle', 5],
  ['CTexture', 6],
  ['CThumbnail', 1],
  ['CVertex', 0],
  ['CViewPage', 12],
  ['CWatermark', 1],
  ['CWatermarkManager', 2],
];

const VERSION_MAP_SENTINEL = 'End-Of-Version-Map';

export function packAbgr(r: number, g: number, b: number, a = 255): number {
  return ((r & 0xff) | ((g & 0xff) << 8) | ((b & 0xff) << 16) | ((a & 0xff) << 24)) >>> 0;
}

function unpackAbgr(word: number): BlankRgba4 {
  const u = Math.trunc(word) >>> 0;
  return [u & 0xff, (u >>> 8) & 0xff, (u >>> 16) & 0xff, (u >>> 24) & 0xff];
}

export function uuidToBytesLe(canonicalGuid: string): Uint8Array {
  const hex = canonicalGuid.replace(/-/g, '');
  const raw = new Uint8Array(16);
  for (let i = 0; i < 16; i++) {
    raw[i] = parseInt(hex.slice(2 * i, 2 * i + 2), 16);
  }
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) {
    out[i] = raw[order[i]];
  }
  return out;
}

function bytesLeToUuid(raw: Uint8Array, pos: number): string {
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  const hex: string[] = [];
  for (let i = 0; i < 16; i++) {
    hex.push(raw[pos + order[i]].toString(16).padStart(2, '0'));
  }
  return (
    hex.slice(0, 4).join('') +
    '-' +
    hex.slice(4, 6).join('') +
    '-' +
    hex.slice(6, 8).join('') +
    '-' +
    hex.slice(8, 10).join('') +
    '-' +
    hex.slice(10, 16).join('')
  );
}

function encodeUtf16Str(text: string): Uint8Array {
  const codeUnits = text.length;
  let headerLen = 4;
  if (codeUnits >= 0xffff) {
    headerLen = 10;
  } else if (codeUnits >= 0xff) {
    headerLen = 6;
  }
  const out = new Uint8Array(headerLen + codeUnits * 2);
  out[0] = UTF16_STRING_MARKER[0];
  out[1] = UTF16_STRING_MARKER[1];
  out[2] = UTF16_STRING_MARKER[2];
  let pos = 3;
  if (codeUnits < 0xff) {
    out[pos++] = codeUnits;
  } else if (codeUnits < 0xffff) {
    out[pos++] = 0xff;
    out[pos++] = codeUnits & 0xff;
    out[pos++] = (codeUnits >>> 8) & 0xff;
  } else {
    out[pos++] = 0xff;
    out[pos++] = 0xff;
    out[pos++] = 0xff;
    out[pos++] = codeUnits & 0xff;
    out[pos++] = (codeUnits >>> 8) & 0xff;
    out[pos++] = (codeUnits >>> 16) & 0xff;
    out[pos++] = (codeUnits >>> 24) & 0xff;
  }
  for (let i = 0; i < codeUnits; i++) {
    const cu = text.charCodeAt(i);
    out[pos++] = cu & 0xff;
    out[pos++] = (cu >>> 8) & 0xff;
  }
  return out;
}

/**
 * Serialize the body of an inline `CSkFont` (schema 1, `pid = 0`) after its MFC tag.
 */
export function packSkFontBody(
  faceName = DEFAULT_FONT_NAME,
  pointSize = DEFAULT_FONT_POINT_SIZE,
  flags = 0,
  useWorldSize = false,
  worldSize = 1.0
): Uint8Array {
  const faceBytes = encodeUtf16Str(faceName);
  const out = new Uint8Array(3 + faceBytes.length + 15);
  const dv = new DataView(out.buffer);
  out.set(faceBytes, 3);
  let p = 3 + faceBytes.length;
  dv.setUint16(p, flags & 0xffff, true);
  p += 2;
  dv.setUint32(p, pointSize >>> 0, true);
  p += 4;
  out[p++] = useWorldSize ? 1 : 0;
  dv.setFloat64(p, worldSize, true);
  return out;
}

export interface PackCameraBodyOptions {
  eye: BlankPoint3;
  target: BlankPoint3;
  up: BlankPoint3;
  clipNear?: number;
  clipFar?: number;
  perspective?: boolean;
  fov?: number;
  orthoHeight?: number;
  windowParams?: BlankPoint3;
  aspectRatio?: number;
  fovIsHeight?: boolean;
  cameraFlag?: number;
  description?: string;
  imageWidth?: number;
  is2d?: boolean;
  scale2d?: number;
  center2d?: readonly [number, number];
}

/**
 * Serialize the body of a `CCamera` (schema 5) object after its MFC tag.
 * With an empty `description` string this body is 176 bytes.
 */
export function packCameraBody(opts: PackCameraBodyOptions): Uint8Array {
  const clipNear = opts.clipNear ?? DEFAULT_CAMERA_CLIP_NEAR;
  const clipFar = opts.clipFar ?? DEFAULT_CAMERA_CLIP_FAR;
  const perspective = opts.perspective ?? DEFAULT_CAMERA_PERSPECTIVE;
  const fov = opts.fov ?? DEFAULT_CAMERA_FOV;
  const orthoHeight = opts.orthoHeight ?? DEFAULT_CAMERA_ORTHO_HEIGHT;
  const windowParams = opts.windowParams ?? [0.0, 0.0, 0.0];
  const aspectRatio = opts.aspectRatio ?? 0.0;
  const fovIsHeight = opts.fovIsHeight ?? true;
  const cameraFlag = opts.cameraFlag ?? 0;
  const description = opts.description ?? '';
  const imageWidth = opts.imageWidth ?? 0.0;
  const is2d = opts.is2d ?? false;
  const scale2d = opts.scale2d ?? 1.0;
  const center2d = opts.center2d ?? [0.0, 0.0];

  const descBytes = encodeUtf16Str(description);
  const out = new Uint8Array(139 + descBytes.length + 33);
  const dv = new DataView(out.buffer);
  let p = 0;
  const putF64 = (v: number): void => {
    dv.setFloat64(p, v, true);
    p += 8;
  };
  putF64(opts.eye[0]);
  putF64(opts.eye[1]);
  putF64(opts.eye[2]);
  putF64(opts.target[0]);
  putF64(opts.target[1]);
  putF64(opts.target[2]);
  putF64(opts.up[0]);
  putF64(opts.up[1]);
  putF64(opts.up[2]);
  putF64(clipNear);
  putF64(clipFar);
  out[p++] = perspective ? 1 : 0;
  putF64(fov);
  putF64(orthoHeight);
  putF64(windowParams[0]);
  putF64(windowParams[1]);
  putF64(windowParams[2]);
  putF64(aspectRatio);
  out[p++] = fovIsHeight ? 1 : 0;
  out[p++] = cameraFlag & 0xff;
  out.set(descBytes, p);
  p += descBytes.length;
  putF64(imageWidth);
  out[p++] = is2d ? 1 : 0;
  putF64(scale2d);
  putF64(center2d[0]);
  putF64(center2d[1]);
  return out;
}

type StylePropertyDef = readonly [number, number | null, number];

// Default 56-entry CSkpStyle property table: [keyId, valueKind, value].
const DEFAULT_STYLE_PROPERTIES: ReadonlyArray<StylePropertyDef> = [
  [1000, STYLE_UINT32, 1],                                       // EdgeDisplayMode: show edges
  [1001, STYLE_UINT32, 0],                                       // EdgeType: standard strokes
  [1002, STYLE_UINT32, 1],                                       // EdgeColorMode: all same
  [1004, STYLE_BOOL, 0],                                         // ExtendLines: false
  [1005, STYLE_UINT32, 4],                                       // LineExtension: 4 px
  [1006, STYLE_BOOL, 1],                                         // DrawSilhouettes (Profiles): true
  [1007, STYLE_UINT32, 2],                                       // SilhouetteWidth: 2 px
  [1008, STYLE_BOOL, 0],                                         // DrawDepthQue: false
  [1009, STYLE_UINT32, 3],                                       // DepthQueWidth: 3 px
  [1010, STYLE_BOOL, 0],                                         // DrawLineEnds (Endpoints): false
  [1011, STYLE_UINT32, 4],                                       // LineEndWidth: 4 px
  [1012, STYLE_BOOL, 0],                                         // JitterEdges: false
  [1014, STYLE_UINT32, packAbgr(...DEFAULT_FOREGROUND_COLOR)],   // ForegroundColor: black
  [1015, STYLE_BOOL, 0],                                         // DrawBackEdges: false
  [1016, STYLE_BOOL, 1],                                         // Edge halo / stroke flag: true
  [2001, STYLE_UINT32, 2],                                       // RenderMode: ShadedWithTextures
  [2002, STYLE_UINT32, packAbgr(...DEFAULT_FACE_FRONT_COLOR)],   // FaceFrontColor: neutral light grey
  [2003, STYLE_UINT32, packAbgr(...DEFAULT_FACE_BACK_COLOR)],    // FaceBackColor: slate blue-grey
  [2004, STYLE_BOOL, 0],                                         // ModelTransparency (X-ray): false
  [2005, STYLE_BOOL, 1],                                         // MaterialTransparency: true
  [2006, STYLE_UINT32, 0],                                       // TransparencySort: faster (0)
  [2007, STYLE_BOOL, 1],                                         // Texture: true
  [2008, STYLE_FLOAT64, 0.5],                                    // X-ray transparency factor: 0.5
  [4000, STYLE_UINT32, packAbgr(...DEFAULT_BACKGROUND_COLOR)],   // BackgroundColor: white
  [4001, STYLE_UINT32, packAbgr(...DEFAULT_SKY_COLOR)],          // SkyColor
  [4002, STYLE_BOOL, 0],                                         // DrawHorizon (Sky): false
  [4003, STYLE_UINT32, packAbgr(...DEFAULT_GROUND_COLOR)],       // GroundColor
  [4004, STYLE_BOOL, 0],                                         // DrawGround: false
  [4005, STYLE_UINT32, 50],                                      // GroundTransparency: 50
  [4006, STYLE_BOOL, 1],                                         // DrawUnderground: true
  [4007, STYLE_UINT32, packAbgr(...DEFAULT_HORIZON_COLOR)],      // HorizonColor: transparent white
  [5000, STYLE_BOOL, 0],                                         // DisplayWatermarks: false
  [5001, null, 0],                                               // Watermarks list: empty (count = 0)
  [7000, STYLE_UINT32, packAbgr(...DEFAULT_HIGHLIGHT_COLOR)],    // HighlightColor
  [7001, STYLE_UINT32, packAbgr(...DEFAULT_LOCKED_COLOR)],       // LockedColor
  [7002, STYLE_UINT32, packAbgr(...DEFAULT_CONSTRUCTION_COLOR)], // ConstructionColor
  [7003, STYLE_UINT32, packAbgr(...DEFAULT_SECTION_ACTIVE_COLOR)],   // SectionActiveColor
  [7004, STYLE_UINT32, packAbgr(...DEFAULT_SECTION_INACTIVE_COLOR)], // SectionInactiveColor
  [7005, STYLE_UINT32, packAbgr(...DEFAULT_SECTION_CUT_COLOR)],  // SectionDefaultCutColor
  [7008, STYLE_BOOL, 1],                                         // DisplaySketchAxes: true
  [7010, STYLE_BOOL, 0],                                         // DrawHidden: false
  [7011, STYLE_BOOL, 0],                                         // DisplayColorByLayer: false
  [7012, STYLE_BOOL, 0],                                         // HideConstructionGeometry: false
  [7013, STYLE_UINT32, 3],                                       // SectionDisplayMode: planes (1) | cuts (2)
  [7014, STYLE_UINT32, 3],                                       // SectionCutWidth: 3 px
  [7015, STYLE_BOOL, 0],                                         // SectionCutFilled: false
  [7016, STYLE_UINT32, packAbgr(...DEFAULT_SECTION_FILL_COLOR)], // SectionDefaultFillColor
  [7017, STYLE_BOOL, 0],                                         // DrawHiddenGeometry: false
  [7018, STYLE_BOOL, 0],                                         // DrawHiddenObjects: false
  [8000, STYLE_BOOL, 1],                                         // Match Photo background image: true
  [8001, STYLE_FLOAT64, 1.0],                                    // Match Photo background opacity: 1.0
  [8002, STYLE_BOOL, 0],                                         // Match Photo foreground photo: false
  [8003, STYLE_FLOAT64, 0.5],                                    // Match Photo foreground opacity: 0.5
  [8100, STYLE_BOOL, 0],                                         // AmbientOcclusion: false
  [8102, STYLE_FLOAT32, 10.0],                                   // AmbientOcclusionDistance: 10.0
  [8103, STYLE_FLOAT32, 0.0],                                    // AmbientOcclusionIntensity: 0.0
];

/**
 * Document-level settings extracted from an opened classic `.skp` file so
 * `openExisting` preserves the source file's defaults.
 */
export interface ClassicDefaults {
  modelGuid: string;
  hasModelGuid: boolean;
  saveTimestamp: number;
  noScaleMask: number;
  modelDescription: string;

  showTransition: boolean;
  transitionTime: number;
  loopSlideshow: boolean;
  slideTime: number;

  lengthPrecision: number;
  lengthFormat: number;
  lengthUnit: number;
  lengthSnapEnabled: boolean;
  lengthSnapLength: number;
  anglePrecision: number;
  angleSnapEnabled: boolean;
  snapAngle: number;
  suppressUnitsDisplay: boolean;
  forceInchDisplay: boolean;
  areaUnit: number;
  volumeUnit: number;
  areaPrecision: number;
  volumePrecision: number;

  cameraEye: BlankPoint3;
  cameraTarget: BlankPoint3;
  cameraUp: BlankPoint3;
  cameraClipNear: number;
  cameraClipFar: number;
  cameraPerspective: boolean;
  cameraFov: number;
  cameraOrthoHeight: number;
  cameraWindowParams: BlankPoint3;
  cameraAspectRatio: number;
  cameraFovIsHeight: boolean;
  cameraFlag: number;
  cameraDescription: string;
  cameraImageWidth: number;
  cameraIs2d: boolean;
  cameraScale2d: number;
  cameraCenter2d: readonly [number, number];

  layer0Color: BlankRgba4;
  layer0Hidden: boolean;

  shadowTime: number;
  daylightSavings: boolean;
  city: string;
  country: string;
  longitude: number;
  latitude: number;
  tzOffset: number;
  northAngle: number;
  northDirX: number;
  northDirY: number;
  displayNorth: boolean;
  displayOnAllFaces: boolean;
  displayOnGroundPlane: boolean;
  edgesCastShadows: boolean;
  shadowLight: number;
  shadowDark: number;
  useSunForAllShading: boolean;

  dimFontName: string;
  dimFontFlags: number;
  dimFontPointSize: number;
  dimFontUseWorldSize: boolean;
  dimFontWorldSize: number;
  textFontName: string;
  textFontFlags: number;
  textFontPointSize: number;
  textFontUseWorldSize: boolean;
  textFontWorldSize: number;

  savedStyleGuid: string;
  savedStyleName: string;
  savedStyleDescription: string;
  savedStyleItems: Map<number, number>;
  workingStyleGuid: string;
  workingStyleName: string;
  workingStyleDescription: string;
  workingStyleItems: Map<number, number>;
  activeStyleChanged: boolean;

  displayShadows: boolean;
  displayInstanceAxes: boolean;
  drawProfilesOnly: boolean;
  inactiveFade: number;
  instanceFade: number;
  inactiveHidden: boolean;
  instanceHidden: boolean;
  displayFog: boolean;
  fogColor: BlankRgba4;
  fogUseBkColor: boolean;
  fogStartDist: number;
  fogEndDist: number;
  displayText: boolean;
  displayDims: boolean;
  creaseAngleRad: number;
  showViewName: boolean;

  geoReferenceEntries: Array<readonly [string, number, number | boolean | string]>;
}

export function defaultClassicDefaults(): ClassicDefaults {
  return {
    modelGuid: DEFAULT_MODEL_GUID,
    hasModelGuid: false,
    saveTimestamp: DEFAULT_SAVE_TIMESTAMP_UNIX,
    noScaleMask: 0,
    modelDescription: '',
    showTransition: true,
    transitionTime: 1.0,
    loopSlideshow: true,
    slideTime: 2.0,
    lengthPrecision: 3,
    lengthFormat: 0,
    lengthUnit: 0,
    lengthSnapEnabled: false,
    lengthSnapLength: 0.1,
    anglePrecision: 1,
    angleSnapEnabled: true,
    snapAngle: 15.0,
    suppressUnitsDisplay: false,
    forceInchDisplay: false,
    areaUnit: 0,
    volumeUnit: 0,
    areaPrecision: 3,
    volumePrecision: 3,
    cameraEye: DEFAULT_CAMERA_EYE,
    cameraTarget: DEFAULT_CAMERA_TARGET,
    cameraUp: DEFAULT_CAMERA_UP,
    cameraClipNear: DEFAULT_CAMERA_CLIP_NEAR,
    cameraClipFar: DEFAULT_CAMERA_CLIP_FAR,
    cameraPerspective: DEFAULT_CAMERA_PERSPECTIVE,
    cameraFov: DEFAULT_CAMERA_FOV,
    cameraOrthoHeight: DEFAULT_CAMERA_ORTHO_HEIGHT,
    cameraWindowParams: [0.0, 0.0, 0.0],
    cameraAspectRatio: 0.0,
    cameraFovIsHeight: true,
    cameraFlag: 0,
    cameraDescription: '',
    cameraImageWidth: 0.0,
    cameraIs2d: false,
    cameraScale2d: 1.0,
    cameraCenter2d: [0.0, 0.0],
    layer0Color: DEFAULT_LAYER0_COLOR,
    layer0Hidden: false,
    shadowTime: DEFAULT_SHADOW_TIME_UNIX,
    daylightSavings: false,
    city: DEFAULT_CITY,
    country: DEFAULT_COUNTRY,
    longitude: DEFAULT_LONGITUDE,
    latitude: DEFAULT_LATITUDE,
    tzOffset: DEFAULT_TZ_OFFSET,
    northAngle: 0.0,
    northDirX: 1.0,
    northDirY: 0.0,
    displayNorth: false,
    displayOnAllFaces: true,
    displayOnGroundPlane: true,
    edgesCastShadows: false,
    shadowLight: DEFAULT_SHADOW_LIGHT,
    shadowDark: DEFAULT_SHADOW_DARK,
    useSunForAllShading: false,
    dimFontName: DEFAULT_FONT_NAME,
    dimFontFlags: 0,
    dimFontPointSize: DEFAULT_FONT_POINT_SIZE,
    dimFontUseWorldSize: false,
    dimFontWorldSize: 1.0,
    textFontName: DEFAULT_FONT_NAME,
    textFontFlags: 0,
    textFontPointSize: DEFAULT_FONT_POINT_SIZE,
    textFontUseWorldSize: false,
    textFontWorldSize: 1.0,
    savedStyleGuid: DEFAULT_SAVED_STYLE_GUID,
    savedStyleName: DEFAULT_STYLE_NAME,
    savedStyleDescription: DEFAULT_STYLE_DESCRIPTION,
    savedStyleItems: new Map<number, number>(),
    workingStyleGuid: DEFAULT_WORKING_STYLE_GUID,
    workingStyleName: DEFAULT_STYLE_NAME,
    workingStyleDescription: DEFAULT_STYLE_DESCRIPTION,
    workingStyleItems: new Map<number, number>(),
    activeStyleChanged: false,
    displayShadows: false,
    displayInstanceAxes: false,
    drawProfilesOnly: false,
    inactiveFade: 0.70,
    instanceFade: 0.50,
    inactiveHidden: false,
    instanceHidden: false,
    displayFog: false,
    fogColor: DEFAULT_BACKGROUND_COLOR,
    fogUseBkColor: true,
    fogStartDist: -1.0,
    fogEndDist: -1.0,
    displayText: true,
    displayDims: true,
    creaseAngleRad: DEFAULT_CREASE_ANGLE_RAD,
    showViewName: true,
    geoReferenceEntries: [],
  };
}

/**
 * Serialized empty v17 `.skp` document together with every named splice
 * position, field offset, length, and MFC store-map slot `create.ts` needs.
 */
export interface BlankDocument {
  readonly data: Uint8Array;
  readonly modelGuidOffset: number;
  readonly pidCounterOffset: number;
  readonly nextPid: number;
  readonly noScaleMaskOffset: number;
  readonly unitOptionOffsets: Readonly<Record<string, number>>;
  readonly attrContainerSlot: number;
  readonly attributeNamedSlot: number;
  readonly ccameraSlot: number;
  readonly cameraBodyOffset: number;
  readonly cameraBodyLen: number;
  readonly renderingOptionsOffset: number;
  readonly renderingOptionsLen: number;
  readonly renderingOptionFields: ReadonlyArray<readonly [number, number, boolean]>;
  readonly materialCountPos: number;
  readonly materialInsertPos: number;
  readonly materialBaseSlot: number;
  readonly layerCountPos: number;
  readonly origLayerCount: number;
  readonly layerInsertPos: number;
  readonly layerWriterBaseSlot: number;
  readonly activeLayerRefPos: number;
  readonly defCountPos: number;
  readonly origDefCount: number;
  readonly rootCountPos: number;
  readonly origRootCount: number;
  readonly tailPos: number;
  readonly scaffoldNextSlot: number;
  readonly scaffoldClassSlot: Readonly<Record<string, number>>;
  readonly shadowInfoTailRel: number;
  readonly shadowInfoLen: number;
  readonly pageListTailRel: number;
  readonly fontTailRefs: readonly number[];
  readonly styleObjectTailRel: number;
  readonly styleTailRefs: readonly [number, number];
  readonly tailRefPositions: readonly number[];
  readonly savedStyleGuidTailRel: number;
  readonly workingStyleGuidTailRel: number;
  readonly savedStyleItemsTailRel: number;
  readonly workingStyleItemsTailRel: number;
  readonly styleItemCount: number;
  readonly dimFontName: string;
  readonly dimFontFlags: number;
  readonly dimFontPointSize: number;
  readonly dimFontUseWorldSize: boolean;
  readonly dimFontWorldSize: number;
}

class BlankArchiveBuilder {
  private buf = new Uint8Array(8192);
  private len = 0;
  private scratch = new DataView(new ArrayBuffer(8));
  nextSlot = 1;
  readonly classSlot: Record<string, number> = {};

  constructor(private readonly d: ClassicDefaults) {}

  toUint8Array(): Uint8Array {
    return this.buf.slice(0, this.len);
  }

  private reserve(extra: number): void {
    const needed = this.len + extra;
    if (needed <= this.buf.length) return;
    let cap = this.buf.length * 2;
    while (cap < needed) cap *= 2;
    const next = new Uint8Array(cap);
    next.set(this.buf.subarray(0, this.len));
    this.buf = next;
  }

  private appendBytes(src: ArrayLike<number>): void {
    this.reserve(src.length);
    for (let i = 0; i < src.length; i++) {
      this.buf[this.len++] = src[i] & 0xff;
    }
  }

  private u8(value: number): void {
    this.reserve(1);
    this.buf[this.len++] = value & 0xff;
  }

  private u16(value: number): void {
    this.reserve(2);
    this.buf[this.len++] = value & 0xff;
    this.buf[this.len++] = (value >>> 8) & 0xff;
  }

  private u32(value: number): void {
    this.reserve(4);
    const v = value >>> 0;
    this.buf[this.len++] = v & 0xff;
    this.buf[this.len++] = (v >>> 8) & 0xff;
    this.buf[this.len++] = (v >>> 16) & 0xff;
    this.buf[this.len++] = (v >>> 24) & 0xff;
  }

  private i32(value: number): void {
    this.u32(value >>> 0);
  }

  private u64(value: number): void {
    this.u32(value >>> 0);
    this.u32(Math.floor(value / 0x100000000) >>> 0);
  }

  private f32(value: number): void {
    this.scratch.setFloat32(0, value, true);
    this.reserve(4);
    for (let i = 0; i < 4; i++) this.buf[this.len++] = this.scratch.getUint8(i);
  }

  private f64(value: number): void {
    this.scratch.setFloat64(0, value, true);
    this.reserve(8);
    for (let i = 0; i < 8; i++) this.buf[this.len++] = this.scratch.getUint8(i);
  }

  private rgba(r: number, g: number, b: number, a = 255): void {
    this.reserve(4);
    this.buf[this.len++] = r & 0xff;
    this.buf[this.len++] = g & 0xff;
    this.buf[this.len++] = b & 0xff;
    this.buf[this.len++] = a & 0xff;
  }

  private uuid(canonicalGuid: string): void {
    this.appendBytes(uuidToBytesLe(canonicalGuid));
  }

  private str(text: string): void {
    this.appendBytes(encodeUtf16Str(text));
  }

  private zeros(count: number): void {
    this.reserve(count);
    this.buf.fill(0, this.len, this.len + count);
    this.len += count;
  }

  private allocSlot(): number {
    const slot = this.nextSlot;
    this.nextSlot += 1;
    return slot;
  }

  private nullRef(): void {
    this.u16(0);
  }

  private backref(slot: number): void {
    this.u16(slot);
  }

  private newObject(className: string, schema: number): number {
    const existing = this.classSlot[className];
    if (existing === undefined) {
      this.u16(0xffff);
      this.u16(schema);
      this.u16(className.length);
      this.reserve(className.length);
      for (let i = 0; i < className.length; i++) {
        this.buf[this.len++] = className.charCodeAt(i) & 0x7f;
      }
      this.classSlot[className] = this.allocSlot();
      return this.allocSlot();
    }
    this.u16(0x8000 | existing);
    return this.allocSlot();
  }

  private encodePid(pid: number): void {
    let mask = 0;
    const payload: number[] = [];
    let rem = pid;
    for (let bit = 0; bit < 8; bit++) {
      const byteVal = rem & 0xff;
      rem = Math.floor(rem / 256);
      if (byteVal !== 0) {
        mask |= 1 << bit;
        payload.push(byteVal);
      }
    }
    this.u8(mask);
    this.appendBytes(payload);
  }

  private entityPreamble(pid = 0): void {
    this.nullRef();
    this.encodePid(pid);
  }

  private writeAttrEntry(key: string, tag: number, value: number | boolean | string): number {
    this.str(key);
    this.u8(tag);
    const valOffset = this.len;
    if (tag === ATTR_BOOL) {
      this.u8(value ? 1 : 0);
    } else if (tag === ATTR_INT32) {
      this.i32(Number(value));
    } else if (tag === ATTR_TIME) {
      this.u32(Number(value));
    } else if (tag === ATTR_DOUBLE) {
      this.f64(Number(value));
    } else if (tag === ATTR_STRING) {
      this.str(String(value));
    } else {
      throw new Error(`unsupported attribute tag 0x${tag.toString(16)}`);
    }
    return valOffset;
  }

  // ── document sections ────────────────────────────────────────────────────

  writeFileHeader(): number {
    this.str(FILE_MAGIC_TEXT);
    this.str(VERSION_STRING_V17);
    const modelGuidOffset = this.len;
    this.uuid(this.d.modelGuid);
    this.str(''); // saved file path string (empty in a fresh document)
    this.u32(this.d.saveTimestamp);
    return modelGuidOffset;
  }

  writeVersionMap(): void {
    this.newObject('CVersionMap', 0);
    for (const [clsName, schemaVer] of VERSION_MAP_V17) {
      this.str(clsName);
      this.u32(schemaVer);
    }
    this.str(VERSION_MAP_SENTINEL);
  }

  writeModelPreamble(): [number, number] {
    this.u32(0); // model header word 0
    this.u32(1); // model header format flag (1 in v17+)
    this.u32(UTF16LE_CODEPAGE);
    this.u32(0); // preview thumbnail status (0 = none)
    const pidCounterOffset = this.len;
    this.u64(INITIAL_NEXT_PERSISTENT_ID);
    this.nullRef(); // null model preview CDib pointer
    this.u32(1); // post-thumbnail model flag
    this.zeros(7); // reserved pre-behavior model header bytes (all 0)
    const noScaleMaskOffset = this.len;
    this.u32(this.d.noScaleMask);
    this.str(this.d.modelDescription);
    this.u32(3); // options-manager format version
    return [pidCounterOffset, noScaleMaskOffset];
  }

  writeOptionsProviders(): Record<string, number> {
    const d = this.d;
    this.u32(4); // four named SUOptionsProvider tables follow

    // 1. NamedOptions (empty)
    this.str('NamedOptions');
    this.str('');

    // 2. PageOptions
    this.str('PageOptions');
    this.writeAttrEntry('ShowTransition', ATTR_BOOL, d.showTransition);
    this.writeAttrEntry('TransitionTime', ATTR_DOUBLE, d.transitionTime);
    this.str('');

    // 3. SlideshowOptions
    this.str('SlideshowOptions');
    this.writeAttrEntry('LoopSlideshow', ATTR_BOOL, d.loopSlideshow);
    this.writeAttrEntry('SlideTime', ATTR_DOUBLE, d.slideTime);
    this.str('');

    // 4. UnitsOptions
    this.str('UnitsOptions');
    const unitOffsets: Record<string, number> = {};
    unitOffsets.LengthPrecision = this.writeAttrEntry('LengthPrecision', ATTR_INT32, d.lengthPrecision);
    unitOffsets.LengthFormat = this.writeAttrEntry('LengthFormat', ATTR_INT32, d.lengthFormat);
    unitOffsets.LengthUnit = this.writeAttrEntry('LengthUnit', ATTR_INT32, d.lengthUnit);
    this.writeAttrEntry('LengthSnapEnabled', ATTR_BOOL, d.lengthSnapEnabled);
    this.writeAttrEntry('LengthSnapLength', ATTR_DOUBLE, d.lengthSnapLength);
    this.writeAttrEntry('AnglePrecision', ATTR_INT32, d.anglePrecision);
    this.writeAttrEntry('AngleSnapEnabled', ATTR_BOOL, d.angleSnapEnabled);
    this.writeAttrEntry('SnapAngle', ATTR_DOUBLE, d.snapAngle);
    this.writeAttrEntry('SuppressUnitsDisplay', ATTR_BOOL, d.suppressUnitsDisplay);
    this.writeAttrEntry('ForceInchDisplay', ATTR_BOOL, d.forceInchDisplay);
    unitOffsets.AreaUnit = this.writeAttrEntry('AreaUnit', ATTR_INT32, d.areaUnit);
    unitOffsets.VolumeUnit = this.writeAttrEntry('VolumeUnit', ATTR_INT32, d.volumeUnit);
    this.writeAttrEntry('AreaPrecision', ATTR_INT32, d.areaPrecision);
    this.writeAttrEntry('VolumePrecision', ATTR_INT32, d.volumePrecision);
    this.str('');
    return unitOffsets;
  }

  writeModelProperties(): void {
    // CAttributeContainer holding one CAttributeNamed("ModelProperties")
    this.newObject('CAttributeContainer', 0);
    this.entityPreamble(0);

    this.newObject('CAttributeNamed', 1);
    this.entityPreamble(0);
    this.u32(0); // CAttribute flags
    this.str('ModelProperties');
    this.writeAttrEntry('IsClassified', ATTR_BOOL, false);
    this.writeAttrEntry('IsDynamic', ATTR_BOOL, false);
    this.writeAttrEntry('IsLive', ATTR_BOOL, false);
    this.str(''); // end of CAttributeNamed entries

    this.nullRef(); // end of CAttributeContainer children
    this.zeros(6); // three null u16 fields before model CCamera
  }

  writeModelCamera(): [number, number] {
    const d = this.d;
    this.newObject('CCamera', 5);
    const bodyOffset = this.len;
    const body = packCameraBody({
      eye: d.cameraEye,
      target: d.cameraTarget,
      up: d.cameraUp,
      clipNear: d.cameraClipNear,
      clipFar: d.cameraClipFar,
      perspective: d.cameraPerspective,
      fov: d.cameraFov,
      orthoHeight: d.cameraOrthoHeight,
      windowParams: d.cameraWindowParams,
      aspectRatio: d.cameraAspectRatio,
      fovIsHeight: d.cameraFovIsHeight,
      cameraFlag: d.cameraFlag,
      description: d.cameraDescription,
      imageWidth: d.cameraImageWidth,
      is2d: d.cameraIs2d,
      scale2d: d.cameraScale2d,
      center2d: d.cameraCenter2d,
    });
    this.appendBytes(body);
    return [bodyOffset, body.length];
  }

  writeRenderingOptions(): [number, number, Array<readonly [number, number, boolean]>] {
    this.entityPreamble(0); // CRenderingOptions CEntity preamble
    const roStart = this.len;
    const fields: Array<[number, number, boolean]> = [];
    const overrides = this.d.workingStyleItems;

    const styleU8 = (defaultVal: number, styleItem?: number): number => {
      if (styleItem !== undefined && overrides.has(styleItem)) {
        return overrides.get(styleItem)! !== 0.0 ? 1 : 0;
      }
      return defaultVal;
    };
    const styleU32 = (defaultVal: number, styleItem?: number): number => {
      if (styleItem !== undefined && overrides.has(styleItem)) {
        return Math.trunc(overrides.get(styleItem)!) >>> 0;
      }
      return defaultVal;
    };
    const styleF64 = (defaultVal: number, styleItem: number): number =>
      overrides.has(styleItem) ? overrides.get(styleItem)! : defaultVal;

    const roU8 = (val: number, styleItem?: number): void => {
      if (styleItem !== undefined) fields.push([styleItem, this.len, true]);
      this.u8(styleU8(val, styleItem));
    };
    const roU32 = (val: number, styleItem?: number): void => {
      if (styleItem !== undefined) fields.push([styleItem, this.len, false]);
      this.u32(styleU32(val, styleItem));
    };
    const roRgba = (rgba: BlankRgba4, styleItem?: number): void => {
      if (styleItem !== undefined) {
        fields.push([styleItem, this.len, false]);
        if (overrides.has(styleItem)) {
          const [r, g, b, a] = unpackAbgr(overrides.get(styleItem)!);
          this.rgba(r, g, b, a);
          return;
        }
      }
      this.rgba(rgba[0], rgba[1], rgba[2], rgba[3]);
    };

    const d = this.d;
    roU32(2, 2001);                               // RenderMode: ShadedWithTextures
    roU8(0, 2004);                                // ModelTransparency (X-ray)
    roU8(1, 2005);                                // MaterialTransparency
    roU8(0, 1012);                                // JitterEdges
    roU32(1, 1000);                               // EdgeDisplayMode: show edges
    roRgba(DEFAULT_BACKGROUND_COLOR, 4000);       // BackgroundColor
    roRgba(DEFAULT_FOREGROUND_COLOR, 1014);       // ForegroundColor
    roRgba(DEFAULT_HIGHLIGHT_COLOR, 7000);        // HighlightColor
    roRgba(DEFAULT_CONSTRUCTION_COLOR, 7002);     // ConstructionColor
    roU8(d.displayShadows ? 1 : 0);               // DisplayShadows
    roU8(d.displayInstanceAxes ? 1 : 0);          // DisplayInstanceAxes
    roU8(0, 7011);                                // DisplayColorByLayer (Color by Tag)
    roU8(1, 2007);                                // Texture
    roU32(1, 1002);                               // EdgeColorMode: all same
    roU8(0, 1004);                                // ExtendLines
    roU32(4, 1005);                               // LineExtension: 4 px
    roU8(1, 1006);                                // DrawSilhouettes (Profiles)
    roU32(2, 1007);                               // SilhouetteWidth: 2 px
    roU8(0, 1008);                                // DrawDepthQue
    roU32(3, 1009);                               // DepthQueWidth: 3 px
    roU8(0, 1010);                                // DrawLineEnds (Endpoints)
    roU32(4, 1011);                               // LineEndWidth: 4 px
    roU8(d.drawProfilesOnly ? 1 : 0);             // DrawProfilesOnly
    roU8(0, 7010);                                // DrawHidden
    this.u32(0);                                  // reserved rendering-options word (0)
    roRgba(DEFAULT_FACE_FRONT_COLOR, 2002);       // FaceFrontColor
    roRgba(DEFAULT_FACE_BACK_COLOR, 2003);        // FaceBackColor
    this.f64(d.inactiveFade);                     // InactiveFade
    this.f64(d.instanceFade);                     // InstanceFade
    roU8(d.inactiveHidden ? 1 : 0);               // InactiveHidden
    roU8(d.instanceHidden ? 1 : 0);               // InstanceHidden
    roU8(d.displayFog ? 1 : 0);                   // DisplayFog
    roRgba(d.fogColor);                           // FogColor
    roU8(d.fogUseBkColor ? 1 : 0);                // FogUseBkColor
    this.f64(d.fogStartDist);                     // FogStartDist (-1 = automatic)
    this.f64(d.fogEndDist);                       // FogEndDist (-1 = automatic)
    this.u32(1);                                  // fog / stroke mode constant (1)
    roU32(0, 1001);                               // EdgeType: standard strokes
    roU8(1, 7008);                                // DisplaySketchAxes
    roU8(d.displayText ? 1 : 0);                  // DisplayText
    roU8(d.displayDims ? 1 : 0);                  // DisplayDims
    roU8(0, 7012);                                // HideConstructionGeometry
    roRgba(DEFAULT_SKY_COLOR, 4001);              // SkyColor
    roRgba(DEFAULT_HORIZON_COLOR, 4007);          // HorizonColor
    roRgba(DEFAULT_GROUND_COLOR, 4003);           // GroundColor
    roU8(0, 4002);                                // DrawHorizon
    roU8(0, 4004);                                // DrawGround
    roU8(1, 4006);                                // DrawUnderground
    roU32(50, 4005);                              // GroundTransparency: 50
    roRgba(DEFAULT_SECTION_ACTIVE_COLOR, 7003);   // SectionActiveColor
    roRgba(DEFAULT_SECTION_INACTIVE_COLOR, 7004); // SectionInactiveColor
    roRgba(DEFAULT_SECTION_CUT_COLOR, 7005);      // SectionDefaultCutColor
    roU32(3, 7014);                               // SectionCutWidth: 3 px
    this.u32(styleU32(3, 7013));                  // SectionDisplayMode: planes (1) | cuts (2)
    roU32(0, 2006);                               // TransparencySort: faster (0)
    this.u8(styleU8(1, 1016));                    // edge halo flag (style item 1016)
    this.f64(d.creaseAngleRad);                   // 15 deg in radians (crease / halo angle)
    roU8(d.showViewName ? 1 : 0);                 // ShowViewName: true
    roRgba(DEFAULT_LOCKED_COLOR, 7001);           // LockedColor
    roU8(0, 5000);                                // DisplayWatermarks: false
    this.f64(styleF64(0.5, 2008));                // transparency factor (style item 2008)
    roU8(0, 1015);                                // DrawBackEdges
    this.u8(styleU8(1, 8000));                    // Match Photo background image (item 8000)
    this.f64(styleF64(1.0, 8001));                // Match Photo background opacity (item 8001)
    this.u8(styleU8(0, 8002));                    // Match Photo foreground photo (item 8002)
    this.f64(styleF64(0.5, 8003));                // Match Photo foreground opacity (item 8003)

    const roLen = this.len - roStart;
    fields.sort((a, b) => a[0] - b[0]);
    return [roStart, roLen, fields];
  }

  writeComponentAndMaterialManager(): [number, number, number] {
    this.u32(0); // post-rendering-options word 0
    this.u32(1); // post-rendering-options word 1
    if (this.d.geoReferenceEntries.length > 0) {
      this.newObject('CAttributeContainer', 0);
      this.entityPreamble(0);
      this.newObject('CAttributeNamed', 1);
      this.entityPreamble(0);
      this.u32(0);
      this.str('GeoReference');
      for (const [k, tag, val] of this.d.geoReferenceEntries) {
        this.writeAttrEntry(k, tag, val);
      }
      this.str('');
      this.u32(0);
      this.nullRef();
      this.encodePid(0);
    } else {
      this.entityPreamble(0); // CSketchUpModel CEntity preamble (null model attributes)
    }
    this.zeros(3); // CComponent base header pad (offsets 0..2)
    this.u8(1); // CComponent base flag 0
    this.u8(1); // CComponent base flag 1
    this.entityPreamble(0); // CMaterialManager CEntity preamble
    this.zeros(5); // CMaterialManager header pad
    const materialCountPos = this.len;
    this.u32(0); // material_count = 0
    const materialInsertPos = this.len;
    const materialBaseSlot = this.nextSlot;
    return [materialCountPos, materialInsertPos, materialBaseSlot];
  }

  writeLayerManager(): [number, number, number, number, number, Record<string, number>] {
    this.nullRef(); // active material ref (null = default unpainted)
    this.entityPreamble(0); // CLayerManager CEntity preamble
    const layerCountPos = this.len;
    const origLayerCount = 1;
    this.u32(origLayerCount);

    // Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
    const layer0Slot = this.newObject('CLayer', 3);
    const middleClassSlot: Record<string, number> = { CLayer: this.classSlot.CLayer };
    this.entityPreamble(LAYER0_PID);
    this.str('Layer0');
    this.u8(this.d.layer0Hidden ? 1 : 0);
    this.u16(0); // layer flags = 0
    this.encodePid(LAYER0_MATERIAL_PID);
    this.str('Layer_Layer0');
    this.u16(0x0100); // embedded layer-colour material flag (256)
    this.rgba(...this.d.layer0Color);
    this.str(''); // empty texture path
    this.u32(0); // colorize mode = 0
    this.u32(0); // colorize flags = 0
    this.f64(0.5); // default layer material alpha/transparency
    this.u8(0); // use_opacity = False
    this.u32(0); // layer trailer word = 0

    const layerInsertPos = this.len;
    const layerWriterBaseSlot = this.nextSlot;
    const activeLayerRefPos = this.len;
    this.backref(layer0Slot); // active layer back-ref -> Layer0
    return [
      layerCountPos,
      origLayerCount,
      layerInsertPos,
      layerWriterBaseSlot,
      activeLayerRefPos,
      middleClassSlot,
    ];
  }

  writeDefinitionAndRootLists(): [number, number, number, number, number, number] {
    const defCountPos = this.len;
    const origDefCount = 0;
    this.u32(origDefCount);

    const rootCountPos = this.len;
    const origRootCount = 0;
    this.u32(origRootCount);

    const tailPos = this.len;
    const scaffoldNextSlot = this.nextSlot;
    return [defCountPos, origDefCount, rootCountPos, origRootCount, tailPos, scaffoldNextSlot];
  }

  writeShadowInfo(tailPos: number): [number, number, number] {
    const d = this.d;
    this.u32(0); // root CRelationship list count = 0
    this.u16(0); // root component closing word = 0
    this.entityPreamble(0); // CShadowInfo CEntity preamble

    const shadowStart = this.len;
    this.u32(d.shadowTime);
    this.u8(d.daylightSavings ? 1 : 0);
    this.str(d.city);
    this.str(d.country);
    this.f64(d.longitude);
    this.f64(d.latitude);
    this.f64(d.tzOffset);
    this.f64(d.northAngle);
    this.f64(d.northDirX);
    this.f64(d.northDirY);
    this.u8(d.displayNorth ? 1 : 0);
    this.u8(d.displayOnAllFaces ? 1 : 0);
    this.u8(d.displayOnGroundPlane ? 1 : 0);
    this.u8(d.edgesCastShadows ? 1 : 0);
    this.u32(d.shadowLight);
    this.u32(d.shadowDark);
    const shadowLen = this.len - shadowStart;

    const pageListTailRel = this.len - tailPos;
    this.u8(d.useSunForAllShading ? 1 : 0);
    return [shadowStart - tailPos, shadowLen, pageListTailRel];
  }

  writePageList(): void {
    this.entityPreamble(0); // CPageList CEntity preamble
    this.u32(0); // page_count = 0
    this.nullRef(); // selected_page_ref = null
  }

  writeModelAxes(): void {
    this.zeros(3); // page-list closing bytes (0)
    this.entityPreamble(0); // CSketchCS CEntity preamble
    this.u8(1); // axis flag 0
    this.u8(1); // axis flag 1
    this.zeros(5); // axis header pad
    this.f64(0.0); // origin.x
    this.f64(0.0); // origin.y
    this.f64(0.0); // origin.z
    this.f64(1.0); // x_axis.x
    this.f64(0.0); // x_axis.y
    this.f64(0.0); // x_axis.z
    this.f64(0.0); // y_axis.x
    this.f64(1.0); // y_axis.y
    this.f64(0.0); // y_axis.z
    this.f64(0.0); // z_axis.x
    this.f64(0.0); // z_axis.y
    this.f64(1.0); // z_axis.z
    this.zeros(68); // empty post-axes model tables before CDimensionStyle
  }

  private writeSkFont(
    faceName: string,
    pointSize: number,
    pid: number,
    flags = 0,
    useWorldSize = false,
    worldSize = 1.0
  ): number {
    const slot = this.newObject('CSkFont', 1);
    this.entityPreamble(pid);
    this.str(faceName);
    this.u16(flags);
    this.u32(pointSize);
    this.u8(useWorldSize ? 1 : 0);
    this.f64(worldSize);
    return slot;
  }

  writeDimensionStyle(): number {
    const d = this.d;
    this.entityPreamble(0); // CDimensionStyle CEntity preamble
    const dimFontSlot = this.writeSkFont(
      d.dimFontName,
      d.dimFontPointSize,
      DIM_STYLE_FONT_PID,
      d.dimFontFlags,
      d.dimFontUseWorldSize,
      d.dimFontWorldSize
    );
    this.u8(0); // has_3d = False
    this.u8(1); // dimension text visibility / placement flag
    this.u32(4); // extension_line_offset = 4
    this.u32(8); // extension_line_overshoot = 8
    this.u32(1); // line_weight = 1
    this.u32(3); // arrow_type = 3 (closed arrow)
    this.u32(8); // arrow_size = 8
    this.u8(0); // highlight_non_associative = False
    this.rgba(...DEFAULT_LOCKED_COLOR);
    this.u8(1); // show_radial_prefix = True
    this.u8(0); // hide_out_of_plane = False
    this.f64(0.5); // hide_out_of_plane_value = 0.5
    this.u8(0); // hide_small = False
    this.f64(8.0); // hide_small_value = 8.0
    this.rgba(48, 48, 48, 255); // dimension colour = dark charcoal
    this.u8(0); // use_text_color = False
    this.zeros(3); // text alignment / flags = 0
    this.u8(1); // show_units = True
    this.zeros(3); // dimension-style trailer pad
    return dimFontSlot;
  }

  writeTextStyleAndFontManager(tailPos: number, dimFontSlot: number): number[] {
    const d = this.d;
    const fontRefs: number[] = [];
    this.entityPreamble(0); // CTextStyle CEntity preamble

    // Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots grow.
    fontRefs.push(this.len - tailPos);
    const textFontSlot = this.writeSkFont(
      d.textFontName,
      d.textFontPointSize,
      TEXT_STYLE_FONT_PID,
      d.textFontFlags,
      d.textFontUseWorldSize,
      d.textFontWorldSize
    );
    this.u32(2); // leader_type = 2 (pushpin)
    this.u32(1); // display_leader = 1
    this.u8(0); // text-style flag = 0
    this.u32(3); // arrow_type = 3 (closed arrow)
    this.u8(1); // leader visibility flag = 1
    this.rgba(32, 32, 32, 255); // text colour = dark charcoal
    this.rgba(32, 32, 32, 255); // leader colour = dark charcoal
    fontRefs.push(this.len - tailPos);
    this.backref(textFontSlot);

    // CFontManager: [preamble][count = 2][dimFont ref][textFont ref][closing u16 = 0]
    this.entityPreamble(0);
    this.u32(2);
    fontRefs.push(this.len - tailPos);
    this.backref(dimFontSlot);
    fontRefs.push(this.len - tailPos);
    this.backref(textFontSlot);
    this.u16(0);
    return fontRefs;
  }

  private writeStyleProperties(
    properties: ReadonlyArray<StylePropertyDef>,
    overrides: ReadonlyMap<number, number>
  ): number {
    this.u32(properties.length);
    const itemsStart = this.len;
    for (const [keyId, kind, defaultVal] of properties) {
      this.u32(keyId);
      if (kind === null) {
        this.u32(0);
        continue;
      }
      const value = overrides.has(keyId) ? overrides.get(keyId)! : defaultVal;
      this.u32(1);
      this.u32(kind);
      if (kind === STYLE_BOOL) {
        this.u8(value !== 0.0 ? 1 : 0);
      } else if (kind === STYLE_UINT32) {
        this.u32(Math.trunc(value) >>> 0);
      } else if (kind === STYLE_FLOAT32) {
        this.f32(value);
      } else if (kind === STYLE_FLOAT64) {
        this.f64(value);
      } else {
        throw new Error(`unsupported style property kind ${kind}`);
      }
    }
    return itemsStart;
  }

  private writeSkpStyle(
    name: string,
    description: string,
    guid: string,
    pid: number,
    overrides: ReadonlyMap<number, number>
  ): [number, number, number] {
    const slot = this.newObject('CSkpStyle', 2);
    this.entityPreamble(pid);
    const guidOffset = this.len;
    this.uuid(guid);
    this.str(''); // source .style path
    this.u32(3); // style format version = 3
    this.str(name);
    this.str(description);
    const itemsOffset = this.writeStyleProperties(DEFAULT_STYLE_PROPERTIES, overrides);
    return [slot, guidOffset, itemsOffset];
  }

  writeStyleManager(
    tailPos: number
  ): [number, [number, number], number, number, number, number, number] {
    const d = this.d;
    this.entityPreamble(0); // CSkpStyleManager CEntity preamble
    this.u32(1); // saved style count = 1

    const styleObjectTailRel = this.len - tailPos;
    const [savedSlot, savedGuidOff, savedItemsOff] = this.writeSkpStyle(
      d.savedStyleName,
      d.savedStyleDescription,
      d.savedStyleGuid,
      SAVED_STYLE_PID,
      d.savedStyleItems
    );

    const selectedRefTailRel = this.len - tailPos;
    this.backref(savedSlot); // selected saved style back-ref

    const workingRefTailRel = this.len - tailPos;
    const [, workingGuidOff, workingItemsOff] = this.writeSkpStyle(
      d.workingStyleName,
      d.workingStyleDescription,
      d.workingStyleGuid,
      0,
      d.workingStyleItems
    );

    this.u8(d.activeStyleChanged ? 1 : 0);
    return [
      styleObjectTailRel,
      [selectedRefTailRel, workingRefTailRel],
      savedGuidOff - tailPos,
      workingGuidOff - tailPos,
      savedItemsOff - tailPos,
      workingItemsOff - tailPos,
      DEFAULT_STYLE_PROPERTIES.length,
    ];
  }

  writeWatermarkManagerAndTrailer(): void {
    const displayWm = (this.d.workingStyleItems.get(5000) ?? 0.0) !== 0.0;
    this.entityPreamble(0); // CWatermarkManager CEntity preamble
    this.u32(0); // watermark_count = 0
    this.u32(0); // watermark flags / selection = 0
    this.u8(displayWm ? 1 : 0);
    this.u32(0); // closing model trailer = 0
  }
}

/**
 * Build the empty classic SketchUp 2017 (v17) document and return its
 * serialized bytes alongside every splice offset and slot index.
 */
export function buildBlankV17(defaults?: Partial<ClassicDefaults>): BlankDocument {
  const d: ClassicDefaults = defaults ? { ...defaultClassicDefaults(), ...defaults } : defaultClassicDefaults();
  const b = new BlankArchiveBuilder(d);
  const modelGuidOffset = b.writeFileHeader();
  b.writeVersionMap();
  const [pidCounterOffset, noScaleMaskOffset] = b.writeModelPreamble();
  const unitOptionOffsets = b.writeOptionsProviders();
  b.writeModelProperties();
  const [cameraBodyOffset, cameraBodyLen] = b.writeModelCamera();
  const [roOffset, roLen, roFields] = b.writeRenderingOptions();
  const [matCountPos, matInsertPos, matBaseSlot] = b.writeComponentAndMaterialManager();
  const [
    layerCountPos,
    origLayerCount,
    layerInsertPos,
    layerWriterBaseSlot,
    activeLayerRefPos,
    scaffoldClassSlot,
  ] = b.writeLayerManager();
  const [
    defCountPos,
    origDefCount,
    rootCountPos,
    origRootCount,
    tailPos,
    scaffoldNextSlot,
  ] = b.writeDefinitionAndRootLists();
  const [shadowTailRel, shadowLen, pageListTailRel] = b.writeShadowInfo(tailPos);
  b.writePageList();
  b.writeModelAxes();
  const dimFontSlot = b.writeDimensionStyle();
  const fontTailRefs = b.writeTextStyleAndFontManager(tailPos, dimFontSlot);
  const [
    styleObjectTailRel,
    styleTailRefs,
    savedGuidTailRel,
    workingGuidTailRel,
    savedItemsTailRel,
    workingItemsTailRel,
    styleItemCount,
  ] = b.writeStyleManager(tailPos);
  b.writeWatermarkManagerAndTrailer();

  return {
    data: b.toUint8Array(),
    modelGuidOffset,
    pidCounterOffset,
    nextPid: INITIAL_NEXT_PERSISTENT_ID,
    noScaleMaskOffset,
    unitOptionOffsets,
    attrContainerSlot: b.classSlot.CAttributeContainer,
    attributeNamedSlot: b.classSlot.CAttributeNamed,
    ccameraSlot: b.classSlot.CCamera,
    cameraBodyOffset,
    cameraBodyLen,
    renderingOptionsOffset: roOffset,
    renderingOptionsLen: roLen,
    renderingOptionFields: roFields,
    materialCountPos: matCountPos,
    materialInsertPos: matInsertPos,
    materialBaseSlot: matBaseSlot,
    layerCountPos,
    origLayerCount,
    layerInsertPos,
    layerWriterBaseSlot,
    activeLayerRefPos,
    defCountPos,
    origDefCount,
    rootCountPos,
    origRootCount,
    tailPos,
    scaffoldNextSlot,
    scaffoldClassSlot,
    shadowInfoTailRel: shadowTailRel,
    shadowInfoLen: shadowLen,
    pageListTailRel,
    fontTailRefs,
    styleObjectTailRel,
    styleTailRefs,
    tailRefPositions: [...fontTailRefs, ...styleTailRefs],
    savedStyleGuidTailRel: savedGuidTailRel,
    workingStyleGuidTailRel: workingGuidTailRel,
    savedStyleItemsTailRel: savedItemsTailRel,
    workingStyleItemsTailRel: workingItemsTailRel,
    styleItemCount,
    dimFontName: d.dimFontName,
    dimFontFlags: d.dimFontFlags,
    dimFontPointSize: d.dimFontPointSize,
    dimFontUseWorldSize: d.dimFontUseWorldSize,
    dimFontWorldSize: d.dimFontWorldSize,
  };
}

// ── classic defaults extraction for openExisting() ───────────────────────

function findSubarray(
  haystack: Uint8Array,
  needle: ArrayLike<number>,
  start = 0,
  end = haystack.length
): number {
  const nLen = needle.length;
  if (nLen === 0 || end - start < nLen) return -1;
  const limit = end - nLen;
  for (let i = start; i <= limit; i++) {
    let ok = true;
    for (let j = 0; j < nLen; j++) {
      if (haystack[i + j] !== needle[j]) {
        ok = false;
        break;
      }
    }
    if (ok) return i;
  }
  return -1;
}

function findClassDecl(raw: Uint8Array, className: string, minSchema: number, maxSchema: number): number {
  const nameLen = className.length;
  const limit = raw.length - (6 + nameLen);
  for (let i = 0; i <= limit; i++) {
    if (raw[i] !== 0xff || raw[i + 1] !== 0xff) continue;
    const schema = raw[i + 2] | (raw[i + 3] << 8);
    if (schema < minSchema || schema > maxSchema) continue;
    const nlen = raw[i + 4] | (raw[i + 5] << 8);
    if (nlen !== nameLen) continue;
    let match = true;
    for (let k = 0; k < nameLen; k++) {
      if (raw[i + 6 + k] !== className.charCodeAt(k)) {
        match = false;
        break;
      }
    }
    if (match) return i;
  }
  return -1;
}

function readUtf16At(data: Uint8Array, dv: DataView, pos: number): [string, number] | null {
  if (
    pos + 4 > data.length ||
    data[pos] !== 0xff ||
    data[pos + 1] !== 0xfe ||
    data[pos + 2] !== 0xff
  ) {
    return null;
  }
  let count = data[pos + 3];
  let p = pos + 4;
  if (count === 0xff) {
    if (p + 2 > data.length) return null;
    count = dv.getUint16(p, true);
    p += 2;
    if (count === 0xffff) {
      if (p + 4 > data.length) return null;
      count = dv.getUint32(p, true);
      p += 4;
    }
  }
  const end = p + 2 * count;
  if (end > data.length || count > 16384) return null;
  let text = '';
  for (let i = 0; i < count; i++) {
    text += String.fromCharCode(dv.getUint16(p + i * 2, true));
  }
  return [text, end];
}

function skipPidAt(data: Uint8Array, pos: number, hasPid: boolean): number | null {
  if (!hasPid) return pos;
  if (pos >= data.length) return null;
  let mask = data[pos];
  let p = pos + 1;
  while (mask !== 0) {
    p += mask & 1;
    mask >>>= 1;
  }
  return p <= data.length ? p : null;
}

function parseSkFontBodyAt(
  data: Uint8Array,
  dv: DataView,
  pos: number,
  hasPid: boolean,
  hasPreamble = true
): [string, number, number, boolean, number, number] | null {
  let p0: number | null;
  if (hasPreamble) {
    if (pos + 2 > data.length || dv.getUint16(pos, true) !== 0) return null;
    p0 = skipPidAt(data, pos + 2, hasPid);
    if (p0 === null) return null;
  } else {
    p0 = pos;
  }
  const faceRes = readUtf16At(data, dv, p0);
  if (faceRes === null) return null;
  const [faceName, p] = faceRes;
  if (faceName.length < 1 || faceName.length > 128) return null;
  for (let i = 0; i < faceName.length; i++) {
    if (faceName.charCodeAt(i) < 32) return null;
  }
  if (p + 15 > data.length) return null;
  const flags = dv.getUint16(p, true);
  const pointSize = dv.getUint32(p + 2, true);
  const useWorldU8 = data[p + 6];
  const worldSize = dv.getFloat64(p + 7, true);
  if (flags > 15 || pointSize < 1 || pointSize > 512 || useWorldU8 > 1) return null;
  if (!Number.isFinite(worldSize) || worldSize <= 0.0 || worldSize > 1e6) return null;
  return [faceName, flags, pointSize, useWorldU8 !== 0, worldSize, p + 15];
}

function parseRenderingOptionsAt(
  raw: Uint8Array,
  dv: DataView,
  pos: number,
  ver: number,
  roSchema: number,
  hasPid: boolean,
  defaults: ClassicDefaults,
  seedPreStyleDefaults: boolean
): boolean {
  let rp: number;
  if (ver >= 6) {
    if (pos + 2 > raw.length || dv.getUint16(pos, true) !== 0) return false;
    const skipped = skipPidAt(raw, pos + 2, hasPid);
    if (skipped === null) return false;
    rp = skipped;
  } else {
    rp = pos;
  }

  const need = (n: number): boolean => rp + n <= raw.length;
  if (!need(45)) return false;

  const styleOut = new Map<number, number>();
  if (seedPreStyleDefaults) {
    styleOut.set(1008, 0.0);
    styleOut.set(1009, 4.0);
    styleOut.set(1010, 0.0);
    styleOut.set(1011, 5.0);
    styleOut.set(1001, 0.0);
    styleOut.set(7008, 1.0);
    styleOut.set(7012, 0.0);
    styleOut.set(4007, packAbgr(0, 0, 0, 0));
    styleOut.set(7001, packAbgr(255, 0, 0, 255));
    styleOut.set(5000, 1.0);
    styleOut.set(2008, 0.5);
    styleOut.set(1015, 0.0);
  }

  const renderMode = dv.getUint32(rp, true);
  rp += 4;
  if (renderMode > 6) return false;
  styleOut.set(2001, renderMode);

  const modelTransp = raw[rp];
  const matTransp = raw[rp + 1];
  rp += 2;
  if (modelTransp > 1 || matTransp > 1) return false;
  styleOut.set(2004, modelTransp !== 0 ? 1.0 : 0.0);
  styleOut.set(2005, matTransp !== 0 ? 1.0 : 0.0);

  if (!need(1)) return false;
  const jitter = raw[rp++];
  if (jitter > 1) return false;
  styleOut.set(1012, jitter !== 0 ? 1.0 : 0.0);

  if (roSchema >= 38) {
    if (!need(1) || raw[rp] > 1) return false;
    rp += 1; // SectionCutDrawEdges (v19+)
  }

  if (!need(24)) return false;
  const edgeDisp = dv.getUint32(rp, true);
  rp += 4;
  if (edgeDisp > 4) return false;
  styleOut.set(1000, edgeDisp);

  for (const sid of [4000, 1014, 7000, 7002]) {
    styleOut.set(sid, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
    rp += 4;
  }

  if (!need(18)) return false;
  const dispShadows = raw[rp];
  const dispInstAxes = raw[rp + 1];
  const cbt = raw[rp + 2];
  const texFlag = raw[rp + 3];
  rp += 4;
  if (Math.max(dispShadows, dispInstAxes, cbt, texFlag) > 1) return false;
  const edgeColorMode = dv.getUint32(rp, true);
  rp += 4;
  const extendLines = raw[rp++];
  const lineExt = dv.getUint32(rp, true);
  rp += 4;
  const drawSil = raw[rp++];
  const silWidth = dv.getUint32(rp, true);
  rp += 4;
  if (extendLines > 1 || drawSil > 1 || edgeColorMode > 4) return false;

  styleOut.set(7011, cbt !== 0 ? 1.0 : 0.0);
  styleOut.set(2007, texFlag !== 0 ? 1.0 : 0.0);
  styleOut.set(1002, edgeColorMode);
  styleOut.set(1004, extendLines !== 0 ? 1.0 : 0.0);
  styleOut.set(1005, lineExt);
  styleOut.set(1006, drawSil !== 0 ? 1.0 : 0.0);
  styleOut.set(1007, silWidth);

  let drawProfilesOnly = 0;
  if (roSchema >= 28) {
    if (!need(11)) return false;
    const dq = raw[rp];
    const dqW = dv.getUint32(rp + 1, true);
    const le = raw[rp + 5];
    const leW = dv.getUint32(rp + 6, true);
    drawProfilesOnly = raw[rp + 10];
    rp += 11;
    if (Math.max(dq, le, drawProfilesOnly) > 1) return false;
    styleOut.set(1008, dq !== 0 ? 1.0 : 0.0);
    styleOut.set(1009, dqW);
    styleOut.set(1010, le !== 0 ? 1.0 : 0.0);
    styleOut.set(1011, leW);
  }

  if (!need(1)) return false;
  const drawHidden = raw[rp++];
  if (drawHidden > 1) return false;
  let drawHiddenObj = drawHidden;
  if (roSchema >= 39) {
    if (!need(1) || raw[rp] > 1) return false;
    drawHiddenObj = raw[rp++];
  }
  styleOut.set(7010, drawHidden !== 0 || drawHiddenObj !== 0 ? 1.0 : 0.0);
  styleOut.set(7017, drawHidden !== 0 ? 1.0 : 0.0);
  styleOut.set(7018, drawHiddenObj !== 0 ? 1.0 : 0.0);

  if (!need(30)) return false;
  rp += 4; // reserved u32
  styleOut.set(2002, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
  rp += 4;
  styleOut.set(2003, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
  rp += 4;
  const inactiveFade = dv.getFloat64(rp, true);
  const instanceFade = dv.getFloat64(rp + 8, true);
  rp += 16;
  const inactiveHidden = raw[rp];
  const instanceHidden = raw[rp + 1];
  rp += 2;
  if (!Number.isFinite(inactiveFade) || !Number.isFinite(instanceFade)) return false;
  if (inactiveHidden > 1 || instanceHidden > 1) return false;

  let displayFog = 0;
  let fogColor: BlankRgba4 = defaults.fogColor;
  let fogUseBk = 1;
  let fogStart = -1.0;
  let fogEnd = -1.0;
  let displayText = 1;
  let displayDims = 1;
  if (roSchema >= 32) {
    if (!need(34)) return false;
    displayFog = raw[rp];
    fogColor = [raw[rp + 1], raw[rp + 2], raw[rp + 3], raw[rp + 4]];
    fogUseBk = raw[rp + 5];
    fogStart = dv.getFloat64(rp + 6, true);
    fogEnd = dv.getFloat64(rp + 14, true);
    const edgeType = dv.getUint32(rp + 26, true);
    const dispAxes = raw[rp + 30];
    displayText = raw[rp + 31];
    displayDims = raw[rp + 32];
    const hideCgeom = raw[rp + 33];
    rp += 34;
    if (!Number.isFinite(fogStart) || !Number.isFinite(fogEnd)) return false;
    if (Math.max(displayFog, fogUseBk, dispAxes, displayText, displayDims, hideCgeom) > 1) return false;
    styleOut.set(1001, edgeType);
    styleOut.set(7008, dispAxes !== 0 ? 1.0 : 0.0);
    styleOut.set(7012, hideCgeom !== 0 ? 1.0 : 0.0);
  }

  if (!need(4)) return false;
  styleOut.set(4001, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
  rp += 4;
  if (roSchema >= 25) {
    if (!need(4)) return false;
    styleOut.set(4007, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
    rp += 4;
  }

  if (!need(31)) return false;
  styleOut.set(4003, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
  rp += 4;
  const drawHorizon = raw[rp];
  const drawGround = raw[rp + 1];
  const drawUnder = raw[rp + 2];
  rp += 3;
  if (Math.max(drawHorizon, drawGround, drawUnder) > 1) return false;
  const groundTransp = dv.getUint32(rp, true);
  rp += 4;
  styleOut.set(4002, drawHorizon !== 0 ? 1.0 : 0.0);
  styleOut.set(4004, drawGround !== 0 ? 1.0 : 0.0);
  styleOut.set(4006, drawUnder !== 0 ? 1.0 : 0.0);
  styleOut.set(4005, groundTransp);

  for (const sid of [7003, 7004, 7005]) {
    styleOut.set(sid, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
    rp += 4;
  }
  const secCutW = dv.getUint32(rp, true);
  const secDispMode = dv.getUint32(rp + 4, true);
  rp += 8;
  styleOut.set(7014, secCutW);
  styleOut.set(7013, secDispMode);

  if (roSchema >= 37) {
    if (!need(5)) return false;
    styleOut.set(7016, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
    const secFilled = raw[rp + 4];
    rp += 5;
    if (secFilled > 1) return false;
    styleOut.set(7015, secFilled !== 0 ? 1.0 : 0.0);
  }

  if (!need(14)) return false;
  const transpSort = dv.getUint32(rp, true);
  const edgeHalo = raw[rp + 4];
  const creaseAngle = dv.getFloat64(rp + 5, true);
  const showViewName = raw[rp + 13];
  rp += 14;
  if (edgeHalo > 1 || showViewName > 1 || !Number.isFinite(creaseAngle)) return false;
  styleOut.set(2006, transpSort);
  styleOut.set(1016, edgeHalo !== 0 ? 1.0 : 0.0);

  if (roSchema >= 28) {
    if (!need(4)) return false;
    styleOut.set(7001, packAbgr(raw[rp], raw[rp + 1], raw[rp + 2], raw[rp + 3]));
    rp += 4;
  }
  if (roSchema >= 32) {
    if (!need(1) || raw[rp] > 1) return false;
    styleOut.set(5000, raw[rp++] !== 0 ? 1.0 : 0.0);
  }
  if (roSchema >= 35) {
    if (!need(8)) return false;
    const tfac = dv.getFloat64(rp, true);
    rp += 8;
    if (!Number.isFinite(tfac)) return false;
    styleOut.set(2008, tfac);
  }
  if (roSchema >= 36) {
    if (!need(19)) return false;
    const dbe = raw[rp];
    const mpBg = raw[rp + 1];
    const mpBgOp = dv.getFloat64(rp + 2, true);
    const mpFg = raw[rp + 10];
    const mpFgOp = dv.getFloat64(rp + 11, true);
    rp += 19;
    if (Math.max(dbe, mpBg, mpFg) > 1 || !Number.isFinite(mpBgOp) || !Number.isFinite(mpFgOp)) return false;
    styleOut.set(1015, dbe !== 0 ? 1.0 : 0.0);
    styleOut.set(8000, mpBg !== 0 ? 1.0 : 0.0);
    styleOut.set(8001, mpBgOp);
    styleOut.set(8002, mpFg !== 0 ? 1.0 : 0.0);
    styleOut.set(8003, mpFgOp);
  }

  defaults.displayShadows = dispShadows !== 0;
  defaults.displayInstanceAxes = dispInstAxes !== 0;
  defaults.drawProfilesOnly = drawProfilesOnly !== 0;
  defaults.inactiveFade = inactiveFade;
  defaults.instanceFade = instanceFade;
  defaults.inactiveHidden = inactiveHidden !== 0;
  defaults.instanceHidden = instanceHidden !== 0;
  defaults.displayFog = displayFog !== 0;
  defaults.fogColor = fogColor;
  defaults.fogUseBkColor = fogUseBk !== 0;
  defaults.fogStartDist = fogStart;
  defaults.fogEndDist = fogEnd;
  defaults.displayText = displayText !== 0;
  defaults.displayDims = displayDims !== 0;
  defaults.creaseAngleRad = creaseAngle;
  defaults.showViewName = showViewName !== 0;

  for (const [sid, sval] of styleOut) {
    defaults.workingStyleItems.set(sid, sval);
    if (!defaults.savedStyleItems.has(sid)) defaults.savedStyleItems.set(sid, sval);
  }
  return true;
}

function findStyleFmtMarker(raw: Uint8Array, start: number): number {
  for (let i = start; i + 7 <= raw.length; i++) {
    const v = raw[i];
    if (
      v >= 1 &&
      v <= 5 &&
      raw[i + 1] === 0x00 &&
      raw[i + 2] === 0x00 &&
      raw[i + 3] === 0x00 &&
      raw[i + 4] === 0xff &&
      raw[i + 5] === 0xfe &&
      raw[i + 6] === 0xff
    ) {
      return i;
    }
  }
  return -1;
}

export interface ClassicParsedModelHint {
  layers?: ReadonlyArray<{ name: string; color: { r: number; g: number; b: number }; hidden: boolean }>;
  faceFrontColor?: readonly [number, number, number] | null;
  faceBackColor?: readonly [number, number, number] | null;
  colorByTag?: boolean;
  root?: { readonly name?: string; readonly noScaleMask?: number };
}

/**
 * Extract document-level defaults from a classic `.skp` byte buffer and
 * optional parsed `SkpModel`.
 */
export function extractClassicDefaults(
  raw: Uint8Array,
  model?: ClassicParsedModelHint
): ClassicDefaults {
  const defaults = defaultClassicDefaults();
  const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);

  const s0 = readUtf16At(raw, dv, 0);
  if (s0 === null || s0[0] !== FILE_MAGIC_TEXT) return defaults;
  const s1 = readUtf16At(raw, dv, s0[1]);
  if (s1 === null) return defaults;
  const [verStr, p] = s1;
  const mVer = /^\{(\d+)\./.exec(verStr);
  const ver = mVer ? parseInt(mVer[1], 10) : 0;
  const hasPid = ver >= 17;

  // 1. Header GUID, timestamp, and CVersionMap schema table.
  const vmapDecl = [0xff, 0xff, 0x00, 0x00, 0x0b, 0x00, ...Array.from('CVersionMap').map((c) => c.charCodeAt(0))];
  if (p + 20 <= raw.length) {
    const sNote = readUtf16At(raw, dv, p + 16);
    if (sNote !== null && sNote[1] + 4 + vmapDecl.length <= raw.length) {
      const afterTs = sNote[1] + 4;
      if (findSubarray(raw, vmapDecl, afterTs, afterTs + vmapDecl.length) === afterTs) {
        defaults.modelGuid = bytesLeToUuid(raw, p);
        defaults.hasModelGuid = true;
        defaults.saveTimestamp = dv.getUint32(sNote[1], true);
      }
    }
  }
  const vmap = new Map<string, number>();
  let vmapEnd: number | null = null;
  const vmapDeclPos = findSubarray(raw, vmapDecl, p, raw.length);
  if (vmapDeclPos >= 0) {
    let vp = vmapDeclPos + vmapDecl.length;
    while (vp < raw.length) {
      const sr = readUtf16At(raw, dv, vp);
      if (sr === null) break;
      const [cname, nextVp] = sr;
      vp = nextVp;
      if (cname === VERSION_MAP_SENTINEL) {
        vmapEnd = vp;
        break;
      }
      if (vp + 4 > raw.length) break;
      vmap.set(cname, dv.getUint32(vp, true));
      vp += 4;
    }
  }

  // 2. Model CCamera (CCamera declaration in v4+, or inline SU3 camera after CVersionMap).
  const camDeclPos = findClassDecl(raw, 'CCamera', 1, 5);
  let camEnd: number | null = null;
  if (camDeclPos >= 0) {
    const camSchema = dv.getUint16(camDeclPos + 2, true);
    const cp = camDeclPos + 13;
    if (cp + 139 <= raw.length) {
      const eye: BlankPoint3 = [dv.getFloat64(cp, true), dv.getFloat64(cp + 8, true), dv.getFloat64(cp + 16, true)];
      const target: BlankPoint3 = [dv.getFloat64(cp + 24, true), dv.getFloat64(cp + 32, true), dv.getFloat64(cp + 40, true)];
      const up: BlankPoint3 = [dv.getFloat64(cp + 48, true), dv.getFloat64(cp + 56, true), dv.getFloat64(cp + 64, true)];
      const clipNear = dv.getFloat64(cp + 72, true);
      const clipFar = dv.getFloat64(cp + 80, true);
      const perspective = raw[cp + 88] !== 0;
      const fov = dv.getFloat64(cp + 89, true);
      const orthoHeight = dv.getFloat64(cp + 97, true);
      const wp: BlankPoint3 = [dv.getFloat64(cp + 105, true), dv.getFloat64(cp + 113, true), dv.getFloat64(cp + 121, true)];
      const aspectRatio = dv.getFloat64(cp + 129, true);
      const fovIsHeight = raw[cp + 137] !== 0;
      const cameraFlag = raw[cp + 138];
      const descRes = readUtf16At(raw, dv, cp + 139);
      const nums = [...eye, ...target, ...up, clipNear, clipFar, fov, orthoHeight, ...wp, aspectRatio];
      if (descRes !== null && nums.every(Number.isFinite) && fov > 0.0 && orthoHeight >= 0.0) {
        defaults.cameraEye = eye;
        defaults.cameraTarget = target;
        defaults.cameraUp = up;
        defaults.cameraClipNear = clipNear;
        defaults.cameraClipFar = clipFar;
        defaults.cameraPerspective = perspective;
        defaults.cameraFov = fov;
        defaults.cameraOrthoHeight = orthoHeight;
        defaults.cameraWindowParams = wp;
        defaults.cameraAspectRatio = aspectRatio;
        defaults.cameraFovIsHeight = fovIsHeight;
        defaults.cameraFlag = cameraFlag;
        defaults.cameraDescription = descRes[0];
        const cp2 = descRes[1];
        const tailCamBytes = ver >= 6 ? 33 : 10;
        if (cp2 + tailCamBytes <= raw.length) {
          camEnd = cp2 + tailCamBytes;
          if (camSchema >= 3 && ver >= 6) {
            const iw = dv.getFloat64(cp2, true);
            const is2d = raw[cp2 + 8] !== 0;
            const s2d = dv.getFloat64(cp2 + 9, true);
            const cx2d = dv.getFloat64(cp2 + 17, true);
            const cy2d = dv.getFloat64(cp2 + 25, true);
            if ([iw, s2d, cx2d, cy2d].every(Number.isFinite)) {
              defaults.cameraImageWidth = iw;
              defaults.cameraIs2d = is2d;
              defaults.cameraScale2d = s2d;
              defaults.cameraCenter2d = [cx2d, cy2d];
            }
          }
        }
      }
    }
  } else if (ver === 3 && vmapEnd !== null && vmapEnd + 21 <= raw.length) {
    let sp3 = vmapEnd + 12;
    const prevRef = dv.getUint16(sp3, true);
    sp3 += 2;
    if (prevRef === 0xffff && sp3 + 12 <= raw.length) {
      const cnameLen = dv.getUint16(sp3 + 2, true);
      sp3 += 4 + cnameLen;
      if (sp3 + 8 <= raw.length) {
        const dibLen = dv.getUint32(sp3 + 4, true);
        sp3 += 8 + dibLen;
      }
    }
    if (sp3 + 7 <= raw.length) {
      sp3 += 7;
      const desc3 = readUtf16At(raw, dv, sp3);
      if (desc3 !== null && desc3[1] + 129 <= raw.length) {
        defaults.modelDescription = desc3[0];
        const cp3 = desc3[1];
        const eye: BlankPoint3 = [dv.getFloat64(cp3, true), dv.getFloat64(cp3 + 8, true), dv.getFloat64(cp3 + 16, true)];
        const dir: BlankPoint3 = [dv.getFloat64(cp3 + 24, true), dv.getFloat64(cp3 + 32, true), dv.getFloat64(cp3 + 40, true)];
        const up: BlankPoint3 = [dv.getFloat64(cp3 + 48, true), dv.getFloat64(cp3 + 56, true), dv.getFloat64(cp3 + 64, true)];
        const clipNear = dv.getFloat64(cp3 + 72, true);
        const clipFar = dv.getFloat64(cp3 + 80, true);
        const perspective = raw[cp3 + 88] !== 0;
        const fov = dv.getFloat64(cp3 + 89, true);
        const orthoHeight = dv.getFloat64(cp3 + 97, true);
        const wp: BlankPoint3 = [dv.getFloat64(cp3 + 105, true), dv.getFloat64(cp3 + 113, true), dv.getFloat64(cp3 + 121, true)];
        const nums3 = [...eye, ...dir, ...up, clipNear, clipFar, fov, orthoHeight, ...wp];
        const dlen3 = Math.hypot(dir[0], dir[1], dir[2]);
        if (nums3.every(Number.isFinite) && dlen3 > 1e-12 && fov > 0.0 && orthoHeight >= 0.0) {
          defaults.cameraEye = eye;
          defaults.cameraTarget = [
            eye[0] + dir[0] / dlen3,
            eye[1] + dir[1] / dlen3,
            eye[2] + dir[2] / dlen3,
          ];
          defaults.cameraUp = up;
          defaults.cameraClipNear = clipNear;
          defaults.cameraClipFar = clipFar;
          defaults.cameraPerspective = perspective;
          defaults.cameraFov = fov;
          defaults.cameraOrthoHeight = orthoHeight;
          defaults.cameraWindowParams = wp;
          camEnd = cp3 + 129;
        }
      }
    }
  }

  const prefixEnd = camDeclPos >= 0 ? camDeclPos : camEnd !== null ? camEnd : Math.min(raw.length, 65536);

  // 3. OptionsProviders (in prefix before CCamera on v7+, or in document tail on v3..v6).
  const readProvider = (pname: string): Map<string, number | boolean> => {
    const out = new Map<string, number | boolean>();
    const marker = encodeUtf16Str(pname);
    let idx = findSubarray(raw, marker, 0, prefixEnd);
    let limit = prefixEnd;
    if (idx < 0) {
      idx = findSubarray(raw, marker, 0, raw.length);
      limit = raw.length;
    }
    if (idx < 0) return out;
    let op = idx + marker.length;
    while (op < limit) {
      const kr = readUtf16At(raw, dv, op);
      if (kr === null) return new Map();
      const [key, nextOp] = kr;
      op = nextOp;
      if (key === '') return out;
      if (op >= limit) return new Map();
      const tag = raw[op++];
      if (tag === ATTR_BOOL && op + 1 <= limit) {
        out.set(key, raw[op++] !== 0);
      } else if (tag === ATTR_INT32 && op + 4 <= limit) {
        out.set(key, dv.getInt32(op, true));
        op += 4;
      } else if (tag === ATTR_DOUBLE && op + 8 <= limit) {
        out.set(key, dv.getFloat64(op, true));
        op += 8;
      } else {
        return new Map();
      }
    }
    return new Map();
  };

  const pageOpts = readProvider('PageOptions');
  if (pageOpts.has('ShowTransition')) defaults.showTransition = Boolean(pageOpts.get('ShowTransition'));
  if (pageOpts.has('TransitionTime')) defaults.transitionTime = Number(pageOpts.get('TransitionTime'));

  const slideOpts = readProvider('SlideshowOptions');
  if (slideOpts.has('LoopSlideshow')) defaults.loopSlideshow = Boolean(slideOpts.get('LoopSlideshow'));
  if (slideOpts.has('SlideTime')) defaults.slideTime = Number(slideOpts.get('SlideTime'));

  const unitOpts = readProvider('UnitsOptions');
  if (unitOpts.has('LengthPrecision')) defaults.lengthPrecision = Number(unitOpts.get('LengthPrecision'));
  if (unitOpts.has('LengthFormat')) defaults.lengthFormat = Number(unitOpts.get('LengthFormat'));
  if (unitOpts.has('LengthUnit')) defaults.lengthUnit = Number(unitOpts.get('LengthUnit'));
  if (unitOpts.has('LengthSnapEnabled')) defaults.lengthSnapEnabled = Boolean(unitOpts.get('LengthSnapEnabled'));
  if (unitOpts.has('LengthSnapLength')) defaults.lengthSnapLength = Number(unitOpts.get('LengthSnapLength'));
  if (unitOpts.has('AnglePrecision')) defaults.anglePrecision = Number(unitOpts.get('AnglePrecision'));
  if (unitOpts.has('AngleSnapEnabled')) defaults.angleSnapEnabled = Boolean(unitOpts.get('AngleSnapEnabled'));
  if (unitOpts.has('SnapAngle')) defaults.snapAngle = Number(unitOpts.get('SnapAngle'));
  if (unitOpts.has('SuppressUnitsDisplay')) defaults.suppressUnitsDisplay = Boolean(unitOpts.get('SuppressUnitsDisplay'));
  if (unitOpts.has('ForceInchDisplay')) defaults.forceInchDisplay = Boolean(unitOpts.get('ForceInchDisplay'));
  if (unitOpts.size > 0) {
    defaults.areaUnit = unitOpts.has('AreaUnit') ? Number(unitOpts.get('AreaUnit')) : defaults.lengthUnit;
    defaults.volumeUnit = unitOpts.has('VolumeUnit') ? Number(unitOpts.get('VolumeUnit')) : defaults.lengthUnit;
    defaults.areaPrecision = unitOpts.has('AreaPrecision') ? Number(unitOpts.get('AreaPrecision')) : 2;
    defaults.volumePrecision = unitOpts.has('VolumePrecision') ? Number(unitOpts.get('VolumePrecision')) : 2;
  }

  // 4. Parsed model properties.
  if (model !== undefined) {
    if (typeof model.root?.noScaleMask === 'number') {
      defaults.noScaleMask = model.root.noScaleMask >>> 0;
    }
    for (const lay of model.layers ?? []) {
      if (lay.name === 'Layer0') {
        defaults.layer0Color = [lay.color.r & 0xff, lay.color.g & 0xff, lay.color.b & 0xff, 255];
        defaults.layer0Hidden = Boolean(lay.hidden);
        break;
      }
    }
  }

  // 5. CSkpStyle saved + working styles (v6+), or pre-style fallback on v3..v5, followed by CRenderingOptions.
  const styleDeclPos = findClassDecl(raw, 'CSkpStyle', 1, 2);
  if (styleDeclPos >= 0) {
    const styleSchema = dv.getUint16(styleDeclPos + 2, true);
    type ParsedStyle = [string | null, string, string, Map<number, number>, number];

    const parseStyleBody = (startPos: number): ParsedStyle | null => {
      if (startPos + 2 > raw.length || dv.getUint16(startPos, true) !== 0) return null;
      let sp = skipPidAt(raw, startPos + 2, hasPid);
      if (sp === null) return null;
      let sguid: string | null = null;
      if (styleSchema >= 2 || ver >= 6) {
        if (sp + 16 > raw.length) return null;
        sguid = bytesLeToUuid(raw, sp);
        sp += 16;
      }
      const rPath = readUtf16At(raw, dv, sp);
      if (rPath === null || rPath[1] + 4 > raw.length) return null;
      sp = rPath[1];
      const fmtVer = dv.getUint32(sp, true);
      if (fmtVer > 10) return null;
      sp += 4;
      const rName = readUtf16At(raw, dv, sp);
      if (rName === null) return null;
      const rDesc = readUtf16At(raw, dv, rName[1]);
      if (rDesc === null || rDesc[1] + 4 > raw.length) return null;
      sp = rDesc[1];
      const nprops = dv.getUint32(sp, true);
      if (nprops > 256) return null;
      sp += 4;
      const items = new Map<number, number>();
      for (let i = 0; i < nprops; i++) {
        if (sp + 8 > raw.length) return null;
        const propId = dv.getUint32(sp, true);
        const valid = dv.getUint32(sp + 4, true);
        sp += 8;
        if (valid === 0) continue;
        if (sp + 4 > raw.length) return null;
        const kind = dv.getUint32(sp, true);
        sp += 4;
        if (kind === STYLE_BOOL && sp + 1 <= raw.length) {
          items.set(propId, raw[sp++] !== 0 ? 1.0 : 0.0);
        } else if (kind === STYLE_INT32 && sp + 4 <= raw.length) {
          items.set(propId, dv.getInt32(sp, true));
          sp += 4;
        } else if ((kind === STYLE_UINT32 || kind === STYLE_COLOR) && sp + 4 <= raw.length) {
          items.set(propId, dv.getUint32(sp, true));
          sp += 4;
        } else if (kind === STYLE_FLOAT32 && sp + 4 <= raw.length) {
          items.set(propId, dv.getFloat32(sp, true));
          sp += 4;
        } else if (kind === STYLE_FLOAT64 && sp + 8 <= raw.length) {
          items.set(propId, dv.getFloat64(sp, true));
          sp += 8;
        } else {
          return null;
        }
      }
      return [sguid, rName[0], rDesc[0], items, sp];
    };

    const parsedStyles: ParsedStyle[] = [];
    const firstSt = parseStyleBody(styleDeclPos + 15);
    if (firstSt !== null) {
      parsedStyles.push(firstSt);
      let scanPos = firstSt[4];
      while (scanPos + 20 < raw.length) {
        const idx3 = findStyleFmtMarker(raw, scanPos);
        if (idx3 < 0) break;
        let foundNext = false;
        const lo = Math.max(firstSt[4], idx3 - 96);
        for (let cand = lo; cand < idx3 - 18; cand++) {
          const stNext = parseStyleBody(cand);
          if (stNext !== null && stNext[4] > idx3) {
            parsedStyles.push(stNext);
            scanPos = stNext[4];
            foundNext = true;
            break;
          }
        }
        if (!foundNext) scanPos = idx3 + 4;
      }
    }

    if (parsedStyles.length > 0) {
      const saved = parsedStyles[0];
      const working = parsedStyles[parsedStyles.length - 1];
      if (saved[0]) defaults.savedStyleGuid = saved[0];
      defaults.savedStyleName = saved[1];
      defaults.savedStyleDescription = saved[2];
      defaults.savedStyleItems = new Map(saved[3]);

      if (working[0]) defaults.workingStyleGuid = working[0];
      else if (saved[0]) defaults.workingStyleGuid = saved[0];
      defaults.workingStyleName = working[1];
      defaults.workingStyleDescription = working[2];
      defaults.workingStyleItems = new Map(working[3]);
      if (working[4] < raw.length && raw[working[4]] <= 1) {
        defaults.activeStyleChanged = raw[working[4]] !== 0;
      }
    }
  } else if (ver > 0 && ver <= 5) {
    defaults.savedStyleName = 'Style';
    defaults.savedStyleDescription = '';
    defaults.workingStyleName = 'Style';
    defaults.workingStyleDescription = '';
  }

  const defaultRoSchemaByVer: Record<number, number> = { 3: 22, 4: 25, 5: 28, 6: 32, 7: 35, 18: 37, 19: 38, 20: 39 };
  const roSchema = vmap.get('CRenderingOptions') ?? defaultRoSchemaByVer[ver] ?? 36;
  let roOk = false;
  if (camEnd !== null && ver >= 3) {
    roOk = parseRenderingOptionsAt(raw, dv, camEnd, ver, roSchema, hasPid, defaults, styleDeclPos < 0 && ver <= 5);
  }

  if (!roOk && model !== undefined) {
    if (model.faceFrontColor && model.faceFrontColor.length >= 3) {
      const fc = packAbgr(model.faceFrontColor[0], model.faceFrontColor[1], model.faceFrontColor[2], 255);
      defaults.workingStyleItems.set(2002, fc);
      if (!defaults.savedStyleItems.has(2002)) defaults.savedStyleItems.set(2002, fc);
    }
    if (model.faceBackColor && model.faceBackColor.length >= 3) {
      const bc = packAbgr(model.faceBackColor[0], model.faceBackColor[1], model.faceBackColor[2], 255);
      defaults.workingStyleItems.set(2003, bc);
      if (!defaults.savedStyleItems.has(2003)) defaults.savedStyleItems.set(2003, bc);
    }
    if (typeof model.colorByTag === 'boolean') {
      const cbt = model.colorByTag ? 1.0 : 0.0;
      defaults.workingStyleItems.set(7011, cbt);
      if (!defaults.savedStyleItems.has(7011)) defaults.savedStyleItems.set(7011, cbt);
    }
  }

  // 6. Model CShadowInfo (first valid CShadowInfo after camera, immediately before CPageList).
  let pos = camEnd !== null ? camEnd : prefixEnd;
  while (pos < raw.length) {
    const idx = findSubarray(raw, UTF16_STRING_MARKER, pos, raw.length);
    if (idx < 5 || idx + 70 > raw.length) break;
    const dst = raw[idx - 1];
    if (dst <= 1) {
      const rCity = readUtf16At(raw, dv, idx);
      if (rCity !== null && rCity[0].length <= 128) {
        const rCountry = readUtf16At(raw, dv, rCity[1]);
        if (rCountry !== null && rCountry[0].length <= 128 && rCountry[1] + 63 <= raw.length) {
          const ep = rCountry[1];
          const lon = dv.getFloat64(ep, true);
          const lat = dv.getFloat64(ep + 8, true);
          const tz = dv.getFloat64(ep + 16, true);
          const na = dv.getFloat64(ep + 24, true);
          const nx = dv.getFloat64(ep + 32, true);
          const ny = dv.getFloat64(ep + 40, true);
          const f0 = raw[ep + 48];
          const f1 = raw[ep + 49];
          const f2 = raw[ep + 50];
          const f3 = raw[ep + 51];
          const light = dv.getUint32(ep + 52, true);
          const dark = dv.getUint32(ep + 56, true);
          const useSun = raw[ep + 60];
          const nextU16 = dv.getUint16(ep + 61, true);
          const norm = Math.hypot(nx, ny);
          if (
            [lon, lat, tz, na, nx, ny].every(Number.isFinite) &&
            lon >= -180.5 &&
            lon <= 180.5 &&
            lat >= -90.5 &&
            lat <= 90.5 &&
            tz >= -24.5 &&
            tz <= 24.5 &&
            norm >= 0.99 &&
            norm <= 1.01 &&
            Math.max(f0, f1, f2, f3, useSun) <= 1 &&
            light <= 100 &&
            dark <= 100 &&
            nextU16 === 0
          ) {
            defaults.shadowTime = dv.getUint32(idx - 5, true);
            defaults.daylightSavings = dst !== 0;
            defaults.city = rCity[0];
            defaults.country = rCountry[0];
            defaults.longitude = lon;
            defaults.latitude = lat;
            defaults.tzOffset = tz;
            defaults.northAngle = na;
            defaults.northDirX = nx;
            defaults.northDirY = ny;
            defaults.displayNorth = f0 !== 0;
            defaults.displayOnAllFaces = f1 !== 0;
            defaults.displayOnGroundPlane = f2 !== 0;
            defaults.edgesCastShadows = f3 !== 0;
            defaults.shadowLight = light;
            defaults.shadowDark = dark;
            defaults.useSunForAllShading = useSun !== 0;
            break;
          }
        }
      }
    }
    pos = idx + 3;
  }

  // 7. Model GeoReference CAttributeNamed dictionary (before CMaterial/CLayer/CComponentDefinition).
  let entitySecEnd = raw.length;
  for (const clsName of ['CMaterial', 'CLayer', 'CComponentDefinition']) {
    const cpos = findClassDecl(raw, clsName, 0, 0xffff);
    if (cpos >= 0 && cpos < entitySecEnd) entitySecEnd = cpos;
  }
  const georefStr = encodeUtf16Str('GeoReference');
  const georefMarker = new Uint8Array(4 + georefStr.length);
  georefMarker.set(georefStr, 4);
  const georefIdx = findSubarray(raw, georefMarker, 0, entitySecEnd);
  if (georefIdx >= 0) {
    let gp = georefIdx + georefMarker.length;
    const geoEntries: Array<readonly [string, number, number | boolean | string]> = [];
    while (gp < entitySecEnd) {
      const kr = readUtf16At(raw, dv, gp);
      if (kr === null) break;
      const [gkey, nextGp] = kr;
      gp = nextGp;
      if (gkey === '') {
        defaults.geoReferenceEntries = geoEntries;
        break;
      }
      if (gp >= entitySecEnd) break;
      const gtag = raw[gp++];
      if (gtag === ATTR_BOOL && gp + 1 <= entitySecEnd) {
        geoEntries.push([gkey, gtag, raw[gp++] !== 0]);
      } else if (gtag === ATTR_INT32 && gp + 4 <= entitySecEnd) {
        geoEntries.push([gkey, gtag, dv.getInt32(gp, true)]);
        gp += 4;
      } else if (gtag === ATTR_TIME && gp + 4 <= entitySecEnd) {
        geoEntries.push([gkey, gtag, dv.getUint32(gp, true)]);
        gp += 4;
      } else if (gtag === ATTR_DOUBLE && gp + 8 <= entitySecEnd) {
        const gval = dv.getFloat64(gp, true);
        if (!Number.isFinite(gval)) break;
        geoEntries.push([gkey, gtag, gval]);
        gp += 8;
      } else if (gtag === ATTR_STRING) {
        const sr = readUtf16At(raw, dv, gp);
        if (sr === null || sr[1] > entitySecEnd) break;
        geoEntries.push([gkey, gtag, sr[0]]);
        gp = sr[1];
      } else {
        break;
      }
    }
  }

  // 8. CDimensionStyle & CTextStyle CSkFont records before CSkpStyleManager.
  const fontSearchEnd = styleDeclPos >= 0 ? styleDeclPos : raw.length;
  const fontSearchStart = Math.max(prefixEnd, fontSearchEnd - 1024);
  const foundFonts: Array<[string, number, number, boolean, number]> = [];
  let fpos = fontSearchStart;
  const hasFontPreamble = ver >= 4;
  while (fpos + 20 <= fontSearchEnd) {
    const fIdx = findSubarray(raw, UTF16_STRING_MARKER, fpos, fontSearchEnd);
    if (fIdx < 0) break;
    let parsedFont: [string, number, number, boolean, number, number] | null = null;
    const minBack = hasFontPreamble ? 2 : 0;
    const maxBack = hasFontPreamble ? (hasPid ? 10 : 2) : 0;
    for (let back = minBack; back <= maxBack; back++) {
      const cand = fIdx - back;
      if (cand < fontSearchStart) continue;
      const pf = parseSkFontBodyAt(raw, dv, cand, hasPid, hasFontPreamble);
      if (pf !== null && pf[5] > fIdx) {
        parsedFont = pf;
        break;
      }
    }
    if (parsedFont !== null) {
      foundFonts.push([parsedFont[0], parsedFont[1], parsedFont[2], parsedFont[3], parsedFont[4]]);
      fpos = parsedFont[5];
    } else {
      fpos = fIdx + 3;
    }
  }

  if (foundFonts.length >= 2) {
    const df = foundFonts[foundFonts.length - 2];
    const tf = foundFonts[foundFonts.length - 1];
    defaults.dimFontName = df[0];
    defaults.dimFontFlags = df[1];
    defaults.dimFontPointSize = df[2];
    defaults.dimFontUseWorldSize = df[3];
    defaults.dimFontWorldSize = df[4];
    defaults.textFontName = tf[0];
    defaults.textFontFlags = tf[1];
    defaults.textFontPointSize = tf[2];
    defaults.textFontUseWorldSize = tf[3];
    defaults.textFontWorldSize = tf[4];
  } else if (foundFonts.length === 1) {
    const df = foundFonts[0];
    defaults.dimFontName = df[0];
    defaults.dimFontFlags = df[1];
    defaults.dimFontPointSize = df[2];
    defaults.dimFontUseWorldSize = df[3];
    defaults.dimFontWorldSize = df[4];
    defaults.textFontName = df[0];
    defaults.textFontFlags = df[1];
    defaults.textFontPointSize = df[2];
    defaults.textFontUseWorldSize = df[3];
    defaults.textFontWorldSize = df[4];
  }

  return defaults;
}
