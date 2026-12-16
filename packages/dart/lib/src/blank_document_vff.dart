/// Construct an empty VFF-format (SketchUp 2021+) `.skp` document in code.
///
/// Every component of the empty VFF container - the 69-byte file header,
/// `meta/meta.dat`, `materials/Layer_Layer0/material.xml`, the saved and
/// working `style.xml` entries, OpenSKP's own minimal placeholder thumbnail PNG,
/// `model.dat`'s 27 top-level TLV sections, and the deterministic ZIP archive -
/// is written field by field through named builder methods, named TLV tag
/// constants, and named setting tables. No bundled binary file, rendered
/// SketchUp thumbnail, raw XML template string, or hex/base64 blob is read or
/// embedded.
///
/// Ported field-for-field from `openskp._blank_document_vff` (Python).
library;

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'create.dart' show Point3;
import 'vff_writer/archive.dart' show ZipEntry, buildSkp, crc32Bytes;
import 'vff_writer/tlv.dart'
    show
        VffRecord,
        concatBytes,
        encodeRecords,
        vffF32,
        vffF64s,
        vffI32,
        vffRecord,
        vffU16,
        vffU32,
        vffU64,
        vffU8,
        vffVarint;

/// RGBA colour tuple with channels in `0..255`.
typedef VffRgba = (int, int, int, int);

/// RGB colour tuple with channels in `0..255`.
typedef VffRgb = (int, int, int);

// ── VFF header framing constants ─────────────────────────────────────────

final Uint8List _utf16StringMarker = Uint8List.fromList([0xFF, 0xFE, 0xFF]);
final Uint8List _vffTrailerMagic = Uint8List.fromList([0x56, 0x46, 0x46]); // "VFF"
const int _vffTrailerPayloadBytes = 8; // u16 container_version + u16 model_revision + u32 integrity_word
const int _vffContainerVersion = 1;

const String _fileMagicText = 'SketchUp Model';
const String _defaultVersionString = '{25.0.571}';
const String _defaultAppVersion = '25.0.571';
const int _defaultReleaseYearCode = 24;
const int _defaultReleaseChannel = 0;
const int _defaultModelRevision = 17;

// ── OpenSKP default identifiers, names, and timestamps ───────────────────

const String _defaultModelGuid = '47a410a7-cea2-539e-8be9-a61d34f0bda9';
const String _defaultSavedPath = '';
const String _defaultClientApp = '';
const int _defaultSaveTimestampUnix = 946684800; // 2000-01-01T00:00:00Z
const int _defaultHistorySessionToken = 0x7D5A00A281FF1897;
const String _defaultUnitsName = 'Inches';

const String _defaultLayerName = 'Layer0';
const int _defaultLayerPid = 1;
const int _defaultLayerMaterialPid = 2;
const VffRgb _defaultLayer0ColorRgb = (120, 120, 120);
const VffRgb defaultNewLayerColorRgb = (120, 120, 120);

const String _defaultFontName = 'Verdana';
const int _defaultFontPid = 3;
const int _defaultFontPointSize = 10;
const double _defaultFontWorldSize = 6.0;

const String _defaultStyleName = 'OpenSKP Default';
const String _defaultStyleDescription =
    'Plain white background with neutral front and back face shading.';
const int _defaultStylePid = 4;
const String _defaultStyleGuid = 'dbc39fea-8813-510b-84df-c2be5594bbc8';
const String _defaultWorkingStyleGuid = '8b2a89e7-d2fd-5716-9035-4446a1d5f99d';

const int _initialNextPersistentId = 17;

const String _modelThumbnailEntry = 'meta/model_thumbnail.png';
const String _previewThumbnailEntry = 'meta/preview_thumbnail.png';
const String _metaDatEntry = 'meta/meta.dat';
const String _modelDatEntry = 'model.dat';
const int _metaImageFormatPng = 4;

// OpenSKP start camera rule (matching classic blank_document.dart).
const Point3 defaultVffCameraEye = (90.0, -120.0, 80.0);
const Point3 defaultVffCameraTarget = (0.0, 0.0, 0.0);
const Point3 defaultVffCameraUp = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
const double _defaultCameraClipNear = 1.0;
const double _defaultCameraClipFar = 2000.0;
const bool defaultVffCameraPerspective = true;
const double defaultVffCameraFov = 35.0;
const double defaultVffCameraOrthoHeight = 150.0;
const double _defaultCameraAspectRatio = 0.0;
const bool _defaultCameraFovIsHeight = true;
const double _defaultCameraImageWidth = 0.0;
const bool _defaultCameraIs2d = false;
const double _defaultCameraScale2d = 1.0;
const (double, double) _defaultCameraCenter2d = (0.0, 0.0);

// OpenSKP definition thumbnail camera rule (0x1585 > 0x251C > 0x251D > 0x34BC).
const Point3 defaultVffThumbnailCameraEye = (9.0, -12.0, 8.0);
const Point3 defaultVffThumbnailCameraTarget = (0.0, 0.0, 0.0);
const Point3 defaultVffThumbnailCameraUp = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
const double defaultVffThumbnailCameraFov = 35.0;
const double defaultVffThumbnailCameraOrthoHeight = 15.0;
const double defaultVffThumbnailCameraScale2d = 1.0;

// Default unlocated shadow settings.
const int _defaultShadowTimeUnix = 1742479200; // 2025-03-20T14:00:00Z
const String _defaultCity = '';
const String _defaultCountry = '';
const double _defaultLongitude = 0.0;
const double _defaultLatitude = 0.0;
const double _defaultTzOffset = 0.0;
const Point3 _defaultNorthVector = (0.0, 1.0, 0.0);
const int _defaultShadowLight = 75;
const int _defaultShadowDark = 35;

// Plain OpenSKP style palette (RGBA, matching classic blank_document.dart).
const VffRgba _defaultBackgroundColor = (255, 255, 255, 255);
const VffRgba _defaultForegroundColor = (0, 0, 0, 255);
const VffRgba _defaultFaceFrontColor = (242, 242, 242, 255);
const VffRgba _defaultFaceBackColor = (148, 166, 184, 255);
const VffRgba _defaultSkyColor = (220, 232, 244, 255);
const VffRgba _defaultGroundColor = (210, 208, 202, 255);
const VffRgba _defaultHorizonColor = (255, 255, 255, 0);
const VffRgba _defaultHighlightColor = (0, 120, 215, 255);
const VffRgba _defaultLockedColor = (200, 40, 40, 255);
const VffRgba _defaultConstructionColor = (112, 112, 112, 255);
const VffRgba _defaultSectionActiveColor = (80, 120, 160, 255);
const VffRgba _defaultSectionInactiveColor = (176, 176, 176, 255);
const VffRgba _defaultSectionCutColor = (32, 32, 32, 255);
const VffRgba _defaultSectionFillColor = (48, 48, 48, 255);
const VffRgba _defaultTextColor = (32, 32, 32, 255);
const VffRgba _defaultDimColor = (48, 48, 48, 255);
const double _defaultCreaseAngleRad = 0.2617993877991494; // 15 deg = pi / 12 rad

// ── TLV Tags (16-bit little-endian integers) ─────────────────────────────

// meta/meta.dat tags
const int _tMeta = 0x0064;
const int _tMetaGuid = 0x0066;
const int _tMetaModelThumbnail = 0x0067;
const int _tMetaPreviewThumbnail = 0x0068;
const int _tMetaHasThumbnail = 0x0069;
const int _tMetaModelName = 0x006A;
const int _tMetaModelDesc = 0x006B;
const int _tMetaAuthor = 0x006C;
const int _tMetaUnits = 0x006D;
const int _tMetaSource = 0x006E;
const int _tMetaSavedPath = 0x006F;
const int _tMetaShowUnits = 0x0070;
const int _tMetaGeoreferenced = 0x0071;
const int _tMetaDynamicFlag = 0x0072;
const int _tMetaContainerVer = 0x0073;
const int _tMetaModelRevision = 0x0074;
const int _tMetaAppVersion = 0x0075;
const int _tMetaReleaseYear = 0x0076;
const int _tMetaReleaseChannel = 0x0077;
const int _tMetaHistory = 0x0078;
const int _tMetaClassified = 0x0079;
const int _tMetaHistoryInner = 0x00C8;
const int _tMetaHistoryEntry = 0x00C9;
const int _tMetaHistoryItem = 0x00CA;
const int _tMetaHistoryApp = 0x00CB;
const int _tMetaHistoryTime = 0x00CC;
const int _tMetaHistoryToken = 0x00CD;
const int _tMetaFileRef = 0x2328;
const int _tMetaFileFormat = 0x2329;
const int _tMetaFilePath = 0x232A;

// model.dat top-level & shared structural tags
const int _tDocZeroWord = 0x0063;
const int _tDocument = 0x01F4;
const int _tNextId = 0x01F5;
const int _tEntities = 0x01F6;
const int _tMaterials = 0x01F7;
const int _tLayers = 0x01F8;
const int _tDefinitions = 0x01F9;
const int _tCameraModel = 0x01FA;
const int _tRendering = 0x01FB;
const int _tAxes = 0x01FC;
const int _tFonts = 0x01FD;
const int _tTextStyle = 0x01FE;
const int _tDimensionStyle = 0x01FF;
const int _tOptionsModel = 0x0200;
const int _tPreviewDib = 0x0201;
const int _tClassifications = 0x0203;
const int _tShadows = 0x0204;
const int _tWatermarks = 0x0205;
const int _tStyles = 0x0206;
const int _tPagesModel = 0x0207;
const int _tLineStyles = 0x0208;
const int _tModelProps = 0x0209;
const int _tMetaPath = 0x020A;
const int _tModelFlagByte = 0x020C;
const int _tModelFeatureMask = 0x020D;
const int _tModelBehaviour = 0x020E;
const int _tModelTrailer = 0x020F;
const int _tOverlays = 0x0210;

const int _tNextIdWrap = 0x03E8;
const int _tNextIdVal = 0x03E9;

const int _tEntityBase = 0x05DC;
const int _tEntityId = 0x05DE;
const int _tDrawing = 0x07D0;
const int _tFlags = 0x07D3;

// Root entities / definitions / relationships / behaviour
const int _tDefinitionContainer = 0x1388;
const int _tRelationships = 0x139B;
const int _tEmpty = 0x139E;
const int _tFlagsContainer = 0x139F;
const int _tDefinitionSection = 0x1770;
const int _tDefinitionList = 0x1771;
const int _tDefinitionBehaviour = 0x1B58;
const int _tBehaviourSnapTo = 0x1B59;
const int _tBehaviourNoScale = 0x1B5A;
const int _tBehaviourCutsOpening = 0x1B5B;
const int _tBehaviourIs2d = 0x1B5C;
const int _tDefinitionAlwaysFaceCamera = 0x1B5D;
const int _tDefinitionShadowsFaceSun = 0x1B5E;

// Classifications
const int _tSchemaMgr = 0x2CEC;
const int _tSchemaList = 0x2CED;
const int _tSchemaFlags = 0x2CEE;

// Materials & Layers
const int _tMaterialSection = 0x30D4;
const int _tMaterialList = 0x30D5;
const int _tMaterial = 0x32C8;
const int _tMaterialOwner = 0x32CA;
const int _tMaterialEmpty = 0x32CB;
const int _tMaterialName = 0x32CC;

const int _tLayerSection = 0x3A98;
const int _tLayerList = 0x3A99;
const int _tLayerActive = 0x3A9A;
const int _tLayerFolders = 0x3A9B;
const int _tLayer = 0x3C8C;
const int _tLayerName = 0x3C8D;
const int _tLayerHidden = 0x3C8E;
const int _tLayerMaterial = 0x3C8F;
const int _tLayerTail = 0x3C90;
const int _tLayerFolderRoot = 0x3E80;
const int _tLayerFolderName = 0x3E81;
const int _tLayerFolderVis = 0x3E82;
const int _tLayerFolderSubs = 0x3E83;
const int _tLayerFolderItems = 0x3E84;
const int _tLayerFolderTail = 0x3E85;

// Attribute dictionaries & OptionsManager
const int _tAttrEmpty = 0x36B0;
const int _tAttrList = 0x36B1;
const int _tAttrSet = 0x36B2;
const int _tAttrDict = 0x36B3;
const int _tAttrName = 0x36B4;
const int _tAttrEntries = 0x36B5;
const int _tAttrKey = 0x36B6;
const int _tAttrTrailer = 0x36B7;

const int _tValue = 0x38A4;
const int _tValueInt = 0x38A7;
const int _tValueDouble = 0x38A9;
const int _tValueBool = 0x38AA;
const int _tValueString = 0x38AD;

const int _tOptionsMgr = 0x61A8;
const int _tOptionsProviders = 0x61A9;
const int _tOptionsProvider = 0x61AA;
const int _tOptionsProvName = 0x61AB;
const int _tOptionsProvEntries = 0x61AC;
const int _tOptionsKey = 0x61AD;

// Camera (0x34BC)
const int _tCamera = 0x34BC;
const int _tCameraEye = 0x34BD;
const int _tCameraTarget = 0x34BE;
const int _tCameraUp = 0x34BF;
const int _tCameraClipNear = 0x34C0;
const int _tCameraClipFar = 0x34C1;
const int _tCameraPerspective = 0x34C2;
const int _tCameraHeight = 0x34C3;
const int _tCameraFov = 0x34C4;
const int _tCameraAspectRatio = 0x34C5;
const int _tCameraFovIsHeight = 0x34C6;
const int _tCameraWindowFlag = 0x34C7;
const int _tCameraDescription = 0x34C8;
const int _tCameraImageWidth = 0x34C9;
const int _tCameraIs2d = 0x34CA;
const int _tCameraScale2d = 0x34CB;
const int _tCameraCenter2dX = 0x34CC;
const int _tCameraCenter2dY = 0x34CD;
const int _tCameraTailFlag = 0x34CE;

// RenderingOptions (0x733C)
const int _tRoContainer = 0x733C;
const int _tRoRenderMode = 0x733D;
const int _tRoModelTransparency = 0x733E;
const int _tRoMaterialTransparency = 0x733F;
const int _tRoTexture = 0x7340;
const int _tRoEdgeDisplayMode = 0x7341;
const int _tRoEdgeType = 0x7342;
const int _tRoDisplaySketchAxes = 0x7343;
const int _tRoDisplayText = 0x7344;
const int _tRoDisplayDims = 0x7345;
const int _tRoHideConstruction = 0x7346;
const int _tRoDisplayColorByLayer = 0x7347;
const int _tRoEdgeColorMode = 0x7348;
const int _tRoDisplayInstanceAxes = 0x7349;
const int _tRoJitterEdges = 0x734B;
const int _tRoEdgeHaloFlag = 0x734C;
const int _tRoExtendLines = 0x734D;
const int _tRoLineExtension = 0x734E;
const int _tRoDrawSilhouettes = 0x734F;
const int _tRoSilhouetteWidth = 0x7350;
const int _tRoDrawDepthQue = 0x7351;
const int _tRoDepthQueWidth = 0x7352;
const int _tRoDrawLineEnds = 0x7353;
const int _tRoLineEndWidth = 0x7354;
const int _tRoDrawProfilesOnly = 0x7355;
const int _tRoDrawBackEdges = 0x7356;
const int _tRoBackgroundColor = 0x7357;
const int _tRoForegroundColor = 0x7358;
const int _tRoHighlightColor = 0x7359;
const int _tRoLockedColor = 0x735A;
const int _tRoConstructionColor = 0x735B;
const int _tRoFaceFrontColor = 0x735C;
const int _tRoFaceBackColor = 0x735D;
const int _tRoDisplayWatermarks = 0x735E;
const int _tRoDisplayFog = 0x735F;
const int _tRoFogColor = 0x7360;
const int _tRoFogUseBkColor = 0x7361;
const int _tRoFogStartDist = 0x7362;
const int _tRoFogEndDist = 0x7363;
const int _tRoStrokeMode = 0x7364;
const int _tRoSkyColor = 0x7365;
const int _tRoHorizonColor = 0x7366;
const int _tRoGroundColor = 0x7367;
const int _tRoDrawHorizon = 0x7368;
const int _tRoDrawGround = 0x7369;
const int _tRoDrawUnderground = 0x736A;
const int _tRoGroundTransparency = 0x736B;
const int _tRoInactiveFade = 0x736C;
const int _tRoInstanceFade = 0x736D;
const int _tRoInactiveHidden = 0x736E;
const int _tRoInstanceHidden = 0x736F;
const int _tRoSectionActiveColor = 0x7370;
const int _tRoSectionInactiveColor = 0x7371;
const int _tRoSectionDefaultCutColor = 0x7372;
const int _tRoSectionDefaultFillColor = 0x7373;
const int _tRoSectionCutWidth = 0x7374;
const int _tRoSectionDisplayMode = 0x7375;
const int _tRoSectionCutFilled = 0x7376;
const int _tRoTransparencySort = 0x7377;
const int _tRoTransparencyFactor = 0x7378;
const int _tRoSectionCutDrawEdges = 0x7379;
const int _tRoCreaseAngleRad = 0x737A;
const int _tRoShowViewName = 0x737B;
const int _tRoMatchPhotoBgEnable = 0x737C;
const int _tRoMatchPhotoBgOpacity = 0x737D;
const int _tRoMatchPhotoFgEnable = 0x737E;
const int _tRoMatchPhotoFgOpacity = 0x737F;
const int _tRoDrawHiddenGeometry = 0x7380;
const int _tRoDrawHiddenObjects = 0x7381;
const int _tRoAoAutoDistance = 0x7382;
const int _tRoAmbientOcclusion = 0x7383;
const int _tRoAoDistance = 0x7385;
const int _tRoAoIntensity = 0x7386;

// ShadowInfo (0x6590)
const int _tShadowContainer = 0x6590;
const int _tShadowTime = 0x6591;
const int _tShadowDaylightSavings = 0x6592;
const int _tShadowCity = 0x6593;
const int _tShadowCountry = 0x6594;
const int _tShadowLongitude = 0x6595;
const int _tShadowLatitude = 0x6596;
const int _tShadowTzOffset = 0x6597;
const int _tShadowNorthVec = 0x6598;
const int _tShadowDisplayShadows = 0x6599;
const int _tShadowDisplayNorth = 0x659A;
const int _tShadowOnAllFaces = 0x659B;
const int _tShadowOnGround = 0x659C;
const int _tShadowEdgesCast = 0x659D;
const int _tShadowLight = 0x659E;
const int _tShadowDark = 0x659F;
const int _tShadowSunShading = 0x65A0;

// Axes (0x4650)
const int _tAxesContainer = 0x4650;
const int _tAxesOrigin = 0x4651;
const int _tAxesX = 0x4652;
const int _tAxesY = 0x4653;
const int _tAxesZ = 0x4654;

// LineStyles (0x4074)
const int _tLineStyleMgr = 0x4074;
const int _tLineStyleList = 0x4075;
const int _tLineStyle = 0x4076;
const int _tLineStyleName = 0x4077;
const int _tLineStylePattern = 0x4078;
const int _tLineStyleWidthScale = 0x4079;
const int _tLineStyleLengthScale = 0x407A;
const int _tLineStyleType = 0x407B;
const int _tLineStyleUserFlag = 0x407C;

// Fonts (0x4E20), TextStyle (0x57E4), DimensionStyle (0x5FB4)
const int _tFontMgr = 0x4E20;
const int _tFontList = 0x4E21;
const int _tFont = 0x5014;
const int _tFontName = 0x5015;
const int _tFontItalic = 0x5016;
const int _tFontBold = 0x5017;
const int _tFontPointSize = 0x5018;
const int _tFontUseWorldSize = 0x5019;
const int _tFontWorldSize = 0x501A;

const int _tTextStyleContainer = 0x57E4;
const int _tTextStyleFontA = 0x57E5;
const int _tTextStyleFontB = 0x57E6;
const int _tTextStyleArrow = 0x57E7;
const int _tTextStyleAlign = 0x57E8;
const int _tTextStyleFlag = 0x57E9;
const int _tTextStyleLeaderType = 0x57EA;
const int _tTextStyleDisplayLeader = 0x57EB;
const int _tTextStyleColor = 0x57EC;
const int _tTextStyleLeaderColor = 0x57ED;

const int _tDimStyleContainer = 0x5FB4;
const int _tDimStyleFont = 0x5FB5;
const int _tDimStyleHas3d = 0x5FB6;
const int _tDimStyleShowUnits = 0x5FB7;
const int _tDimStyleExtOffset = 0x5FB8;
const int _tDimStyleExtOvershoot = 0x5FB9;
const int _tDimStyleLineWeight = 0x5FBA;
const int _tDimStyleArrowType = 0x5FBB;
const int _tDimStyleArrowSize = 0x5FBC;
const int _tDimStyleHlNonassoc = 0x5FBD;
const int _tDimStyleHlColor = 0x5FBE;
const int _tDimStyleRadialPrefix = 0x5FBF;
const int _tDimStyleHideOutOfPlane = 0x5FC0;
const int _tDimStyleHideOopVal = 0x5FC1;
const int _tDimStyleHideSmall = 0x5FC2;
const int _tDimStyleHideSmallVal = 0x5FC3;
const int _tDimStyleColor = 0x5FC4;
const int _tDimStyleTextColor = 0x5FC5;
const int _tDimStyleAlignMode = 0x5FC6;

// Relationships, Styles, Overlays, Pages
const int _tRelationshipGroup = 0x639F;
const int _tRelationshipList = 0x63A0;

const int _tStyleMgr = 0x6978;
const int _tStyleList = 0x6979;
const int _tStyleSelected = 0x697A;
const int _tStyleWorking = 0x697B;
const int _tStyleChanged = 0x697C;
const int _tStyle = 0x6B6C;
const int _tStyleGuid = 0x6B6D;
const int _tStylePath = 0x6B6E;
const int _tStyleName = 0x6B6F;
const int _tStyleDesc = 0x6B70;

const int _tPageList = 0x6D60;
const int _tPageItems = 0x6D61;

const int _tOverlayMgr = 0x7918;
const int _tOverlayList = 0x7919;

// ── Primitive encoders ───────────────────────────────────────────────────

Uint8List _utf8Bytes(String text) => Uint8List.fromList(utf8.encode(text));

Uint8List _encodeUtf16Str(String text) {
  final units = text.codeUnits;
  final raw = Uint8List(units.length * 2);
  final view = ByteData.sublistView(raw);
  for (var i = 0; i < units.length; i++) {
    view.setUint16(i * 2, units[i], Endian.little);
  }
  final count = units.length;
  if (count < 0xFF) {
    return concatBytes([_utf16StringMarker, vffU8(count), raw]);
  }
  if (count < 0xFFFF) {
    return concatBytes([_utf16StringMarker, vffU8(0xFF), vffU16(count), raw]);
  }
  return concatBytes([
    _utf16StringMarker,
    Uint8List.fromList([0xFF, 0xFF, 0xFF]),
    vffU32(count),
    raw,
  ]);
}

const List<int> _windowsGuidPerm = [
  3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15,
];

Uint8List _uuidToWindowsBytes(String uuidText) {
  final hex = uuidText.replaceAll('-', '');
  if (hex.length != 32) {
    throw ArgumentError.value(uuidText, 'uuidText', 'expected 32 hex digits');
  }
  final wire = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    wire[i] = int.parse(hex.substring(i * 2, i * 2 + 2), radix: 16);
  }
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = wire[_windowsGuidPerm[i]];
  }
  return out;
}

int _packRgbaU32(int r, int g, int b, [int a = 255]) =>
    (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16) | ((a & 0xFF) << 24);

int _packRgbaI32(int r, int g, int b, [int a = 255]) {
  final word = _packRgbaU32(r, g, b, a);
  return word >= 0x80000000 ? word - 0x100000000 : word;
}

Uint8List _packRgbaBytes(VffRgba rgba) =>
    vffU32(_packRgbaU32(rgba.$1, rgba.$2, rgba.$3, rgba.$4));

String _xmlAttr(String value) {
  return value
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&apos;');
}

const String _unsafeFolderChars = '*<>:|?/\\"\t\n\r';

String _sanitizeArchiveFolder(String name) {
  final sb = StringBuffer();
  for (var i = 0; i < name.length; i++) {
    final ch = name[i];
    sb.write(_unsafeFolderChars.contains(ch) ? '_' : ch);
  }
  final cleaned = sb.toString();
  return cleaned.isEmpty ? '_' : cleaned;
}

/// Build OpenSKP's own minimal valid RGBA PNG image in code via `ZLibEncoder`.
///
/// Generated from scratch (1x1 transparent pixel by default) - zero bytes
/// come from any SketchUp-rendered thumbnail.
Uint8List buildPlainPng({
  int width = 1,
  int height = 1,
  VffRgba rgba = (255, 255, 255, 0),
}) {
  Uint8List pngChunk(String chunkType, Uint8List body) {
    final typeBytes = Uint8List.fromList(ascii.encode(chunkType));
    final crc = crc32Bytes(concatBytes([typeBytes, body]));
    final out = Uint8List(12 + body.length);
    final view = ByteData.sublistView(out);
    view.setUint32(0, body.length, Endian.big);
    out.setRange(4, 8, typeBytes);
    out.setRange(8, 8 + body.length, body);
    view.setUint32(8 + body.length, crc, Endian.big);
    return out;
  }

  final ihdr = Uint8List(13);
  final iv = ByteData.sublistView(ihdr);
  iv.setUint32(0, width, Endian.big);
  iv.setUint32(4, height, Endian.big);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // RGBA
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  final rowLen = 1 + width * 4;
  final raw = Uint8List(rowLen * height);
  for (var y = 0; y < height; y++) {
    final rowStart = y * rowLen;
    raw[rowStart] = 0; // filter byte None
    for (var x = 0; x < width; x++) {
      final px = rowStart + 1 + x * 4;
      raw[px] = rgba.$1 & 0xFF;
      raw[px + 1] = rgba.$2 & 0xFF;
      raw[px + 2] = rgba.$3 & 0xFF;
      raw[px + 3] = rgba.$4 & 0xFF;
    }
  }
  final idat = Uint8List.fromList(ZLibEncoder(level: 9).convert(raw));
  return concatBytes([
    Uint8List.fromList([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]),
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', idat),
    pngChunk('IEND', Uint8List(0)),
  ]);
}

// ── Named setting tables ─────────────────────────────────────────────────

enum _SettingType { boolVal, i32, u32, f32, f64, str, rgba }

typedef _NamedSetting = (String, _SettingType, Object);
typedef _RenderingSetting = (int, String, _SettingType, Object);
typedef _StyleSetting = (int, String, int, Object);

// 1. ModelProperties attribute dictionary (0x0209)
const List<_NamedSetting> _defaultModelProperties = [
  ('Description', _SettingType.str, ''),
  ('IsClassified', _SettingType.boolVal, false),
  ('IsDynamic', _SettingType.boolVal, false),
  ('IsLive', _SettingType.boolVal, false),
  ('Name', _SettingType.str, ''),
];

// 2. SUOptionsManager providers (0x0200)
const List<(String, List<_NamedSetting>)> _defaultOptionsProviders = [
  (
    'UnitsOptions',
    [
      ('LengthPrecision', _SettingType.i32, 3),
      ('LengthFormat', _SettingType.i32, 0), // 0 = Decimal
      ('LengthUnit', _SettingType.i32, 0), // 0 = Inches
      ('LengthSnapEnabled', _SettingType.boolVal, false),
      ('LengthSnapLength', _SettingType.f64, 0.1),
      ('AnglePrecision', _SettingType.i32, 1),
      ('AngleSnapEnabled', _SettingType.boolVal, true),
      ('SnapAngle', _SettingType.f64, 15.0),
      ('SuppressUnitsDisplay', _SettingType.boolVal, false),
      ('ForceInchDisplay', _SettingType.boolVal, false),
      ('AreaUnit', _SettingType.i32, 0),
      ('VolumeUnit', _SettingType.i32, 0),
      ('AreaPrecision', _SettingType.i32, 3),
      ('VolumePrecision', _SettingType.i32, 3),
    ],
  ),
  (
    'PageOptions',
    [
      ('ShowTransition', _SettingType.boolVal, true),
      ('TransitionTime', _SettingType.f64, 1.0),
    ],
  ),
  (
    'SlideshowOptions',
    [
      ('LoopSlideshow', _SettingType.boolVal, true),
      ('SlideTime', _SettingType.f64, 2.0),
    ],
  ),
  ('NamedOptions', []),
  ('PrintOptions', []),
];

// 3. CRenderingOptions (0x01FB > 0x733C) in exact record order.
const List<_RenderingSetting> _defaultRenderingOptions = [
  (_tRoRenderMode, 'RenderMode', _SettingType.u32, 2),
  (_tRoModelTransparency, 'ModelTransparency', _SettingType.boolVal, false),
  (_tRoMaterialTransparency, 'MaterialTransparency', _SettingType.boolVal, true),
  (_tRoTexture, 'Texture', _SettingType.boolVal, true),
  (_tRoEdgeDisplayMode, 'EdgeDisplayMode', _SettingType.u32, 1),
  (_tRoEdgeType, 'EdgeType', _SettingType.u32, 0),
  (_tRoDisplaySketchAxes, 'DisplaySketchAxes', _SettingType.boolVal, true),
  (_tRoDisplayText, 'DisplayText', _SettingType.boolVal, true),
  (_tRoDisplayDims, 'DisplayDims', _SettingType.boolVal, true),
  (_tRoHideConstruction, 'HideConstructionGeometry', _SettingType.boolVal, false),
  (_tRoDisplayColorByLayer, 'DisplayColorByLayer', _SettingType.boolVal, false),
  (_tRoEdgeColorMode, 'EdgeColorMode', _SettingType.u32, 1),
  (_tRoDisplayInstanceAxes, 'DisplayInstanceAxes', _SettingType.boolVal, false),
  (_tRoDrawHiddenGeometry, 'DrawHiddenGeometry', _SettingType.boolVal, false),
  (_tRoDrawHiddenObjects, 'DrawHiddenObjects', _SettingType.boolVal, false),
  (_tRoJitterEdges, 'JitterEdges', _SettingType.boolVal, false),
  (_tRoEdgeHaloFlag, 'EdgeHaloFlag', _SettingType.boolVal, true),
  (_tRoExtendLines, 'ExtendLines', _SettingType.boolVal, false),
  (_tRoLineExtension, 'LineExtension', _SettingType.u32, 4),
  (_tRoDrawSilhouettes, 'DrawSilhouettes', _SettingType.boolVal, true),
  (_tRoSilhouetteWidth, 'SilhouetteWidth', _SettingType.u32, 2),
  (_tRoDrawDepthQue, 'DrawDepthQue', _SettingType.boolVal, false),
  (_tRoDepthQueWidth, 'DepthQueWidth', _SettingType.u32, 3),
  (_tRoDrawLineEnds, 'DrawLineEnds', _SettingType.boolVal, false),
  (_tRoLineEndWidth, 'LineEndWidth', _SettingType.u32, 4),
  (_tRoDrawProfilesOnly, 'DrawProfilesOnly', _SettingType.boolVal, false),
  (_tRoDrawBackEdges, 'DrawBackEdges', _SettingType.boolVal, false),
  (_tRoBackgroundColor, 'BackgroundColor', _SettingType.rgba, _defaultBackgroundColor),
  (_tRoForegroundColor, 'ForegroundColor', _SettingType.rgba, _defaultForegroundColor),
  (_tRoHighlightColor, 'HighlightColor', _SettingType.rgba, _defaultHighlightColor),
  (_tRoLockedColor, 'LockedColor', _SettingType.rgba, _defaultLockedColor),
  (_tRoConstructionColor, 'ConstructionColor', _SettingType.rgba, _defaultConstructionColor),
  (_tRoFaceFrontColor, 'FaceFrontColor', _SettingType.rgba, _defaultFaceFrontColor),
  (_tRoFaceBackColor, 'FaceBackColor', _SettingType.rgba, _defaultFaceBackColor),
  (_tRoDisplayWatermarks, 'DisplayWatermarks', _SettingType.boolVal, false),
  (_tRoDisplayFog, 'DisplayFog', _SettingType.boolVal, false),
  (_tRoFogColor, 'FogColor', _SettingType.rgba, _defaultBackgroundColor),
  (_tRoFogUseBkColor, 'FogUseBkColor', _SettingType.boolVal, true),
  (_tRoFogStartDist, 'FogStartDist', _SettingType.f64, -1.0),
  (_tRoFogEndDist, 'FogEndDist', _SettingType.f64, -1.0),
  (_tRoStrokeMode, 'StrokeMode', _SettingType.u32, 1),
  (_tRoSkyColor, 'SkyColor', _SettingType.rgba, _defaultSkyColor),
  (_tRoHorizonColor, 'HorizonColor', _SettingType.rgba, _defaultHorizonColor),
  (_tRoGroundColor, 'GroundColor', _SettingType.rgba, _defaultGroundColor),
  (_tRoDrawHorizon, 'DrawHorizon', _SettingType.boolVal, false),
  (_tRoDrawGround, 'DrawGround', _SettingType.boolVal, false),
  (_tRoDrawUnderground, 'DrawUnderground', _SettingType.boolVal, true),
  (_tRoGroundTransparency, 'GroundTransparency', _SettingType.u32, 50),
  (_tRoInactiveFade, 'InactiveFade', _SettingType.f64, 0.70),
  (_tRoInstanceFade, 'InstanceFade', _SettingType.f64, 0.50),
  (_tRoInactiveHidden, 'InactiveHidden', _SettingType.boolVal, false),
  (_tRoInstanceHidden, 'InstanceHidden', _SettingType.boolVal, false),
  (_tRoSectionActiveColor, 'SectionActiveColor', _SettingType.rgba, _defaultSectionActiveColor),
  (_tRoSectionInactiveColor, 'SectionInactiveColor', _SettingType.rgba, _defaultSectionInactiveColor),
  (_tRoSectionDefaultCutColor, 'SectionDefaultCutColor', _SettingType.rgba, _defaultSectionCutColor),
  (_tRoSectionDefaultFillColor, 'SectionDefaultFillColor', _SettingType.rgba, _defaultSectionFillColor),
  (_tRoSectionCutWidth, 'SectionCutWidth', _SettingType.u32, 3),
  (_tRoSectionDisplayMode, 'SectionDisplayMode', _SettingType.u32, 3),
  (_tRoSectionCutFilled, 'SectionCutFilled', _SettingType.boolVal, false),
  (_tRoTransparencySort, 'TransparencySort', _SettingType.u32, 0),
  (_tRoTransparencyFactor, 'TransparencyFactor', _SettingType.f64, 0.5),
  (_tRoSectionCutDrawEdges, 'SectionCutDrawEdges', _SettingType.boolVal, true),
  (_tRoCreaseAngleRad, 'CreaseAngleRad', _SettingType.f64, _defaultCreaseAngleRad),
  (_tRoShowViewName, 'ShowViewName', _SettingType.boolVal, true),
  (_tRoMatchPhotoBgEnable, 'MatchPhotoBackgroundEnable', _SettingType.boolVal, true),
  (_tRoMatchPhotoBgOpacity, 'MatchPhotoBackgroundOpacity', _SettingType.f64, 1.0),
  (_tRoMatchPhotoFgEnable, 'MatchPhotoForegroundEnable', _SettingType.boolVal, false),
  (_tRoMatchPhotoFgOpacity, 'MatchPhotoForegroundOpacity', _SettingType.f64, 0.5),
  (_tRoAoAutoDistance, 'AmbientOcclusionAutoDistanceOff', _SettingType.boolVal, false),
  (_tRoAmbientOcclusion, 'AmbientOcclusion', _SettingType.boolVal, false),
  (_tRoAoDistance, 'AmbientOcclusionDistance', _SettingType.f32, 10.0),
  (_tRoAoIntensity, 'AmbientOcclusionIntensity', _SettingType.f32, 0.0),
];

// 4. Built-in CLineStyle table (0x0208 > 0x4074 > 0x4075)
const List<(int, String, String)> _defaultLineStyles = [
  (5, 'Solid Basic', '16.0'),
  (6, 'Short dash', '6.0, -6.0'),
  (7, 'Dash', '12.0, -6.0'),
  (8, 'Dot', '1.0, -6.0'),
  (9, 'Dash dot', '12.0, -6.0, 1.0, -6.0'),
  (10, 'Dash double-dot', '12.0, -6.0, 1.0, -6.0, 1.0, -6.0'),
  (11, 'Dash triple-dot', '12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0'),
  (12, 'Double-dash dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0'),
  (13, 'Double-dash double-dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0'),
  (14, 'Double-dash triple-dot', '12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0'),
  (15, 'Long-dash dash', '36.0, -10.0, 12.0, -10.0'),
  (16, 'Long-dash double-dash', '36.0, -10.0, 12.0, -10.0, 12.0, -10.0'),
];

// 5. material.xml named setting tables
const String _materialNamespace =
    'http://sketchup.google.com/schemas/sketchup/1.0/material';

final List<_NamedSetting> _defaultLayer0MaterialSettings = [
  ('type', _SettingType.i32, 0),
  ('workflow', _SettingType.i32, 0),
  ('colorRed', _SettingType.i32, _defaultLayer0ColorRgb.$1),
  ('colorGreen', _SettingType.i32, _defaultLayer0ColorRgb.$2),
  ('colorBlue', _SettingType.i32, _defaultLayer0ColorRgb.$3),
  ('colorizeType', _SettingType.i32, 0),
  ('trans', _SettingType.f64, 1.0),
  ('useTrans', _SettingType.boolVal, false),
  ('pbrPromoState', _SettingType.i32, 0),
  ('hasTexture', _SettingType.boolVal, false),
];

const List<_NamedSetting> _defaultMaterialPbrAttrs = [
  ('xScale', _SettingType.f64, 1.0),
  ('yScale', _SettingType.f64, 1.0),
];

final List<_NamedSetting> _defaultMaterialPbrSettings = [
  ('enable_metalness', _SettingType.boolVal, false),
  ('enable_roughness', _SettingType.boolVal, false),
  ('enable_normal', _SettingType.boolVal, false),
  ('enable_occlusion', _SettingType.boolVal, false),
  ('metallicFactor', _SettingType.f64, 1.0),
  ('roughnessFactor', _SettingType.f64, 1.0),
  ('normalMapStyle', _SettingType.i32, 1),
  ('normalScale', _SettingType.f64, 1.0),
  ('occlusionStrength', _SettingType.f64, 1.0),
  ('baseColorFactor', _SettingType.u32, _packRgbaU32(255, 255, 255, 255)),
];

// 6. style.xml named setting table
const String _styleNamespace =
    'http://sketchup.google.com/schemas/sketchup/1.0/style';
const String _typesNamespace =
    'http://sketchup.google.com/schemas/1.0/types';
const String _wmlistNamespace =
    'http://sketchup.google.com/schemas/sketchup/1.0/wmlist';

const int _styleVarBool = 1;
const int _styleVarInt32 = 4;
const int _styleVarFloat32 = 6;
const int _styleVarFloat64 = 7;
const int _styleVarWmlist = 13;

const List<_StyleSetting> _defaultStyleXmlSettings = [
  (1000, 'EdgeDisplayMode', _styleVarInt32, 1),
  (1001, 'EdgeType', _styleVarInt32, 0),
  (1002, 'EdgeColorMode', _styleVarInt32, 1),
  (1004, 'ExtendLines', _styleVarBool, false),
  (1005, 'LineExtension', _styleVarInt32, 4),
  (1006, 'DrawSilhouettes', _styleVarBool, true),
  (1007, 'SilhouetteWidth', _styleVarInt32, 2),
  (1008, 'DrawDepthQue', _styleVarBool, false),
  (1009, 'DepthQueWidth', _styleVarInt32, 3),
  (1010, 'DrawLineEnds', _styleVarBool, false),
  (1011, 'LineEndWidth', _styleVarInt32, 4),
  (1012, 'JitterEdges', _styleVarBool, false),
  (1014, 'ForegroundColor', _styleVarInt32, _defaultForegroundColor),
  (1015, 'DrawBackEdges', _styleVarBool, false),
  (1016, 'EdgeHaloFlag', _styleVarBool, true),
  (2001, 'RenderMode', _styleVarInt32, 2),
  (2002, 'FaceFrontColor', _styleVarInt32, _defaultFaceFrontColor),
  (2003, 'FaceBackColor', _styleVarInt32, _defaultFaceBackColor),
  (2004, 'ModelTransparency', _styleVarBool, false),
  (2005, 'MaterialTransparency', _styleVarBool, true),
  (2006, 'TransparencySort', _styleVarInt32, 0),
  (2007, 'Texture', _styleVarBool, true),
  (2008, 'TransparencyFactor', _styleVarFloat64, 0.5),
  (4000, 'BackgroundColor', _styleVarInt32, _defaultBackgroundColor),
  (4001, 'SkyColor', _styleVarInt32, _defaultSkyColor),
  (4002, 'DrawHorizon', _styleVarBool, false),
  (4003, 'GroundColor', _styleVarInt32, _defaultGroundColor),
  (4004, 'DrawGround', _styleVarBool, false),
  (4005, 'GroundTransparency', _styleVarInt32, 50),
  (4006, 'DrawUnderground', _styleVarBool, true),
  (4007, 'HorizonColor', _styleVarInt32, _defaultHorizonColor),
  (5000, 'DisplayWatermarks', _styleVarBool, false),
  (5001, 'WatermarksList', _styleVarWmlist, 0),
  (7000, 'HighlightColor', _styleVarInt32, _defaultHighlightColor),
  (7001, 'LockedColor', _styleVarInt32, _defaultLockedColor),
  (7002, 'ConstructionColor', _styleVarInt32, _defaultConstructionColor),
  (7003, 'SectionActiveColor', _styleVarInt32, _defaultSectionActiveColor),
  (7004, 'SectionInactiveColor', _styleVarInt32, _defaultSectionInactiveColor),
  (7005, 'SectionDefaultCutColor', _styleVarInt32, _defaultSectionCutColor),
  (7008, 'DisplaySketchAxes', _styleVarBool, true),
  (7010, 'DrawHidden', _styleVarBool, false),
  (7011, 'DisplayColorByLayer', _styleVarBool, false),
  (7012, 'HideConstructionGeometry', _styleVarBool, false),
  (7013, 'SectionDisplayMode', _styleVarInt32, 3),
  (7014, 'SectionCutWidth', _styleVarInt32, 3),
  (7015, 'SectionCutFilled', _styleVarBool, false),
  (7016, 'SectionDefaultFillColor', _styleVarInt32, _defaultSectionFillColor),
  (7017, 'DrawHiddenGeometry', _styleVarBool, false),
  (7018, 'DrawHiddenObjects', _styleVarBool, false),
  (8000, 'MatchPhotoBackgroundEnable', _styleVarBool, true),
  (8001, 'MatchPhotoBackgroundOpacity', _styleVarFloat64, 1.0),
  (8002, 'MatchPhotoForegroundEnable', _styleVarBool, false),
  (8003, 'MatchPhotoForegroundOpacity', _styleVarFloat64, 0.5),
  (8100, 'AmbientOcclusion', _styleVarBool, false),
  (8101, 'AmbientOcclusionAutoDistance', _styleVarBool, true),
  (8102, 'AmbientOcclusionDistance', _styleVarFloat32, 10.0),
  (8103, 'AmbientOcclusionIntensity', _styleVarFloat32, 0.0),
];

// ── XML table serializers ────────────────────────────────────────────────

String _formatGeneralFloat(double value, int precision) {
  if (value == 0.0) {
    return value.isNegative ? '-0' : '0';
  }
  final sign = value < 0.0 ? '-' : '';
  final abs = value.abs();
  final parts = abs.toStringAsExponential(precision - 1).split('e');
  final mantissa = parts[0];
  final exp = int.parse(parts[1]);
  final digits = mantissa.replaceAll('.', '');
  if (exp < -4 || exp >= precision) {
    final frac = digits.substring(1).replaceFirst(RegExp(r'0+$'), '');
    final eSign = exp >= 0 ? '+' : '-';
    final eDigits = exp.abs().toString().padLeft(2, '0');
    return '$sign${digits[0]}${frac.isEmpty ? '' : '.$frac'}e$eSign$eDigits';
  }
  if (exp >= 0) {
    final intLen = exp + 1;
    final intPart = intLen <= digits.length
        ? digits.substring(0, intLen)
        : digits.padRight(intLen, '0');
    final frac = intLen < digits.length
        ? digits.substring(intLen).replaceFirst(RegExp(r'0+$'), '')
        : '';
    return '$sign$intPart${frac.isEmpty ? '' : '.$frac'}';
  }
  final zeros = '0' * (-exp - 1);
  final frac = '$zeros$digits'.replaceFirst(RegExp(r'0+$'), '');
  return '${sign}0.$frac';
}

String _formatXmlSettingValue(_SettingType valueType, Object value) {
  switch (valueType) {
    case _SettingType.boolVal:
      return (value as bool) ? '1' : '0';
    case _SettingType.i32:
    case _SettingType.u32:
      return (value as int).toString();
    case _SettingType.f32:
    case _SettingType.f64:
      var text = (value as num)
          .toDouble()
          .toStringAsFixed(6)
          .replaceFirst(RegExp(r'0+$'), '')
          .replaceFirst(RegExp(r'\.$'), '');
      if (text.isEmpty || text == '-0') text = '0';
      return text;
    case _SettingType.str:
      return _xmlAttr(value as String);
    case _SettingType.rgba:
      throw ArgumentError('RGBA setting cannot be formatted as XML scalar');
  }
}

Uint8List _serializeMaterialXmlFromTable(
  String materialName, {
  List<_NamedSetting>? materialSettings,
  List<_NamedSetting>? pbrAttrs,
  List<_NamedSetting>? pbrSettings,
}) {
  final matTable = materialSettings ?? _defaultLayer0MaterialSettings;
  final pbrAttrTable = pbrAttrs ?? _defaultMaterialPbrAttrs;
  final pbrTable = pbrSettings ?? _defaultMaterialPbrSettings;

  final matAttrParts = <String>['name="${_xmlAttr(materialName)}"'];
  for (final (name, vtype, val) in matTable) {
    matAttrParts.add('$name="${_formatXmlSettingValue(vtype, val)}"');
  }
  final pbrAttrParts = <String>[
    for (final (name, vtype, val) in pbrAttrTable)
      '$name="${_formatXmlSettingValue(vtype, val)}"',
  ];

  final lines = <String>[
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
    '<materialDocument xmlns="$_materialNamespace" xmlns:mat="$_materialNamespace">',
    '  <mat:material ${matAttrParts.join(' ')}>',
    '    <mat:pbrMR ${pbrAttrParts.join(' ')}>',
    for (final (name, vtype, val) in pbrTable)
      '      <mat:$name>${_formatXmlSettingValue(vtype, val)}</mat:$name>',
    '    </mat:pbrMR>',
    '  </mat:material>',
    '</materialDocument>',
    '',
  ];
  return _utf8Bytes(lines.join('\n'));
}

Uint8List _serializeStyleXmlFromTable({
  String styleName = _defaultStyleName,
  String styleDescription = _defaultStyleDescription,
  List<_StyleSetting> settings = _defaultStyleXmlSettings,
}) {
  final lines = <String>[
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>',
    '<styleDocument xmlns="$_styleNamespace" xmlns:sty="$_styleNamespace">',
    '  <sty:style xmlns:t="$_typesNamespace" '
        'name="${_xmlAttr(styleName)}" desc="${_xmlAttr(styleDescription)}">',
  ];
  for (final (itemId, _, varType, value) in settings) {
    lines.add('    <sty:item id="$itemId">');
    if (varType == _styleVarWmlist) {
      lines.add(
        '      <t:variant type="$varType" xmlns:n0="$_wmlistNamespace">',
      );
      lines.add('        <n0:wmlist count="${value as int}"/>');
      lines.add('      </t:variant>');
    } else {
      String formatted;
      if (varType == _styleVarBool) {
        formatted = (value as bool) ? '1' : '0';
      } else if (varType == _styleVarInt32) {
        if (value is VffRgba) {
          formatted =
              _packRgbaI32(value.$1, value.$2, value.$3, value.$4).toString();
        } else {
          formatted = (value as int).toString();
        }
      } else if (varType == _styleVarFloat32) {
        formatted = _formatGeneralFloat((value as num).toDouble(), 9);
      } else if (varType == _styleVarFloat64) {
        formatted = _formatGeneralFloat((value as num).toDouble(), 17);
      } else {
        throw ArgumentError('unknown style.xml variant type: $varType');
      }
      lines.add('      <t:variant type="$varType">$formatted</t:variant>');
    }
    lines.add('    </sty:item>');
  }
  lines.addAll(['  </sty:style>', '</styleDocument>', '']);
  return _utf8Bytes(lines.join('\n'));
}

// ── Public output object ─────────────────────────────────────────────────

/// Serialized empty 2021+ VFF `.skp` document together with every ID, offset,
/// archive path, and default value used by `createVff()`.
class BlankDocumentVff {
  final Uint8List data;
  final Uint8List header;
  final int headerVffOffset;
  final int integrityWordOffset;
  final int zipOffset;
  final String versionString;
  final int modelRevision;
  final int initialNextId;
  final String defaultLayerName;
  final int defaultLayerId;
  final int defaultLayerMaterialId;
  final String defaultLayerMaterialFolder;
  final VffRgb defaultNewLayerRgb;
  final String defaultFontName;
  final int defaultFontId;
  final String defaultStyleName;
  final int defaultStyleId;
  final String savedStyleFolder;
  final String workingStyleFolder;
  final List<(String, int)> lineStyleIds;
  final Point3 defaultCameraEye;
  final Point3 defaultCameraTarget;
  final Point3 defaultCameraUp;
  final bool defaultCameraPerspective;
  final double defaultCameraFov;
  final double defaultCameraOrthoHeight;
  final Uint8List metaDat;
  final Uint8List layer0MaterialXml;
  final Uint8List styleXml;
  final Uint8List thumbnailPng;
  final Uint8List modelDat;
  final List<ZipEntry> entries;

  const BlankDocumentVff({
    required this.data,
    required this.header,
    required this.headerVffOffset,
    required this.integrityWordOffset,
    required this.zipOffset,
    required this.versionString,
    required this.modelRevision,
    required this.initialNextId,
    required this.defaultLayerName,
    required this.defaultLayerId,
    required this.defaultLayerMaterialId,
    required this.defaultLayerMaterialFolder,
    required this.defaultNewLayerRgb,
    required this.defaultFontName,
    required this.defaultFontId,
    required this.defaultStyleName,
    required this.defaultStyleId,
    required this.savedStyleFolder,
    required this.workingStyleFolder,
    required this.lineStyleIds,
    required this.defaultCameraEye,
    required this.defaultCameraTarget,
    required this.defaultCameraUp,
    required this.defaultCameraPerspective,
    required this.defaultCameraFov,
    required this.defaultCameraOrthoHeight,
    required this.metaDat,
    required this.layer0MaterialXml,
    required this.styleXml,
    required this.thumbnailPng,
    required this.modelDat,
    required this.entries,
  });
}

// ── Builder implementation ───────────────────────────────────────────────

class _BlankDocumentVffWriter {
  VffRecord _encodeTypedValue(_SettingType valueType, Object value) {
    VffRecord child;
    switch (valueType) {
      case _SettingType.boolVal:
        child = vffRecord(_tValueBool, vffU8((value as bool) ? 1 : 0));
      case _SettingType.i32:
        child = vffRecord(_tValueInt, vffI32(value as int));
      case _SettingType.f64:
        child = vffRecord(_tValueDouble, vffF64s([(value as num).toDouble()]));
      case _SettingType.str:
        child = vffRecord(_tValueString, _utf8Bytes(value as String));
      case _SettingType.u32:
      case _SettingType.f32:
      case _SettingType.rgba:
        throw ArgumentError('unsupported typed value kind: $valueType');
    }
    return VffRecord(_tValue, children: [child]);
  }

  VffRecord _encodeAttrDict(
    String name,
    List<_NamedSetting> entries, {
    int trailer = 0,
  }) {
    final pairRecords = <VffRecord>[];
    for (final (key, vtype, val) in entries) {
      pairRecords.add(vffRecord(_tAttrKey, _utf8Bytes(key)));
      pairRecords.add(_encodeTypedValue(vtype, val));
    }
    return VffRecord(
      _tAttrDict,
      children: [
        vffRecord(_tAttrEmpty),
        vffRecord(_tAttrName, _utf8Bytes(name)),
        VffRecord(_tAttrEntries, children: pairRecords),
        vffRecord(_tAttrTrailer, vffU32(trailer)),
      ],
    );
  }

  VffRecord _entityIdRecord(int entityId) =>
      VffRecord(_tEntityBase, children: [vffRecord(_tEntityId, vffVarint(entityId))]);

  // ── 1. 69-byte file header ─────────────────────────────────────────────

  (Uint8List, int, int) _writeHeader({
    String versionString = _defaultVersionString,
    int modelRevision = _defaultModelRevision,
    int integrityWordValue = 0,
  }) {
    final prefix = concatBytes([
      _encodeUtf16Str(_fileMagicText),
      _encodeUtf16Str(versionString),
    ]);
    final vffOffset = prefix.length;
    final integrityOffset = vffOffset + 9;
    final trailer = concatBytes([
      _vffTrailerMagic,
      vffU16(_vffTrailerPayloadBytes),
      vffU16(_vffContainerVersion),
      vffU16(modelRevision),
      vffU32(integrityWordValue),
    ]);
    return (concatBytes([prefix, trailer]), vffOffset, integrityOffset);
  }

  // ── 2. meta/meta.dat ───────────────────────────────────────────────────

  VffRecord _thumbnailRefRecord(int outerTag, String archivePath) {
    return VffRecord(
      outerTag,
      children: [
        VffRecord(
          _tMetaFileRef,
          children: [
            vffRecord(_tMetaFileFormat, vffU32(_metaImageFormatPng)),
            vffRecord(_tMetaFilePath, _utf8Bytes(archivePath)),
          ],
        ),
      ],
    );
  }

  Uint8List _writeMetaDat() {
    final historyItem = VffRecord(
      _tMetaHistoryItem,
      children: [
        vffRecord(_tMetaHistoryApp, _utf8Bytes(_defaultClientApp)),
        vffRecord(_tMetaHistoryTime, vffU32(_defaultSaveTimestampUnix)),
        vffRecord(_tMetaHistoryToken, vffU64(_defaultHistorySessionToken)),
      ],
    );
    final root = VffRecord(
      _tMeta,
      children: [
        vffRecord(_tMetaAppVersion, _utf8Bytes(_defaultAppVersion)),
        vffRecord(_tMetaReleaseYear, vffU16(_defaultReleaseYearCode)),
        vffRecord(_tMetaReleaseChannel, vffU16(_defaultReleaseChannel)),
        vffRecord(_tMetaContainerVer, vffU16(_vffContainerVersion)),
        vffRecord(_tMetaModelRevision, vffU16(_defaultModelRevision)),
        vffRecord(_tMetaGuid, _uuidToWindowsBytes(_defaultModelGuid)),
        _thumbnailRefRecord(_tMetaModelThumbnail, _modelThumbnailEntry),
        _thumbnailRefRecord(_tMetaPreviewThumbnail, _previewThumbnailEntry),
        vffRecord(_tMetaHasThumbnail, vffU8(1)),
        vffRecord(_tMetaModelName),
        vffRecord(_tMetaModelDesc),
        vffRecord(_tMetaAuthor),
        vffRecord(_tMetaSource),
        vffRecord(_tMetaGeoreferenced, vffU8(0)),
        vffRecord(_tMetaClassified, vffU8(0)),
        vffRecord(_tMetaDynamicFlag, vffU8(0)),
        vffRecord(_tMetaUnits, _utf8Bytes(_defaultUnitsName)),
        vffRecord(_tMetaShowUnits, vffU8(1)),
        vffRecord(_tMetaSavedPath, _utf8Bytes(_defaultSavedPath)),
        VffRecord(
          _tMetaHistory,
          children: [
            VffRecord(
              _tMetaHistoryInner,
              children: [
                VffRecord(_tMetaHistoryEntry, children: [historyItem]),
              ],
            ),
          ],
        ),
      ],
    );
    return encodeRecords([root]);
  }

  // ── 3. XML entries & placeholder thumbnail ─────────────────────────────

  Uint8List _writeLayer0MaterialXml(String layerMaterialName) =>
      _serializeMaterialXmlFromTable(layerMaterialName);

  Uint8List _writeStyleXml() => _serializeStyleXmlFromTable(
        styleName: _defaultStyleName,
        styleDescription: _defaultStyleDescription,
        settings: _defaultStyleXmlSettings,
      );

  Uint8List _writeThumbnailPng() => buildPlainPng();

  // ── 4. model.dat sections (27 top-level records) ───────────────────────

  List<VffRecord> _recordsPreambleAndMetaPath() => [
        vffRecord(_tDocZeroWord, vffU32(0)),
        vffRecord(_tMetaPath, _utf8Bytes(_metaDatEntry)),
      ];

  VffRecord _recordModelProperties() {
    final propDict =
        _encodeAttrDict('ModelProperties', _defaultModelProperties, trailer: 0);
    return VffRecord(
      _tModelProps,
      children: [
        VffRecord(
          _tAttrList,
          children: [
            VffRecord(_tAttrSet, children: [propDict]),
          ],
        ),
      ],
    );
  }

  VffRecord _recordOptionsManager() {
    final providerRecords = <VffRecord>[];
    for (final (provName, provEntries) in _defaultOptionsProviders) {
      final entryChildren = <VffRecord>[];
      for (final (key, vtype, val) in provEntries) {
        entryChildren.add(vffRecord(_tOptionsKey, _utf8Bytes(key)));
        entryChildren.add(_encodeTypedValue(vtype, val));
      }
      providerRecords.add(
        VffRecord(
          _tOptionsProvider,
          children: [
            vffRecord(_tOptionsProvName, _utf8Bytes(provName)),
            VffRecord(_tOptionsProvEntries, children: entryChildren),
          ],
        ),
      );
    }
    return VffRecord(
      _tOptionsModel,
      children: [
        VffRecord(
          _tOptionsMgr,
          children: [
            VffRecord(_tOptionsProviders, children: providerRecords),
          ],
        ),
      ],
    );
  }

  VffRecord _recordNextId() => VffRecord(
        _tNextId,
        children: [
          VffRecord(
            _tNextIdWrap,
            children: [
              vffRecord(_tNextIdVal, vffVarint(_initialNextPersistentId)),
            ],
          ),
        ],
      );

  VffRecord _recordModelCamera() {
    final cam = VffRecord(
      _tCamera,
      children: [
        vffRecord(
          _tCameraEye,
          vffF64s([
            defaultVffCameraEye.$1,
            defaultVffCameraEye.$2,
            defaultVffCameraEye.$3,
          ]),
        ),
        vffRecord(
          _tCameraTarget,
          vffF64s([
            defaultVffCameraTarget.$1,
            defaultVffCameraTarget.$2,
            defaultVffCameraTarget.$3,
          ]),
        ),
        vffRecord(
          _tCameraUp,
          vffF64s([
            defaultVffCameraUp.$1,
            defaultVffCameraUp.$2,
            defaultVffCameraUp.$3,
          ]),
        ),
        vffRecord(_tCameraClipNear, vffF64s([_defaultCameraClipNear])),
        vffRecord(_tCameraClipFar, vffF64s([_defaultCameraClipFar])),
        vffRecord(
          _tCameraPerspective,
          vffU8(defaultVffCameraPerspective ? 1 : 0),
        ),
        vffRecord(_tCameraFov, vffF64s([defaultVffCameraFov])),
        vffRecord(_tCameraHeight, vffF64s([defaultVffCameraOrthoHeight])),
        vffRecord(_tCameraAspectRatio, vffF64s([_defaultCameraAspectRatio])),
        vffRecord(_tCameraFovIsHeight, vffU8(_defaultCameraFovIsHeight ? 1 : 0)),
        vffRecord(_tCameraWindowFlag, vffU8(0)),
        vffRecord(_tCameraDescription),
        vffRecord(_tCameraImageWidth, vffF64s([_defaultCameraImageWidth])),
        vffRecord(_tCameraIs2d, vffU8(_defaultCameraIs2d ? 1 : 0)),
        vffRecord(_tCameraScale2d, vffF64s([_defaultCameraScale2d])),
        vffRecord(_tCameraCenter2dX, vffF64s([_defaultCameraCenter2d.$1])),
        vffRecord(_tCameraCenter2dY, vffF64s([_defaultCameraCenter2d.$2])),
        vffRecord(_tCameraTailFlag, vffU8(0)),
      ],
    );
    return VffRecord(_tCameraModel, children: [cam]);
  }

  VffRecord _recordRenderingOptions() {
    final children = <VffRecord>[];
    for (final (tag, _, vtype, val) in _defaultRenderingOptions) {
      Uint8List payload;
      switch (vtype) {
        case _SettingType.boolVal:
          payload = vffU8((val as bool) ? 1 : 0);
        case _SettingType.u32:
          payload = vffU32(val as int);
        case _SettingType.f32:
          payload = vffF32((val as num).toDouble());
        case _SettingType.f64:
          payload = vffF64s([(val as num).toDouble()]);
        case _SettingType.rgba:
          payload = _packRgbaBytes(val as VffRgba);
        case _SettingType.i32:
        case _SettingType.str:
          throw ArgumentError('unsupported rendering option type: $vtype');
      }
      children.add(vffRecord(tag, payload));
    }
    return VffRecord(
      _tRendering,
      children: [VffRecord(_tRoContainer, children: children)],
    );
  }

  VffRecord _recordShadowInfo() {
    final shadow = VffRecord(
      _tShadowContainer,
      children: [
        vffRecord(_tShadowTime, vffU32(_defaultShadowTimeUnix)),
        vffRecord(_tShadowDaylightSavings, vffU8(0)),
        vffRecord(_tShadowCity, _utf8Bytes(_defaultCity)),
        vffRecord(_tShadowCountry, _utf8Bytes(_defaultCountry)),
        vffRecord(_tShadowLongitude, vffF64s([_defaultLongitude])),
        vffRecord(_tShadowLatitude, vffF64s([_defaultLatitude])),
        vffRecord(_tShadowTzOffset, vffF64s([_defaultTzOffset])),
        vffRecord(
          _tShadowNorthVec,
          vffF64s([
            _defaultNorthVector.$1,
            _defaultNorthVector.$2,
            _defaultNorthVector.$3,
          ]),
        ),
        vffRecord(_tShadowDisplayShadows, vffU8(0)),
        vffRecord(_tShadowDisplayNorth, vffU8(0)),
        vffRecord(_tShadowOnAllFaces, vffU8(1)),
        vffRecord(_tShadowOnGround, vffU8(1)),
        vffRecord(_tShadowEdgesCast, vffU8(0)),
        vffRecord(_tShadowLight, vffU32(_defaultShadowLight)),
        vffRecord(_tShadowDark, vffU32(_defaultShadowDark)),
        vffRecord(_tShadowSunShading, vffU8(0)),
      ],
    );
    return VffRecord(_tShadows, children: [shadow]);
  }

  VffRecord _recordAxes() {
    final axes = VffRecord(
      _tAxesContainer,
      children: [
        VffRecord(_tDrawing, children: [vffRecord(_tFlags, vffU8(0x06))]),
        vffRecord(_tAxesOrigin, vffF64s([0.0, 0.0, 0.0])),
        vffRecord(_tAxesX, vffF64s([1.0, 0.0, 0.0])),
        vffRecord(_tAxesY, vffF64s([0.0, 1.0, 0.0])),
        vffRecord(_tAxesZ, vffF64s([0.0, 0.0, 1.0])),
      ],
    );
    return VffRecord(_tAxes, children: [axes]);
  }

  VffRecord _recordLineStyles() {
    final items = <VffRecord>[];
    for (final (lsId, lsName, lsPattern) in _defaultLineStyles) {
      items.add(
        VffRecord(
          _tLineStyle,
          children: [
            _entityIdRecord(lsId),
            vffRecord(_tLineStyleName, _utf8Bytes(lsName)),
            vffRecord(_tLineStylePattern, _utf8Bytes(lsPattern)),
            vffRecord(_tLineStyleLengthScale, vffF64s([1.0])),
            vffRecord(_tLineStyleWidthScale, vffF64s([1.0])),
            vffRecord(_tLineStyleType, vffU32(0)),
            vffRecord(_tLineStyleUserFlag, vffU8(0)),
          ],
        ),
      );
    }
    return VffRecord(
      _tLineStyles,
      children: [
        VffRecord(
          _tLineStyleMgr,
          children: [VffRecord(_tLineStyleList, children: items)],
        ),
      ],
    );
  }

  VffRecord _recordMaterialsSection() => VffRecord(
        _tMaterials,
        children: [
          VffRecord(
            _tMaterialSection,
            children: [VffRecord(_tMaterialList, children: [])],
          ),
        ],
      );

  VffRecord _recordLayersSection(String layerMaterialFolder) {
    final layer0Mat = VffRecord(
      _tMaterial,
      children: [
        _entityIdRecord(_defaultLayerMaterialPid),
        vffRecord(_tMaterialName, _utf8Bytes(layerMaterialFolder)),
        vffRecord(_tMaterialOwner, vffU8(1)),
        vffRecord(_tMaterialEmpty),
      ],
    );
    final layer0 = VffRecord(
      _tLayer,
      children: [
        _entityIdRecord(_defaultLayerPid),
        vffRecord(_tLayerName, _utf8Bytes(_defaultLayerName)),
        vffRecord(_tLayerHidden, vffU8(0)),
        VffRecord(_tLayerMaterial, children: [layer0Mat]),
        vffRecord(_tLayerTail, vffU32(0)),
      ],
    );
    final folderRoot = VffRecord(
      _tLayerFolderRoot,
      children: [
        vffRecord(_tLayerFolderName),
        vffRecord(_tLayerFolderSubs),
        vffRecord(_tLayerFolderItems),
        vffRecord(_tLayerFolderVis, vffU8(0)),
        vffRecord(_tLayerFolderTail, vffU8(0)),
      ],
    );
    return VffRecord(
      _tLayers,
      children: [
        VffRecord(
          _tLayerSection,
          children: [
            VffRecord(_tLayerList, children: [layer0]),
            vffRecord(_tLayerActive, vffVarint(_defaultLayerPid)),
            VffRecord(_tLayerFolders, children: [folderRoot]),
          ],
        ),
      ],
    );
  }

  VffRecord _recordFontsSection() {
    final font = VffRecord(
      _tFont,
      children: [
        _entityIdRecord(_defaultFontPid),
        vffRecord(_tFontName, _utf8Bytes(_defaultFontName)),
        vffRecord(_tFontItalic, vffU8(0)),
        vffRecord(_tFontBold, vffU8(0)),
        vffRecord(_tFontPointSize, vffU32(_defaultFontPointSize)),
        vffRecord(_tFontUseWorldSize, vffU8(0)),
        vffRecord(_tFontWorldSize, vffF64s([_defaultFontWorldSize])),
      ],
    );
    return VffRecord(
      _tFonts,
      children: [
        VffRecord(
          _tFontMgr,
          children: [VffRecord(_tFontList, children: [font])],
        ),
      ],
    );
  }

  VffRecord _recordTextStyle() {
    final tstyle = VffRecord(
      _tTextStyleContainer,
      children: [
        vffRecord(_tTextStyleFontA, vffVarint(_defaultFontPid)),
        vffRecord(_tTextStyleFontB, vffVarint(_defaultFontPid)),
        vffRecord(_tTextStyleArrow, vffU32(3)),
        vffRecord(_tTextStyleAlign, vffU32(1)),
        vffRecord(_tTextStyleFlag, vffU8(0)),
        vffRecord(_tTextStyleLeaderType, vffU32(2)),
        vffRecord(_tTextStyleDisplayLeader, vffU8(1)),
        vffRecord(_tTextStyleColor, _packRgbaBytes(_defaultTextColor)),
        vffRecord(_tTextStyleLeaderColor, _packRgbaBytes(_defaultTextColor)),
      ],
    );
    return VffRecord(_tTextStyle, children: [tstyle]);
  }

  VffRecord _recordDimensionStyle() {
    final dstyle = VffRecord(
      _tDimStyleContainer,
      children: [
        vffRecord(_tDimStyleFont, vffVarint(_defaultFontPid)),
        vffRecord(_tDimStyleHas3d, vffU8(0)),
        vffRecord(_tDimStyleShowUnits, vffU8(1)),
        vffRecord(_tDimStyleExtOffset, vffU32(4)),
        vffRecord(_tDimStyleExtOvershoot, vffU32(8)),
        vffRecord(_tDimStyleLineWeight, vffU32(1)),
        vffRecord(_tDimStyleArrowType, vffU32(3)),
        vffRecord(_tDimStyleArrowSize, vffU32(8)),
        vffRecord(_tDimStyleHlNonassoc, vffU8(0)),
        vffRecord(_tDimStyleHlColor, _packRgbaBytes(_defaultLockedColor)),
        vffRecord(_tDimStyleRadialPrefix, vffU8(1)),
        vffRecord(_tDimStyleHideOutOfPlane, vffU8(0)),
        vffRecord(_tDimStyleHideOopVal, vffF64s([0.5])),
        vffRecord(_tDimStyleHideSmall, vffU8(0)),
        vffRecord(_tDimStyleHideSmallVal, vffF64s([8.0])),
        vffRecord(_tDimStyleColor, _packRgbaBytes(_defaultDimColor)),
        vffRecord(_tDimStyleTextColor, _packRgbaBytes(_defaultTextColor)),
        vffRecord(_tDimStyleAlignMode, vffU32(3)),
      ],
    );
    return VffRecord(_tDimensionStyle, children: [dstyle]);
  }

  List<VffRecord> _recordsClassificationsAndDefinitions() {
    final previewDib = vffRecord(_tPreviewDib);
    final classifications = VffRecord(
      _tClassifications,
      children: [
        VffRecord(
          _tSchemaMgr,
          children: [
            vffRecord(_tSchemaList),
            vffRecord(_tSchemaFlags, vffU32(0)),
          ],
        ),
      ],
    );
    final definitions = VffRecord(
      _tDefinitions,
      children: [
        vffRecord(_tDocZeroWord, vffU32(0)),
        VffRecord(
          _tDefinitionSection,
          children: [
            vffRecord(_tDocZeroWord, vffU32(0)),
            VffRecord(
              _tDefinitionList,
              children: [vffRecord(_tDocZeroWord, vffU32(0))],
            ),
          ],
        ),
      ],
    );
    return [previewDib, classifications, definitions];
  }

  VffRecord _recordRootEntities() {
    final drawing = VffRecord(
      _tDrawing,
      children: [
        VffRecord(_tEntityBase, children: []),
        vffRecord(_tFlags, vffU8(0x06)),
      ],
    );
    final relationships = VffRecord(
      _tRelationships,
      children: [
        VffRecord(
          _tRelationshipGroup,
          children: [vffRecord(_tRelationshipList)],
        ),
      ],
    );
    final container = VffRecord(
      _tDefinitionContainer,
      children: [
        drawing,
        vffRecord(_tEmpty),
        relationships,
        vffRecord(_tFlagsContainer, vffU8(0)),
      ],
    );
    return VffRecord(_tEntities, children: [container]);
  }

  List<VffRecord> _recordsStylesSection(
    String savedStyleFolder,
    String workingStyleFolder,
  ) {
    final savedStyleGuidBytes = _uuidToWindowsBytes(_defaultStyleGuid);
    final workingStyleGuidBytes = _uuidToWindowsBytes(_defaultWorkingStyleGuid);
    final savedStyle = VffRecord(
      _tStyle,
      children: [
        _entityIdRecord(_defaultStylePid),
        vffRecord(_tStyleGuid, savedStyleGuidBytes),
        vffRecord(_tStylePath),
        vffRecord(_tStyleName, _utf8Bytes(savedStyleFolder)),
        vffRecord(_tStyleDesc),
      ],
    );
    final workingStyle = VffRecord(
      _tStyle,
      children: [
        vffRecord(_tStyleGuid, workingStyleGuidBytes),
        vffRecord(_tStylePath),
        vffRecord(_tStyleName, _utf8Bytes(workingStyleFolder)),
      ],
    );
    final stylesMgr = VffRecord(
      _tStyles,
      children: [
        VffRecord(
          _tStyleMgr,
          children: [
            VffRecord(_tStyleList, children: [savedStyle]),
            vffRecord(_tStyleSelected, vffVarint(_defaultStylePid)),
            VffRecord(_tStyleWorking, children: [workingStyle]),
            vffRecord(_tStyleChanged, vffU8(0)),
          ],
        ),
      ],
    );
    return [
      vffRecord(_tModelFlagByte, vffU8(1)),
      vffRecord(_tModelFeatureMask, vffU32(1)),
      stylesMgr,
    ];
  }

  List<VffRecord> _recordsOverlaysPagesWatermarks() {
    final overlays = VffRecord(
      _tOverlays,
      children: [
        VffRecord(_tOverlayMgr, children: [vffRecord(_tOverlayList)]),
      ],
    );
    final pages = VffRecord(
      _tPagesModel,
      children: [
        VffRecord(_tPageList, children: [vffRecord(_tPageItems)]),
      ],
    );
    final watermarks = vffRecord(_tWatermarks);
    return [overlays, pages, watermarks];
  }

  List<VffRecord> _recordsRootBehaviourAndTrailer() {
    final behaviour = VffRecord(
      _tModelBehaviour,
      children: [
        VffRecord(
          _tDefinitionBehaviour,
          children: [
            vffRecord(_tBehaviourSnapTo, vffU32(0)),
            vffRecord(_tBehaviourNoScale, vffU32(0)),
            vffRecord(_tBehaviourCutsOpening, vffU8(0)),
            vffRecord(_tBehaviourIs2d, vffU8(0)),
            vffRecord(_tDefinitionAlwaysFaceCamera, vffU8(0)),
            vffRecord(_tDefinitionShadowsFaceSun, vffU8(0)),
          ],
        ),
      ],
    );
    return [behaviour, vffRecord(_tModelTrailer, vffU32(0))];
  }

  Uint8List _writeModelDat(
    String layerMaterialFolder,
    String savedStyleFolder,
    String workingStyleFolder,
  ) {
    final children = <VffRecord>[
      ..._recordsPreambleAndMetaPath(),
      _recordModelProperties(),
      _recordOptionsManager(),
      _recordNextId(),
      _recordModelCamera(),
      _recordRenderingOptions(),
      _recordShadowInfo(),
      _recordAxes(),
      _recordLineStyles(),
      _recordMaterialsSection(),
      _recordLayersSection(layerMaterialFolder),
      _recordFontsSection(),
      _recordTextStyle(),
      _recordDimensionStyle(),
      ..._recordsClassificationsAndDefinitions(),
      _recordRootEntities(),
      ..._recordsStylesSection(savedStyleFolder, workingStyleFolder),
      ..._recordsOverlaysPagesWatermarks(),
      ..._recordsRootBehaviourAndTrailer(),
    ];
    return VffRecord(_tDocument, children: children).encode();
  }

  // ── 5. Deterministic archive assembly ──────────────────────────────────

  BlankDocumentVff build() {
    const layerMaterialName = 'Layer_$_defaultLayerName';
    final layerMaterialFolder = _sanitizeArchiveFolder(layerMaterialName);
    final savedStyleFolder = _sanitizeArchiveFolder(_defaultStyleName);
    final workingStyleFolder = '${savedStyleFolder}_1';

    final metaDat = _writeMetaDat();
    final layer0Xml = _writeLayer0MaterialXml(layerMaterialName);
    final styleXml = _writeStyleXml();
    final thumbPng = _writeThumbnailPng();
    final modelDat = _writeModelDat(
      layerMaterialFolder,
      savedStyleFolder,
      workingStyleFolder,
    );

    final entries = List<ZipEntry>.unmodifiable([
      ZipEntry(_modelThumbnailEntry, thumbPng, flag: 0x0000),
      ZipEntry(_previewThumbnailEntry, thumbPng, flag: 0x0000),
      ZipEntry(_metaDatEntry, metaDat, flag: 0x0006),
      ZipEntry(
        'materials/$layerMaterialFolder/material.xml',
        layer0Xml,
        flag: 0x0006,
      ),
      ZipEntry('styles/$savedStyleFolder/style.xml', styleXml, flag: 0x0006),
      ZipEntry('styles/$workingStyleFolder/style.xml', styleXml, flag: 0x0006),
      ZipEntry(_modelDatEntry, modelDat, flag: 0x0006),
    ]);

    final (rawHeader, vffOffset, integrityOffset) = _writeHeader();
    final fullSkp = buildSkp(rawHeader, entries);
    final zipOffset = rawHeader.length;
    final finalHeader = Uint8List.fromList(fullSkp.sublist(0, zipOffset));

    return BlankDocumentVff(
      data: fullSkp,
      header: finalHeader,
      headerVffOffset: vffOffset,
      integrityWordOffset: integrityOffset,
      zipOffset: zipOffset,
      versionString: _defaultVersionString,
      modelRevision: _defaultModelRevision,
      initialNextId: _initialNextPersistentId,
      defaultLayerName: _defaultLayerName,
      defaultLayerId: _defaultLayerPid,
      defaultLayerMaterialId: _defaultLayerMaterialPid,
      defaultLayerMaterialFolder: layerMaterialFolder,
      defaultNewLayerRgb: defaultNewLayerColorRgb,
      defaultFontName: _defaultFontName,
      defaultFontId: _defaultFontPid,
      defaultStyleName: _defaultStyleName,
      defaultStyleId: _defaultStylePid,
      savedStyleFolder: savedStyleFolder,
      workingStyleFolder: workingStyleFolder,
      lineStyleIds: List<(String, int)>.unmodifiable([
        for (final (pid, name, _) in _defaultLineStyles) (name, pid),
      ]),
      defaultCameraEye: defaultVffCameraEye,
      defaultCameraTarget: defaultVffCameraTarget,
      defaultCameraUp: defaultVffCameraUp,
      defaultCameraPerspective: defaultVffCameraPerspective,
      defaultCameraFov: defaultVffCameraFov,
      defaultCameraOrthoHeight: defaultVffCameraOrthoHeight,
      metaDat: metaDat,
      layer0MaterialXml: layer0Xml,
      styleXml: styleXml,
      thumbnailPng: thumbPng,
      modelDat: modelDat,
      entries: entries,
    );
  }
}

/// Construct the empty 2021+ VFF `.skp` document and return its bytes and metadata.
BlankDocumentVff buildBlankVff() => _BlankDocumentVffWriter().build();
