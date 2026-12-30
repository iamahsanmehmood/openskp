/// Template document model for the VFF (SketchUp 2021+) writer.
///
/// Parses `model.dat` into a TLV record tree, edits the sections it owns
/// (materials, layers, definitions, entity containers, camera, pages, next-id),
/// and re-encodes the tree so both the code-built blank document and any
/// SketchUp-written VFF document can serve as the template while preserving
/// unknown sections.
///
/// Ported from `openskp._vff_writer.template` (Python).
library;

import 'dart:convert';
import 'dart:math' show Random, max, min, pi;
import 'dart:typed_data';

import 'package:xml/xml.dart';

import '../blank_document_vff.dart'
    show
        BlankDocumentVff,
        VffRgb,
        buildPlainPng,
        defaultNewLayerColorRgb,
        defaultVffCameraEye,
        defaultVffCameraFov,
        defaultVffCameraOrthoHeight,
        defaultVffCameraPerspective,
        defaultVffCameraTarget,
        defaultVffCameraUp,
        defaultVffThumbnailCameraEye,
        defaultVffThumbnailCameraFov,
        defaultVffThumbnailCameraOrthoHeight,
        defaultVffThumbnailCameraScale2d,
        defaultVffThumbnailCameraTarget,
        defaultVffThumbnailCameraUp;
import '../create.dart' show Point3, SkpWriteError;
import '../model.dart'
    show
        AttrArray,
        AttrBool,
        AttrDouble,
        AttrFloat,
        AttrInt32,
        AttrLength,
        AttrNull,
        AttrPoint3d,
        AttrString,
        AttrTimestamp,
        AttrVector3d;
import 'archive.dart'
    show ZipEntry, buildSkp, entriesOf, headerOffset, zipLocal;
import 'tlv.dart'
    show
        VffRecord,
        encodeRecords,
        findSublist,
        parseRecords,
        vffDecodeIdList,
        vffF32,
        vffF64s,
        vffHypot3,
        vffI32,
        vffIdList,
        vffNewellNormal,
        vffReadVarint,
        vffRecord,
        vffSum3,
        vffU16,
        vffU32,
        vffU8,
        vffUnitNormal,
        vffVarint;
import 'uv.dart' show uvAttribute, uvMatrixFromPins;

/// Ordered attribute dictionary `(name, [(key, value), ...])` for VFF encoding.
typedef VffAttributeDict = (String, List<(String, Object?)>);

// ── TLV Tags (16-bit little-endian values) ───────────────────────────────

const int tDocument = 0x01F4;
const int tNextId = 0x01F5;
const int tEntities = 0x01F6;
const int tMaterials = 0x01F7;
const int tLayers = 0x01F8;
const int tDefinitions = 0x01F9;
const int tCameraModel = 0x01FA;
const int tRendering = 0x01FB;
const int tAxes = 0x01FC;
const int tFonts = 0x01FD;
const int tShadows = 0x0204;
const int tStyles = 0x0206;
const int tPagesModel = 0x0207;

const int tNextIdWrap = 0x03E8;
const int tNextIdVal = 0x03E9;

const int tEntityBase = 0x05DC;
const int tAttrBlock = 0x05DD;
const int tEntityId = 0x05DE;
const int tDrawing = 0x07D0;
const int tFrontMaterial = 0x07D1;
const int tLayerRef = 0x07D2;
const int tFlags = 0x07D3;

const int tDefinitionContainer = 0x1388;
const int tVertices = 0x1389;
const int tEdges = 0x138A;
const int tFaces = 0x138B;
const int tComponents = 0x138C;
const int tGroups = 0x138D;
const int tOrder = 0x138E;
const int tGuideLines = 0x1391;
const int tGuidePoints = 0x1392;
const int tSectionPlanes = 0x1393;
const int tActiveSection = 0x1394;
const int tCurves = 0x1396;
const int tArcCurves = 0x1397;
const int tTexts = 0x1398;
const int tDimensions = 0x1399;
const int tRelationships = 0x139B;
const int tEmpty = 0x139E;
const int tFlagsContainer = 0x139F;
const int tBounds = 0x13A0;

const int tVertex = 0x09C4;
const int tPoint = 0x09C5;
const int tEdge = 0x0BB8;
const int tEdgeStart = 0x0BB9;
const int tEdgeEnd = 0x0BBA;
const int tEdgeCurve = 0x0BBB;
const int tFace = 0x0DAC;
const int tPlane = 0x0DAD;
const int tLoops = 0x0DAE;
const int tBackMaterial = 0x0DAF;
const int tLoop = 0x1194;
const int tLoopEdges = 0x1195;
const int tEdgeUse = 0x0FA0;
const int tEdgeUseId = 0x0FA1;
const int tEdgeUseForward = 0x0FA2;

const int tMaterialSection = 0x30D4;
const int tMaterialList = 0x30D5;
const int tMaterial = 0x32C8;
const int tMaterialOwner = 0x32CA;
const int tMaterialEmpty = 0x32CB;
const int tMaterialName = 0x32CC;

const int tLayerSection = 0x3A98;
const int tLayerList = 0x3A99;
const int tLayer = 0x3C8C;
const int tLayerName = 0x3C8D;
const int tLayerHidden = 0x3C8E;
const int tLayerMaterial = 0x3C8F;
const int tLayerTail = 0x3C90;

const int tGroup = 0x1D4C;

const int tCurve = 0x4A38;
const int tCurveCount = 0x4A39;
const int tCurveFlag = 0x4A3A;
const int tCurveFirst = 0x4A3B;
const int tCurveLast = 0x4A3C;
const int tArcCurve = 0x4C2C;
const int tArcFrame = 0x4C2D;

const int tText = 0x55F0;
const int tTextString = 0x55F1;
const int tTextEmpty = 0x55FF;
const int tTextZeroA = 0x55F2;
const int tTextZeroB = 0x55F3;
const int tTextAnchor = 0x55F4;
const int tTextVector = 0x55F5;
const int tTextOne = 0x55F6;
const int tTextUp = 0x55F7;
const int tTextZero = 0x55F8;
const int tTextFont = 0x55F9;
const int tTextArrow = 0x55FA;
const int tTextLeaderFlagA = 0x55FB;
const int tTextLeaderFlag = 0x55FC;
const int tTextLeaderType = 0x55FD;
const int tTextScreen = 0x55FE;

const int tDimension = 0x5BCC;
const int tDimensionHead = 0x59D8;
const int tDimensionHeadEmpty = 0x59D9;
const int tDimensionFont = 0x59DA;
const int tDimensionHeadFlag = 0x59DB;
const int tDimensionHeadArrow = 0x59DC;
const int tDimStart = 0x5BCD;
const int tDimEnd = 0x5BCE;
const int tDimNormal = 0x5BCF;
const int tDimXaxis = 0x5BD0;
const int tDimAxis = 0x5BD1;
const int tDimOffset = 0x5BD2;
const int tDimZero = 0x5BD3;
const int tDimArrow = 0x5BD4;
const int tConnection = 0x5208;
const int tConnectionType = 0x5209;
const int tConnectionPoint = 0x520A;
const int tConnectionRefA = 0x520B;
const int tConnectionRefB = 0x520C;
const int tConnectionRef = 0x53FC;
const int tConnectionVertex = 0x53FD;
const int tConnectionPath = 0x53FE;

const int tSection = 0x445C;
const int tSectionPlane = 0x445D;
const int tSectionName = 0x445E;
const int tSectionSymbol = 0x445F;

const int tAnnotationBase = 0x4268;
const int tGuideLine = 0x4269;
const int tGuideBody = 0x426A;
const int tGuideStipple = 0x426B;
const int tGuidePoint = 0x426C;
const int tGuidePosition = 0x426D;
const int tGuideAnchor = 0x426E;
const int tGuideTail = 0x426F;

const int tCamera = 0x34BC;
const int tCameraEye = 0x34BD;
const int tCameraTarget = 0x34BE;
const int tCameraUp = 0x34BF;
const int tCameraClipNear = 0x34C0;
const int tCameraClipFar = 0x34C1;
const int tCameraPerspective = 0x34C2;
const int tCameraHeight = 0x34C3;
const int tCameraFov = 0x34C4;
const int tCameraAspectRatio = 0x34C5;
const int tCameraFovIsHeight = 0x34C6;
const int tCameraWindowFlag = 0x34C7;
const int tCameraDescription = 0x34C8;
const int tCameraImageWidth = 0x34C9;
const int tCameraIs2d = 0x34CA;
const int tCameraScale2d = 0x34CB;
const int tCameraCenter2dX = 0x34CC;
const int tCameraCenter2dY = 0x34CD;
const int tCameraTailFlag = 0x34CE;

const int tPageList = 0x6D60;
const int tPageItems = 0x6D61;
const int tPageSelected = 0x6D62;
const int tPageBase = 0x6F54;
const int tPageName = 0x6F55;
const int tPage = 0x7148;
const int tPageProperties = 0x7149;
const int tPageCamera = 0x714A;
const int tPageFlagsEmpty = 0x714B;
const int tPageStyle = 0x714C;
const int tPageRendering = 0x714D;
const int tPageShadows = 0x714E;
const int tPageAxes = 0x714F;
const int tPageHiddenLayers = 0x7150;
const int tPageEmptyB = 0x7151;
const int tPageAnimation = 0x7152;
const int tPageDisplayName = 0x7153;
const int tPageTransition = 0x7154;
const int tPageDelay = 0x7155;
const int tPageThumbnailFlag = 0x7157;
const int tPageEmptyA = 0x7159;
const int tPageStyleFlags = 0x715B;
const int tPageEnvIbl = 0x7B0F;
const int tPageEnvDraw = 0x7B10;
const int tPageEnvRotation = 0x7B11;
const int tPageEnvReflection = 0x7B12;
const int tPageEnvSkyExposure = 0x7B13;
const int tPageEnvAoEnable = 0x7B14;
const int tPageEnvAoDistance = 0x7B15;
const int tPageEnvAoIntensity = 0x7B16;

const int tAttrEmpty = 0x36B0;
const int tAttrList = 0x36B1;
const int tAttrSet = 0x36B2;
const int tAttrDict = 0x36B3;
const int tAttrName = 0x36B4;
const int tAttrEntries = 0x36B5;
const int tAttrKey = 0x36B6;
const int tAttrTrailer = 0x36B7;

const int tValue = 0x38A4;
const int tValueInt = 0x38A7;
const int tValueDouble = 0x38A9;
const int tValueBool = 0x38AA;
const int tValueTime = 0x38AC;
const int tValueString = 0x38AD;
const int tValueArray = 0x38AE;
const int tValueLength = 0x38AF;
const int tValuePoint3d = 0x38B4;
const int tValueVector3d = 0x38B5;

const int tDefinition = 0x157C;
const int tDefinitionGuid = 0x157D;
const int tDefinitionName = 0x157E;
const int tDefinitionDescription = 0x157F;
const int tDefinitionSource = 0x1580;
const int tDefinitionTimestamp = 0x1581;
const int tDefinitionFlag = 0x1582;
const int tDefinitionKind = 0x1583;
const int tDefinitionThumbnail = 0x1585;
const int tDefinitionBehaviour = 0x1B58;
const int tDefinitionAlwaysFaceCamera = 0x1B5D;
const int tDefinitionShadowsFaceSun = 0x1B5E;
const int tDefinitionList = 0x1771;
const int tDefinitionSection = 0x1770;

const int tThumbnail = 0x251C;
const int tThumbnailCamera = 0x251D;

const int tInstance = 0x1964;
const int tInstanceName = 0x1965;
const int tInstanceTransform = 0x1966;
const int tInstanceDefinition = 0x1967;
const int tInstanceGuid = 0x1968;

const int tRelationshipGroup = 0x639F;
const int tRelationshipList = 0x63A0;

const int tMeta = 0x0064;
const int tMetaGuid = 0x0066;
const int tMetaHistory = 0x0078;
const int tMetaHistoryInner = 0x00C8;
const int tMetaHistoryEntry = 0x00C9;
const int tMetaHistoryItem = 0x00CA;
const int tMetaHistoryTime = 0x00CC;

/// Record tags the template reader walks into. Everything else stays opaque
/// so unknown/future records survive an edit byte for byte.
const Set<int> modelContainers = {
  tDocument,
  tNextId,
  tNextIdWrap,
  tEntities,
  tMaterials,
  tMaterialSection,
  tMaterialList,
  tMaterial,
  tEntityBase,
  tLayers,
  tLayerSection,
  tLayerList,
  tLayer,
  tDefinitions,
  tDefinitionSection,
  tDefinitionList,
  tDefinitionContainer,
  tCameraModel,
  tCamera,
  tPagesModel,
  tPageList,
  tPageItems,
  tPage,
  tPageBase,
  tVertices,
  tEdges,
  tFaces,
  tComponents,
  tGroups,
  tCurves,
  tArcCurves,
  tTexts,
  tDimensions,
  tSectionPlanes,
  tGuideLines,
  tGuidePoints,
  tRelationships,
};

const Set<int> metaContainers = {
  tMeta,
  tMetaHistory,
  tMetaHistoryInner,
  tMetaHistoryEntry,
  tMetaHistoryItem,
};

const List<int> _poolTags = [
  tVertices,
  tCurves,
  tArcCurves,
  tEdges,
  tFaces,
  tComponents,
  tGroups,
  tGuideLines,
  tGuidePoints,
  tSectionPlanes,
  tTexts,
  tDimensions,
];

const Set<int> _poolTagSet = {
  tVertices,
  tCurves,
  tArcCurves,
  tEdges,
  tFaces,
  tComponents,
  tGroups,
  tGuideLines,
  tGuidePoints,
  tSectionPlanes,
  tTexts,
  tDimensions,
};

final Random _secureRandom = Random.secure();

Uint8List _utf8Bytes(String text) => Uint8List.fromList(utf8.encode(text));

// ── Small record constructors ────────────────────────────────────────────

VffRecord _entityBase(int? entityId, [VffRecord? attributes]) {
  final children = <VffRecord>[];
  if (entityId != null) {
    children.add(vffRecord(tEntityId, vffVarint(entityId)));
  }
  if (attributes != null) {
    children.add(attributes);
  }
  return VffRecord(tEntityBase, children: children);
}

VffRecord _drawing(
  int? entityId, {
  int? material,
  int? layer,
  int flags = 0x06,
  VffRecord? attributes,
}) {
  final children = <VffRecord>[_entityBase(entityId, attributes)];
  if (material != null && material != 0) {
    children.add(vffRecord(tFrontMaterial, vffVarint(material)));
  }
  if (layer != null && layer != 0) {
    children.add(vffRecord(tLayerRef, vffVarint(layer)));
  }
  if (flags != 0) {
    children.add(vffRecord(tFlags, vffU8(flags)));
  }
  return VffRecord(tDrawing, children: children);
}

VffRecord _materialRecord(
  int entityId,
  String name,
  int owner, [
  VffRecord? attributes,
]) {
  return VffRecord(
    tMaterial,
    children: [
      _entityBase(entityId, attributes),
      vffRecord(tMaterialName, _utf8Bytes(name)),
      vffRecord(tMaterialOwner, vffU8(owner)),
      vffRecord(tMaterialEmpty),
    ],
  );
}

VffRecord _definitionThumbnail() {
  final camera = VffRecord(
    tCamera,
    children: [
      vffRecord(
        tCameraEye,
        vffF64s([
          defaultVffThumbnailCameraEye.$1,
          defaultVffThumbnailCameraEye.$2,
          defaultVffThumbnailCameraEye.$3,
        ]),
      ),
      vffRecord(
        tCameraTarget,
        vffF64s([
          defaultVffThumbnailCameraTarget.$1,
          defaultVffThumbnailCameraTarget.$2,
          defaultVffThumbnailCameraTarget.$3,
        ]),
      ),
      vffRecord(
        tCameraUp,
        vffF64s([
          defaultVffThumbnailCameraUp.$1,
          defaultVffThumbnailCameraUp.$2,
          defaultVffThumbnailCameraUp.$3,
        ]),
      ),
      vffRecord(tCameraClipNear, vffF64s([0.0])),
      vffRecord(tCameraClipFar, vffF64s([0.0])),
      vffRecord(tCameraPerspective, vffU8(1)),
      vffRecord(tCameraFov, vffF64s([defaultVffThumbnailCameraFov])),
      vffRecord(tCameraHeight, vffF64s([defaultVffThumbnailCameraOrthoHeight])),
      vffRecord(tCameraAspectRatio, vffF64s([0.0])),
      vffRecord(tCameraFovIsHeight, vffU8(1)),
      vffRecord(tCameraWindowFlag, vffU8(0)),
      vffRecord(tCameraDescription),
      vffRecord(tCameraImageWidth, vffF64s([0.0])),
      vffRecord(tCameraIs2d, vffU8(0)),
      vffRecord(tCameraScale2d, vffF64s([defaultVffThumbnailCameraScale2d])),
      vffRecord(tCameraCenter2dX, vffF64s([0.0])),
      vffRecord(tCameraCenter2dY, vffF64s([0.0])),
      vffRecord(tCameraTailFlag, vffU8(0)),
    ],
  );
  return VffRecord(
    tDefinitionThumbnail,
    children: [
      VffRecord(
        tThumbnail,
        children: [
          VffRecord(tThumbnailCamera, children: [camera]),
        ],
      ),
    ],
  );
}

VffRecord _definitionRecord(
  VffRecord container,
  String name,
  Uint8List guid,
  int timestamp, {
  int kind = 0,
  bool alwaysFacesCamera = false,
  bool shadowsFaceSun = false,
}) {
  final behaviour = VffRecord(
    tDefinitionBehaviour,
    children: [
      vffRecord(0x1B59, vffU32(0)),
      vffRecord(0x1B5A, vffU32(0)),
      vffRecord(0x1B5B, vffU8(0)),
      vffRecord(0x1B5C, vffU8(0)),
      vffRecord(tDefinitionAlwaysFaceCamera, vffU8(alwaysFacesCamera ? 1 : 0)),
      vffRecord(tDefinitionShadowsFaceSun, vffU8(shadowsFaceSun ? 1 : 0)),
    ],
  );
  return VffRecord(
    tDefinition,
    children: [
      container,
      vffRecord(tDefinitionGuid, guid),
      vffRecord(tDefinitionName, _utf8Bytes(name)),
      vffRecord(tDefinitionDescription),
      vffRecord(tDefinitionSource),
      vffRecord(tDefinitionFlag, vffU8(0)),
      vffRecord(tDefinitionKind, vffU32(kind)),
      vffRecord(tDefinitionTimestamp, vffU32(timestamp)),
      behaviour,
      _definitionThumbnail(),
    ],
  );
}

VffRecord _emptyRelationships() => VffRecord(
      tRelationships,
      children: [
        VffRecord(tRelationshipGroup, children: [vffRecord(tRelationshipList)]),
      ],
    );

VffRecord _newIdListTag(Iterable<int> ids) => vffRecord(tOrder, vffIdList(ids));

int? _identityOf(VffRecord rec) {
  if (rec.tag != tEntityBase) return null;
  final identifier = rec.child(tEntityId);
  return identifier == null ? null : vffReadVarint(identifier.payload);
}

int? _findEntityId(VffRecord rec) {
  final kids = rec.children;
  if (kids == null) return null;
  for (final child in kids) {
    final id = _identityOf(child);
    if (id != null) return id;
  }
  return null;
}

// ── Attribute dictionaries (TLV) ─────────────────────────────────────────

VffRecord _attributeValue(Object? value, [int depth = 0]) {
  if (depth > 64) {
    throw SkpWriteError('attribute array nesting exceeds maximum depth');
  }
  final children = <VffRecord>[];
  if (value == null || value is AttrNull) {
    // Empty 0x38A4 record.
  } else if (value is bool) {
    children.add(vffRecord(tValueBool, vffU8(value ? 1 : 0)));
  } else if (value is AttrBool) {
    children.add(vffRecord(tValueBool, vffU8(value.value ? 1 : 0)));
  } else if (value is AttrTimestamp) {
    if (value.value < 0 || value.value > 0xFFFFFFFF) {
      throw SkpWriteError('Timestamp must be in [0, 2**32)');
    }
    children.add(vffRecord(tValueTime, vffU32(value.value)));
  } else if (value is AttrLength) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Length values must be finite');
    }
    children.add(vffRecord(tValueLength, vffF64s([value.value])));
  } else if (value is int) {
    if (value < -2147483648 || value > 2147483647) {
      throw SkpWriteError('attribute integers must fit a signed 32-bit value');
    }
    children.add(vffRecord(tValueInt, vffI32(value)));
  } else if (value is AttrInt32) {
    if (value.value < -2147483648 || value.value > 2147483647) {
      throw SkpWriteError('attribute integers must fit a signed 32-bit value');
    }
    children.add(vffRecord(tValueInt, vffI32(value.value)));
  } else if (value is double) {
    if (!value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    children.add(vffRecord(tValueDouble, vffF64s([value])));
  } else if (value is AttrDouble) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    children.add(vffRecord(tValueDouble, vffF64s([value.value])));
  } else if (value is AttrFloat) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    children.add(vffRecord(tValueDouble, vffF64s([value.value])));
  } else if (value is String) {
    children.add(vffRecord(tValueString, _utf8Bytes(value)));
  } else if (value is AttrString) {
    children.add(vffRecord(tValueString, _utf8Bytes(value.value)));
  } else if (value is AttrPoint3d) {
    if (!value.x.isFinite || !value.y.isFinite || !value.z.isFinite) {
      throw SkpWriteError('attribute Point3d values must be finite');
    }
    children.add(vffRecord(tValuePoint3d, vffF64s([value.x, value.y, value.z])));
  } else if (value is AttrVector3d) {
    if (!value.x.isFinite || !value.y.isFinite || !value.z.isFinite) {
      throw SkpWriteError('attribute Vector3d values must be finite');
    }
    children.add(vffRecord(tValueVector3d, vffF64s([value.x, value.y, value.z])));
  } else if (value is AttrArray) {
    children.add(
      VffRecord(
        tValueArray,
        children: [
          for (final elem in value.items) _attributeValue(elem, depth + 1),
        ],
      ),
    );
  } else if (value is List) {
    children.add(
      VffRecord(
        tValueArray,
        children: [
          for (final elem in value) _attributeValue(elem, depth + 1),
        ],
      ),
    );
  } else {
    throw SkpWriteError(
      'unsupported attribute value type: ${value.runtimeType}',
    );
  }
  return VffRecord(tValue, children: children);
}

VffRecord _attributeDictionary(String name, List<(String, Object?)> entries) {
  final pairs = <VffRecord>[];
  for (final (key, val) in entries) {
    pairs.add(vffRecord(tAttrKey, _utf8Bytes(key)));
    pairs.add(_attributeValue(val));
  }
  return VffRecord(
    tAttrDict,
    children: [
      vffRecord(tAttrEmpty),
      vffRecord(tAttrName, _utf8Bytes(name)),
      VffRecord(tAttrEntries, children: pairs),
      vffRecord(tAttrTrailer, vffU32(0)),
    ],
  );
}

VffRecord? _attributeContainer({
  List<VffAttributeDict> attributeDicts = const [],
  VffRecord? uv,
}) {
  if (uv == null && attributeDicts.isEmpty) return null;
  final children = <VffRecord>[
    for (final (name, entries) in attributeDicts)
      _attributeDictionary(name, entries),
  ];
  if (uv != null) {
    children.add(uv);
  }
  return VffRecord(
    tAttrBlock,
    children: [
      VffRecord(
        tAttrList,
        children: [VffRecord(tAttrSet, children: children)],
      ),
    ],
  );
}

// ── Material XML & folder naming ─────────────────────────────────────────

String _xmlNumber(double value) {
  var text = value
      .toStringAsFixed(6)
      .replaceFirst(RegExp(r'0+$'), '')
      .replaceFirst(RegExp(r'\.$'), '');
  if (text.isEmpty || text == '-0') text = '0';
  return text;
}

/// Format a finite float64 losslessly and identically to Python's `_xml_double`.
String _xmlDouble(double value) {
  if (value == 0.0) return '0';
  final sign = value < 0.0 ? '-' : '';
  final text = value.abs().toString().toLowerCase();
  String mant;
  int exp10;
  final eIdx = text.indexOf('e');
  if (eIdx >= 0) {
    mant = text.substring(0, eIdx);
    exp10 = int.parse(text.substring(eIdx + 1));
  } else {
    mant = text;
    exp10 = 0;
  }
  String digits;
  final dotIdx = mant.indexOf('.');
  if (dotIdx >= 0) {
    final intPart = mant.substring(0, dotIdx);
    final fracPart = mant.substring(dotIdx + 1);
    digits = intPart + fracPart;
    exp10 += intPart.length - 1;
  } else {
    digits = mant;
    exp10 += mant.length - 1;
  }
  var leading = 0;
  while (leading < digits.length && digits.codeUnitAt(leading) == 0x30) {
    leading++;
  }
  digits = digits.substring(leading).replaceFirst(RegExp(r'0+$'), '');
  exp10 -= leading;
  if (digits.isEmpty) return '0';
  if (exp10 >= -4 && exp10 < 16) {
    if (exp10 < 0) {
      return '${sign}0.${'0' * (-exp10 - 1)}$digits';
    }
    final pos = exp10 + 1;
    if (pos >= digits.length) {
      return '$sign$digits${'0' * (pos - digits.length)}';
    }
    return '$sign${digits.substring(0, pos)}.${digits.substring(pos)}';
  }
  final eSign = exp10 >= 0 ? '+' : '-';
  final eAbs = exp10.abs();
  if (digits.length == 1) {
    return '$sign${digits}e$eSign$eAbs';
  }
  return '$sign${digits[0]}.${digits.substring(1)}e$eSign$eAbs';
}

String _xmlAttr(String value) {
  return value
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&apos;');
}

String _xmlCdata(String value) =>
    '<![CDATA[${value.replaceAll(']]>', ']]]]><![CDATA[>')}]]>';

/// Reject characters XML 1.0 cannot hold, before they reach a file.
void validateXmlName(String name, String kind) {
  final units = name.codeUnits;
  for (var i = 0; i < units.length; i++) {
    final code = units[i];
    if (code >= 0xD800 && code <= 0xDBFF) {
      if (i + 1 < units.length &&
          units[i + 1] >= 0xDC00 &&
          units[i + 1] <= 0xDFFF) {
        i++;
        continue;
      }
      throw SkpWriteError(
        '$kind name contains an unpaired surrogate character XML cannot hold',
      );
    }
    if (code >= 0xDC00 && code <= 0xDFFF) {
      throw SkpWriteError(
        '$kind name contains an unpaired surrogate character XML cannot hold',
      );
    }
    if ((code < 0x20 && code != 0x09 && code != 0x0A && code != 0x0D) ||
        code == 0xFFFE ||
        code == 0xFFFF) {
      throw SkpWriteError(
        '$kind name contains a character XML cannot hold: U+${code.toRadixString(16).padLeft(4, '0')}',
      );
    }
  }
}

String _xmlAttrValueLine(
  Object? value,
  String tag,
  String keyAttr,
  String indent, [
  int depth = 0,
]) {
  if (depth > 64) {
    throw SkpWriteError('attribute array nesting exceeds maximum depth');
  }
  if (value == null || value is AttrNull) {
    return '$indent<$tag$keyAttr type="0"/>\n';
  }
  if (value is bool) {
    return '$indent<$tag$keyAttr type="7">${value ? 1 : 0}</$tag>\n';
  }
  if (value is AttrBool) {
    return '$indent<$tag$keyAttr type="7">${value.value ? 1 : 0}</$tag>\n';
  }
  if (value is AttrTimestamp) {
    if (value.value < 0 || value.value > 0xFFFFFFFF) {
      throw SkpWriteError('Timestamp must be in [0, 2**32)');
    }
    return '$indent<$tag$keyAttr type="9">${value.value}</$tag>\n';
  }
  if (value is AttrLength) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Length values must be finite');
    }
    return '$indent<$tag$keyAttr type="12">${_xmlDouble(value.value)}</$tag>\n';
  }
  if (value is int) {
    if (value < -2147483648 || value > 2147483647) {
      throw SkpWriteError('attribute integers must fit a signed 32-bit value');
    }
    return '$indent<$tag$keyAttr type="4">$value</$tag>\n';
  }
  if (value is AttrInt32) {
    if (value.value < -2147483648 || value.value > 2147483647) {
      throw SkpWriteError('attribute integers must fit a signed 32-bit value');
    }
    return '$indent<$tag$keyAttr type="4">${value.value}</$tag>\n';
  }
  if (value is double) {
    if (!value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    return '$indent<$tag$keyAttr type="6">${_xmlDouble(value)}</$tag>\n';
  }
  if (value is AttrDouble) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    return '$indent<$tag$keyAttr type="6">${_xmlDouble(value.value)}</$tag>\n';
  }
  if (value is AttrFloat) {
    if (!value.value.isFinite) {
      throw SkpWriteError('attribute Float values must be finite');
    }
    return '$indent<$tag$keyAttr type="6">${_xmlDouble(value.value)}</$tag>\n';
  }
  if (value is String) {
    validateXmlName(value, 'attribute string');
    return '$indent<$tag$keyAttr type="10">${_xmlCdata(value)}</$tag>\n';
  }
  if (value is AttrString) {
    validateXmlName(value.value, 'attribute string');
    return '$indent<$tag$keyAttr type="10">${_xmlCdata(value.value)}</$tag>\n';
  }
  if (value is AttrPoint3d) {
    if (!value.x.isFinite || !value.y.isFinite || !value.z.isFinite) {
      throw SkpWriteError('attribute Point3d values must be finite');
    }
    return '$indent<$tag$keyAttr type="17">\n'
        '$indent  <point x="${_xmlDouble(value.x)}" '
        'y="${_xmlDouble(value.y)}" z="${_xmlDouble(value.z)}"/>\n'
        '$indent</$tag>\n';
  }
  if (value is AttrVector3d) {
    if (!value.x.isFinite || !value.y.isFinite || !value.z.isFinite) {
      throw SkpWriteError('attribute Vector3d values must be finite');
    }
    return '$indent<$tag$keyAttr type="18">\n'
        '$indent  <vector x="${_xmlDouble(value.x)}" '
        'y="${_xmlDouble(value.y)}" z="${_xmlDouble(value.z)}"/>\n'
        '$indent</$tag>\n';
  }
  if (value is AttrArray || value is List) {
    final items = value is AttrArray ? value.items : (value as List);
    if (items.isEmpty) {
      return '$indent<$tag$keyAttr type="11" count="0"/>\n';
    }
    final sb = StringBuffer()
      ..write('$indent<$tag$keyAttr type="11" count="${items.length}">\n');
    for (final element in items) {
      sb.write(_xmlAttrValueLine(element, 'value', '', '$indent  ', depth + 1));
    }
    sb.write('$indent</$tag>\n');
    return sb.toString();
  }
  throw SkpWriteError('unsupported attribute value type: ${value.runtimeType}');
}

String _materialAttributeDictionariesXml(List<VffAttributeDict> attributeDicts) {
  if (attributeDicts.isEmpty) return '';
  final sb = StringBuffer()
    ..write('    <n0:AttributeDictionaries count="${attributeDicts.length}">\n');
  for (final (dictName, entries) in attributeDicts) {
    validateXmlName(dictName, 'attribute dictionary');
    if (entries.isEmpty) {
      sb.write(
        '      <n0:AttributeDictionary name="${_xmlAttr(dictName)}" count="0"/>\n',
      );
      continue;
    }
    sb.write(
      '      <n0:AttributeDictionary name="${_xmlAttr(dictName)}" count="${entries.length}">\n',
    );
    for (final (key, val) in entries) {
      validateXmlName(key, 'attribute key');
      sb.write(
        _xmlAttrValueLine(
          val,
          'n0:Attribute',
          ' key="${_xmlAttr(key)}"',
          '        ',
          0,
        ),
      );
    }
    sb.write('      </n0:AttributeDictionary>\n');
  }
  sb.write('    </n0:AttributeDictionaries>\n');
  return sb.toString();
}

int _packedAverage(VffRgb rgb) =>
    (0xFF << 24) | ((rgb.$3 & 0xFF) << 16) | ((rgb.$2 & 0xFF) << 8) | (rgb.$1 & 0xFF);

String _pbrBlock(double xScale, double yScale) {
  return '    <mat:pbrMR xScale="${_xmlNumber(xScale)}" yScale="${_xmlNumber(yScale)}">\n'
      '      <mat:enable_metalness>0</mat:enable_metalness>\n'
      '      <mat:enable_roughness>0</mat:enable_roughness>\n'
      '      <mat:enable_normal>0</mat:enable_normal>\n'
      '      <mat:enable_occlusion>0</mat:enable_occlusion>\n'
      '      <mat:metallicFactor>1</mat:metallicFactor>\n'
      '      <mat:roughnessFactor>1</mat:roughnessFactor>\n'
      '      <mat:normalMapStyle>1</mat:normalMapStyle>\n'
      '      <mat:normalScale>1</mat:normalScale>\n'
      '      <mat:occlusionStrength>1</mat:occlusionStrength>\n'
      '      <mat:baseColorFactor>4294967295</mat:baseColorFactor>\n'
      '    </mat:pbrMR>\n';
}

/// Texture metadata embedded inside `material.xml`.
class VffTextureXmlSpec {
  final double width;
  final double height;
  final String filename;
  final String basename;

  const VffTextureXmlSpec({
    required this.width,
    required this.height,
    required this.filename,
    required this.basename,
  });
}

/// Build a `material.xml` entry matching SketchUp 2025's solid/textured/layer
/// layout, including optional `<n0:AttributeDictionaries>`.
Uint8List materialXml(
  String name, {
  VffRgb rgb = (255, 255, 255),
  bool layerColor = false,
  double opacity = 1.0,
  VffTextureXmlSpec? texture,
  List<VffAttributeDict> attributeDicts = const [],
}) {
  validateXmlName(name, 'material');
  final red = rgb.$1.clamp(0, 255);
  final green = rgb.$2.clamp(0, 255);
  final blue = rgb.$3.clamp(0, 255);
  final promo = layerColor ? '0' : '2';
  final clampedOpacity = opacity.clamp(0.0, 1.0);
  final String transAttr;
  final String useTrans;
  if (clampedOpacity >= 1.0) {
    transAttr = '0.5';
    useTrans = '0';
  } else {
    transAttr = _xmlNumber(1.0 - clampedOpacity);
    useTrans = '1';
  }
  final String typeAttr;
  final String hasTexture;
  final String block;
  if (texture == null) {
    typeAttr = '0';
    hasTexture = '0';
    block = _pbrBlock(1.0, 1.0);
  } else {
    validateXmlName(texture.filename, 'texture file');
    validateXmlName(texture.basename, 'texture file');
    final packed = _packedAverage((red, green, blue));
    typeAttr = '1';
    hasTexture = '1';
    block = '    <mat:texture textureFilename="${_xmlAttr(texture.filename)}" '
        'xScale="${_xmlNumber(texture.width)}" yScale="${_xmlNumber(texture.height)}" '
        'avgColor="$packed">\n'
        '      <mat:images>\n'
        '        <mat:image id="1" path="./${_xmlAttr(texture.basename)}" '
        'file_name="${_xmlAttr(texture.basename)}"/>\n'
        '      </mat:images>\n'
        '    </mat:texture>\n'
        '${_pbrBlock(texture.width, texture.height)}';
  }
  final attrsBlock = _materialAttributeDictionariesXml(attributeDicts);
  final typesNs = attrsBlock.isNotEmpty
      ? ' xmlns:n0="http://sketchup.google.com/schemas/1.0/types"'
      : '';
  final text = '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>\n'
      '<materialDocument xmlns="http://sketchup.google.com/schemas/sketchup/1.0/material" '
      'xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">\n'
      '  <mat:material name="${_xmlAttr(name)}" type="$typeAttr" workflow="0" '
      'colorRed="$red" colorGreen="$green" colorBlue="$blue" '
      'colorizeType="0" trans="$transAttr" useTrans="$useTrans" '
      'pbrPromoState="$promo" hasTexture="$hasTexture"$typesNs>\n'
      '$block'
      '$attrsBlock'
      '  </mat:material>\n'
      '</materialDocument>\n';
  return _utf8Bytes(text);
}

const int _folderMaxLength = 80;
const String _folderUnsafe = '*<>:|?/\\"\t\n\r';

/// SketchUp's archive folder for a material/tag name, before truncation.
String sanitizeFolder(String name) {
  final sb = StringBuffer();
  for (var i = 0; i < name.length; i++) {
    final ch = name[i];
    sb.write(_folderUnsafe.contains(ch) ? '_' : ch);
  }
  final folder = sb.toString();
  return folder.isEmpty ? '_' : folder;
}

String _truncateFolder(String folder) {
  var result = folder;
  while (result.length > _folderMaxLength) {
    result = result.substring(0, (2 * result.length) ~/ 3);
    if (result.length == _folderMaxLength) {
      result = result.substring(0, (2 * result.length) ~/ 3);
    }
  }
  return result.isEmpty ? '_' : result;
}

String _materialFolderFor(String name, Set<String> taken) {
  final base = _truncateFolder(sanitizeFolder(name));
  if (!taken.contains(base.toLowerCase())) {
    return base;
  }
  final stripped = name.replaceFirst(RegExp(r'^[A-Za-z]:'), '');
  final fallback = _truncateFolder(sanitizeFolder(stripped));
  var counter = 1;
  while (taken.contains('${fallback}_$counter'.toLowerCase())) {
    counter += 1;
  }
  return '${fallback}_$counter';
}

// ── Template options, camera/scene state & existing-def metadata ─────────

/// Internal deterministic/override options passed into [VffTemplate].
class VffTemplateOptions {
  int? guidSeed;
  int? saveTime;
  int? definitionTime;

  /// Either a 16-byte [Uint8List] (Windows GUID byte order) or a 32-hex-digit
  /// (optional hyphens) [String] copied verbatim as raw bytes.
  Object? modelGuid;

  VffTemplateOptions({
    this.guidSeed,
    this.saveTime,
    this.definitionTime,
    this.modelGuid,
  });
}

/// Metadata extracted from a definition already present in an input template.
class ExistingVffDefinitionInfo {
  final int? id;
  final String name;
  final bool isGroup;
  final List<double>? bounds;

  const ExistingVffDefinitionInfo({
    required this.id,
    required this.name,
    required this.isGroup,
    required this.bounds,
  });
}

class _VffCameraState {
  final Point3 eye;
  final Point3 target;
  final Point3 up;
  final bool perspective;
  final double fov;
  final double orthoHeight;

  const _VffCameraState({
    required this.eye,
    required this.target,
    required this.up,
    required this.perspective,
    required this.fov,
    required this.orthoHeight,
  });
}

class VffSceneState extends _VffCameraState {
  final String name;
  final List<int> hiddenLayers;

  const VffSceneState({
    required this.name,
    required super.eye,
    required super.target,
    required super.up,
    required super.perspective,
    required super.fov,
    required super.orthoHeight,
    required this.hiddenLayers,
  });
}

// ── VffTemplate ──────────────────────────────────────────────────────────

/// A VFF document (from [buildBlankVff] or a user template) parsed into an
/// editable record tree.
class VffTemplate {
  final VffTemplateOptions options;
  int _guidCounter = 0;

  late Uint8List header;
  late int headerOffsetPos;
  late List<ZipEntry> entries;
  late Map<String, ZipEntry> _byName;
  late VffRecord document;
  late Map<int, VffRecord> sections;
  late int nextId;

  final Map<String, int> layers = {};
  final Map<int, String> layerIds = {};
  final Map<String, String> _layerNames = {};

  final Map<String, int> materials = {};
  final Map<int, String> materialIds = {};
  final Map<String, String> _materialNames = {};
  final Map<int, (double, double)> textureSizes = {};
  final List<String> materialFolders = [];
  final Set<String> _materialFolderKeys = {};

  int? defaultLayerId;
  VffRgb _defaultLayerColor = defaultNewLayerColorRgb;
  Uint8List? _thumbnailPng;
  int? fontId;
  int? styleId;

  final List<VffSceneState> scenes = [];
  _VffCameraState? camera;

  late List<ExistingVffDefinitionInfo> definitions;
  final List<ZipEntry> newEntries = [];
  late Set<String> _entryNames;

  VffTemplate.fromBlankDocument(
    BlankDocumentVff doc, [
    VffTemplateOptions? options,
  ]) : options = options ?? VffTemplateOptions() {
    header = Uint8List.fromList(doc.header);
    headerOffsetPos = doc.headerVffOffset;
    entries = List<ZipEntry>.from(doc.entries);
    _byName = {for (final e in entries) e.name: e};
    final top = parseRecords(doc.modelDat, containers: modelContainers);
    document = top[0];
    sections = {};
    for (final child in document.children ?? const <VffRecord>[]) {
      sections.putIfAbsent(child.tag, () => child);
    }
    nextId = doc.initialNextId;
    layers[doc.defaultLayerName] = doc.defaultLayerId;
    layerIds[doc.defaultLayerId] = doc.defaultLayerName;
    _layerNames[doc.defaultLayerName.toLowerCase()] = doc.defaultLayerName;
    materialFolders.add(doc.defaultLayerMaterialFolder);
    _materialFolderKeys.add(doc.defaultLayerMaterialFolder.toLowerCase());
    defaultLayerId = doc.defaultLayerId;
    _defaultLayerColor = doc.defaultNewLayerRgb;
    _thumbnailPng = doc.thumbnailPng;
    fontId = doc.defaultFontId;
    styleId = doc.defaultStyleId;
    definitions = [];
    _entryNames = Set<String>.from(_byName.keys);
  }

  VffTemplate.fromBytes(
    Uint8List data, [
    VffTemplateOptions? options,
  ]) : options = options ?? VffTemplateOptions() {
    final zipOffset = findSublist(data, zipLocal);
    if (zipOffset < 0) {
      throw const FormatException('not a VFF file: no embedded ZIP archive');
    }
    headerOffsetPos = headerOffset(data);
    header = Uint8List.fromList(data.sublist(0, zipOffset));
    entries = entriesOf(data);
    _byName = {for (final e in entries) e.name: e};
    final modelEntry = _byName['model.dat'];
    if (modelEntry == null) {
      throw const FormatException('template has no model.dat');
    }
    if (!_byName.containsKey('meta/meta.dat')) {
      throw const FormatException('template has no meta/meta.dat');
    }
    final top = parseRecords(modelEntry.data, containers: modelContainers);
    if (top.length != 1 || top[0].tag != tDocument) {
      throw const FormatException(
        'template model.dat is not a single 0x01f4 document',
      );
    }
    document = top[0];
    sections = {};
    for (final child in document.children ?? const <VffRecord>[]) {
      sections.putIfAbsent(child.tag, () => child);
    }
    for (final requiredTag in const [
      tNextId,
      tEntities,
      tMaterials,
      tLayers,
      tDefinitions,
    ]) {
      if (!sections.containsKey(requiredTag)) {
        final hex = requiredTag.toRadixString(16).padLeft(4, '0');
        throw FormatException(
          'template is missing the 0x$hex section this writer edits',
        );
      }
    }
    nextId = _readNextId();
    for (final entry in entries) {
      if (entry.name.startsWith('materials/') &&
          entry.name.endsWith('/material.xml')) {
        final parts = entry.name.split('/');
        if (parts.length >= 3) {
          materialFolders.add(parts[1]);
          _materialFolderKeys.add(parts[1].toLowerCase());
        }
      }
    }
    _readLayers();
    _readMaterials();
    defaultLayerId = layers.isEmpty ? null : layers.values.first;
    _defaultLayerColor = defaultNewLayerColorRgb;
    _thumbnailPng = null;
    fontId = _readFontId();
    styleId = _readStyleId();
    definitions = _readDefinitions();
    _entryNames = Set<String>.from(_byName.keys);
  }

  /// Windows-order 16-byte GUID; random RFC 4122 v4 by default, or
  /// deterministic xorshift32 sequence when [VffTemplateOptions.guidSeed] is set.
  Uint8List guidBytes() {
    final seed = options.guidSeed;
    if (seed == null) {
      final bytes = Uint8List(16);
      for (var i = 0; i < 16; i++) {
        bytes[i] = _secureRandom.nextInt(256);
      }
      bytes[7] = (bytes[7] & 0x0F) | 0x40;
      bytes[8] = (bytes[8] & 0x3F) | 0x80;
      return bytes;
    }
    var state =
        ((seed & 0xFFFFFFFF) ^ ((_guidCounter * 0x9E3779B9) & 0xFFFFFFFF)) &
            0xFFFFFFFF;
    _guidCounter += 1;
    final out = Uint8List(16);
    final view = ByteData.sublistView(out);
    for (var i = 0; i < 4; i++) {
      state = (state ^ ((state << 13) & 0xFFFFFFFF)) & 0xFFFFFFFF;
      state = (state ^ (state >>> 17)) & 0xFFFFFFFF;
      state = (state ^ ((state << 5) & 0xFFFFFFFF)) & 0xFFFFFFFF;
      view.setUint32(i * 4, state, Endian.little);
    }
    return out;
  }

  Uint8List modelGuidBytes() {
    final supplied = options.modelGuid;
    if (supplied != null) {
      if (supplied is String) {
        final hex = supplied.replaceAll('-', '');
        if (hex.length != 32 || !RegExp(r'^[0-9a-fA-F]{32}$').hasMatch(hex)) {
          throw const FormatException('invalid modelGuid hex string');
        }
        final out = Uint8List(16);
        for (var i = 0; i < 16; i++) {
          out[i] = int.parse(hex.substring(i * 2, i * 2 + 2), radix: 16);
        }
        return out;
      }
      if (supplied is Uint8List) {
        if (supplied.length != 16) {
          throw const FormatException('modelGuid byte buffer must be 16 bytes');
        }
        return Uint8List.fromList(supplied);
      }
      throw const FormatException(
        'modelGuid must be a hex String or 16-byte Uint8List',
      );
    }
    return guidBytes();
  }

  int saveTime() =>
      options.saveTime ?? (DateTime.now().millisecondsSinceEpoch ~/ 1000);

  int definitionTime() =>
      options.definitionTime ?? (DateTime.now().millisecondsSinceEpoch ~/ 1000);

  int allocId() {
    final value = nextId;
    nextId += 1;
    return value;
  }

  int _readNextId() {
    final section = sections[tNextId]!;
    final wrapper = section.child(tNextIdWrap);
    if (wrapper == null) {
      throw const FormatException('template has no next-id record');
    }
    final value = wrapper.child(tNextIdVal);
    if (value == null) {
      throw const FormatException('template has an empty next-id record');
    }
    return vffReadVarint(value.payload);
  }

  VffRecord _materialList() {
    final section = sections[tMaterials]!;
    final wrapper = section.child(tMaterialSection);
    if (wrapper == null) {
      throw const FormatException('template materials section is malformed');
    }
    var list = wrapper.child(tMaterialList);
    if (list == null) {
      list = VffRecord(tMaterialList, children: []);
      wrapper.children ??= [];
      wrapper.children!.add(list);
    }
    list.children ??= [];
    return list;
  }

  VffRecord _layerList() {
    final section = sections[tLayers]!;
    final wrapper = section.child(tLayerSection);
    if (wrapper == null) {
      throw const FormatException('template layers section is malformed');
    }
    var list = wrapper.child(tLayerList);
    if (list == null) {
      list = VffRecord(tLayerList, children: []);
      wrapper.children ??= [];
      wrapper.children!.add(list);
    }
    list.children ??= [];
    return list;
  }

  VffRecord _definitionList() {
    final section = sections[tDefinitions]!;
    final wrapper = section.child(tDefinitionSection);
    if (wrapper == null) {
      throw const FormatException('template definitions section is malformed');
    }
    var list = wrapper.child(tDefinitionList);
    if (list == null) {
      list = VffRecord(tDefinitionList, children: []);
      wrapper.children ??= [];
      wrapper.children!.add(list);
    }
    list.children ??= [];
    return list;
  }

  void _readLayers() {
    for (final layer in _layerList().children ?? const <VffRecord>[]) {
      if (layer.tag != tLayer) continue;
      final id = _findEntityId(layer);
      final nameNode = layer.child(tLayerName);
      if (id == null || nameNode == null) continue;
      final name = utf8.decode(nameNode.payload, allowMalformed: true);
      layers.putIfAbsent(name, () => id);
      layerIds[id] = name;
      _layerNames.putIfAbsent(name.toLowerCase(), () => name);
    }
  }

  String _materialXmlName(String folder) {
    final entry = _byName['materials/$folder/material.xml'];
    if (entry == null) return folder;
    try {
      final doc = XmlDocument.parse(utf8.decode(entry.data));
      for (final elem in doc.descendants.whereType<XmlElement>()) {
        if (elem.localName == 'material') {
          final attr = elem.getAttribute('name');
          if (attr != null && attr.isNotEmpty) return attr;
        }
      }
    } catch (_) {
      // Fall back to folder name on malformed/non-standard material XML.
    }
    return folder;
  }

  void _readMaterials() {
    for (final mat in _materialList().children ?? const <VffRecord>[]) {
      if (mat.tag != tMaterial) continue;
      final id = _findEntityId(mat);
      final folderNode = mat.child(tMaterialName);
      if (id == null || folderNode == null) continue;
      final folder = utf8.decode(folderNode.payload, allowMalformed: true);
      final name = _materialXmlName(folder);
      materialIds[id] = name;
      materials[name] = id;
      _materialNames.putIfAbsent(name.toLowerCase(), () => name);
    }
  }

  List<ExistingVffDefinitionInfo> _readDefinitions() {
    final section = sections[tDefinitions];
    if (section == null) return [];
    final wrapper = section.child(tDefinitionSection);
    final listing = wrapper?.child(tDefinitionList);
    if (listing == null || listing.children == null) return [];
    final result = <ExistingVffDefinitionInfo>[];
    for (final def in listing.children!) {
      if (def.tag != tDefinition) continue;
      List<VffRecord> parts;
      try {
        parts = parseRecords(
          def.payload,
          containers: const {tDefinitionContainer, tDrawing, tEntityBase},
        );
      } on FormatException {
        continue;
      }
      VffRecord? container;
      VffRecord? nameNode;
      VffRecord? kindNode;
      for (final part in parts) {
        if (part.tag == tDefinitionContainer && container == null) {
          container = part;
        } else if (part.tag == tDefinitionName && nameNode == null) {
          nameNode = part;
        } else if (part.tag == tDefinitionKind && kindNode == null) {
          kindNode = part;
        }
      }
      final drawing = container?.child(tDrawing);
      final id = drawing != null ? _findEntityId(drawing) : null;
      final boundsNode = container?.child(tBounds);
      List<double>? bounds;
      if (boundsNode != null && boundsNode.payload.length == 48) {
        final view = ByteData.sublistView(boundsNode.payload);
        bounds = [
          for (var i = 0; i < 6; i++) view.getFloat64(i * 8, Endian.little),
        ];
      }
      final isGroup = kindNode != null &&
          kindNode.payload.isNotEmpty &&
          vffReadVarint(kindNode.payload) == 1;
      result.add(
        ExistingVffDefinitionInfo(
          id: id,
          name: nameNode != null
              ? utf8.decode(nameNode.payload, allowMalformed: true)
              : '',
          isGroup: isGroup,
          bounds: bounds,
        ),
      );
    }
    return result;
  }

  int? _readFontId() {
    final section = sections[tFonts];
    if (section == null) return null;
    List<VffRecord> nodes;
    try {
      nodes = parseRecords(
        section.payload,
        containers: const {0x4E20, 0x4E21, 0x5014, tEntityBase},
      );
    } on FormatException {
      return null;
    }
    for (final wrapper in nodes) {
      if (wrapper.tag != 0x4E20 || wrapper.children == null) continue;
      for (final pool in wrapper.children!) {
        if (pool.tag != 0x4E21 || pool.children == null) continue;
        for (final font in pool.children!) {
          if (font.tag == 0x5014) {
            final id = _findEntityId(font);
            if (id != null) return id;
          }
        }
      }
    }
    return null;
  }

  int? _readStyleId() {
    final section = sections[tStyles];
    if (section == null) return null;
    List<VffRecord> nodes;
    try {
      nodes = parseRecords(
        section.payload,
        containers: const {0x6978, 0x6979, 0x6B6C, tEntityBase},
      );
    } on FormatException {
      return null;
    }
    for (final wrapper in nodes) {
      if (wrapper.tag != 0x6978 || wrapper.children == null) continue;
      for (final pool in wrapper.children!) {
        if (pool.tag != 0x6979 || pool.children == null) continue;
        for (final style in pool.children!) {
          if (style.tag == 0x6B6C) {
            return _findEntityId(style);
          }
        }
      }
    }
    return null;
  }

  // -- adding materials / layers / definitions ----------------------------

  String _uniqueMaterialName(String name) {
    if (materials.containsKey(name)) return name;
    if (_materialNames.containsKey(name.toLowerCase())) {
      var counter = 1;
      while (_materialNames.containsKey('$name$counter'.toLowerCase())) {
        counter += 1;
      }
      return '$name$counter';
    }
    return name;
  }

  /// Register a solid-colour material and emit its `material.xml` entry.
  int addMaterial(
    String name,
    VffRgb rgb, {
    double opacity = 1.0,
    List<VffAttributeDict> attributeDicts = const [],
  }) {
    validateXmlName(name, 'material');
    final existing = materials[name];
    if (existing != null) return existing;
    final uniqueName = _uniqueMaterialName(name);
    final xml = materialXml(
      uniqueName,
      rgb: rgb,
      opacity: opacity,
      attributeDicts: attributeDicts,
    );
    final folder = _materialFolderFor(uniqueName, _materialFolderKeys);
    final id = allocId();
    _materialList().children!.add(_materialRecord(id, folder, 0));
    materialIds[id] = uniqueName;
    materialFolders.add(folder);
    _materialFolderKeys.add(folder.toLowerCase());
    materials[uniqueName] = id;
    _materialNames[uniqueName.toLowerCase()] = uniqueName;
    _addEntry('materials/$folder/material.xml', xml);
    return id;
  }

  /// Append an image-textured material and its two archive entries.
  int addTextureMaterial(
    String name,
    Uint8List image,
    String imageName,
    double width,
    double height,
    double opacity,
    VffRgb averageRgb,
    String textureFilename, {
    List<VffAttributeDict> attributeDicts = const [],
  }) {
    final existing = materials[name];
    if (existing != null) return existing;
    if (width <= 0.0 || height <= 0.0) {
      throw SkpWriteError("a texture's applied size must be positive");
    }
    final uniqueName = _uniqueMaterialName(name);
    final xml = materialXml(
      uniqueName,
      rgb: averageRgb,
      opacity: opacity,
      texture: VffTextureXmlSpec(
        width: width,
        height: height,
        filename: textureFilename,
        basename: imageName,
      ),
      attributeDicts: attributeDicts,
    );
    final folder = _materialFolderFor(uniqueName, _materialFolderKeys);
    final id = allocId();
    _materialList().children!.add(_materialRecord(id, folder, 0));
    materialIds[id] = uniqueName;
    materialFolders.add(folder);
    _materialFolderKeys.add(folder.toLowerCase());
    materials[uniqueName] = id;
    _materialNames[uniqueName.toLowerCase()] = uniqueName;
    textureSizes[id] = (width, height);
    _addEntry('materials/$folder/$imageName', image, flag: 0x0000);
    _addEntry('materials/$folder/material.xml', xml);
    return id;
  }

  /// Register a tag/layer and emit its `Layer_<name>/material.xml` entry.
  int addLayer(
    String name, {
    VffRgb? color,
    bool hidden = false,
    List<VffAttributeDict> attributeDicts = const [],
  }) {
    validateXmlName(name, 'tag');
    final existing = layers[name];
    if (existing != null) return existing;
    final existingCaseName = _layerNames[name.toLowerCase()];
    if (existingCaseName != null) {
      return layers[existingCaseName]!;
    }
    final attrRec = _attributeContainer(attributeDicts: attributeDicts);
    final colour = color ?? _defaultLayerColor;
    final id = allocId();
    final materialId = allocId();
    final folder = _materialFolderFor('Layer_$name', _materialFolderKeys);
    materialFolders.add(folder);
    _materialFolderKeys.add(folder.toLowerCase());
    final layer = VffRecord(
      tLayer,
      children: [
        _entityBase(id, attrRec),
        vffRecord(tLayerName, _utf8Bytes(name)),
        vffRecord(tLayerHidden, vffU8(hidden ? 1 : 0)),
        VffRecord(
          tLayerMaterial,
          children: [_materialRecord(materialId, folder, 1)],
        ),
        vffRecord(tLayerTail, vffU32(0)),
      ],
    );
    _layerList().children!.add(layer);
    layers[name] = id;
    layerIds[id] = name;
    _layerNames[name.toLowerCase()] = name;
    _addEntry(
      'materials/$folder/material.xml',
      materialXml('Layer_$name', rgb: colour, layerColor: true),
    );
    return id;
  }

  /// Append a finalized component/group definition to `0x01F9`.
  int addDefinition(
    VffRecord container,
    String name,
    int containerId, {
    int kind = 0,
    Uint8List? guid,
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
  }) {
    final def = _definitionRecord(
      container,
      name,
      guid ?? guidBytes(),
      definitionTime(),
      kind: kind,
      alwaysFacesCamera: alwaysFacesCamera,
      shadowsFaceSun: shadowsFaceSun,
    );
    _definitionList().children!.add(def);
    return containerId;
  }

  void _addEntry(String name, Uint8List data, {int flag = 0x0006}) {
    if (_entryNames.contains(name)) {
      throw StateError('archive entry already exists: $name');
    }
    _entryNames.add(name);
    newEntries.add(ZipEntry(name, data, flag: flag));
  }

  // -- scenes & start camera ----------------------------------------------

  static Point3 _orthogonalUp(Point3 up, Point3 direction) {
    final length = vffHypot3(direction.$1, direction.$2, direction.$3);
    if (!length.isFinite) {
      throw SkpWriteError('scene camera values must be finite numbers');
    }
    if (length == 0.0) {
      throw SkpWriteError('scene camera eye and target coincide');
    }
    final dx = direction.$1 / length;
    final dy = direction.$2 / length;
    final dz = direction.$3 / length;
    final dot = vffSum3(up.$1 * dx, up.$2 * dy, up.$3 * dz);
    final px = up.$1 - dot * dx;
    final py = up.$2 - dot * dy;
    final pz = up.$3 - dot * dz;
    final plen = vffHypot3(px, py, pz);
    if (!plen.isFinite) {
      throw SkpWriteError('scene camera values must be finite numbers');
    }
    if (plen < 1e-9) {
      throw SkpWriteError(
        'scene up vector is zero or parallel to the view direction',
      );
    }
    return (px / plen, py / plen, pz / plen);
  }

  static Point3 _defaultUp(Point3 eye, Point3 target) {
    final direction = (
      target.$1 - eye.$1,
      target.$2 - eye.$2,
      target.$3 - eye.$3,
    );
    final length = vffHypot3(direction.$1, direction.$2, direction.$3);
    if (!length.isFinite || length == 0.0) {
      throw SkpWriteError('scene camera values must be finite numbers');
    }
    final dz = direction.$3 / length;
    final seed = dz.abs() > 0.999 ? (0.0, 1.0, 0.0) : (0.0, 0.0, 1.0);
    return _orthogonalUp(seed, direction);
  }

  void addScene(
    String name,
    Point3 eye,
    Point3 target,
    Point3? up, {
    required bool perspective,
    required double fov,
    required double orthoHeight,
    required List<int> hiddenLayers,
  }) {
    if (name.isEmpty) {
      throw SkpWriteError('a scene needs a name');
    }
    if (scenes.any((s) => s.name == name)) {
      throw SkpWriteError("a scene named '$name' already exists");
    }
    if (!(fov > 0.0 && fov < 180.0)) {
      throw SkpWriteError('scene field of view must be between 0 and 180 degrees');
    }
    if (!(orthoHeight > 0.0)) {
      throw SkpWriteError('scene ortho_height must be positive');
    }
    final dedupHidden = <int>[];
    final seen = <int>{};
    for (final id in hiddenLayers) {
      if (!layerIds.containsKey(id)) {
        throw SkpWriteError('unknown layer handle: $id');
      }
      if (seen.add(id)) dedupHidden.add(id);
    }
    final direction = (
      target.$1 - eye.$1,
      target.$2 - eye.$2,
      target.$3 - eye.$3,
    );
    if (direction.$1 == 0.0 && direction.$2 == 0.0 && direction.$3 == 0.0) {
      throw SkpWriteError('scene camera eye and target coincide');
    }
    final corrected = up == null
        ? _defaultUp(eye, target)
        : _orthogonalUp(up, direction);
    scenes.add(
      VffSceneState(
        name: name,
        eye: eye,
        target: target,
        up: corrected,
        perspective: perspective,
        fov: fov,
        orthoHeight: orthoHeight,
        hiddenLayers: dedupHidden,
      ),
    );
  }

  void setCamera(
    Point3 eye,
    Point3 target,
    Point3? up, {
    bool perspective = true,
    double fov = 35.0,
    double orthoHeight = 200.0,
  }) {
    final direction = (
      target.$1 - eye.$1,
      target.$2 - eye.$2,
      target.$3 - eye.$3,
    );
    final corrected = up == null
        ? _defaultUp(eye, target)
        : _orthogonalUp(up, direction);
    camera = _VffCameraState(
      eye: eye,
      target: target,
      up: corrected,
      perspective: perspective,
      fov: fov,
      orthoHeight: orthoHeight,
    );
  }

  VffRecord _cameraTemplate() {
    final section = sections[tCameraModel];
    if (section == null) {
      throw SkpWriteError('the template has no camera section');
    }
    var cam = section.child(tCamera);
    if (cam == null && section.payload.isNotEmpty) {
      try {
        final nodes = parseRecords(section.payload, containers: const {tCamera});
        for (final node in nodes) {
          if (node.tag == tCamera) {
            cam = node;
            break;
          }
        }
      } on FormatException {
        cam = null;
      }
    }
    if (cam == null || cam.children == null) {
      throw SkpWriteError('the template camera record is malformed');
    }
    return cam;
  }

  VffRecord _cameraRecord(_VffCameraState cam) {
    final tmpl = _cameraTemplate();
    final replacements = <int, Uint8List>{
      tCameraEye: vffF64s([cam.eye.$1, cam.eye.$2, cam.eye.$3]),
      tCameraTarget: vffF64s([cam.target.$1, cam.target.$2, cam.target.$3]),
      tCameraUp: vffF64s([cam.up.$1, cam.up.$2, cam.up.$3]),
      tCameraPerspective: vffU8(cam.perspective ? 1 : 0),
      tCameraFov: vffF64s([cam.fov]),
      tCameraHeight: vffF64s([cam.orthoHeight]),
    };
    final children = <VffRecord>[
      for (final child in tmpl.children ?? const <VffRecord>[])
        VffRecord(child.tag, payload: replacements[child.tag] ?? child.payload),
    ];
    return VffRecord(tCamera, children: children);
  }

  VffRecord? _buildPages() {
    if (scenes.isEmpty) return null;
    final section = sections[tPagesModel];
    if (section == null) return null;
    if (section.children == null) {
      try {
        section.children = parseRecords(
          section.payload,
          containers: const {tPageList, tPageItems, tPage, tPageBase},
        );
      } on FormatException {
        section.children = [];
      }
      section.payload = Uint8List(0);
    }
    var listRecord = section.child(tPageList);
    if (listRecord == null) {
      listRecord = VffRecord(
        tPageList,
        children: [VffRecord(tPageItems, children: [])],
      );
      section.children!.add(listRecord);
    }
    var items = listRecord.child(tPageItems);
    if (items == null) {
      items = VffRecord(tPageItems, children: []);
      listRecord.children ??= [];
      listRecord.children!.add(items);
    }
    items.children ??= [];

    final pageIds = <int>[];
    for (final existing in items.children!) {
      final base = existing.child(tPageBase);
      final id = base != null ? _findEntityId(base) : null;
      if (id != null) pageIds.add(id);
    }
    final stylePayload = styleId != null ? vffVarint(styleId!) : Uint8List(0);
    final renderingPayload = sections[tRendering]?.payload ?? Uint8List(0);
    final shadowsPayload = sections[tShadows]?.payload ?? Uint8List(0);
    final axesPayload = sections[tAxes]?.payload ?? Uint8List(0);

    for (final scene in scenes) {
      final pageId = allocId();
      final hiddenPayload = vffIdList(scene.hiddenLayers);
      final page = VffRecord(
        tPage,
        children: [
          VffRecord(
            tPageBase,
            children: [
              _entityBase(pageId),
              vffRecord(tPageName, _utf8Bytes(scene.name)),
            ],
          ),
          vffRecord(tPageProperties, vffU32(1 | 2 | 4 | 8 | 32)),
          VffRecord(tPageCamera, children: [_cameraRecord(scene)]),
          vffRecord(tPageFlagsEmpty),
          vffRecord(tPageStyle, stylePayload),
          vffRecord(tPageRendering, renderingPayload),
          vffRecord(tPageShadows, shadowsPayload),
          VffRecord(
            tPageStyleFlags,
            children: [
              vffRecord(tPageEnvIbl, vffU8(0)),
              vffRecord(tPageEnvDraw, vffU8(0)),
              vffRecord(tPageEnvRotation, vffF32(0.0)),
              vffRecord(tPageEnvReflection, vffF32(1.0)),
              vffRecord(tPageEnvSkyExposure, vffF32(1.0)),
              vffRecord(tPageEnvAoEnable, vffU8(0)),
              vffRecord(tPageEnvAoDistance, vffF32(0.0)),
              vffRecord(tPageEnvAoIntensity, vffF32(0.0)),
            ],
          ),
          vffRecord(tPageAxes, axesPayload),
          vffRecord(tPageHiddenLayers, hiddenPayload),
          vffRecord(tPageEmptyA),
          vffRecord(tPageEmptyB),
          vffRecord(tPageAnimation, vffU8(1)),
          vffRecord(tPageDisplayName, _utf8Bytes(scene.name)),
          vffRecord(tPageTransition, vffF64s([-1.0])),
          vffRecord(tPageDelay, vffF64s([-1.0])),
          vffRecord(tPageThumbnailFlag, vffU8(1)),
        ],
      );
      items.children!.add(page);
      pageIds.add(pageId);
    }
    if (pageIds.isNotEmpty) {
      final selected = listRecord.child(tPageSelected);
      if (selected == null) {
        listRecord.children ??= [];
        listRecord.children!.add(
          vffRecord(tPageSelected, vffVarint(pageIds.first)),
        );
      } else {
        selected.payload = vffVarint(pageIds.first);
      }
    }
    return section;
  }

  void _patchModelCamera() {
    final cam = camera ??
        const _VffCameraState(
          eye: defaultVffCameraEye,
          target: defaultVffCameraTarget,
          up: defaultVffCameraUp,
          perspective: defaultVffCameraPerspective,
          fov: defaultVffCameraFov,
          orthoHeight: defaultVffCameraOrthoHeight,
        );
    final section = sections[tCameraModel];
    if (section == null) return;
    section.children = [_cameraRecord(cam)];
    section.payload = Uint8List(0);
  }

  // -- meta.dat & final build ---------------------------------------------

  Uint8List _metaBytes() {
    final metaEntry = _byName['meta/meta.dat'];
    if (metaEntry == null) {
      throw const FormatException('template has no meta/meta.dat');
    }
    final records = parseRecords(metaEntry.data, containers: metaContainers);
    if (records.length != 1 || records[0].tag != tMeta) {
      throw const FormatException(
        'template meta.dat is not a single 0x0064 record',
      );
    }
    final root = records[0];
    final guid = root.child(tMetaGuid);
    if (guid == null) {
      throw const FormatException('template meta.dat has no model GUID');
    }
    guid.payload = modelGuidBytes();

    final history = root.child(tMetaHistory);
    if (history != null) {
      final wrappers = history.child(tMetaHistoryInner);
      final historyEntry = wrappers?.child(tMetaHistoryEntry);
      final items =
          historyEntry?.childrenWith(tMetaHistoryItem) ?? const <VffRecord>[];
      if (items.isNotEmpty) {
        final stamp = items.last.child(tMetaHistoryTime);
        if (stamp != null) {
          stamp.payload = vffU32(saveTime() & 0xFFFFFFFF);
        }
      }
    }
    return encodeRecords(records);
  }

  /// The model's own `0x1388` root entity container.
  VffRecord get rootContainer {
    final section = sections[tEntities]!;
    final container = section.child(tDefinitionContainer);
    if (container == null || container.children == null) {
      throw const FormatException('template model has no root entity container');
    }
    return container;
  }

  /// Finalize the edited document and assemble the complete `.skp` bytes.
  Uint8List build() {
    _buildPages();
    if (camera != null) {
      _patchModelCamera();
    }
    final nextSection = sections[tNextId]!;
    nextSection.children = [
      VffRecord(
        tNextIdWrap,
        children: [vffRecord(tNextIdVal, vffVarint(nextId))],
      ),
    ];
    final modelDat = document.encode();
    if (modelDat.length > 0xFFFFFFFF) {
      throw const FormatException('model.dat is too large to write');
    }

    final meta = _metaBytes();

    final thumbnails = <ZipEntry>[];
    final materialEntries = <ZipEntry>[];
    final others = <ZipEntry>[];

    for (final entry in entries) {
      if (entry.name == 'model.dat' || entry.name == 'meta/meta.dat') {
        continue;
      }
      if (entry.name == 'meta/model_thumbnail.png' ||
          entry.name == 'meta/preview_thumbnail.png') {
        thumbnails.add(ZipEntry(entry.name, entry.data, flag: 0x0000));
      } else if (entry.name.startsWith('materials/')) {
        materialEntries.add(entry);
      } else {
        others.add(entry);
      }
    }

    if (thumbnails.length < 2) {
      final fallbackPng = _thumbnailPng ?? buildPlainPng();
      final existingNames = {for (final e in thumbnails) e.name};
      for (final name in const [
        'meta/model_thumbnail.png',
        'meta/preview_thumbnail.png',
      ]) {
        if (!existingNames.contains(name)) {
          thumbnails.add(ZipEntry(name, fallbackPng, flag: 0x0000));
        }
      }
    }
    final orderedThumbnails = [
      thumbnails.firstWhere((e) => e.name == 'meta/model_thumbnail.png'),
      thumbnails.firstWhere((e) => e.name == 'meta/preview_thumbnail.png'),
    ];

    final finalEntries = <ZipEntry>[
      ...orderedThumbnails,
      ZipEntry('meta/meta.dat', meta, flag: 0x0006),
      ...materialEntries,
      ...newEntries,
      ...others,
      ZipEntry('model.dat', modelDat, flag: 0x0006),
    ];
    return buildSkp(header, finalEntries);
  }
}

// ── Entity containers ────────────────────────────────────────────────────

/// Build vertices/edges/faces/curves/instances/groups/annotations inside one
/// `0x1388` container.
class VffEntityEditor {
  final VffTemplate template;
  final bool fresh;
  final VffRecord container;
  final int? containerId;

  final Map<Point3, int> vertices = {};
  final Map<(int, int), (int, int)> edges = {};
  final List<int> order = [];
  List<double>? bounds;
  int? activeSection;
  final Map<int, VffRecord> _pools = {};
  late List<int> _existingOrderList;
  late Set<int> _existingOrder;

  VffEntityEditor(
    this.template, {
    VffRecord? container,
    this.containerId,
    List<VffAttributeDict> attributes = const [],
  })  : fresh = container == null,
        container = container ??
            _blankContainer(
              containerId,
              _attributeContainer(attributeDicts: attributes),
            ) {
    for (final child in this.container.children ?? const <VffRecord>[]) {
      if (_poolTagSet.contains(child.tag) && child.children != null) {
        _pools[child.tag] = child;
      }
    }
    _existingOrderList = _readOrder();
    _existingOrder = Set<int>.from(_existingOrderList);
  }

  static VffRecord _blankContainer(int? containerId, VffRecord? attributes) {
    return VffRecord(
      tDefinitionContainer,
      children: [
        _drawing(containerId, attributes: attributes),
        VffRecord(tEmpty, children: []),
        _emptyRelationships(),
        vffRecord(tFlagsContainer, vffU8(0)),
      ],
    );
  }

  List<int> _readOrder() {
    final ord = container.child(tOrder);
    if (ord == null || ord.children != null) return [];
    try {
      return vffDecodeIdList(ord.payload);
    } on FormatException {
      return [];
    }
  }

  VffRecord _pool(int tag) =>
      _pools.putIfAbsent(tag, () => VffRecord(tag, children: []));

  void _extendBounds(Point3 point) {
    final (x, y, z) = point;
    final b = bounds;
    if (b == null) {
      bounds = [x, y, z, x, y, z];
      return;
    }
    b[0] = min(b[0], x);
    b[1] = min(b[1], y);
    b[2] = min(b[2], z);
    b[3] = max(b[3], x);
    b[4] = max(b[4], y);
    b[5] = max(b[5], z);
  }

  /// Deduplicate and emit a `0x09C4` vertex record.
  int addVertex(Point3 point) {
    final existing = vertices[point];
    if (existing != null) return existing;
    final id = template.allocId();
    final vertex = VffRecord(
      tVertex,
      children: [
        _entityBase(id),
        vffRecord(tPoint, vffF64s([point.$1, point.$2, point.$3])),
      ],
    );
    _pool(tVertices).children!.add(vertex);
    vertices[point] = id;
    _extendBounds(point);
    return id;
  }

  /// Deduplicate and emit a `0x0BB8` edge record; returns `(edgeId, forward)`.
  (int, bool) addEdge(
    int start,
    int end,
    int? layer, {
    int flags = 0x06,
    int? curve,
  }) {
    final key = start <= end ? (start, end) : (end, start);
    final existing = edges[key];
    if (existing != null) {
      final (id, storedStart) = existing;
      return (id, storedStart == start);
    }
    final id = template.allocId();
    final children = <VffRecord>[
      _drawing(id, layer: layer, flags: flags),
      vffRecord(tEdgeStart, vffVarint(start)),
      vffRecord(tEdgeEnd, vffVarint(end)),
    ];
    if (curve != null) {
      children.add(vffRecord(tEdgeCurve, vffVarint(curve)));
    }
    _pool(tEdges).children!.add(VffRecord(tEdge, children: children));
    edges[key] = (id, start);
    order.add(id);
    return (id, true);
  }

  List<double> _uvPlacement(
    List<(Point3, (double, double))> pins,
    int? material,
    Point3 normal,
  ) {
    final size = material != null ? template.textureSizes[material] : null;
    final (tileW, tileH) = size ?? (1.0, 1.0);
    try {
      return uvMatrixFromPins(pins, normal, tileW, tileH);
    } on FormatException catch (exc) {
      throw SkpWriteError(exc.message);
    }
  }

  VffRecord? _faceAttributeBlock(
    List<VffAttributeDict> attributes,
    List<(Point3, (double, double))>? frontUv,
    List<(Point3, (double, double))>? backUv,
    int? material,
    int? backMaterial,
    Point3 normal,
  ) {
    VffRecord? uvCoords;
    if (frontUv != null || backUv != null) {
      final frontMatrix =
          frontUv == null ? null : _uvPlacement(frontUv, material, normal);
      final backMatrix =
          backUv == null ? null : _uvPlacement(backUv, backMaterial, normal);
      uvCoords = uvAttribute(front: frontMatrix, back: backMatrix);
    }
    return _attributeContainer(attributeDicts: attributes, uv: uvCoords);
  }

  /// Throw before geometry is added if attributes/UV cannot be encoded.
  void validateFaceAttributes(
    List<VffAttributeDict> attributes,
    List<(Point3, (double, double))>? frontUv,
    List<(Point3, (double, double))>? backUv,
    int? material,
    int? backMaterial,
    Point3 normal,
  ) {
    _faceAttributeBlock(
      attributes,
      frontUv,
      backUv,
      material,
      backMaterial,
      normal,
    );
  }

  /// Emit a `0x0DAC` face record (and its loops/edges/vertices).
  int addFace(
    List<Point3> outer, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    List<List<Point3>> holes = const [],
    int edgeFlags = 0x06,
    List<(Point3, (double, double))>? frontUv,
    List<(Point3, (double, double))>? backUv,
    List<VffAttributeDict> attributes = const [],
  }) {
    if (outer.length < 3) {
      throw const FormatException('a face needs at least three points');
    }
    final normal = vffUnitNormal(vffNewellNormal(outer));
    final planeD = -(normal.$1 * outer[0].$1 +
        normal.$2 * outer[0].$2 +
        normal.$3 * outer[0].$3);
    final rings = <List<Point3>>[outer];
    for (final hole in holes) {
      if (hole.length < 3) {
        throw const FormatException('a hole needs at least three points');
      }
      var ring = List<Point3>.from(hole);
      for (var i = 0; i < ring.length; i++) {
        if (ring[i] == ring[(i + 1) % ring.length]) {
          throw const FormatException('a face ring has a repeated adjacent point');
        }
      }
      final holeNormal = vffNewellNormal(ring);
      final dot = holeNormal.$1 * normal.$1 +
          holeNormal.$2 * normal.$2 +
          holeNormal.$3 * normal.$3;
      if (dot > 0.0) {
        ring = ring.reversed.toList();
      }
      rings.add(ring);
    }
    for (var i = 0; i < outer.length; i++) {
      if (outer[i] == outer[(i + 1) % outer.length]) {
        throw const FormatException('a face ring has a repeated adjacent point');
      }
    }

    final attributeBlock = _faceAttributeBlock(
      attributes,
      frontUv,
      backUv,
      material,
      backMaterial,
      normal,
    );

    final loops = <VffRecord>[];
    for (final ring in rings) {
      final uses = <VffRecord>[];
      for (var i = 0; i < ring.length; i++) {
        final start = addVertex(ring[i]);
        final end = addVertex(ring[(i + 1) % ring.length]);
        final (edgeId, forward) = addEdge(start, end, layer, flags: edgeFlags);
        uses.add(
          VffRecord(
            tEdgeUse,
            children: [
              vffRecord(tEdgeUseId, vffVarint(edgeId)),
              vffRecord(tEdgeUseForward, vffU8(forward ? 0 : 1)),
            ],
          ),
        );
      }
      loops.add(
        VffRecord(
          tLoop,
          children: [VffRecord(tLoopEdges, children: uses)],
        ),
      );
    }

    final id = template.allocId();
    final flags = 0x06 | (hidden ? 0x01 : 0);
    final children = <VffRecord>[
      _drawing(
        id,
        material: material,
        layer: layer,
        flags: flags,
        attributes: attributeBlock,
      ),
      vffRecord(tPlane, vffF64s([normal.$1, normal.$2, normal.$3, planeD])),
      VffRecord(tLoops, children: loops),
    ];
    if (backMaterial != null && backMaterial != 0) {
      children.add(vffRecord(tBackMaterial, vffVarint(backMaterial)));
    }
    _pool(tFaces).children!.add(VffRecord(tFace, children: children));
    order.add(id);
    return id;
  }

  /// Emit a `0x1964` component instance record inside `0x138C`.
  int addInstance(
    int definitionContainerId,
    List<double> matrix13, {
    List<double>? definitionBounds,
    String name = '',
    int? material,
    int? layer,
    bool hidden = false,
    List<VffAttributeDict> attributes = const [],
  }) {
    final attrBlock = _attributeContainer(attributeDicts: attributes);
    final id = template.allocId();
    final flags = 0x06 | (hidden ? 0x01 : 0);
    final instance = VffRecord(
      tInstance,
      children: [
        _drawing(
          id,
          material: material,
          layer: layer,
          flags: flags,
          attributes: attrBlock,
        ),
        vffRecord(tInstanceName, _utf8Bytes(name)),
        vffRecord(tInstanceTransform, vffF64s(matrix13)),
        vffRecord(tInstanceDefinition, vffVarint(definitionContainerId)),
        vffRecord(tInstanceGuid, template.guidBytes()),
      ],
    );
    _pool(tComponents).children!.add(instance);
    order.add(id);
    if (definitionBounds != null) {
      for (final corner in _boxCorners(definitionBounds)) {
        _extendBounds(_transformPoint(corner, matrix13));
      }
    }
    return id;
  }

  /// Emit a `0x1D4C` group placement inside `0x138D`.
  int addGroup(
    int definitionContainerId,
    List<double> matrix13, {
    List<double>? definitionBounds,
    String name = '',
    int? material,
    int? layer,
    bool hidden = false,
    List<VffAttributeDict> attributes = const [],
  }) {
    final attrBlock = _attributeContainer(attributeDicts: attributes);
    final id = template.allocId();
    final flags = 0x06 | (hidden ? 0x01 : 0);
    final instance = VffRecord(
      tInstance,
      children: [
        _drawing(
          id,
          material: material,
          layer: layer,
          flags: flags,
          attributes: attrBlock,
        ),
        vffRecord(tInstanceName, _utf8Bytes(name)),
        vffRecord(tInstanceTransform, vffF64s(matrix13)),
        vffRecord(tInstanceDefinition, vffVarint(definitionContainerId)),
        vffRecord(tInstanceGuid, template.guidBytes()),
      ],
    );
    _pool(tGroups).children!.add(VffRecord(tGroup, children: [instance]));
    order.add(id);
    if (definitionBounds != null) {
      for (final corner in _boxCorners(definitionBounds)) {
        _extendBounds(_transformPoint(corner, matrix13));
      }
    }
    return id;
  }

  int _requireFontId() {
    final font = template.fontId;
    if (font == null) {
      throw SkpWriteError('the template has no font record to reference');
    }
    return font;
  }

  static VffRecord _freeConnection(Point3 point) {
    return VffRecord(
      tConnection,
      children: [
        vffRecord(tConnectionType, vffU32(1)),
        vffRecord(tConnectionPoint, vffF64s([point.$1, point.$2, point.$3])),
        VffRecord(
          tConnectionRefA,
          children: [
            VffRecord(tConnectionRef, children: [vffRecord(tConnectionPath)]),
          ],
        ),
        VffRecord(
          tConnectionRefB,
          children: [
            VffRecord(tConnectionRef, children: [vffRecord(tConnectionPath)]),
          ],
        ),
      ],
    );
  }

  /// Emit a `0x55F0` text annotation inside `0x1398`.
  int addText(
    String text,
    Point3 point,
    Point3 labelPoint, {
    int leaderType = 2,
    int arrowType = 3,
    (double, double)? screenPosition,
    bool displayLeader = true,
    int? layer,
    bool hidden = false,
  }) {
    final font = _requireFontId();
    final id = template.allocId();
    final (sx, sy) = screenPosition ?? (0.0, 0.0);
    final item = VffRecord(
      tText,
      children: [
        _drawing(id, layer: layer, flags: 0x06 | (hidden ? 0x01 : 0)),
        vffRecord(tTextString, _utf8Bytes(text)),
        vffRecord(tTextEmpty),
        vffRecord(tTextZeroA, vffF64s([sx])),
        vffRecord(tTextZeroB, vffF64s([sy])),
        VffRecord(tTextAnchor, children: [_freeConnection(point)]),
        vffRecord(
          tTextVector,
          vffF64s([labelPoint.$1, labelPoint.$2, labelPoint.$3]),
        ),
        vffRecord(tTextOne, vffU8(1)),
        vffRecord(tTextUp, vffF64s([0.0, 0.0, 1.0])),
        vffRecord(tTextZero, vffU8(0)),
        vffRecord(tTextFont, vffVarint(font)),
        vffRecord(tTextArrow, vffU32(arrowType)),
        vffRecord(tTextLeaderFlagA, vffU32(1)),
        vffRecord(tTextLeaderFlag, vffU8(displayLeader ? 1 : 0)),
        vffRecord(tTextLeaderType, vffU32(leaderType)),
        vffRecord(tTextScreen, vffU32(screenPosition != null ? 1 : 0)),
      ],
    );
    _pool(tTexts).children!.add(item);
    order.add(id);
    return id;
  }

  /// Emit a `0x5BCC` linear dimension inside `0x1399`.
  int addDimension(
    Point3 p1,
    Point3 p2,
    Point3 normal,
    Point3 xaxis,
    double offset, {
    required int axis,
    int? layer,
    bool hidden = false,
    String text = '',
  }) {
    final font = _requireFontId();
    final id = template.allocId();
    final item = VffRecord(
      tDimension,
      children: [
        VffRecord(
          tDimensionHead,
          children: [
            _drawing(id, layer: layer, flags: 0x06 | (hidden ? 0x01 : 0)),
            vffRecord(tDimensionHeadEmpty, _utf8Bytes(text)),
            vffRecord(tDimensionFont, vffVarint(font)),
            vffRecord(tDimensionHeadFlag, vffU8(0)),
            vffRecord(tDimensionHeadArrow, vffU32(3)),
          ],
        ),
        VffRecord(tDimStart, children: [_freeConnection(p1)]),
        VffRecord(tDimEnd, children: [_freeConnection(p2)]),
        vffRecord(tDimNormal, vffF64s([normal.$1, normal.$2, normal.$3])),
        vffRecord(tDimXaxis, vffF64s([xaxis.$1, xaxis.$2, xaxis.$3])),
        vffRecord(tDimAxis, vffU32(axis)),
        vffRecord(tDimZero, vffF64s([0.0])),
        vffRecord(tDimOffset, vffF64s([offset])),
        vffRecord(tDimArrow, vffU32(3)),
      ],
    );
    _pool(tDimensions).children!.add(item);
    order.add(id);
    return id;
  }

  /// Emit a `0x4269` construction line inside `0x1391`.
  int addGuideLine(
    Point3 point,
    Point3 direction,
    double startParam,
    double endParam, {
    int? layer,
    bool hidden = false,
  }) {
    final id = template.allocId();
    final item = VffRecord(
      tGuideLine,
      children: [
        VffRecord(
          tAnnotationBase,
          children: [
            _drawing(id, layer: layer, flags: 0x06 | (hidden ? 0x01 : 0)),
          ],
        ),
        vffRecord(
          tGuideBody,
          vffF64s([
            point.$1,
            point.$2,
            point.$3,
            direction.$1,
            direction.$2,
            direction.$3,
            startParam,
            endParam,
          ]),
        ),
        vffRecord(tGuideStipple, vffU16(0xFFFF)),
      ],
    );
    _pool(tGuideLines).children!.add(item);
    order.add(id);
    return id;
  }

  /// Emit a `0x426C` construction point inside `0x1392`.
  int addGuidePoint(
    Point3 position, {
    int? layer,
    bool hidden = false,
  }) {
    final id = template.allocId();
    final item = VffRecord(
      tGuidePoint,
      children: [
        VffRecord(
          tAnnotationBase,
          children: [
            _drawing(id, layer: layer, flags: 0x06 | (hidden ? 0x01 : 0)),
          ],
        ),
        vffRecord(
          tGuidePosition,
          vffF64s([position.$1, position.$2, position.$3]),
        ),
        vffRecord(tGuideAnchor, vffF64s([0.0, 0.0, 0.0])),
        vffRecord(tGuideTail, vffU8(0)),
      ],
    );
    _pool(tGuidePoints).children!.add(item);
    order.add(id);
    _extendBounds(position);
    return id;
  }

  /// Emit a `0x445C` section plane inside `0x1393`.
  int addSectionPlane(
    Point3 point,
    Point3 normal, {
    String name = '',
    String symbol = '',
    bool active = false,
    int? layer,
    bool hidden = false,
    bool locked = false,
  }) {
    final nlen = vffHypot3(normal.$1, normal.$2, normal.$3);
    if (!nlen.isFinite || nlen == 0.0) {
      throw SkpWriteError('addSectionPlane: normal must be nonzero');
    }
    final a = normal.$1 / nlen;
    final b = normal.$2 / nlen;
    final c = normal.$3 / nlen;
    final d = -(a * point.$1 + b * point.$2 + c * point.$3);
    if (!d.isFinite) {
      throw SkpWriteError(
        'addSectionPlane: section plane offset must be finite',
      );
    }
    final id = template.allocId();
    final flags = 0x06 | (hidden ? 0x01 : 0) | (locked ? 0x20 : 0);
    final item = VffRecord(
      tSection,
      children: [
        _drawing(id, layer: layer, flags: flags),
        vffRecord(tSectionPlane, vffF64s([a, b, c, d])),
        vffRecord(tSectionName, _utf8Bytes(name)),
        vffRecord(tSectionSymbol, _utf8Bytes(symbol)),
      ],
    );
    _pool(tSectionPlanes).children!.add(item);
    order.add(id);
    if (active) {
      activeSection = id;
    }
    return id;
  }

  /// Create `CCurve` / `CArcCurve` records over the not-yet-existing edges of
  /// [points], matching `template.py::EntityEditor.add_curve_edges`.
  (int, List<int>) addCurveEdges(
    List<Point3> points, {
    bool closed = false,
    List<double>? arcFrame,
    int? layer,
    int flags = 0x06,
  }) {
    if (points.length < 2) {
      throw const FormatException('a curve needs at least two points');
    }
    final count = closed ? points.length : points.length - 1;
    if (count == 1) {
      final startPt = points[0];
      final endPt = points[1];
      if (startPt == endPt) {
        throw const FormatException('a curve has a repeated adjacent point');
      }
      final start = addVertex(startPt);
      final end = addVertex(endPt);
      final (edgeId, _) = addEdge(start, end, layer, flags: flags);
      return (0, [edgeId]);
    }
    final tempIds = <Point3, int>{};
    var nextTemp = -1;

    int simVertexId(Point3 p) {
      final existing = vertices[p];
      if (existing != null) return existing;
      return tempIds.putIfAbsent(p, () => nextTemp--);
    }

    final added = <(int, int)>{};
    final segNew = <bool>[];
    for (var i = 0; i < count; i++) {
      final start = points[i % points.length];
      final end = points[(i + 1) % points.length];
      if (start == end) {
        throw const FormatException('a curve has a repeated adjacent point');
      }
      final a = simVertexId(start);
      final b = simVertexId(end);
      final key = a <= b ? (a, b) : (b, a);
      final exists = (a >= 0 && b >= 0 && edges.containsKey(key)) || added.contains(key);
      if (exists) {
        segNew.add(false);
      } else {
        added.add(key);
        segNew.add(true);
      }
    }

    var runs = <List<int>>[];
    var current = <int>[];
    for (var i = 0; i < segNew.length; i++) {
      if (segNew[i]) {
        current.add(i);
      } else if (current.isNotEmpty) {
        runs.add(current);
        current = <int>[];
      }
    }
    if (current.isNotEmpty) {
      runs.add(current);
    }
    if (closed &&
        runs.length >= 2 &&
        runs.first.first == 0 &&
        runs.last.last == count - 1) {
      runs = [
        [...runs.last, ...runs.first],
        ...runs.sublist(1, runs.length - 1),
      ];
    }
    runs = [for (final r in runs) if (r.length >= 2) r];

    final curveForSeg = <int, int>{};
    final runCurves = <(int, List<int>, List<double>?)>[];
    for (final run in runs) {
      final curveId = template.allocId();
      var frame = arcFrame;
      if (frame != null && !(run.length == count && run.first == 0)) {
        final startAngle = frame[14];
        final endAngle = frame[15];
        final sweep = endAngle - startAngle;
        final first = run.first;
        var a0 = startAngle + sweep * (first / count);
        var a1 = startAngle + sweep * ((first + run.length) / count);
        if (closed && first + run.length > count) {
          a0 -= 2.0 * pi;
          a1 -= 2.0 * pi;
        }
        frame = [
          ...frame.sublist(0, 14),
          a0,
          a1,
        ];
      }
      runCurves.add((curveId, run, frame));
      for (final idx in run) {
        curveForSeg[idx] = curveId;
      }
    }

    final edgeIds = <int>[];
    final runEdges = <int, List<int>>{
      for (final (curveId, _, _) in runCurves) curveId: <int>[],
    };
    for (var i = 0; i < count; i++) {
      final start = addVertex(points[i % points.length]);
      final end = addVertex(points[(i + 1) % points.length]);
      final curveId = curveForSeg[i];
      final (edgeId, _) = addEdge(
        start,
        end,
        layer,
        flags: flags,
        curve: curveId,
      );
      edgeIds.add(edgeId);
      if (curveId != null) {
        runEdges[curveId]!.add(edgeId);
      }
    }

    final firstCurve = runCurves.isNotEmpty ? runCurves.first.$1 : 0;
    for (final (curveId, _, frame) in runCurves) {
      final curveEdgeList = runEdges[curveId]!;
      final curveRecord = VffRecord(
        tCurve,
        children: [
          _entityBase(curveId),
          vffRecord(tCurveCount, vffU32(curveEdgeList.length)),
          vffRecord(tCurveFlag, vffU8(0)),
          vffRecord(tCurveFirst, vffVarint(curveEdgeList.first)),
          vffRecord(tCurveLast, vffVarint(curveEdgeList.last)),
        ],
      );
      if (frame != null) {
        _pool(tArcCurves).children!.add(
              VffRecord(
                tArcCurve,
                children: [curveRecord, vffRecord(tArcFrame, vffF64s(frame))],
              ),
            );
      } else {
        _pool(tCurves).children!.add(curveRecord);
      }
    }
    return (firstCurve, edgeIds);
  }

  /// Attach or replace dictionaries in the model's `0x05DD` attribute block.
  void addModelAttributes(List<VffAttributeDict> attributeDicts) {
    if (attributeDicts.isEmpty) return;
    VffRecord? drawing;
    for (final child in container.children ?? const <VffRecord>[]) {
      if (child.tag == tDrawing) {
        drawing = child;
        break;
      }
    }
    if (drawing == null) {
      throw const FormatException('the model container has no drawing element');
    }
    final entityRecords = parseRecords(
      drawing.payload,
      containers: const {tEntityBase, tAttrBlock, tAttrList, tAttrSet, tAttrDict},
    );
    VffRecord? entity;
    for (final candidate in entityRecords) {
      if (candidate.tag == tEntityBase) {
        entity = candidate;
        break;
      }
    }
    if (entity == null) {
      throw const FormatException('the model drawing element is malformed');
    }
    entity.children ??= [];
    final existing = entity.child(tAttrBlock);
    if (existing == null) {
      entity.children!
          .add(_attributeContainer(attributeDicts: attributeDicts)!);
      drawing.payload = encodeRecords(entityRecords);
      return;
    }
    VffRecord? attributeSet;
    for (final candidate in existing.children ?? const <VffRecord>[]) {
      if (candidate.tag == tAttrList) {
        attributeSet = candidate.child(tAttrSet);
        if (attributeSet != null) break;
      }
    }
    if (attributeSet == null) {
      attributeSet = VffRecord(tAttrSet, children: []);
      existing.children = [
        VffRecord(tAttrList, children: [attributeSet]),
        ...(existing.children ?? const <VffRecord>[]),
      ];
    }
    final kids = attributeSet.children ?? <VffRecord>[];
    for (final (name, entries) in attributeDicts) {
      final replacement = _attributeDictionary(name, entries);
      final nameBytes = _utf8Bytes(name);
      var replaced = false;
      for (var i = 0; i < kids.length; i++) {
        if (kids[i].tag != tAttrDict) continue;
        final nameNode = kids[i].child(tAttrName);
        if (nameNode != null && _bytesEqual(nameNode.payload, nameBytes)) {
          kids[i] = replacement;
          replaced = true;
          break;
        }
      }
      if (!replaced) {
        kids.add(replacement);
      }
    }
    attributeSet.children = kids;
    drawing.payload = encodeRecords(entityRecords);
  }

  /// Write pools, order list, flags, and bounding box back into [container].
  VffRecord finalize() {
    final existing = container.children ?? const <VffRecord>[];
    final children = <VffRecord>[];

    VffRecord? drawing;
    for (final c in existing) {
      if (c.tag == tDrawing) {
        drawing = c;
        break;
      }
    }
    children.add(drawing ?? _drawing(containerId));

    for (final tag in _poolTags) {
      final pool = _pools[tag];
      if (pool != null) {
        children.add(pool);
      }
    }

    final ahead = <VffRecord>[];
    final trailing = <VffRecord>[];
    VffRecord? existingActive;
    for (final child in existing) {
      if (_poolTagSet.contains(child.tag) ||
          child.tag == tDrawing ||
          child.tag == tOrder ||
          child.tag == tFlagsContainer ||
          child.tag == tBounds ||
          child.tag == tActiveSection) {
        if (child.tag == tActiveSection) {
          existingActive = child;
        }
        continue;
      }
      if (child.tag == tRelationships) {
        trailing.add(child);
      } else {
        ahead.add(child);
      }
    }

    children.addAll(ahead);

    final mergedOrder = <int>[
      ..._existingOrderList,
      for (final id in order)
        if (!_existingOrder.contains(id)) id,
    ];
    if (mergedOrder.isNotEmpty) {
      children.add(_newIdListTag(mergedOrder));
    }

    if (activeSection != null) {
      children.add(vffRecord(tActiveSection, vffVarint(activeSection!)));
    } else if (existingActive != null) {
      children.add(existingActive);
    }

    children.addAll(trailing);

    final flagsRecord = container.child(tFlagsContainer);
    if (fresh) {
      children.add(vffRecord(tFlagsContainer, vffU8(1)));
    } else if (flagsRecord != null) {
      children.add(flagsRecord);
    }

    final oldBounds = container.child(tBounds);
    if (fresh || oldBounds != null) {
      var finalBounds = bounds == null ? null : List<double>.from(bounds!);
      if (oldBounds != null && oldBounds.payload.length == 48) {
        final view = ByteData.sublistView(oldBounds.payload);
        final values = [
          for (var i = 0; i < 6; i++) view.getFloat64(i * 8, Endian.little),
        ];
        if (finalBounds == null) {
          finalBounds = values;
        } else {
          finalBounds = [
            min(values[0], finalBounds[0]),
            min(values[1], finalBounds[1]),
            min(values[2], finalBounds[2]),
            max(values[3], finalBounds[3]),
            max(values[4], finalBounds[4]),
            max(values[5], finalBounds[5]),
          ];
        }
      }
      finalBounds ??= [0.0, 0.0, 0.0, 0.0, 0.0, 0.0];
      children.add(vffRecord(tBounds, vffF64s(finalBounds)));
    }

    container.children = children;
    return container;
  }
}

bool _bytesEqual(Uint8List a, Uint8List b) {
  if (a.length != b.length) return false;
  for (var i = 0; i < a.length; i++) {
    if (a[i] != b[i]) return false;
  }
  return true;
}

List<Point3> _boxCorners(List<double> b) {
  final minX = b[0], minY = b[1], minZ = b[2];
  final maxX = b[3], maxY = b[4], maxZ = b[5];
  return [
    (minX, minY, minZ),
    (minX, minY, maxZ),
    (minX, maxY, minZ),
    (minX, maxY, maxZ),
    (maxX, minY, minZ),
    (maxX, minY, maxZ),
    (maxX, maxY, minZ),
    (maxX, maxY, maxZ),
  ];
}

Point3 _transformPoint(Point3 point, List<double> m) {
  final (x, y, z) = point;
  return (
    m[0] * x + m[1] * y + m[2] * z + m[9],
    m[3] * x + m[4] * y + m[5] * z + m[10],
    m[6] * x + m[7] * y + m[8] * z + m[11],
  );
}
