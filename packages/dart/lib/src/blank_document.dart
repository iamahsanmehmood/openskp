/// Construct an empty classic-format (SketchUp 2017, v17) `.skp` document in code.
///
/// Every record of the empty MFC `CArchive` document is written field by field
/// through named builder methods and named OpenSKP defaults — no bundled binary
/// file, hex blob, or SDK-written template is read or embedded. As each section
/// is emitted, the builder tracks the 1-based MFC store-map slots and byte
/// offsets that `create.dart` splices into or patches when writing geometry,
/// materials, layers, component definitions, scenes, and document options.
///
/// When `edit.dart` opens an existing classic `.skp` file,
/// [extractClassicDefaults] reads that file's units, start camera, `Layer0`
/// colour and visibility, geo-location and shadow settings, annotation fonts,
/// and style settings so [buildBlankV17] preserves the opened file's own
/// defaults instead of substituting OpenSKP's.
library;

import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'model.dart';

typedef BlankPoint3 = (double, double, double);
typedef BlankRgba4 = (int, int, int, int);

const String scaffoldSha256 =
    '2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5';

// MFC CArchive UTF-16LE string prefix marker.
const List<int> _utf16StringMarker = [0xFF, 0xFE, 0xFF];

// CAttributeNamed value-type tags used in OptionsManager providers and ModelProperties.
const int _attrInt32 = 0x04;
const int _attrDouble = 0x06;
const int _attrBool = 0x07;

// CSkpStyle typed-property value tags.
const int _styleBool = 1;
const int _styleUint32 = 4;
const int _styleFloat32 = 6;
const int _styleFloat64 = 7;

// File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
const String _fileMagicText = 'SketchUp Model';
const String _versionStringV17 = '{17.0.1}';
const String defaultModelGuid = '76774bbc-1cde-5fba-b9ba-6914fe7e4bda';
const int defaultSaveTimestampUnix = 946684800; // 2000-01-01T00:00:00Z (time_t)
const int _utf16LeCodepage = 1200; // Windows UTF-16LE code page (0x04B0)
const int initialNextPersistentId = 6;

// Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
const int _savedStylePid = 1;
const int _dimStyleFontPid = 2;
const int _textStyleFontPid = 3;
const int _layer0Pid = 4;
const int _layer0MaterialPid = 5;

// Saved and working CSkpStyle GUIDs (deterministic OpenSKP UUIDv5 under OID namespace).
const String defaultSavedStyleGuid = 'd2957f00-13db-5621-8993-cee60bbb9f03';
const String defaultWorkingStyleGuid = '9cc8082f-1730-5af9-a42a-02571a0803bb';
const String defaultStyleName = 'OpenSKP Default';
const String defaultStyleDescription =
    'Plain white background with neutral front and back face shading.';

// OpenSKP start camera rule:
//   - target at world origin (0, 0, 0);
//   - eye at (90, -120, 80) inches in the front-right-top (+X, -Y, +Z) octant:
//     horizontal distance hypot(90, -120) = 150 in (3-4-5 right triangle * 30),
//     eye-to-origin distance hypot(150, 80) = 170 in (8-15-17 right triangle * 10);
//   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17),
//     giving exact rational unit vector (-24/85, 32/85, 15/17);
//   - 35 deg vertical field of view in 3D perspective, 150 in parallel height,
//     near/far clip planes at 1 in and 2000 in.
const BlankPoint3 defaultCameraEye = (90.0, -120.0, 80.0);
const BlankPoint3 defaultCameraTarget = (0.0, 0.0, 0.0);
const BlankPoint3 defaultCameraUp = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
const double defaultCameraClipNear = 1.0;
const double defaultCameraClipFar = 2000.0;
const bool defaultCameraPerspective = true;
const double defaultCameraFov = 35.0;
const double defaultCameraOrthoHeight = 150.0;

// Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
const int defaultShadowTimeUnix = 1742479200; // 2025-03-20T14:00:00Z
const String defaultCity = '';
const String defaultCountry = '';
const double defaultLongitude = 0.0;
const double defaultLatitude = 0.0;
const double defaultTzOffset = 0.0;
const int defaultShadowLight = 75;
const int defaultShadowDark = 35;

// Cross-platform annotation font available on both Windows and macOS.
const String defaultFontName = 'Verdana';
const int defaultFontPointSize = 10;

// Plain OpenSKP style and default layer colours (RGBA).
const BlankRgba4 _defaultBackgroundColor = (255, 255, 255, 255);
const BlankRgba4 _defaultForegroundColor = (0, 0, 0, 255);
const BlankRgba4 _defaultFaceFrontColor = (242, 242, 242, 255);
const BlankRgba4 _defaultFaceBackColor = (148, 166, 184, 255);
const BlankRgba4 _defaultSkyColor = (220, 232, 244, 255);
const BlankRgba4 _defaultGroundColor = (210, 208, 202, 255);
const BlankRgba4 _defaultHorizonColor = (255, 255, 255, 0);
const BlankRgba4 _defaultHighlightColor = (0, 120, 215, 255);
const BlankRgba4 _defaultLockedColor = (200, 40, 40, 255);
const BlankRgba4 _defaultConstructionColor = (112, 112, 112, 255);
const BlankRgba4 _defaultSectionActiveColor = (80, 120, 160, 255);
const BlankRgba4 _defaultSectionInactiveColor = (176, 176, 176, 255);
const BlankRgba4 _defaultSectionCutColor = (32, 32, 32, 255);
const BlankRgba4 _defaultSectionFillColor = (48, 48, 48, 255);
const BlankRgba4 defaultLayer0Color = (120, 120, 120, 255);
const double _defaultCreaseAngleRad = 0.2617993877991494; // 15 deg = pi / 12 rad

/// SketchUp 2017 `CVersionMap` schema table (alphabetical class name -> schema version).
const List<(String, int)> versionMapV17 = [
  ('CArcCurve', 3),
  ('CAttribute', 0),
  ('CAttributeContainer', 0),
  ('CAttributeNamed', 1),
  ('CBackgroundImage', 10),
  ('CCamera', 5),
  ('CComponent', 11),
  ('CComponentBehavior', 5),
  ('CComponentDefinition', 10),
  ('CComponentInstance', 5),
  ('CConstructionGeometry', 0),
  ('CConstructionLine', 1),
  ('CConstructionPoint', 0),
  ('CCurve', 4),
  ('CDefinitionList', 0),
  ('CDib', 3),
  ('CDimension', 1),
  ('CDimensionLinear', 6),
  ('CDimensionRadial', 2),
  ('CDimensionStyle', 4),
  ('CDrawingElement', 9),
  ('CEdge', 2),
  ('CEdgeUse', 1),
  ('CEntity', 5),
  ('CFace', 3),
  ('CFaceTextureCoords', 4),
  ('CFontManager', 0),
  ('CGroup', 1),
  ('CImage', 1),
  ('CLayer', 2),
  ('CLayerManager', 4),
  ('CLoop', 1),
  ('CMaterial', 12),
  ('CMaterialManager', 4),
  ('CPageList', 1),
  ('CPolyline3d', 0),
  ('CRelationship', 0),
  ('CRelationshipMap', 0),
  ('CRenderingOptions', 36),
  ('CSchemaFile', 1),
  ('CSchemaFilterFile', 0),
  ('CSchemaZipFile', 1),
  ('CSectionPlane', 2),
  ('CShadowInfo', 7),
  ('CSkFont', 1),
  ('CSketchCS', 0),
  ('CSketchUpModel', 26),
  ('CSketchUpPage', 1),
  ('CSkpStyle', 1),
  ('CSkpStyleManager', 2),
  ('CText', 9),
  ('CTextStyle', 5),
  ('CTexture', 6),
  ('CThumbnail', 1),
  ('CVertex', 0),
  ('CViewPage', 12),
  ('CWatermark', 1),
  ('CWatermarkManager', 2),
];

const String _versionMapSentinel = 'End-Of-Version-Map';

int packAbgr(int r, int g, int b, [int a = 255]) =>
    ((r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16) | ((a & 0xFF) << 24)) & 0xFFFFFFFF;

int _packAbgr4(BlankRgba4 c) => packAbgr(c.$1, c.$2, c.$3, c.$4);

BlankRgba4 _unpackAbgr(double word) {
  final u = word.truncate() & 0xFFFFFFFF;
  return (u & 0xFF, (u >> 8) & 0xFF, (u >> 16) & 0xFF, (u >> 24) & 0xFF);
}

Uint8List uuidToBytesLe(String canonicalGuid) {
  final hex = canonicalGuid.replaceAll('-', '');
  final raw = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    raw[i] = int.parse(hex.substring(2 * i, 2 * i + 2), radix: 16);
  }
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = raw[order[i]];
  }
  return out;
}

String _bytesLeToUuid(Uint8List raw, int offset) {
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  final sb = StringBuffer();
  for (var i = 0; i < 16; i++) {
    if (i == 4 || i == 6 || i == 8 || i == 10) sb.write('-');
    sb.write(raw[offset + order[i]].toRadixString(16).padLeft(2, '0'));
  }
  return sb.toString();
}

Uint8List _encodeUtf16Str(String text) {
  final units = text.codeUnits;
  final n = units.length;
  final headerLen = n >= 0xFFFF ? 10 : (n >= 0xFF ? 6 : 4);
  final out = Uint8List(headerLen + n * 2);
  out[0] = _utf16StringMarker[0];
  out[1] = _utf16StringMarker[1];
  out[2] = _utf16StringMarker[2];
  var pos = 3;
  if (n < 0xFF) {
    out[pos++] = n;
  } else if (n < 0xFFFF) {
    out[pos++] = 0xFF;
    out[pos++] = n & 0xFF;
    out[pos++] = (n >> 8) & 0xFF;
  } else {
    out[pos++] = 0xFF;
    out[pos++] = 0xFF;
    out[pos++] = 0xFF;
    out[pos++] = n & 0xFF;
    out[pos++] = (n >> 8) & 0xFF;
    out[pos++] = (n >> 16) & 0xFF;
    out[pos++] = (n >> 24) & 0xFF;
  }
  for (var i = 0; i < n; i++) {
    final cu = units[i];
    out[pos++] = cu & 0xFF;
    out[pos++] = (cu >> 8) & 0xFF;
  }
  return out;
}

/// Serialize the body of an inline `CSkFont` (schema 1, `pid = 0`) after its MFC tag.
Uint8List packSkFontBody({
  String faceName = defaultFontName,
  int pointSize = defaultFontPointSize,
  int flags = 0,
  bool useWorldSize = false,
  double worldSize = 1.0,
}) {
  final nameBytes = _encodeUtf16Str(faceName);
  final out = Uint8List(3 + nameBytes.length + 15);
  final bd = ByteData.sublistView(out);
  out.setRange(3, 3 + nameBytes.length, nameBytes);
  final p = 3 + nameBytes.length;
  bd.setUint16(p, flags & 0xFFFF, Endian.little);
  bd.setUint32(p + 2, pointSize & 0xFFFFFFFF, Endian.little);
  out[p + 6] = useWorldSize ? 1 : 0;
  bd.setFloat64(p + 7, worldSize, Endian.little);
  return out;
}

/// Serialize the body of a `CCamera` (schema 5) object after its MFC tag.
/// With an empty `description` string this body is 176 bytes.
Uint8List packCameraBody({
  required BlankPoint3 eye,
  required BlankPoint3 target,
  required BlankPoint3 up,
  double clipNear = defaultCameraClipNear,
  double clipFar = defaultCameraClipFar,
  bool perspective = defaultCameraPerspective,
  double fov = defaultCameraFov,
  double orthoHeight = defaultCameraOrthoHeight,
  BlankPoint3 windowParams = (0.0, 0.0, 0.0),
  double aspectRatio = 0.0,
  bool fovIsHeight = true,
  int cameraFlag = 0,
  String description = '',
  double imageWidth = 0.0,
  bool is2d = false,
  double scale2d = 1.0,
  (double, double) center2d = (0.0, 0.0),
}) {
  final descBytes = _encodeUtf16Str(description);
  final out = Uint8List(139 + descBytes.length + 33);
  final bd = ByteData.sublistView(out);
  var p = 0;
  void putF64(double v) {
    bd.setFloat64(p, v, Endian.little);
    p += 8;
  }

  putF64(eye.$1);
  putF64(eye.$2);
  putF64(eye.$3);
  putF64(target.$1);
  putF64(target.$2);
  putF64(target.$3);
  putF64(up.$1);
  putF64(up.$2);
  putF64(up.$3);
  putF64(clipNear);
  putF64(clipFar);
  out[p++] = perspective ? 1 : 0;
  putF64(fov);
  putF64(orthoHeight);
  putF64(windowParams.$1);
  putF64(windowParams.$2);
  putF64(windowParams.$3);
  putF64(aspectRatio);
  out[p++] = fovIsHeight ? 1 : 0;
  out[p++] = cameraFlag & 0xFF;
  out.setRange(p, p + descBytes.length, descBytes);
  p += descBytes.length;
  putF64(imageWidth);
  out[p++] = is2d ? 1 : 0;
  putF64(scale2d);
  putF64(center2d.$1);
  putF64(center2d.$2);
  return out;
}

// Default 56-entry CSkpStyle property table: (keyId, valueKind, value).
final List<(int, int?, double)> _defaultStyleProperties = [
  (1000, _styleUint32, 1),                                              // EdgeDisplayMode: show edges
  (1001, _styleUint32, 0),                                              // EdgeType: standard strokes
  (1002, _styleUint32, 1),                                              // EdgeColorMode: all same
  (1004, _styleBool, 0),                                                // ExtendLines: false
  (1005, _styleUint32, 4),                                              // LineExtension: 4 px
  (1006, _styleBool, 1),                                                // DrawSilhouettes (Profiles): true
  (1007, _styleUint32, 2),                                              // SilhouetteWidth: 2 px
  (1008, _styleBool, 0),                                                // DrawDepthQue: false
  (1009, _styleUint32, 3),                                              // DepthQueWidth: 3 px
  (1010, _styleBool, 0),                                                // DrawLineEnds (Endpoints): false
  (1011, _styleUint32, 4),                                              // LineEndWidth: 4 px
  (1012, _styleBool, 0),                                                // JitterEdges: false
  (1014, _styleUint32, _packAbgr4(_defaultForegroundColor).toDouble()), // ForegroundColor: black
  (1015, _styleBool, 0),                                                // DrawBackEdges: false
  (1016, _styleBool, 1),                                                // Edge halo / stroke flag: true
  (2001, _styleUint32, 2),                                              // RenderMode: ShadedWithTextures
  (2002, _styleUint32, _packAbgr4(_defaultFaceFrontColor).toDouble()),  // FaceFrontColor: neutral light grey
  (2003, _styleUint32, _packAbgr4(_defaultFaceBackColor).toDouble()),   // FaceBackColor: slate blue-grey
  (2004, _styleBool, 0),                                                // ModelTransparency (X-ray): false
  (2005, _styleBool, 1),                                                // MaterialTransparency: true
  (2006, _styleUint32, 0),                                              // TransparencySort: faster (0)
  (2007, _styleBool, 1),                                                // Texture: true
  (2008, _styleFloat64, 0.5),                                           // X-ray transparency factor: 0.5
  (4000, _styleUint32, _packAbgr4(_defaultBackgroundColor).toDouble()), // BackgroundColor: white
  (4001, _styleUint32, _packAbgr4(_defaultSkyColor).toDouble()),        // SkyColor
  (4002, _styleBool, 0),                                                // DrawHorizon (Sky): false
  (4003, _styleUint32, _packAbgr4(_defaultGroundColor).toDouble()),     // GroundColor
  (4004, _styleBool, 0),                                                // DrawGround: false
  (4005, _styleUint32, 50),                                             // GroundTransparency: 50
  (4006, _styleBool, 1),                                                // DrawUnderground: true
  (4007, _styleUint32, _packAbgr4(_defaultHorizonColor).toDouble()),    // HorizonColor: transparent white
  (5000, _styleBool, 0),                                                // DisplayWatermarks: false
  (5001, null, 0),                                                      // Watermarks list: empty (count = 0)
  (7000, _styleUint32, _packAbgr4(_defaultHighlightColor).toDouble()),  // HighlightColor
  (7001, _styleUint32, _packAbgr4(_defaultLockedColor).toDouble()),     // LockedColor
  (7002, _styleUint32, _packAbgr4(_defaultConstructionColor).toDouble()),   // ConstructionColor
  (7003, _styleUint32, _packAbgr4(_defaultSectionActiveColor).toDouble()),  // SectionActiveColor
  (7004, _styleUint32, _packAbgr4(_defaultSectionInactiveColor).toDouble()), // SectionInactiveColor
  (7005, _styleUint32, _packAbgr4(_defaultSectionCutColor).toDouble()),     // SectionDefaultCutColor
  (7008, _styleBool, 1),                                                // DisplaySketchAxes: true
  (7010, _styleBool, 0),                                                // DrawHidden: false
  (7011, _styleBool, 0),                                                // DisplayColorByLayer: false
  (7012, _styleBool, 0),                                                // HideConstructionGeometry: false
  (7013, _styleUint32, 3),                                              // SectionDisplayMode: planes (1) | cuts (2)
  (7014, _styleUint32, 3),                                              // SectionCutWidth: 3 px
  (7015, _styleBool, 0),                                                // SectionCutFilled: false
  (7016, _styleUint32, _packAbgr4(_defaultSectionFillColor).toDouble()),    // SectionDefaultFillColor
  (7017, _styleBool, 0),                                                // DrawHiddenGeometry: false
  (7018, _styleBool, 0),                                                // DrawHiddenObjects: false
  (8000, _styleBool, 1),                                                // Match Photo background image: true
  (8001, _styleFloat64, 1.0),                                           // Match Photo background opacity: 1.0
  (8002, _styleBool, 0),                                                // Match Photo foreground photo: false
  (8003, _styleFloat64, 0.5),                                           // Match Photo foreground opacity: 0.5
  (8100, _styleBool, 0),                                                // AmbientOcclusion: false
  (8102, _styleFloat32, 10.0),                                          // AmbientOcclusionDistance: 10.0
  (8103, _styleFloat32, 0.0),                                           // AmbientOcclusionIntensity: 0.0
];

/// Document-level settings extracted from an opened classic `.skp` file
/// so `openExisting` preserves the source file's defaults.
class ClassicDefaults {
  String modelGuid = defaultModelGuid;
  bool hasModelGuid = false;
  int saveTimestamp = defaultSaveTimestampUnix;
  int noScaleMask = 0;
  String modelDescription = '';

  // PageOptions & SlideshowOptions
  bool showTransition = true;
  double transitionTime = 1.0;
  bool loopSlideshow = true;
  double slideTime = 2.0;

  // UnitsOptions
  int lengthPrecision = 3;
  int lengthFormat = 0;
  int lengthUnit = 0;
  bool lengthSnapEnabled = false;
  double lengthSnapLength = 0.1;
  int anglePrecision = 1;
  bool angleSnapEnabled = true;
  double snapAngle = 15.0;
  bool suppressUnitsDisplay = false;
  bool forceInchDisplay = false;
  int areaUnit = 0;
  int volumeUnit = 0;
  int areaPrecision = 3;
  int volumePrecision = 3;

  // Start CCamera
  BlankPoint3 cameraEye = defaultCameraEye;
  BlankPoint3 cameraTarget = defaultCameraTarget;
  BlankPoint3 cameraUp = defaultCameraUp;
  double cameraClipNear = defaultCameraClipNear;
  double cameraClipFar = defaultCameraClipFar;
  bool cameraPerspective = defaultCameraPerspective;
  double cameraFov = defaultCameraFov;
  double cameraOrthoHeight = defaultCameraOrthoHeight;
  BlankPoint3 cameraWindowParams = (0.0, 0.0, 0.0);
  double cameraAspectRatio = 0.0;
  bool cameraFovIsHeight = true;
  int cameraFlag = 0;
  String cameraDescription = '';
  double cameraImageWidth = 0.0;
  bool cameraIs2d = false;
  double cameraScale2d = 1.0;
  (double, double) cameraCenter2d = (0.0, 0.0);

  // Layer0
  BlankRgba4 layer0Color = defaultLayer0Color;
  bool layer0Hidden = false;

  // CShadowInfo
  int shadowTime = defaultShadowTimeUnix;
  bool daylightSavings = false;
  String city = defaultCity;
  String country = defaultCountry;
  double longitude = defaultLongitude;
  double latitude = defaultLatitude;
  double tzOffset = defaultTzOffset;
  double northAngle = 0.0;
  double northDirX = 1.0;
  double northDirY = 0.0;
  bool displayNorth = false;
  bool displayOnAllFaces = true;
  bool displayOnGroundPlane = true;
  bool edgesCastShadows = false;
  int shadowLight = defaultShadowLight;
  int shadowDark = defaultShadowDark;
  bool useSunForAllShading = false;

  // CDimensionStyle & CTextStyle fonts
  String dimFontName = defaultFontName;
  int dimFontFlags = 0;
  int dimFontPointSize = defaultFontPointSize;
  bool dimFontUseWorldSize = false;
  double dimFontWorldSize = 1.0;
  String textFontName = defaultFontName;
  int textFontFlags = 0;
  int textFontPointSize = defaultFontPointSize;
  bool textFontUseWorldSize = false;
  double textFontWorldSize = 1.0;

  // CSkpStyleManager (saved + working styles)
  String savedStyleGuid = defaultSavedStyleGuid;
  String savedStyleName = defaultStyleName;
  String savedStyleDescription = defaultStyleDescription;
  Map<int, double> savedStyleItems = {};
  String workingStyleGuid = defaultWorkingStyleGuid;
  String workingStyleName = defaultStyleName;
  String workingStyleDescription = defaultStyleDescription;
  Map<int, double> workingStyleItems = {};
  bool activeStyleChanged = false;
}

/// Serialized empty v17 `.skp` document together with every named splice
/// position, field offset, length, and MFC store-map slot `create.dart` needs.
class BlankDocument {
  final Uint8List data;
  final int modelGuidOffset;
  final int pidCounterOffset;
  final int nextPid;
  final int noScaleMaskOffset;
  final Map<String, int> unitOptionOffsets;
  final int attrContainerSlot;
  final int attributeNamedSlot;
  final int ccameraSlot;
  final int cameraBodyOffset;
  final int cameraBodyLen;
  final int renderingOptionsOffset;
  final int renderingOptionsLen;
  final List<(int, int, bool)> renderingOptionFields;
  final int materialCountPos;
  final int materialInsertPos;
  final int materialBaseSlot;
  final int layerCountPos;
  final int origLayerCount;
  final int layerInsertPos;
  final int layerWriterBaseSlot;
  final int activeLayerRefPos;
  final int defCountPos;
  final int origDefCount;
  final int rootCountPos;
  final int origRootCount;
  final int tailPos;
  final int scaffoldNextSlot;
  final Map<String, int> scaffoldClassSlot;
  final int shadowInfoTailRel;
  final int shadowInfoLen;
  final int pageListTailRel;
  final List<int> fontTailRefs;
  final int styleObjectTailRel;
  final (int, int) styleTailRefs;
  final List<int> tailRefPositions;
  final int savedStyleGuidTailRel;
  final int workingStyleGuidTailRel;
  final int savedStyleItemsTailRel;
  final int workingStyleItemsTailRel;
  final int styleItemCount;
  final String dimFontName;
  final int dimFontFlags;
  final int dimFontPointSize;
  final bool dimFontUseWorldSize;
  final double dimFontWorldSize;

  const BlankDocument({
    required this.data,
    required this.modelGuidOffset,
    required this.pidCounterOffset,
    required this.nextPid,
    required this.noScaleMaskOffset,
    required this.unitOptionOffsets,
    required this.attrContainerSlot,
    required this.attributeNamedSlot,
    required this.ccameraSlot,
    required this.cameraBodyOffset,
    required this.cameraBodyLen,
    required this.renderingOptionsOffset,
    required this.renderingOptionsLen,
    required this.renderingOptionFields,
    required this.materialCountPos,
    required this.materialInsertPos,
    required this.materialBaseSlot,
    required this.layerCountPos,
    required this.origLayerCount,
    required this.layerInsertPos,
    required this.layerWriterBaseSlot,
    required this.activeLayerRefPos,
    required this.defCountPos,
    required this.origDefCount,
    required this.rootCountPos,
    required this.origRootCount,
    required this.tailPos,
    required this.scaffoldNextSlot,
    required this.scaffoldClassSlot,
    required this.shadowInfoTailRel,
    required this.shadowInfoLen,
    required this.pageListTailRel,
    required this.fontTailRefs,
    required this.styleObjectTailRel,
    required this.styleTailRefs,
    required this.tailRefPositions,
    required this.savedStyleGuidTailRel,
    required this.workingStyleGuidTailRel,
    required this.savedStyleItemsTailRel,
    required this.workingStyleItemsTailRel,
    required this.styleItemCount,
    this.dimFontName = defaultFontName,
    this.dimFontFlags = 0,
    this.dimFontPointSize = defaultFontPointSize,
    this.dimFontUseWorldSize = false,
    this.dimFontWorldSize = 1.0,
  });
}

class _BlankArchiveBuilder {
  final ClassicDefaults d;
  final BytesBuilder _buf = BytesBuilder(copy: false);
  final ByteData _scratch = ByteData(8);
  int nextSlot = 1;
  final Map<String, int> classSlot = {};

  _BlankArchiveBuilder(this.d);

  int get length => _buf.length;

  Uint8List takeBytes() => _buf.toBytes();

  void _u8(int value) {
    _buf.addByte(value & 0xFF);
  }

  void _u16(int value) {
    _buf.addByte(value & 0xFF);
    _buf.addByte((value >> 8) & 0xFF);
  }

  void _u32(int value) {
    _buf.addByte(value & 0xFF);
    _buf.addByte((value >> 8) & 0xFF);
    _buf.addByte((value >> 16) & 0xFF);
    _buf.addByte((value >> 24) & 0xFF);
  }

  void _i32(int value) {
    _u32(value & 0xFFFFFFFF);
  }

  void _u64(int value) {
    _u32(value & 0xFFFFFFFF);
    _u32((value ~/ 0x100000000) & 0xFFFFFFFF);
  }

  void _f32(double value) {
    _scratch.setFloat32(0, value, Endian.little);
    _buf.add(Uint8List.fromList([
      _scratch.getUint8(0),
      _scratch.getUint8(1),
      _scratch.getUint8(2),
      _scratch.getUint8(3),
    ]));
  }

  void _f64(double value) {
    _scratch.setFloat64(0, value, Endian.little);
    _buf.add(Uint8List.fromList([
      _scratch.getUint8(0),
      _scratch.getUint8(1),
      _scratch.getUint8(2),
      _scratch.getUint8(3),
      _scratch.getUint8(4),
      _scratch.getUint8(5),
      _scratch.getUint8(6),
      _scratch.getUint8(7),
    ]));
  }

  void _rgba(int r, int g, int b, [int a = 255]) {
    _buf.add(Uint8List.fromList([r & 0xFF, g & 0xFF, b & 0xFF, a & 0xFF]));
  }

  void _rgba4(BlankRgba4 c) => _rgba(c.$1, c.$2, c.$3, c.$4);

  void _uuid(String canonicalGuid) {
    _buf.add(uuidToBytesLe(canonicalGuid));
  }

  void _str(String text) {
    _buf.add(_encodeUtf16Str(text));
  }

  void _zeros(int count) {
    _buf.add(Uint8List(count));
  }

  int _allocSlot() {
    final slot = nextSlot;
    nextSlot += 1;
    return slot;
  }

  void _nullRef() => _u16(0);

  void _backref(int slot) => _u16(slot);

  int _newObject(String className, int schema) {
    final existing = classSlot[className];
    if (existing == null) {
      _u16(0xFFFF);
      _u16(schema);
      final nameBytes = ascii.encode(className);
      _u16(nameBytes.length);
      _buf.add(nameBytes);
      classSlot[className] = _allocSlot();
      return _allocSlot();
    }
    _u16(0x8000 | existing);
    return _allocSlot();
  }

  void _encodePid(int pid) {
    var mask = 0;
    final payload = <int>[];
    var rem = pid;
    for (var bit = 0; bit < 8; bit++) {
      final byteVal = rem & 0xFF;
      rem = rem ~/ 256;
      if (byteVal != 0) {
        mask |= 1 << bit;
        payload.add(byteVal);
      }
    }
    _u8(mask);
    if (payload.isNotEmpty) {
      _buf.add(Uint8List.fromList(payload));
    }
  }

  void _entityPreamble([int pid = 0]) {
    _nullRef();
    _encodePid(pid);
  }

  int _writeAttrBool(String key, bool value) {
    _str(key);
    _u8(_attrBool);
    final valOffset = length;
    _u8(value ? 1 : 0);
    return valOffset;
  }

  int _writeAttrInt32(String key, int value) {
    _str(key);
    _u8(_attrInt32);
    final valOffset = length;
    _i32(value);
    return valOffset;
  }

  int _writeAttrDouble(String key, double value) {
    _str(key);
    _u8(_attrDouble);
    final valOffset = length;
    _f64(value);
    return valOffset;
  }

  // ── document sections ────────────────────────────────────────────────────

  int writeFileHeader() {
    _str(_fileMagicText);
    _str(_versionStringV17);
    final modelGuidOffset = length;
    _uuid(d.modelGuid);
    _str(''); // saved file path string (empty in a fresh document)
    _u32(d.saveTimestamp);
    return modelGuidOffset;
  }

  void writeVersionMap() {
    _newObject('CVersionMap', 0);
    for (final (clsName, schemaVer) in versionMapV17) {
      _str(clsName);
      _u32(schemaVer);
    }
    _str(_versionMapSentinel);
  }

  (int, int) writeModelPreamble() {
    _u32(0); // model header word 0
    _u32(1); // model header format flag (1 in v17+)
    _u32(_utf16LeCodepage);
    _u32(0); // preview thumbnail status (0 = none)
    final pidCounterOffset = length;
    _u64(initialNextPersistentId);
    _nullRef(); // null model preview CDib pointer
    _u32(1); // post-thumbnail model flag
    _zeros(7); // reserved pre-behavior model header bytes (all 0)
    final noScaleMaskOffset = length;
    _u32(d.noScaleMask);
    _str(d.modelDescription);
    _u32(3); // options-manager format version
    return (pidCounterOffset, noScaleMaskOffset);
  }

  Map<String, int> writeOptionsProviders() {
    _u32(4); // four named SUOptionsProvider tables follow

    // 1. NamedOptions (empty)
    _str('NamedOptions');
    _str('');

    // 2. PageOptions
    _str('PageOptions');
    _writeAttrBool('ShowTransition', d.showTransition);
    _writeAttrDouble('TransitionTime', d.transitionTime);
    _str('');

    // 3. SlideshowOptions
    _str('SlideshowOptions');
    _writeAttrBool('LoopSlideshow', d.loopSlideshow);
    _writeAttrDouble('SlideTime', d.slideTime);
    _str('');

    // 4. UnitsOptions
    _str('UnitsOptions');
    final unitOffsets = <String, int>{};
    unitOffsets['LengthPrecision'] = _writeAttrInt32('LengthPrecision', d.lengthPrecision);
    unitOffsets['LengthFormat'] = _writeAttrInt32('LengthFormat', d.lengthFormat);
    unitOffsets['LengthUnit'] = _writeAttrInt32('LengthUnit', d.lengthUnit);
    _writeAttrBool('LengthSnapEnabled', d.lengthSnapEnabled);
    _writeAttrDouble('LengthSnapLength', d.lengthSnapLength);
    _writeAttrInt32('AnglePrecision', d.anglePrecision);
    _writeAttrBool('AngleSnapEnabled', d.angleSnapEnabled);
    _writeAttrDouble('SnapAngle', d.snapAngle);
    _writeAttrBool('SuppressUnitsDisplay', d.suppressUnitsDisplay);
    _writeAttrBool('ForceInchDisplay', d.forceInchDisplay);
    unitOffsets['AreaUnit'] = _writeAttrInt32('AreaUnit', d.areaUnit);
    unitOffsets['VolumeUnit'] = _writeAttrInt32('VolumeUnit', d.volumeUnit);
    _writeAttrInt32('AreaPrecision', d.areaPrecision);
    _writeAttrInt32('VolumePrecision', d.volumePrecision);
    _str('');
    return unitOffsets;
  }

  void writeModelProperties() {
    // CAttributeContainer holding one CAttributeNamed("ModelProperties")
    _newObject('CAttributeContainer', 0);
    _entityPreamble(0);

    _newObject('CAttributeNamed', 1);
    _entityPreamble(0);
    _u32(0); // CAttribute flags
    _str('ModelProperties');
    _writeAttrBool('IsClassified', false);
    _writeAttrBool('IsDynamic', false);
    _writeAttrBool('IsLive', false);
    _str(''); // end of CAttributeNamed entries

    _nullRef(); // end of CAttributeContainer children
    _zeros(6); // three null u16 fields before model CCamera
  }

  (int, int) writeModelCamera() {
    _newObject('CCamera', 5);
    final bodyOffset = length;
    final body = packCameraBody(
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
    );
    _buf.add(body);
    return (bodyOffset, body.length);
  }

  (int, int, List<(int, int, bool)>) writeRenderingOptions() {
    _entityPreamble(0); // CRenderingOptions CEntity preamble
    final roStart = length;
    final fields = <(int, int, bool)>[];
    final overrides = d.workingStyleItems;

    int styleU8(int defaultVal, [int? styleItem]) {
      if (styleItem != null && overrides.containsKey(styleItem)) {
        return overrides[styleItem]! != 0.0 ? 1 : 0;
      }
      return defaultVal;
    }

    int styleU32(int defaultVal, [int? styleItem]) {
      if (styleItem != null && overrides.containsKey(styleItem)) {
        return overrides[styleItem]!.truncate() & 0xFFFFFFFF;
      }
      return defaultVal;
    }

    double styleF64(double defaultVal, int styleItem) =>
        overrides.containsKey(styleItem) ? overrides[styleItem]! : defaultVal;

    void roU8(int val, [int? styleItem]) {
      if (styleItem != null) fields.add((styleItem, length, true));
      _u8(styleU8(val, styleItem));
    }

    void roU32(int val, [int? styleItem]) {
      if (styleItem != null) fields.add((styleItem, length, false));
      _u32(styleU32(val, styleItem));
    }

    void roRgba(BlankRgba4 rgba, [int? styleItem]) {
      if (styleItem != null) {
        fields.add((styleItem, length, false));
        if (overrides.containsKey(styleItem)) {
          _rgba4(_unpackAbgr(overrides[styleItem]!));
          return;
        }
      }
      _rgba4(rgba);
    }

    roU32(2, 2001);                               // RenderMode: ShadedWithTextures
    roU8(0, 2004);                                // ModelTransparency (X-ray)
    roU8(1, 2005);                                // MaterialTransparency
    roU8(0, 1012);                                // JitterEdges
    roU32(1, 1000);                               // EdgeDisplayMode: show edges
    roRgba(_defaultBackgroundColor, 4000);        // BackgroundColor
    roRgba(_defaultForegroundColor, 1014);        // ForegroundColor
    roRgba(_defaultHighlightColor, 7000);         // HighlightColor
    roRgba(_defaultConstructionColor, 7002);      // ConstructionColor
    roU8(0);                                      // DisplayShadows
    roU8(0);                                      // DisplayInstanceAxes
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
    roU8(0);                                      // DrawProfilesOnly
    roU8(0, 7010);                                // DrawHidden
    _u32(0);                                      // reserved rendering-options word (0)
    roRgba(_defaultFaceFrontColor, 2002);         // FaceFrontColor
    roRgba(_defaultFaceBackColor, 2003);          // FaceBackColor
    _f64(0.70);                                   // InactiveFade
    _f64(0.50);                                   // InstanceFade
    roU8(0);                                      // InactiveHidden
    roU8(0);                                      // InstanceHidden
    roU8(0);                                      // DisplayFog
    roRgba(_defaultBackgroundColor);              // FogColor
    roU8(1);                                      // FogUseBkColor
    _f64(-1.0);                                   // FogStartDist (-1 = automatic)
    _f64(-1.0);                                   // FogEndDist (-1 = automatic)
    _u32(1);                                      // fog / stroke mode constant (1)
    roU32(0, 1001);                               // EdgeType: standard strokes
    roU8(1, 7008);                                // DisplaySketchAxes
    roU8(1);                                      // DisplayText
    roU8(1);                                      // DisplayDims
    roU8(0, 7012);                                // HideConstructionGeometry
    roRgba(_defaultSkyColor, 4001);               // SkyColor
    roRgba(_defaultHorizonColor, 4007);           // HorizonColor
    roRgba(_defaultGroundColor, 4003);            // GroundColor
    roU8(0, 4002);                                // DrawHorizon
    roU8(0, 4004);                                // DrawGround
    roU8(1, 4006);                                // DrawUnderground
    roU32(50, 4005);                              // GroundTransparency: 50
    roRgba(_defaultSectionActiveColor, 7003);     // SectionActiveColor
    roRgba(_defaultSectionInactiveColor, 7004);   // SectionInactiveColor
    roRgba(_defaultSectionCutColor, 7005);        // SectionDefaultCutColor
    roU32(3, 7014);                               // SectionCutWidth: 3 px
    _u32(styleU32(3, 7013));                      // SectionDisplayMode: planes (1) | cuts (2)
    roU32(0, 2006);                               // TransparencySort: faster (0)
    _u8(styleU8(1, 1016));                        // edge halo flag (style item 1016)
    _f64(_defaultCreaseAngleRad);                 // 15 deg in radians (crease / halo angle)
    roU8(1);                                      // ShowViewName: true
    roRgba(_defaultLockedColor, 7001);            // LockedColor
    roU8(0, 5000);                                // DisplayWatermarks: false
    _f64(styleF64(0.5, 2008));                    // transparency factor (style item 2008)
    roU8(0, 1015);                                // DrawBackEdges
    _u8(styleU8(1, 8000));                        // Match Photo background image (item 8000)
    _f64(styleF64(1.0, 8001));                    // Match Photo background opacity (item 8001)
    _u8(styleU8(0, 8002));                        // Match Photo foreground photo (item 8002)
    _f64(styleF64(0.5, 8003));                    // Match Photo foreground opacity (item 8003)

    final roLen = length - roStart;
    fields.sort((a, b) => a.$1.compareTo(b.$1));
    return (roStart, roLen, fields);
  }

  (int, int, int) writeComponentAndMaterialManager() {
    _u32(0); // post-rendering-options word 0
    _u32(1); // post-rendering-options word 1
    _entityPreamble(0); // CSketchUpModel CEntity preamble (null model attributes)
    _zeros(3); // CComponent base header pad (offsets 0..2)
    _u8(1); // CComponent base flag 0
    _u8(1); // CComponent base flag 1
    _entityPreamble(0); // CMaterialManager CEntity preamble
    _zeros(5); // CMaterialManager header pad
    final materialCountPos = length;
    _u32(0); // material_count = 0
    final materialInsertPos = length;
    final materialBaseSlot = nextSlot;
    return (materialCountPos, materialInsertPos, materialBaseSlot);
  }

  (int, int, int, int, int, Map<String, int>) writeLayerManager() {
    _nullRef(); // active material ref (null = default unpainted)
    _entityPreamble(0); // CLayerManager CEntity preamble
    final layerCountPos = length;
    const origLayerCount = 1;
    _u32(origLayerCount);

    // Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
    final layer0Slot = _newObject('CLayer', 3);
    final middleClassSlot = <String, int>{'CLayer': classSlot['CLayer']!};
    _entityPreamble(_layer0Pid);
    _str('Layer0');
    _u8(d.layer0Hidden ? 1 : 0);
    _u16(0); // layer flags = 0
    _encodePid(_layer0MaterialPid);
    _str('Layer_Layer0');
    _u16(0x0100); // embedded layer-colour material flag (256)
    _rgba4(d.layer0Color);
    _str(''); // empty texture path
    _u32(0); // colorize mode = 0
    _u32(0); // colorize flags = 0
    _f64(0.5); // default layer material alpha/transparency
    _u8(0); // use_opacity = False
    _u32(0); // layer trailer word = 0

    final layerInsertPos = length;
    final layerWriterBaseSlot = nextSlot;
    final activeLayerRefPos = length;
    _backref(layer0Slot); // active layer back-ref -> Layer0
    return (
      layerCountPos,
      origLayerCount,
      layerInsertPos,
      layerWriterBaseSlot,
      activeLayerRefPos,
      middleClassSlot,
    );
  }

  (int, int, int, int, int, int) writeDefinitionAndRootLists() {
    final defCountPos = length;
    const origDefCount = 0;
    _u32(origDefCount);

    final rootCountPos = length;
    const origRootCount = 0;
    _u32(origRootCount);

    final tailPos = length;
    final scaffoldNextSlot = nextSlot;
    return (
      defCountPos,
      origDefCount,
      rootCountPos,
      origRootCount,
      tailPos,
      scaffoldNextSlot,
    );
  }

  (int, int, int) writeShadowInfo(int tailPos) {
    _u32(0); // root CRelationship list count = 0
    _u16(0); // root component closing word = 0
    _entityPreamble(0); // CShadowInfo CEntity preamble

    final shadowStart = length;
    _u32(d.shadowTime);
    _u8(d.daylightSavings ? 1 : 0);
    _str(d.city);
    _str(d.country);
    _f64(d.longitude);
    _f64(d.latitude);
    _f64(d.tzOffset);
    _f64(d.northAngle);
    _f64(d.northDirX);
    _f64(d.northDirY);
    _u8(d.displayNorth ? 1 : 0);
    _u8(d.displayOnAllFaces ? 1 : 0);
    _u8(d.displayOnGroundPlane ? 1 : 0);
    _u8(d.edgesCastShadows ? 1 : 0);
    _u32(d.shadowLight);
    _u32(d.shadowDark);
    final shadowLen = length - shadowStart;

    final pageListTailRel = length - tailPos;
    _u8(d.useSunForAllShading ? 1 : 0);
    return (shadowStart - tailPos, shadowLen, pageListTailRel);
  }

  void writePageList() {
    _entityPreamble(0); // CPageList CEntity preamble
    _u32(0); // page_count = 0
    _nullRef(); // selected_page_ref = null
  }

  void writeModelAxes() {
    _zeros(3); // page-list closing bytes (0)
    _entityPreamble(0); // CSketchCS CEntity preamble
    _u8(1); // axis flag 0
    _u8(1); // axis flag 1
    _zeros(5); // axis header pad
    _f64(0.0); // origin.x
    _f64(0.0); // origin.y
    _f64(0.0); // origin.z
    _f64(1.0); // x_axis.x
    _f64(0.0); // x_axis.y
    _f64(0.0); // x_axis.z
    _f64(0.0); // y_axis.x
    _f64(1.0); // y_axis.y
    _f64(0.0); // y_axis.z
    _f64(0.0); // z_axis.x
    _f64(0.0); // z_axis.y
    _f64(1.0); // z_axis.z
    _zeros(68); // empty post-axes model tables before CDimensionStyle
  }

  int _writeSkFont(
    String faceName,
    int pointSize,
    int pid, [
    int flags = 0,
    bool useWorldSize = false,
    double worldSize = 1.0,
  ]) {
    final slot = _newObject('CSkFont', 1);
    _entityPreamble(pid);
    _str(faceName);
    _u16(flags);
    _u32(pointSize);
    _u8(useWorldSize ? 1 : 0);
    _f64(worldSize);
    return slot;
  }

  int writeDimensionStyle() {
    _entityPreamble(0); // CDimensionStyle CEntity preamble
    final dimFontSlot = _writeSkFont(
      d.dimFontName,
      d.dimFontPointSize,
      _dimStyleFontPid,
      d.dimFontFlags,
      d.dimFontUseWorldSize,
      d.dimFontWorldSize,
    );
    _u8(0); // has_3d = False
    _u8(1); // dimension text visibility / placement flag
    _u32(4); // extension_line_offset = 4
    _u32(8); // extension_line_overshoot = 8
    _u32(1); // line_weight = 1
    _u32(3); // arrow_type = 3 (closed arrow)
    _u32(8); // arrow_size = 8
    _u8(0); // highlight_non_associative = False
    _rgba4(_defaultLockedColor);
    _u8(1); // show_radial_prefix = True
    _u8(0); // hide_out_of_plane = False
    _f64(0.5); // hide_out_of_plane_value = 0.5
    _u8(0); // hide_small = False
    _f64(8.0); // hide_small_value = 8.0
    _rgba(48, 48, 48, 255); // dimension colour = dark charcoal
    _u8(0); // use_text_color = False
    _zeros(3); // text alignment / flags = 0
    _u8(1); // show_units = True
    _zeros(3); // dimension-style trailer pad
    return dimFontSlot;
  }

  List<int> writeTextStyleAndFontManager(int tailPos, int dimFontSlot) {
    final fontRefs = <int>[];
    _entityPreamble(0); // CTextStyle CEntity preamble

    // Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots grow.
    fontRefs.add(length - tailPos);
    final textFontSlot = _writeSkFont(
      d.textFontName,
      d.textFontPointSize,
      _textStyleFontPid,
      d.textFontFlags,
      d.textFontUseWorldSize,
      d.textFontWorldSize,
    );
    _u32(2); // leader_type = 2 (pushpin)
    _u32(1); // display_leader = 1
    _u8(0); // text-style flag = 0
    _u32(3); // arrow_type = 3 (closed arrow)
    _u8(1); // leader visibility flag = 1
    _rgba(32, 32, 32, 255); // text colour = dark charcoal
    _rgba(32, 32, 32, 255); // leader colour = dark charcoal
    fontRefs.add(length - tailPos);
    _backref(textFontSlot);

    // CFontManager: [preamble][count = 2][dimFont ref][textFont ref][closing u16 = 0]
    _entityPreamble(0);
    _u32(2);
    fontRefs.add(length - tailPos);
    _backref(dimFontSlot);
    fontRefs.add(length - tailPos);
    _backref(textFontSlot);
    _u16(0);
    return fontRefs;
  }

  int _writeStyleProperties(
    List<(int, int?, double)> properties,
    Map<int, double> overrides,
  ) {
    _u32(properties.length);
    final itemsStart = length;
    for (final (keyId, kind, defaultVal) in properties) {
      _u32(keyId);
      if (kind == null) {
        _u32(0);
        continue;
      }
      final value = overrides.containsKey(keyId) ? overrides[keyId]! : defaultVal;
      _u32(1);
      _u32(kind);
      if (kind == _styleBool) {
        _u8(value != 0.0 ? 1 : 0);
      } else if (kind == _styleUint32) {
        _u32(value.truncate() & 0xFFFFFFFF);
      } else if (kind == _styleFloat32) {
        _f32(value);
      } else if (kind == _styleFloat64) {
        _f64(value);
      } else {
        throw StateError('unsupported style property kind $kind');
      }
    }
    return itemsStart;
  }

  (int, int, int) _writeSkpStyle({
    required String name,
    required String description,
    required String guid,
    required int pid,
    required Map<int, double> overrides,
  }) {
    final slot = _newObject('CSkpStyle', 2);
    _entityPreamble(pid);
    final guidOffset = length;
    _uuid(guid);
    _str(''); // source .style path
    _u32(3); // style format version = 3
    _str(name);
    _str(description);
    final itemsOffset = _writeStyleProperties(_defaultStyleProperties, overrides);
    return (slot, guidOffset, itemsOffset);
  }

  (int, (int, int), int, int, int, int, int) writeStyleManager(int tailPos) {
    _entityPreamble(0); // CSkpStyleManager CEntity preamble
    _u32(1); // saved style count = 1

    final styleObjectTailRel = length - tailPos;
    final (savedSlot, savedGuidOff, savedItemsOff) = _writeSkpStyle(
      name: d.savedStyleName,
      description: d.savedStyleDescription,
      guid: d.savedStyleGuid,
      pid: _savedStylePid,
      overrides: d.savedStyleItems,
    );

    final selectedRefTailRel = length - tailPos;
    _backref(savedSlot); // selected saved style back-ref

    final workingRefTailRel = length - tailPos;
    final (_, workingGuidOff, workingItemsOff) = _writeSkpStyle(
      name: d.workingStyleName,
      description: d.workingStyleDescription,
      guid: d.workingStyleGuid,
      pid: 0,
      overrides: d.workingStyleItems,
    );

    _u8(d.activeStyleChanged ? 1 : 0);
    return (
      styleObjectTailRel,
      (selectedRefTailRel, workingRefTailRel),
      savedGuidOff - tailPos,
      workingGuidOff - tailPos,
      savedItemsOff - tailPos,
      workingItemsOff - tailPos,
      _defaultStyleProperties.length,
    );
  }

  void writeWatermarkManagerAndTrailer() {
    final displayWm = (d.workingStyleItems[5000] ?? 0.0) != 0.0;
    _entityPreamble(0); // CWatermarkManager CEntity preamble
    _u32(0); // watermark_count = 0
    _u32(0); // watermark flags / selection = 0
    _u8(displayWm ? 1 : 0);
    _u32(0); // closing model trailer = 0
  }
}

/// Build the empty classic SketchUp 2017 (v17) document and return its
/// serialized bytes alongside every splice offset and slot index.
BlankDocument buildBlankV17([ClassicDefaults? defaults]) {
  final d = defaults ?? ClassicDefaults();
  final b = _BlankArchiveBuilder(d);
  final modelGuidOffset = b.writeFileHeader();
  b.writeVersionMap();
  final (pidCounterOffset, noScaleMaskOffset) = b.writeModelPreamble();
  final unitOptionOffsets = b.writeOptionsProviders();
  b.writeModelProperties();
  final (cameraBodyOffset, cameraBodyLen) = b.writeModelCamera();
  final (roOffset, roLen, roFields) = b.writeRenderingOptions();
  final (matCountPos, matInsertPos, matBaseSlot) = b.writeComponentAndMaterialManager();
  final (
    layerCountPos,
    origLayerCount,
    layerInsertPos,
    layerWriterBaseSlot,
    activeLayerRefPos,
    scaffoldClassSlot,
  ) = b.writeLayerManager();
  final (
    defCountPos,
    origDefCount,
    rootCountPos,
    origRootCount,
    tailPos,
    scaffoldNextSlot,
  ) = b.writeDefinitionAndRootLists();
  final (shadowTailRel, shadowLen, pageListTailRel) = b.writeShadowInfo(tailPos);
  b.writePageList();
  b.writeModelAxes();
  final dimFontSlot = b.writeDimensionStyle();
  final fontTailRefs = b.writeTextStyleAndFontManager(tailPos, dimFontSlot);
  final (
    styleObjectTailRel,
    styleTailRefs,
    savedGuidTailRel,
    workingGuidTailRel,
    savedItemsTailRel,
    workingItemsTailRel,
    styleItemCount,
  ) = b.writeStyleManager(tailPos);
  b.writeWatermarkManagerAndTrailer();

  return BlankDocument(
    data: b.takeBytes(),
    modelGuidOffset: modelGuidOffset,
    pidCounterOffset: pidCounterOffset,
    nextPid: initialNextPersistentId,
    noScaleMaskOffset: noScaleMaskOffset,
    unitOptionOffsets: Map.unmodifiable(unitOptionOffsets),
    attrContainerSlot: b.classSlot['CAttributeContainer']!,
    attributeNamedSlot: b.classSlot['CAttributeNamed']!,
    ccameraSlot: b.classSlot['CCamera']!,
    cameraBodyOffset: cameraBodyOffset,
    cameraBodyLen: cameraBodyLen,
    renderingOptionsOffset: roOffset,
    renderingOptionsLen: roLen,
    renderingOptionFields: List.unmodifiable(roFields),
    materialCountPos: matCountPos,
    materialInsertPos: matInsertPos,
    materialBaseSlot: matBaseSlot,
    layerCountPos: layerCountPos,
    origLayerCount: origLayerCount,
    layerInsertPos: layerInsertPos,
    layerWriterBaseSlot: layerWriterBaseSlot,
    activeLayerRefPos: activeLayerRefPos,
    defCountPos: defCountPos,
    origDefCount: origDefCount,
    rootCountPos: rootCountPos,
    origRootCount: origRootCount,
    tailPos: tailPos,
    scaffoldNextSlot: scaffoldNextSlot,
    scaffoldClassSlot: Map.unmodifiable(scaffoldClassSlot),
    shadowInfoTailRel: shadowTailRel,
    shadowInfoLen: shadowLen,
    pageListTailRel: pageListTailRel,
    fontTailRefs: List.unmodifiable(fontTailRefs),
    styleObjectTailRel: styleObjectTailRel,
    styleTailRefs: styleTailRefs,
    tailRefPositions: List.unmodifiable([
      ...fontTailRefs,
      styleTailRefs.$1,
      styleTailRefs.$2,
    ]),
    savedStyleGuidTailRel: savedGuidTailRel,
    workingStyleGuidTailRel: workingGuidTailRel,
    savedStyleItemsTailRel: savedItemsTailRel,
    workingStyleItemsTailRel: workingItemsTailRel,
    styleItemCount: styleItemCount,
    dimFontName: d.dimFontName,
    dimFontFlags: d.dimFontFlags,
    dimFontPointSize: d.dimFontPointSize,
    dimFontUseWorldSize: d.dimFontUseWorldSize,
    dimFontWorldSize: d.dimFontWorldSize,
  );
}

// ── classic defaults extraction for openExisting() ────────────────────────

int _findSubarray(Uint8List haystack, List<int> needle, [int start = 0, int? end]) {
  final limitEnd = end != null && end < haystack.length ? end : haystack.length;
  if (needle.isEmpty || limitEnd - start < needle.length) return -1;
  final limit = limitEnd - needle.length;
  for (var i = start < 0 ? 0 : start; i <= limit; i++) {
    var ok = true;
    for (var j = 0; j < needle.length; j++) {
      if (haystack[i + j] != needle[j]) {
        ok = false;
        break;
      }
    }
    if (ok) return i;
  }
  return -1;
}

int _findClassDecl(Uint8List raw, ByteData bd, String className, int minSchema, int maxSchema) {
  final nameLen = className.length;
  final limit = raw.length - (6 + nameLen);
  for (var i = 0; i <= limit; i++) {
    if (raw[i] != 0xFF || raw[i + 1] != 0xFF) continue;
    final schema = bd.getUint16(i + 2, Endian.little);
    if (schema < minSchema || schema > maxSchema) continue;
    final nlen = bd.getUint16(i + 4, Endian.little);
    if (nlen != nameLen) continue;
    var match = true;
    for (var k = 0; k < nameLen; k++) {
      if (raw[i + 6 + k] != className.codeUnitAt(k)) {
        match = false;
        break;
      }
    }
    if (match) return i;
  }
  return -1;
}

(String, int)? _readUtf16At(Uint8List data, ByteData bd, int pos) {
  if (pos + 4 > data.length ||
      data[pos] != 0xFF ||
      data[pos + 1] != 0xFE ||
      data[pos + 2] != 0xFF) {
    return null;
  }
  var count = data[pos + 3];
  var p = pos + 4;
  if (count == 0xFF) {
    if (p + 2 > data.length) return null;
    count = bd.getUint16(p, Endian.little);
    p += 2;
    if (count == 0xFFFF) {
      if (p + 4 > data.length) return null;
      count = bd.getUint32(p, Endian.little);
      p += 4;
    }
  }
  if (count > 16384) return null;
  final end = p + 2 * count;
  if (end > data.length) return null;
  final units = List<int>.generate(count, (i) => bd.getUint16(p + i * 2, Endian.little));
  return (String.fromCharCodes(units), end);
}

int? _skipPidAt(Uint8List data, int pos, bool hasPid) {
  if (!hasPid) return pos;
  if (pos >= data.length) return null;
  var mask = data[pos];
  var p = pos + 1;
  while (mask != 0) {
    p += mask & 1;
    mask >>= 1;
  }
  return p <= data.length ? p : null;
}

(String, int, int, bool, double, int)? _parseSkFontBodyAt(
  Uint8List data,
  ByteData bd,
  int pos,
  bool hasPid,
) {
  if (pos + 2 > data.length || bd.getUint16(pos, Endian.little) != 0) return null;
  final p0 = _skipPidAt(data, pos + 2, hasPid);
  if (p0 == null) return null;
  final faceRes = _readUtf16At(data, bd, p0);
  if (faceRes == null) return null;
  final (faceName, p) = faceRes;
  if (faceName.isEmpty || faceName.length > 128) return null;
  for (var i = 0; i < faceName.length; i++) {
    if (faceName.codeUnitAt(i) < 32) return null;
  }
  if (p + 15 > data.length) return null;
  final flags = bd.getUint16(p, Endian.little);
  final pointSize = bd.getUint32(p + 2, Endian.little);
  final useWorldU8 = data[p + 6];
  final worldSize = bd.getFloat64(p + 7, Endian.little);
  if (flags > 15 || pointSize < 1 || pointSize > 512 || useWorldU8 > 1) return null;
  if (!worldSize.isFinite || worldSize <= 0.0 || worldSize > 1e6) return null;
  return (faceName, flags, pointSize, useWorldU8 != 0, worldSize, p + 15);
}

/// Extract document-level defaults from a classic `.skp` byte buffer and
/// optional parsed [SkpModel].
ClassicDefaults extractClassicDefaults(Uint8List raw, [SkpModel? model]) {
  final defaults = ClassicDefaults();
  final bd = ByteData.sublistView(raw);

  final s0 = _readUtf16At(raw, bd, 0);
  if (s0 == null || s0.$1 != _fileMagicText) return defaults;
  final s1 = _readUtf16At(raw, bd, s0.$2);
  if (s1 == null) return defaults;
  final (verStr, p) = s1;
  final mVer = RegExp(r'^\{(\d+)\.').firstMatch(verStr);
  final ver = mVer != null ? int.parse(mVer.group(1)!) : 0;
  final hasPid = ver >= 17;

  // 1. Header GUID & timestamp.
  final vmapDecl = <int>[0xFF, 0xFF, 0x00, 0x00, 0x0B, 0x00, ...'CVersionMap'.codeUnits];
  if (p + 20 <= raw.length) {
    final sNote = _readUtf16At(raw, bd, p + 16);
    if (sNote != null && sNote.$2 + 4 + vmapDecl.length <= raw.length) {
      final afterTs = sNote.$2 + 4;
      if (_findSubarray(raw, vmapDecl, afterTs, afterTs + vmapDecl.length) == afterTs) {
        defaults.modelGuid = _bytesLeToUuid(raw, p);
        defaults.hasModelGuid = true;
        defaults.saveTimestamp = bd.getUint32(sNote.$2, Endian.little);
      }
    }
  }

  // 2. Model CCamera.
  final camDecl = _findClassDecl(raw, bd, 'CCamera', 1, 5);
  final prefixEnd = camDecl >= 0 ? camDecl : math.min(raw.length, 65536);
  if (camDecl >= 0) {
    final camSchema = bd.getUint16(camDecl + 2, Endian.little);
    final cp = camDecl + 6 + 7;
    if (cp + 139 <= raw.length) {
      final ex = bd.getFloat64(cp, Endian.little);
      final ey = bd.getFloat64(cp + 8, Endian.little);
      final ez = bd.getFloat64(cp + 16, Endian.little);
      final tx = bd.getFloat64(cp + 24, Endian.little);
      final ty = bd.getFloat64(cp + 32, Endian.little);
      final tz = bd.getFloat64(cp + 40, Endian.little);
      final ux = bd.getFloat64(cp + 48, Endian.little);
      final uy = bd.getFloat64(cp + 56, Endian.little);
      final uz = bd.getFloat64(cp + 64, Endian.little);
      final cnear = bd.getFloat64(cp + 72, Endian.little);
      final cfar = bd.getFloat64(cp + 80, Endian.little);
      final persp = raw[cp + 88];
      final fov = bd.getFloat64(cp + 89, Endian.little);
      final orthoH = bd.getFloat64(cp + 97, Endian.little);
      final wx = bd.getFloat64(cp + 105, Endian.little);
      final wy = bd.getFloat64(cp + 113, Endian.little);
      final wz = bd.getFloat64(cp + 121, Endian.little);
      final aspect = bd.getFloat64(cp + 129, Endian.little);
      final fovH = raw[cp + 137];
      final cflag = raw[cp + 138];
      final descRes = _readUtf16At(raw, bd, cp + 139);
      final floatsOk = [
        ex, ey, ez, tx, ty, tz, ux, uy, uz, cnear, cfar, fov, orthoH, wx, wy, wz, aspect,
      ].every((v) => v.isFinite);
      if (descRes != null && floatsOk && fov > 0.0 && orthoH >= 0.0) {
        defaults.cameraEye = (ex, ey, ez);
        defaults.cameraTarget = (tx, ty, tz);
        defaults.cameraUp = (ux, uy, uz);
        defaults.cameraClipNear = cnear;
        defaults.cameraClipFar = cfar;
        defaults.cameraPerspective = persp != 0;
        defaults.cameraFov = fov;
        defaults.cameraOrthoHeight = orthoH;
        defaults.cameraWindowParams = (wx, wy, wz);
        defaults.cameraAspectRatio = aspect;
        defaults.cameraFovIsHeight = fovH != 0;
        defaults.cameraFlag = cflag;
        defaults.cameraDescription = descRes.$1;
        final cp2 = descRes.$2;
        if (camSchema >= 3 && cp2 + 33 <= raw.length) {
          final iw = bd.getFloat64(cp2, Endian.little);
          final is2d = raw[cp2 + 8];
          final s2d = bd.getFloat64(cp2 + 9, Endian.little);
          final cx2d = bd.getFloat64(cp2 + 17, Endian.little);
          final cy2d = bd.getFloat64(cp2 + 25, Endian.little);
          if (iw.isFinite && s2d.isFinite && cx2d.isFinite && cy2d.isFinite) {
            defaults.cameraImageWidth = iw;
            defaults.cameraIs2d = is2d != 0;
            defaults.cameraScale2d = s2d;
            defaults.cameraCenter2d = (cx2d, cy2d);
          }
        }
      }
    }
  }

  // 3. OptionsProviders in prefix before CCamera.
  Map<String, double> readProvider(String pname) {
    final marker = _encodeUtf16Str(pname);
    final idx = _findSubarray(raw, marker, 0, prefixEnd);
    final entries = <String, double>{};
    if (idx < 0) return entries;
    var op = idx + marker.length;
    while (op < prefixEnd) {
      final kr = _readUtf16At(raw, bd, op);
      if (kr == null) return {};
      final (key, nextOp) = kr;
      op = nextOp;
      if (key.isEmpty) return entries;
      if (op >= prefixEnd) return {};
      final tag = raw[op++];
      if (tag == _attrBool && op + 1 <= prefixEnd) {
        entries[key] = raw[op++] != 0 ? 1.0 : 0.0;
      } else if (tag == _attrInt32 && op + 4 <= prefixEnd) {
        entries[key] = bd.getInt32(op, Endian.little).toDouble();
        op += 4;
      } else if (tag == _attrDouble && op + 8 <= prefixEnd) {
        entries[key] = bd.getFloat64(op, Endian.little);
        op += 8;
      } else {
        return {};
      }
    }
    return {};
  }

  final pageOpts = readProvider('PageOptions');
  if (pageOpts.containsKey('ShowTransition')) defaults.showTransition = pageOpts['ShowTransition']! != 0.0;
  if (pageOpts.containsKey('TransitionTime')) defaults.transitionTime = pageOpts['TransitionTime']!;

  final slideOpts = readProvider('SlideshowOptions');
  if (slideOpts.containsKey('LoopSlideshow')) defaults.loopSlideshow = slideOpts['LoopSlideshow']! != 0.0;
  if (slideOpts.containsKey('SlideTime')) defaults.slideTime = slideOpts['SlideTime']!;

  final unitOpts = readProvider('UnitsOptions');
  if (unitOpts.containsKey('LengthPrecision')) defaults.lengthPrecision = unitOpts['LengthPrecision']!.truncate();
  if (unitOpts.containsKey('LengthFormat')) defaults.lengthFormat = unitOpts['LengthFormat']!.truncate();
  if (unitOpts.containsKey('LengthUnit')) defaults.lengthUnit = unitOpts['LengthUnit']!.truncate();
  if (unitOpts.containsKey('LengthSnapEnabled')) defaults.lengthSnapEnabled = unitOpts['LengthSnapEnabled']! != 0.0;
  if (unitOpts.containsKey('LengthSnapLength')) defaults.lengthSnapLength = unitOpts['LengthSnapLength']!;
  if (unitOpts.containsKey('AnglePrecision')) defaults.anglePrecision = unitOpts['AnglePrecision']!.truncate();
  if (unitOpts.containsKey('AngleSnapEnabled')) defaults.angleSnapEnabled = unitOpts['AngleSnapEnabled']! != 0.0;
  if (unitOpts.containsKey('SnapAngle')) defaults.snapAngle = unitOpts['SnapAngle']!;
  if (unitOpts.containsKey('SuppressUnitsDisplay')) {
    defaults.suppressUnitsDisplay = unitOpts['SuppressUnitsDisplay']! != 0.0;
  }
  if (unitOpts.containsKey('ForceInchDisplay')) {
    defaults.forceInchDisplay = unitOpts['ForceInchDisplay']! != 0.0;
  }
  if (unitOpts.containsKey('AreaUnit')) defaults.areaUnit = unitOpts['AreaUnit']!.truncate();
  if (unitOpts.containsKey('VolumeUnit')) defaults.volumeUnit = unitOpts['VolumeUnit']!.truncate();
  if (unitOpts.containsKey('AreaPrecision')) defaults.areaPrecision = unitOpts['AreaPrecision']!.truncate();
  if (unitOpts.containsKey('VolumePrecision')) defaults.volumePrecision = unitOpts['VolumePrecision']!.truncate();

  // 4. Parsed model properties (Layer0).
  if (model != null) {
    for (final lay in model.layers) {
      if (lay.name == 'Layer0') {
        defaults.layer0Color = (lay.colorR & 0xFF, lay.colorG & 0xFF, lay.colorB & 0xFF, 255);
        defaults.layer0Hidden = lay.hidden;
        break;
      }
    }
  }

  // 5. CSkpStyle saved + working styles.
  final styleDecl = _findClassDecl(raw, bd, 'CSkpStyle', 1, 2);
  if (styleDecl >= 0) {
    final styleSchema = bd.getUint16(styleDecl + 2, Endian.little);
    final styleDeclEnd = styleDecl + 6 + 9;

    (String?, String, String, Map<int, double>, int)? parseStyleBody(int sp0) {
      var sp = sp0;
      if (sp + 2 > raw.length || bd.getUint16(sp, Endian.little) != 0) return null;
      final sp2 = _skipPidAt(raw, sp + 2, hasPid);
      if (sp2 == null) return null;
      sp = sp2;
      String? sguid;
      if (styleSchema >= 2 || ver >= 6) {
        if (sp + 16 > raw.length) return null;
        sguid = _bytesLeToUuid(raw, sp);
        sp += 16;
      }
      final rPath = _readUtf16At(raw, bd, sp);
      if (rPath == null || rPath.$2 + 4 > raw.length) return null;
      sp = rPath.$2;
      final fmtVer = bd.getUint32(sp, Endian.little);
      if (fmtVer > 10) return null;
      sp += 4;
      final rName = _readUtf16At(raw, bd, sp);
      if (rName == null) return null;
      final rDesc = _readUtf16At(raw, bd, rName.$2);
      if (rDesc == null || rDesc.$2 + 4 > raw.length) return null;
      sp = rDesc.$2;
      final nprops = bd.getUint32(sp, Endian.little);
      if (nprops > 256) return null;
      sp += 4;
      final items = <int, double>{};
      for (var k = 0; k < nprops; k++) {
        if (sp + 8 > raw.length) return null;
        final propId = bd.getUint32(sp, Endian.little);
        final valid = bd.getUint32(sp + 4, Endian.little);
        sp += 8;
        if (valid == 0) continue;
        if (sp + 4 > raw.length) return null;
        final kind = bd.getUint32(sp, Endian.little);
        sp += 4;
        if (kind == _styleBool && sp + 1 <= raw.length) {
          items[propId] = raw[sp] != 0 ? 1.0 : 0.0;
          sp += 1;
        } else if (kind == _styleUint32 && sp + 4 <= raw.length) {
          items[propId] = bd.getUint32(sp, Endian.little).toDouble();
          sp += 4;
        } else if (kind == _styleFloat32 && sp + 4 <= raw.length) {
          items[propId] = bd.getFloat32(sp, Endian.little);
          sp += 4;
        } else if (kind == _styleFloat64 && sp + 8 <= raw.length) {
          items[propId] = bd.getFloat64(sp, Endian.little);
          sp += 8;
        } else {
          return null;
        }
      }
      return (sguid, rName.$1, rDesc.$1, items, sp);
    }

    final parsedStyles = <(String?, String, String, Map<int, double>, int)>[];
    final firstSt = parseStyleBody(styleDeclEnd);
    if (firstSt != null) {
      parsedStyles.add(firstSt);
      const verMarker = [0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF];
      var scanPos = firstSt.$5;
      while (scanPos + 20 < raw.length) {
        final idx3 = _findSubarray(raw, verMarker, scanPos);
        if (idx3 < 0) break;
        var foundNext = false;
        final startCand = math.max(firstSt.$5, idx3 - 96);
        for (var candSp = startCand; candSp < idx3 - 18; candSp++) {
          final stNext = parseStyleBody(candSp);
          if (stNext != null && stNext.$5 > idx3) {
            parsedStyles.add(stNext);
            scanPos = stNext.$5;
            foundNext = true;
            break;
          }
        }
        if (!foundNext) scanPos = idx3 + 4;
      }
    }

    if (parsedStyles.isNotEmpty) {
      final saved = parsedStyles.first;
      final working = parsedStyles.last;
      if (saved.$1 != null && saved.$1!.isNotEmpty) defaults.savedStyleGuid = saved.$1!;
      defaults.savedStyleName = saved.$2;
      defaults.savedStyleDescription = saved.$3;
      defaults.savedStyleItems = Map<int, double>.from(saved.$4);

      if (working.$1 != null && working.$1!.isNotEmpty) {
        defaults.workingStyleGuid = working.$1!;
      } else if (saved.$1 != null && saved.$1!.isNotEmpty) {
        defaults.workingStyleGuid = saved.$1!;
      }
      defaults.workingStyleName = working.$2;
      defaults.workingStyleDescription = working.$3;
      defaults.workingStyleItems = Map<int, double>.from(working.$4);
      if (working.$5 < raw.length && raw[working.$5] <= 1) {
        defaults.activeStyleChanged = raw[working.$5] != 0;
      }
    }
  }

  if (model != null) {
    final fc = model.faceFrontColor;
    if (fc != null) {
      final v = packAbgr(fc.$1, fc.$2, fc.$3, 255).toDouble();
      defaults.workingStyleItems[2002] = v;
      defaults.savedStyleItems.putIfAbsent(2002, () => v);
    }
    final bc = model.faceBackColor;
    if (bc != null) {
      final v = packAbgr(bc.$1, bc.$2, bc.$3, 255).toDouble();
      defaults.workingStyleItems[2003] = v;
      defaults.savedStyleItems.putIfAbsent(2003, () => v);
    }
    final cbtVal = model.colorByTag ? 1.0 : 0.0;
    defaults.workingStyleItems[7011] = cbtVal;
    defaults.savedStyleItems.putIfAbsent(7011, () => cbtVal);
  }

  // 6. Model CShadowInfo.
  var pos = prefixEnd;
  while (true) {
    final idx = _findSubarray(raw, _utf16StringMarker, pos);
    if (idx < 5 || idx + 70 > raw.length) break;
    final dst = raw[idx - 1];
    if (dst <= 1) {
      final rcity = _readUtf16At(raw, bd, idx);
      if (rcity != null && rcity.$1.length <= 128) {
        final rcountry = _readUtf16At(raw, bd, rcity.$2);
        if (rcountry != null && rcountry.$1.length <= 128 && rcountry.$2 + 63 <= raw.length) {
          final ep = rcountry.$2;
          final lon = bd.getFloat64(ep, Endian.little);
          final lat = bd.getFloat64(ep + 8, Endian.little);
          final tz = bd.getFloat64(ep + 16, Endian.little);
          final na = bd.getFloat64(ep + 24, Endian.little);
          final nx = bd.getFloat64(ep + 32, Endian.little);
          final ny = bd.getFloat64(ep + 40, Endian.little);
          final f0 = raw[ep + 48];
          final f1 = raw[ep + 49];
          final f2 = raw[ep + 50];
          final f3 = raw[ep + 51];
          final light = bd.getUint32(ep + 52, Endian.little);
          final dark = bd.getUint32(ep + 56, Endian.little);
          final useSun = raw[ep + 60];
          final nextU16 = bd.getUint16(ep + 61, Endian.little);
          final nlen = math.sqrt(nx * nx + ny * ny);
          if (lon.isFinite &&
              lat.isFinite &&
              tz.isFinite &&
              na.isFinite &&
              nx.isFinite &&
              ny.isFinite &&
              lon >= -180.5 &&
              lon <= 180.5 &&
              lat >= -90.5 &&
              lat <= 90.5 &&
              tz >= -24.5 &&
              tz <= 24.5 &&
              nlen >= 0.99 &&
              nlen <= 1.01 &&
              f0 <= 1 &&
              f1 <= 1 &&
              f2 <= 1 &&
              f3 <= 1 &&
              useSun <= 1 &&
              light <= 100 &&
              dark <= 100 &&
              nextU16 == 0) {
            defaults.shadowTime = bd.getUint32(idx - 5, Endian.little);
            defaults.daylightSavings = dst != 0;
            defaults.city = rcity.$1;
            defaults.country = rcountry.$1;
            defaults.longitude = lon;
            defaults.latitude = lat;
            defaults.tzOffset = tz;
            defaults.northAngle = na;
            defaults.northDirX = nx;
            defaults.northDirY = ny;
            defaults.displayNorth = f0 != 0;
            defaults.displayOnAllFaces = f1 != 0;
            defaults.displayOnGroundPlane = f2 != 0;
            defaults.edgesCastShadows = f3 != 0;
            defaults.shadowLight = light;
            defaults.shadowDark = dark;
            defaults.useSunForAllShading = useSun != 0;
            break;
          }
        }
      }
    }
    pos = idx + 3;
  }

  // 7. CDimensionStyle & CTextStyle CSkFont records in the tail before CSkpStyleManager.
  final fontSearchEnd = styleDecl >= 0 ? styleDecl : raw.length;
  final fontSearchStart = math.max(prefixEnd, fontSearchEnd - 1024);
  final foundFonts = <(String, int, int, bool, double)>[];
  var fpos = fontSearchStart;
  while (fpos + 20 <= fontSearchEnd) {
    final fIdx = _findSubarray(raw, _utf16StringMarker, fpos, fontSearchEnd);
    if (fIdx < 2) break;
    (String, int, int, bool, double, int)? parsedFont;
    final maxBack = hasPid ? 10 : 2;
    for (var back = 2; back <= maxBack; back++) {
      final cand = fIdx - back;
      if (cand < fontSearchStart) continue;
      final pf = _parseSkFontBodyAt(raw, bd, cand, hasPid);
      if (pf != null && pf.$6 > fIdx) {
        parsedFont = pf;
        break;
      }
    }
    if (parsedFont != null) {
      foundFonts.add((parsedFont.$1, parsedFont.$2, parsedFont.$3, parsedFont.$4, parsedFont.$5));
      fpos = parsedFont.$6;
    } else {
      fpos = fIdx + 3;
    }
  }

  if (foundFonts.length >= 2) {
    final df = foundFonts[foundFonts.length - 2];
    final tf = foundFonts.last;
    defaults.dimFontName = df.$1;
    defaults.dimFontFlags = df.$2;
    defaults.dimFontPointSize = df.$3;
    defaults.dimFontUseWorldSize = df.$4;
    defaults.dimFontWorldSize = df.$5;
    defaults.textFontName = tf.$1;
    defaults.textFontFlags = tf.$2;
    defaults.textFontPointSize = tf.$3;
    defaults.textFontUseWorldSize = tf.$4;
    defaults.textFontWorldSize = tf.$5;
  } else if (foundFonts.length == 1) {
    final df = foundFonts.first;
    defaults.dimFontName = df.$1;
    defaults.dimFontFlags = df.$2;
    defaults.dimFontPointSize = df.$3;
    defaults.dimFontUseWorldSize = df.$4;
    defaults.dimFontWorldSize = df.$5;
    defaults.textFontName = df.$1;
    defaults.textFontFlags = df.$2;
    defaults.textFontPointSize = df.$3;
    defaults.textFontUseWorldSize = df.$4;
    defaults.textFontWorldSize = df.$5;
  }

  return defaults;
}
