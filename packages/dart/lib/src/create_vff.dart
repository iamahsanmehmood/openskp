/// Create native VFF (SketchUp 2021+) `.skp` files from scratch or an existing
/// VFF template.
///
/// By default, the empty VFF document (69-byte file header, `meta/meta.dat`,
/// `material.xml`, `style.xml`, OpenSKP's own minimal placeholder PNG,
/// `model.dat`'s 27 top-level TLV sections, and the deterministic ZIP archive)
/// is constructed in code field by field by [buildBlankVff] - no bundled `.skp`
/// file, rendered SketchUp thumbnail, or byte blob is shipped or read at run
/// time. Callers may also pass an existing VFF file path, byte buffer, or
/// [BlankDocumentVff] via `template:` to extend an existing document while
/// preserving its archive entries, definitions, materials, tags, scenes, and
/// unknown sections.
///
/// Covers planar faces (with holes, edge flags, and `autoTriangulate`), solid
/// and PNG/JPEG textured materials, positioned UVs, tags, reusable component
/// definitions and groups (including nested groups and instances), curves,
/// arcs, polylines, attribute dictionaries, texts, linear dimensions,
/// construction lines/points, section planes, scenes, and the model start
/// camera. Coordinates are in **inches**.
///
/// Ported from `openskp.create_vff` (Python).
library;

import 'dart:io';
import 'dart:math' show Random, cos, max, min, pi, sin, sqrt;
import 'dart:typed_data';

import 'blank_document_vff.dart' show BlankDocumentVff, VffRgb, buildBlankVff;
import 'create.dart'
    show
        DocumentOptions,
        Matrix3x3,
        Point3,
        Rotation,
        SkpWriteError,
        rotationMatrix3x3;
import 'model.dart' show TypedAttributeDict;
import 'vff_writer/archive.dart'
    show
        integrityWord,
        readZip,
        storedIntegrityWord,
        verifyIntegrity,
        zipLocal;
import 'vff_writer/jpeg_average.dart' show averageTextureRgb;
import 'vff_writer/template.dart'
    show VffAttributeDict, VffEntityEditor, VffTemplate, VffTemplateOptions;
import 'vff_writer/tlv.dart' show findSublist, vffHypot3, vffSum3;

/// A model-point / tile-space UV pin pair used by `frontUv` and `backUv`.
typedef VffUvPair = (Point3, (double, double));

/// A curve written by [VffBuilder.addCircleCurve].
class VffCurveHandle {
  final List<Point3> points;
  final int curveId;
  final List<int> edgeIds;

  const VffCurveHandle(this.points, this.curveId, [this.edgeIds = const []]);
}

// ── Public integrity helpers ─────────────────────────────────────────────

/// The 32-bit integrity word implied by the embedded ZIP archive in [data].
int computeIntegrityWord(Uint8List data) {
  try {
    final offset = findSublist(data, zipLocal);
    if (offset < 0) {
      throw const FormatException('not a VFF file: no embedded ZIP archive');
    }
    return integrityWord(readZip(data, offset));
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

/// The integrity word stored in [data]'s 13-byte VFF header block.
int readStoredIntegrityWord(Uint8List data) {
  try {
    return storedIntegrityWord(data);
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

/// Whether [data]'s stored header word matches the archive it describes.
bool checkIntegrity(Uint8List data) {
  try {
    return verifyIntegrity(data);
  } on SkpWriteError {
    rethrow;
  } catch (exc) {
    throw SkpWriteError('$exc');
  }
}

// ── Validation & geometry helpers ────────────────────────────────────────

const double _clineInfinite = 1e30;
final Random _uuidRandom = Random.secure();

const List<int> _windowsGuidOrder = [
  3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15,
];

Uint8List _uuid4Bytes() {
  final wire = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    wire[i] = _uuidRandom.nextInt(256);
  }
  wire[6] = (wire[6] & 0x0F) | 0x40;
  wire[8] = (wire[8] & 0x3F) | 0x80;
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = wire[_windowsGuidOrder[i]];
  }
  return out;
}

Uint8List _archiveUuid([String? value]) {
  if (value == null || value.isEmpty) {
    return _uuid4Bytes();
  }
  String hex;
  if (value.length == 32) {
    hex = value;
  } else if (value.length == 36 &&
      value[8] == '-' &&
      value[13] == '-' &&
      value[18] == '-' &&
      value[23] == '-') {
    final sb = StringBuffer();
    for (var i = 0; i < value.length; i++) {
      if (i != 8 && i != 13 && i != 18 && i != 23) sb.write(value[i]);
    }
    hex = sb.toString();
  } else {
    throw SkpWriteError(
      'GUID must contain 32 hex digits or use 8-4-4-4-12 notation',
    );
  }
  int hexDigit(int code) {
    if (code >= 0x30 && code <= 0x39) return code - 0x30;
    if (code >= 0x61 && code <= 0x66) return code - 0x61 + 10;
    if (code >= 0x41 && code <= 0x46) return code - 0x41 + 10;
    return -1;
  }

  final wire = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    final hi = hexDigit(hex.codeUnitAt(2 * i));
    final lo = hexDigit(hex.codeUnitAt(2 * i + 1));
    if (hi < 0 || lo < 0) {
      throw SkpWriteError('GUID contains a non-hex digit');
    }
    wire[i] = (hi << 4) | lo;
  }
  final out = Uint8List(16);
  for (var i = 0; i < 16; i++) {
    out[i] = wire[_windowsGuidOrder[i]];
  }
  return out;
}

(int, int, int, int) _validatedRgba(List<int> rgba, [double? opacity]) {
  if (rgba.length != 3 && rgba.length != 4) {
    throw SkpWriteError('rgba must be 3 or 4 integers in 0-255');
  }
  final r = rgba[0];
  final g = rgba[1];
  final b = rgba[2];
  final a = rgba.length == 4 ? rgba[3] : 255;
  if (r < 0 ||
      r > 255 ||
      g < 0 ||
      g > 255 ||
      b < 0 ||
      b > 255 ||
      a < 0 ||
      a > 255) {
    throw SkpWriteError('rgba must be 3 or 4 integers in 0-255');
  }
  if (opacity != null && !opacity.isFinite) {
    throw SkpWriteError('material opacity must be finite');
  }
  return (r, g, b, a);
}

List<VffAttributeDict> _resolveAttributeDicts(
  Map<String, Object?>? attributes,
  String attributeDictName, [
  List<(String, Map<String, Object?>)> attributeDicts = const [],
  List<TypedAttributeDict> typedAttributeDicts = const [],
]) {
  final hasAttributes = attributes != null && attributes.isNotEmpty;
  final sources = (hasAttributes ? 1 : 0) +
      (attributeDicts.isNotEmpty ? 1 : 0) +
      (typedAttributeDicts.isNotEmpty ? 1 : 0);
  if (sources > 1) {
    throw SkpWriteError(
      'pass either attributes/attributeDictName or attributeDicts, not both',
    );
  }
  if (hasAttributes) {
    return [
      (
        attributeDictName,
        [for (final e in attributes.entries) (e.key, e.value)],
      ),
    ];
  }
  if (attributeDicts.isNotEmpty) {
    return [
      for (final (dName, entries) in attributeDicts)
        (dName, [for (final e in entries.entries) (e.key, e.value)]),
    ];
  }
  if (typedAttributeDicts.isNotEmpty) {
    return [
      for (final d in typedAttributeDicts)
        (d.name, [for (final (k, v) in d.entries) (k, v)]),
    ];
  }
  return const [];
}

String _imageExtension(Uint8List image) {
  if (image.length >= 8 &&
      image[0] == 0x89 &&
      image[1] == 0x50 &&
      image[2] == 0x4E &&
      image[3] == 0x47 &&
      image[4] == 0x0D &&
      image[5] == 0x0A &&
      image[6] == 0x1A &&
      image[7] == 0x0A) {
    return 'png';
  }
  if (image.length >= 3 &&
      image[0] == 0xFF &&
      image[1] == 0xD8 &&
      image[2] == 0xFF) {
    return 'jpg';
  }
  throw SkpWriteError(
    'unrecognized image format - only PNG and JPEG textures are supported '
    "(detected from the file's own magic bytes, not any extension)",
  );
}

String _pathBasename(String path) {
  final parts =
      path.split(RegExp(r'[/\\]')).where((part) => part.isNotEmpty).toList();
  return parts.isEmpty ? '' : parts.last;
}

String _textureEntryName(String name) {
  final cleaned = name
      .replaceAll('/', '_')
      .replaceAll('\\', '_')
      .replaceAll('"', '_');
  if (cleaned == '.' || cleaned == '..') {
    throw SkpWriteError("a texture image name cannot be '.' or '..'");
  }
  final units = cleaned.codeUnits;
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
        'texture file name contains an unpaired surrogate character',
      );
    }
    if (code >= 0xDC00 && code <= 0xDFFF) {
      throw SkpWriteError(
        'texture file name contains an unpaired surrogate character',
      );
    }
    if (code < 0x20) {
      throw SkpWriteError(
        'texture file name contains a character a ZIP entry cannot hold',
      );
    }
  }
  return cleaned.isEmpty ? 'texture' : cleaned;
}

void _checkValidUtf16(String text, String errorMessage) {
  final units = text.codeUnits;
  for (var i = 0; i < units.length; i++) {
    final code = units[i];
    if (code >= 0xD800 && code <= 0xDBFF) {
      if (i + 1 >= units.length ||
          units[i + 1] < 0xDC00 ||
          units[i + 1] > 0xDFFF) {
        throw SkpWriteError(errorMessage);
      }
      i++;
    } else if (code >= 0xDC00 && code <= 0xDFFF) {
      throw SkpWriteError(errorMessage);
    }
  }
}

int _edgeFlags(bool hidden, bool soft, bool smooth) =>
    0x06 | (hidden ? 0x01 : 0) | (soft ? 0x08 : 0) | (smooth ? 0x10 : 0);

Point3 _finitePoint3(Point3 p, String caller) {
  if (!p.$1.isFinite || !p.$2.isFinite || !p.$3.isFinite) {
    throw SkpWriteError('$caller: coordinates must be finite');
  }
  return p;
}

Point3 _normalizeVec(Point3 v, String errorMsg) {
  final len = sqrt(v.$1 * v.$1 + v.$2 * v.$2 + v.$3 * v.$3);
  if (!len.isFinite || len < 1e-12) {
    throw SkpWriteError(errorMsg);
  }
  return (v.$1 / len, v.$2 / len, v.$3 / len);
}

Point3 _cross3(Point3 a, Point3 b) => (
      a.$2 * b.$3 - a.$3 * b.$2,
      a.$3 * b.$1 - a.$1 * b.$3,
      a.$1 * b.$2 - a.$2 * b.$1,
    );

(Point3, Point3) _circleBasis(Point3 normal) {
  final seed = normal.$3.abs() < 0.9 ? (0.0, 0.0, 1.0) : (1.0, 0.0, 0.0);
  final dot = seed.$1 * normal.$1 + seed.$2 * normal.$2 + seed.$3 * normal.$3;
  final uRaw = (
    seed.$1 - dot * normal.$1,
    seed.$2 - dot * normal.$2,
    seed.$3 - dot * normal.$3,
  );
  final u = _normalizeVec(uRaw, 'degenerate circle normal');
  final w = _normalizeVec(_cross3(normal, u), 'degenerate circle normal');
  return (u, w);
}

List<Point3> _circlePoints(
  Point3 center,
  int numSegments,
  double radius,
  Point3 u,
  Point3 w,
) {
  final points = <Point3>[];
  for (var i = 0; i < numSegments; i++) {
    final angle = 2.0 * pi * i / numSegments;
    final c = cos(angle);
    final s = sin(angle);
    points.add((
      center.$1 + radius * (c * u.$1 + s * w.$1),
      center.$2 + radius * (c * u.$2 + s * w.$2),
      center.$3 + radius * (c * u.$3 + s * w.$3),
    ));
  }
  return points;
}

List<Point3> _arcPoints(
  Point3 center,
  int numSegments,
  double radius,
  Point3 u,
  Point3 w,
  double startAngle,
  double endAngle,
) {
  final points = <Point3>[];
  for (var i = 0; i <= numSegments; i++) {
    final angle = startAngle + (endAngle - startAngle) * i / numSegments;
    final c = cos(angle);
    final s = sin(angle);
    points.add((
      center.$1 + radius * (c * u.$1 + s * w.$1),
      center.$2 + radius * (c * u.$2 + s * w.$2),
      center.$3 + radius * (c * u.$3 + s * w.$3),
    ));
  }
  return points;
}

(Point3, Point3, Point3, Point3, List<Point3>) _curvePoints(
  Point3 center,
  Point3 normal,
  double radius,
  int numSegments, [
  double? startAngle,
  double? endAngle,
]) {
  if (numSegments < 3 || numSegments > 255) {
    throw SkpWriteError('numSegments must be between 3 and 255, got $numSegments');
  }
  if (!center.$1.isFinite || !center.$2.isFinite || !center.$3.isFinite) {
    throw SkpWriteError('a curve centre must contain only finite numbers');
  }
  if (!radius.isFinite) {
    throw SkpWriteError('a curve radius must be finite');
  }
  if (radius <= 0.0) {
    throw SkpWriteError('a curve radius must be positive, got $radius');
  }
  final unitN = _normalizeVec(normal, 'a curve normal must not be the zero vector');
  final (u, w) = _circleBasis(unitN);
  List<Point3> points;
  if (startAngle == null || endAngle == null) {
    points = _circlePoints(center, numSegments, radius, u, w);
  } else {
    if (!startAngle.isFinite || !endAngle.isFinite) {
      throw SkpWriteError('arc angles must contain only finite numbers');
    }
    points = _arcPoints(
      center,
      numSegments,
      radius,
      u,
      w,
      startAngle,
      endAngle,
    );
  }
  for (final p in points) {
    if (!p.$1.isFinite || !p.$2.isFinite || !p.$3.isFinite) {
      throw SkpWriteError(
        'curve points overflowed to a non-finite coordinate; '
        'use a smaller centre, radius or angle',
      );
    }
  }
  return (center, unitN, u, w, points);
}

List<double> _arcFrame(
  Point3 center,
  Point3 normal,
  double radius,
  Point3 u,
  Point3 w,
  double startAngle,
  double endAngle,
) {
  final offset = -(normal.$1 * center.$1 +
      normal.$2 * center.$2 +
      normal.$3 * center.$3);
  return [
    center.$1,
    center.$2,
    center.$3,
    normal.$1,
    normal.$2,
    normal.$3,
    offset,
    radius * u.$1,
    radius * u.$2,
    radius * u.$3,
    radius * w.$1,
    radius * w.$2,
    radius * w.$3,
    radius,
    startAngle,
    endAngle,
  ];
}

List<double> _matrix13(
  Point3 translation,
  Matrix3x3? matrix3x3,
  Rotation? rotation,
) {
  if (matrix3x3 != null && rotation != null) {
    throw SkpWriteError(
      'pass at most one of matrix3x3/rotation - rotation is just a '
      'convenience for matrix3x3',
    );
  }
  Matrix3x3 resolved;
  if (rotation != null) {
    final (axis, angle) = rotation;
    if (!axis.$1.isFinite ||
        !axis.$2.isFinite ||
        !axis.$3.isFinite ||
        !angle.isFinite) {
      throw SkpWriteError(
        'rotation axis and angle must contain only finite numbers',
      );
    }
    resolved = rotationMatrix3x3(axis, angle);
  } else {
    resolved = matrix3x3 ??
        (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0);
  }
  if (!resolved.$1.isFinite ||
      !resolved.$2.isFinite ||
      !resolved.$3.isFinite ||
      !resolved.$4.isFinite ||
      !resolved.$5.isFinite ||
      !resolved.$6.isFinite ||
      !resolved.$7.isFinite ||
      !resolved.$8.isFinite ||
      !resolved.$9.isFinite) {
    throw SkpWriteError('matrix3x3 must contain only finite numbers');
  }
  if (!translation.$1.isFinite ||
      !translation.$2.isFinite ||
      !translation.$3.isFinite) {
    throw SkpWriteError('translation must contain only finite numbers');
  }
  return [
    resolved.$1,
    resolved.$2,
    resolved.$3,
    resolved.$4,
    resolved.$5,
    resolved.$6,
    resolved.$7,
    resolved.$8,
    resolved.$9,
    translation.$1,
    translation.$2,
    translation.$3,
    1.0,
  ];
}

List<Point3> _validatePoints(List<Point3> points, String label) {
  final out = <Point3>[];
  for (final p in points) {
    if (!p.$1.isFinite || !p.$2.isFinite || !p.$3.isFinite) {
      throw SkpWriteError('$label point coordinate must be finite, got $p');
    }
    out.add(p);
  }
  return out;
}

List<Point3> _extractHolePoints(Object hole) {
  if (hole is VffCurveHandle) {
    return _validatePoints(hole.points, 'hole');
  }
  if (hole is List<Point3>) {
    return _validatePoints(hole, 'hole');
  }
  if (hole is List) {
    final pts = <Point3>[];
    for (final item in hole) {
      if (item is (num, num, num)) {
        pts.add((item.$1.toDouble(), item.$2.toDouble(), item.$3.toDouble()));
      } else {
        throw SkpWriteError('hole must be a List<Point3> or VffCurveHandle');
      }
    }
    return _validatePoints(pts, 'hole');
  }
  throw SkpWriteError('hole must be a List<Point3> or VffCurveHandle');
}

double _spanOf(List<Point3> points) {
  var minX = points[0].$1, maxX = points[0].$1;
  var minY = points[0].$2, maxY = points[0].$2;
  var minZ = points[0].$3, maxZ = points[0].$3;
  for (var i = 1; i < points.length; i++) {
    final p = points[i];
    minX = min(minX, p.$1);
    maxX = max(maxX, p.$1);
    minY = min(minY, p.$2);
    maxY = max(maxY, p.$2);
    minZ = min(minZ, p.$3);
    maxZ = max(maxZ, p.$3);
  }
  return max(maxX - minX, max(maxY - minY, maxZ - minZ));
}

(double, double, double, double) _planeFromPolygon(List<Point3> points) {
  final n = points.length;
  var nx = 0.0, ny = 0.0, nz = 0.0;
  for (var i = 0; i < n; i++) {
    final (x0, y0, z0) = points[i];
    final (x1, y1, z1) = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  final length = sqrt(nx * nx + ny * ny + nz * nz);
  if (!length.isFinite || length < 1e-9) {
    throw SkpWriteError(
      'face points are collinear or degenerate; cannot compute a plane',
    );
  }
  nx /= length;
  ny /= length;
  nz /= length;
  var cx = 0.0, cy = 0.0, cz = 0.0;
  for (final p in points) {
    cx += p.$1;
    cy += p.$2;
    cz += p.$3;
  }
  cx /= n;
  cy /= n;
  cz /= n;
  final d = nx * cx + ny * cy + nz * cz;
  final span = _spanOf(points);
  final tol = (span > 1.0 ? span : 1.0) * 1e-6;
  if (!d.isFinite || !span.isFinite || !tol.isFinite) {
    throw SkpWriteError('face points overflow plane calculation');
  }
  for (final p in points) {
    final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - d;
    if (!dist.isFinite || dist.abs() > tol) {
      throw SkpWriteError(
        'face points are not coplanar (point $p is ${dist.abs()} units off '
        'the fitted plane) - openskp.createVff only supports planar faces',
      );
    }
  }
  return (nx, ny, nz, d);
}

bool _isCoplanar(List<Point3> points) {
  final n = points.length;
  var nx = 0.0, ny = 0.0, nz = 0.0;
  for (var i = 0; i < n; i++) {
    final (x0, y0, z0) = points[i];
    final (x1, y1, z1) = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  final length = sqrt(nx * nx + ny * ny + nz * nz);
  if (!length.isFinite || length < 1e-9) {
    throw SkpWriteError(
      'face points are collinear or degenerate; cannot compute a plane',
    );
  }
  nx /= length;
  ny /= length;
  nz /= length;
  var cx = 0.0, cy = 0.0, cz = 0.0;
  for (final p in points) {
    cx += p.$1;
    cy += p.$2;
    cz += p.$3;
  }
  cx /= n;
  cy /= n;
  cz /= n;
  final d = nx * cx + ny * cy + nz * cz;
  final span = _spanOf(points);
  final tol = (span > 1.0 ? span : 1.0) * 1e-6;
  if (!d.isFinite || !span.isFinite || !tol.isFinite) {
    throw SkpWriteError('face points overflow plane calculation');
  }
  return points.every((p) {
    final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - d;
    return dist.isFinite && dist.abs() <= tol;
  });
}

(Point3, (double, double)?, int, bool) _prepareText(
  String text,
  Point3 point,
  Point3 leader,
  int leaderType,
  int arrowType,
  (double, double)? screenPosition,
  bool displayLeader,
) {
  _checkValidUtf16(text, 'addText text contains an unpaired UTF-16 surrogate');
  if (!point.$1.isFinite ||
      !point.$2.isFinite ||
      !point.$3.isFinite ||
      !leader.$1.isFinite ||
      !leader.$2.isFinite ||
      !leader.$3.isFinite) {
    throw SkpWriteError('addText coordinates must be finite');
  }
  if (leaderType < 0 || leaderType > 2 || arrowType < 0 || arrowType > 4) {
    throw SkpWriteError('addText invalid leader or arrow type');
  }
  if (screenPosition != null) {
    if (!screenPosition.$1.isFinite ||
        !screenPosition.$2.isFinite ||
        screenPosition.$1 < 0.0 ||
        screenPosition.$1 > 1.0 ||
        screenPosition.$2 < 0.0 ||
        screenPosition.$2 > 1.0) {
      throw SkpWriteError(
        'addText screen position must be between zero and one',
      );
    }
  }
  final effLeaderType =
      screenPosition != null ? 0 : (leaderType == 0 ? 2 : leaderType);
  final effDisplayLeader =
      displayLeader && (screenPosition != null || leaderType != 0);
  return (leader, screenPosition, effLeaderType, effDisplayLeader);
}

(Point3, Point3, Point3, Point3, double, int) _prepareDimension(
  Point3 p1,
  Point3 p2, {
  double? offset,
  Point3? offsetVector,
}) {
  if (offset != null && offsetVector != null) {
    throw SkpWriteError('pass either offset or offsetVector, not both');
  }
  _finitePoint3(p1, 'addDimension');
  _finitePoint3(p2, 'addDimension');
  if (p1 == p2) {
    throw SkpWriteError('addDimension endpoints coincide');
  }
  if (offsetVector != null) {
    _finitePoint3(offsetVector, 'addDimension');
    final dx = p2.$1 - p1.$1;
    final dy = p2.$2 - p1.$2;
    final dz = p2.$3 - p1.$3;
    final length = sqrt(dx * dx + dy * dy + dz * dz);
    if (!length.isFinite || length == 0.0) {
      throw SkpWriteError(
        'addDimension segment length must be finite and nonzero',
      );
    }
    final xaxis = (dx / length, dy / length, dz / length);
    final nx = xaxis.$2 * offsetVector.$3 - xaxis.$3 * offsetVector.$2;
    final ny = xaxis.$3 * offsetVector.$1 - xaxis.$1 * offsetVector.$3;
    final nz = xaxis.$1 * offsetVector.$2 - xaxis.$2 * offsetVector.$1;
    final scalar = sqrt(nx * nx + ny * ny + nz * nz);
    if (!scalar.isFinite) {
      throw SkpWriteError('addDimension offset must be finite');
    }
    Point3 normal;
    if (scalar > 0.0) {
      normal = (nx / scalar, ny / scalar, nz / scalar);
    } else {
      final seed = xaxis.$3.abs() < 0.9 ? (0.0, 0.0, 1.0) : (0.0, 1.0, 0.0);
      final cx = xaxis.$2 * seed.$3 - xaxis.$3 * seed.$2;
      final cy = xaxis.$3 * seed.$1 - xaxis.$1 * seed.$3;
      final cz = xaxis.$1 * seed.$2 - xaxis.$2 * seed.$1;
      final clen = sqrt(cx * cx + cy * cy + cz * cz);
      normal = (cx / clen, cy / clen, cz / clen);
    }
    return (p1, p2, normal, xaxis, scalar, 1);
  }
  final scalar = offset ?? 10.0;
  if (!scalar.isFinite) {
    throw SkpWriteError('addDimension coordinates must be finite');
  }
  return (p1, p2, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), scalar, 0);
}

(Point3, Point3, double, double) _resolveConstructionLineParams(
  Point3 point, {
  Point3? point2,
  Point3? direction,
}) {
  _finitePoint3(point, 'addConstructionLine');
  if ((point2 == null) == (direction == null)) {
    throw SkpWriteError(
      'addConstructionLine: pass exactly one of point2 or direction',
    );
  }
  if (point2 != null) {
    _finitePoint3(point2, 'addConstructionLine');
    final dx = point2.$1 - point.$1;
    final dy = point2.$2 - point.$2;
    final dz = point2.$3 - point.$3;
    final length = sqrt(dx * dx + dy * dy + dz * dz);
    if (!length.isFinite || length == 0.0) {
      throw SkpWriteError('addConstructionLine: point and point2 coincide');
    }
    return (point, (dx / length, dy / length, dz / length), 0.0, length);
  }
  final d = _finitePoint3(direction!, 'addConstructionLine');
  final dlen = sqrt(d.$1 * d.$1 + d.$2 * d.$2 + d.$3 * d.$3);
  if (!dlen.isFinite || dlen == 0.0) {
    throw SkpWriteError(
      'addConstructionLine: direction must be finite and nonzero',
    );
  }
  return (
    point,
    (d.$1 / dlen, d.$2 / dlen, d.$3 / dlen),
    -_clineInfinite,
    _clineInfinite,
  );
}

Point3 _defaultCameraUp(Point3 eye, Point3 target) {
  final dx = target.$1 - eye.$1;
  final dy = target.$2 - eye.$2;
  final dz = target.$3 - eye.$3;
  final n = sqrt(vffSum3(dx * dx, dy * dy, dz * dz));
  if (n == 0.0) {
    throw SkpWriteError('scene camera eye and target coincide');
  }
  final ux = dx / n;
  final uy = dy / n;
  final uz = dz / n;
  final upx = -uz * ux;
  final upy = -uz * uy;
  final upz = 1.0 - uz * uz;
  final un = sqrt(vffSum3(upx * upx, upy * upy, upz * upz));
  if (un < 1e-9) {
    return (0.0, 1.0, 0.0);
  }
  return (upx / un, upy / un, upz / un);
}

class _GroupPlacementSpec {
  final Point3 translation;
  final Matrix3x3? matrix3x3;
  final Rotation? rotation;
  final int? material;
  final int? layer;
  final bool hidden;
  final List<VffAttributeDict> attributes;
  String name;

  _GroupPlacementSpec({
    required this.translation,
    required this.matrix3x3,
    required this.rotation,
    required this.material,
    required this.layer,
    required this.hidden,
    required this.attributes,
  }) : name = '';
}

// ── Component definitions & groups ───────────────────────────────────────

/// A VFF component definition under construction.
///
/// Construct via [VffBuilder.addComponentDefinition] (callback style, matching
/// classic `create()`) or [VffBuilder.openComponentDefinition] (explicit
/// [close]).
class VffComponentDefinitionBuilder {
  final VffBuilder _builder;
  final String name;
  final int kind;
  final VffEntityEditor? _owner;
  final VffComponentDefinitionBuilder? _parent;
  final Set<VffComponentDefinitionBuilder> _children = {};
  final _GroupPlacementSpec? _placement;
  final int _containerId;
  late final VffEntityEditor _editor;
  final bool _alwaysFacesCamera;
  final bool _shadowsFaceSun;
  final Uint8List? _guid;

  bool _closed = false;
  int? _instanceId;

  VffComponentDefinitionBuilder._(
    this._builder,
    this.name, {
    this.kind = 0,
    VffEntityEditor? owner,
    _GroupPlacementSpec? placement,
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    Uint8List? guid,
    VffComponentDefinitionBuilder? parent,
    List<VffAttributeDict> attributes = const [],
  })  : _owner = owner,
        _placement = placement,
        _alwaysFacesCamera = alwaysFacesCamera,
        _shadowsFaceSun = shadowsFaceSun,
        _guid = guid,
        _parent = parent,
        _containerId = _builder._template.allocId() {
    _builder._openDefinitions.add(this);
    parent?._children.add(this);
    _editor = VffEntityEditor(
      _builder._template,
      containerId: _containerId,
      attributes: attributes,
    );
  }

  /// Persistent container ID of this closed definition.
  int get id {
    if (!_closed) {
      throw SkpWriteError('definition is still open');
    }
    return _containerId;
  }

  /// Placed instance ID if this builder was created by `addGroup` / `openGroup`.
  int? get instanceId => _instanceId;

  /// Whether this definition is a group (`kind == 1`).
  bool get isGroup => kind == 1;

  /// Whether this definition has been closed.
  bool get isClosed => _closed;

  /// Bounding box `[minX, minY, minZ, maxX, maxY, maxZ]` of this definition's
  /// geometry, or `null` if empty.
  List<double>? get bounds =>
      _editor.bounds == null ? null : List<double>.unmodifiable(_editor.bounds!);

  void _ensureOpen() {
    if (_closed) {
      throw SkpWriteError('this definition is already closed');
    }
  }

  /// Add one planar face inside this definition.
  void addFace(
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    List<VffUvPair>? frontUv,
    List<VffUvPair>? backUv,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool autoTriangulate = false,
    List<Object> holes = const [],
  }) {
    _ensureOpen();
    _builder._addFaceTo(
      _editor,
      points,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      hiddenEdges: hiddenEdges,
      frontUv: frontUv,
      backUv: backUv,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
      autoTriangulate: autoTriangulate,
      holes: holes,
    );
  }

  /// Add one circular face inside this definition.
  void addCircle(
    Point3 center,
    Point3 normal,
    double radius, {
    int numSegments = 24,
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    List<VffUvPair>? frontUv,
    List<VffUvPair>? backUv,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    List<Object> holes = const [],
  }) {
    _ensureOpen();
    _builder._addCircleTo(
      _editor,
      center,
      normal,
      radius,
      numSegments: numSegments,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      frontUv: frontUv,
      backUv: backUv,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
      holes: holes,
    );
  }

  /// Add one open arc inside this definition.
  void addArc(
    Point3 center,
    Point3 normal,
    double radius,
    double startAngle,
    double endAngle, {
    int numSegments = 24,
    bool hiddenEdges = false,
    bool softEdges = false,
    bool smoothEdges = false,
  }) {
    _ensureOpen();
    _builder._addArcTo(
      _editor,
      center,
      normal,
      radius,
      startAngle,
      endAngle,
      numSegments: numSegments,
      hiddenEdges: hiddenEdges,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
    );
  }

  /// Add one freeform polyline curve inside this definition.
  void addPolyline(
    List<Point3> points, {
    bool closed = false,
    bool hiddenEdges = false,
    bool softEdges = false,
    bool smoothEdges = false,
    int? layer,
  }) {
    _ensureOpen();
    _builder._addPolylineTo(
      _editor,
      points,
      closed: closed,
      hiddenEdges: hiddenEdges,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      layer: layer,
    );
  }

  /// Add a leader or screen text annotation inside this definition.
  void addText(
    String text,
    Point3 point, {
    Point3 leader = (15.0, 15.0, 15.0),
    int? layer,
    bool hidden = false,
    int leaderType = 2,
    int arrowType = 3,
    (double, double)? screenPosition,
    bool displayLeader = true,
  }) {
    _ensureOpen();
    _builder._validateLayer(layer);
    final (lb, screen, effLeader, effDisplay) = _prepareText(
      text,
      point,
      leader,
      leaderType,
      arrowType,
      screenPosition,
      displayLeader,
    );
    _editor.addText(
      text,
      point,
      lb,
      leaderType: effLeader,
      arrowType: arrowType,
      screenPosition: screen,
      displayLeader: effDisplay,
      layer: layer,
      hidden: hidden,
    );
  }

  /// Add a free linear dimension inside this definition.
  void addDimension(
    Point3 p1,
    Point3 p2, {
    double? offset,
    Point3? offsetVector,
    int? layer,
    bool hidden = false,
    String text = '',
  }) {
    _ensureOpen();
    _builder._validateLayer(layer);
    _checkValidUtf16(
      text,
      'addDimension: text contains an unpaired UTF-16 surrogate',
    );
    final (a, b, normal, xaxis, scalar, axis) = _prepareDimension(
      p1,
      p2,
      offset: offset,
      offsetVector: offsetVector,
    );
    _editor.addDimension(
      a,
      b,
      normal,
      xaxis,
      scalar,
      axis: axis,
      layer: layer,
      hidden: hidden,
      text: text,
    );
  }

  /// Add a bounded or unbounded construction line inside this definition.
  void addConstructionLine(
    Point3 point, {
    Point3? point2,
    Point3? direction,
    int? layer,
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._validateLayer(layer);
    final (p, dirv, start, end) = _resolveConstructionLineParams(
      point,
      point2: point2,
      direction: direction,
    );
    _editor.addGuideLine(p, dirv, start, end, layer: layer, hidden: hidden);
  }

  /// Add a construction point inside this definition.
  void addConstructionPoint(
    Point3 position, {
    int? layer,
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._validateLayer(layer);
    final p = _finitePoint3(position, 'addConstructionPoint');
    _editor.addGuidePoint(p, layer: layer, hidden: hidden);
  }

  /// Add a section plane inside this definition.
  void addSectionPlane(
    Point3 point,
    Point3 normal, {
    int? layer,
    bool hidden = false,
    bool locked = false,
    String name = '',
    String symbol = '',
  }) {
    _ensureOpen();
    _builder._validateLayer(layer);
    final p = _finitePoint3(point, 'addSectionPlane');
    final n = _finitePoint3(normal, 'addSectionPlane');
    if (n == (0.0, 0.0, 0.0)) {
      throw SkpWriteError('addSectionPlane: normal must be nonzero');
    }
    _checkValidUtf16(
      name,
      'addSectionPlane: name contains an unpaired UTF-16 surrogate',
    );
    _checkValidUtf16(
      symbol,
      'addSectionPlane: symbol contains an unpaired UTF-16 surrogate',
    );
    _editor.addSectionPlane(
      p,
      n,
      name: name,
      symbol: symbol,
      layer: layer,
      hidden: hidden,
      locked: locked,
    );
  }

  /// Place an instance of a closed [definition] inside this definition.
  void addInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _editor.addInstance(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
    );
  }

  /// Place a group instance referencing a closed [definition] inside this
  /// definition.
  void addGroupInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _editor.addGroup(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
    );
  }

  /// Start a nested group inside this definition, run [body], then close and
  /// place it immediately.
  VffGroupBuilder addGroup(
    void Function(VffGroupBuilder group) body, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    final grp = openGroup(
      name: name,
      translation: translation,
      matrix3x3: matrix3x3,
      rotation: rotation,
      material: material,
      layer: layer,
      attributes: attributes,
      attributeDictName: attributeDictName,
      attributeDicts: attributeDicts,
      typedAttributeDicts: typedAttributeDicts,
      hidden: hidden,
    );
    body(grp);
    grp.close();
    return grp;
  }

  /// Open a nested group inside this definition for explicit [close] lifecycle.
  VffGroupBuilder openGroup({
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _ensureOpen();
    _builder._validateMaterial(material);
    _builder._validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
    return VffGroupBuilder._(
      _builder,
      name,
      owner: _editor,
      parent: this,
      placement: _GroupPlacementSpec(
        translation: translation,
        matrix3x3: matrix3x3,
        rotation: rotation,
        material: material,
        layer: layer,
        hidden: hidden,
        attributes: _resolveAttributeDicts(
          attributes,
          attributeDictName,
          attributeDicts,
          typedAttributeDicts,
        ),
      ),
    );
  }

  /// Finalize this definition, register it in `0x01F9`, and (for groups) place
  /// its instance in the owner container.
  VffComponentDefinitionBuilder close() {
    if (!_closed) {
      if (_children.isNotEmpty) {
        final child = _children.first;
        throw SkpWriteError(
          "component definition '$name' has an open group or definition "
          "'${child.name}' - close it before closing '$name'",
        );
      }
      final parent = _parent;
      if (parent != null && parent._closed) {
        throw SkpWriteError(
          "component definition '${parent.name}' is already closed - "
          "cannot close '$name' after it",
        );
      }
      _editor.finalize();
      _builder._template.addDefinition(
        _editor.container,
        name,
        _containerId,
        kind: kind,
        guid: _guid,
        alwaysFacesCamera: _alwaysFacesCamera,
        shadowsFaceSun: _shadowsFaceSun,
      );
      _closed = true;
      _builder._openDefinitions.remove(this);
      parent?._children.remove(this);
      final placement = _placement;
      if (placement != null) {
        _instanceId = _owner!.addGroup(
          _containerId,
          _matrix13(
            placement.translation,
            placement.matrix3x3,
            placement.rotation,
          ),
          definitionBounds: _editor.bounds,
          name: placement.name,
          material: placement.material,
          layer: placement.layer,
          hidden: placement.hidden,
          attributes: placement.attributes,
        );
      }
    }
    return this;
  }
}

/// A VFF group: a definition (`kind == 1`) plus the placement created on close.
class VffGroupBuilder extends VffComponentDefinitionBuilder {
  VffGroupBuilder._(
    VffBuilder builder,
    String? name, {
    required VffEntityEditor owner,
    required _GroupPlacementSpec placement,
    VffComponentDefinitionBuilder? parent,
  }) : super._(
          builder,
          builder._uniqueDefinitionName(
            (name == null || name.isEmpty) ? 'Group' : name,
          ),
          kind: 1,
          owner: owner,
          placement: placement,
          parent: parent,
        ) {
    placement.name = this.name;
  }
}

// ── VffBuilder ───────────────────────────────────────────────────────────

/// Native VFF (SketchUp 2021+) `.skp` file builder.
class VffBuilder {
  late final VffTemplate _template;
  late final VffEntityEditor _root;

  /// Registered materials by name -> persistent entity ID.
  late final Map<String, int> materialsByName;

  /// Registered tags/layers by name -> persistent entity ID.
  late final Map<String, int> layersByName;

  final Set<VffComponentDefinitionBuilder> _openDefinitions = {};
  late final Set<String> _definitionNames;

  /// Create a builder starting from [buildBlankVff] (when [template] is `null`)
  /// or an existing VFF file path (`String`), raw bytes (`Uint8List` /
  /// `List<int>`), or [BlankDocumentVff].
  VffBuilder({
    Object? template,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    int? guidSeed,
    int? saveTime,
    int? definitionTime,
    Object? modelGuid,
  }) {
    final modelAttrs = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    final opts = VffTemplateOptions(
      guidSeed: guidSeed,
      saveTime: saveTime,
      definitionTime: definitionTime,
      modelGuid: modelGuid,
    );
    try {
      if (template == null) {
        _template = VffTemplate.fromBlankDocument(buildBlankVff(), opts);
      } else if (template is BlankDocumentVff) {
        _template = VffTemplate.fromBlankDocument(template, opts);
      } else if (template is Uint8List) {
        _template = VffTemplate.fromBytes(template, opts);
      } else if (template is List<int>) {
        _template = VffTemplate.fromBytes(Uint8List.fromList(template), opts);
      } else if (template is String) {
        Uint8List raw;
        try {
          raw = File(template).readAsBytesSync();
        } on FileSystemException catch (exc) {
          throw SkpWriteError("cannot read VFF template '$template': $exc");
        }
        _template = VffTemplate.fromBytes(raw, opts);
      } else {
        throw SkpWriteError(
          'unsupported VFF template source: ${template.runtimeType}',
        );
      }
      _root = VffEntityEditor(_template, container: _template.rootContainer);
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('cannot use VFF template: $exc');
    }

    materialsByName = Map<String, int>.from(_template.materials);
    layersByName = Map<String, int>.from(_template.layers);
    _definitionNames = {
      for (final def in _template.definitions)
        if (def.name.isNotEmpty) def.name.toLowerCase(),
    };
    if (modelAttrs.isNotEmpty) {
      _root.addModelAttributes(modelAttrs);
    }
  }

  String _uniqueDefinitionName(String name) {
    if (!_definitionNames.contains(name.toLowerCase())) {
      _definitionNames.add(name.toLowerCase());
      return name;
    }
    var counter = 1;
    while (_definitionNames.contains('$name#$counter'.toLowerCase())) {
      counter += 1;
    }
    final unique = '$name#$counter';
    _definitionNames.add(unique.toLowerCase());
    return unique;
  }

  // -- materials & layers -------------------------------------------------

  /// Register a solid-colour material and return its handle for [addFace] /
  /// [addInstance].
  int addMaterial(
    String name,
    List<int> rgba, {
    double? opacity,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
  }) {
    final existing = materialsByName[name];
    if (existing != null) return existing;
    final (red, green, blue, alpha) = _validatedRgba(rgba, opacity);
    var resolvedOpacity = opacity;
    if (resolvedOpacity == null && alpha < 255) {
      resolvedOpacity = alpha / 255.0;
    }
    final resolvedAttrs = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    try {
      final id = _template.addMaterial(
        name,
        (red, green, blue),
        opacity: resolvedOpacity ?? 1.0,
        attributeDicts: resolvedAttrs,
      );
      materialsByName[name] = id;
      return id;
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Register a PNG/JPEG-textured material from a file on disk and return its
  /// handle. When [filename] is omitted, the file name of [imagePath] is stored
  /// without its folder.
  int addTextureMaterial(
    String name,
    String imagePath, {
    double? appliedWidth,
    double? appliedHeight,
    double? opacity,
    String? filename,
    String? imageName,
    List<int>? averageColor,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
  }) {
    final existing = materialsByName[name];
    if (existing != null) return existing;
    final resolvedAttrs = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    Uint8List imageBytes;
    try {
      imageBytes = File(imagePath).readAsBytesSync();
    } on FileSystemException catch (exc) {
      throw SkpWriteError("cannot read texture '$imagePath': $exc");
    }
    final ext = _imageExtension(imageBytes);
    final baseName = _pathBasename(imagePath);
    final sourceName =
        (imageName != null && imageName.isNotEmpty)
            ? imageName
            : (baseName.isNotEmpty ? baseName : 'texture.$ext');
    // Never the folder: it would put the author's own folders into every shared file.
    final storedFilename = filename ?? baseName;
    return _addTextureMaterialCore(
      name,
      imageBytes,
      sourceName,
      storedFilename,
      appliedWidth: appliedWidth,
      appliedHeight: appliedHeight,
      opacity: opacity,
      averageColor: averageColor,
      resolvedAttrs: resolvedAttrs,
    );
  }

  /// Register a PNG/JPEG-textured material from bytes in memory and return its
  /// handle.
  int addTextureMaterialBytes(
    String name,
    Uint8List imageBytes, {
    double? appliedWidth,
    double? appliedHeight,
    double? opacity,
    String? filename,
    String? imageName,
    List<int>? averageColor,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
  }) {
    final existing = materialsByName[name];
    if (existing != null) return existing;
    final resolvedAttrs = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    if (imageBytes.isEmpty) {
      throw SkpWriteError('empty texture image bytes for material: $name');
    }
    final ext = _imageExtension(imageBytes);
    final defaultName = '$name.$ext';
    final sourceName =
        (imageName != null && imageName.isNotEmpty) ? imageName : defaultName;
    final storedFilename = filename ?? defaultName;
    return _addTextureMaterialCore(
      name,
      imageBytes,
      sourceName,
      storedFilename,
      appliedWidth: appliedWidth,
      appliedHeight: appliedHeight,
      opacity: opacity,
      averageColor: averageColor,
      resolvedAttrs: resolvedAttrs,
    );
  }

  int _addTextureMaterialCore(
    String name,
    Uint8List imageBytes,
    String sourceName,
    String storedFilename, {
    required double? appliedWidth,
    required double? appliedHeight,
    required double? opacity,
    required List<int>? averageColor,
    required List<VffAttributeDict> resolvedAttrs,
  }) {
    final entryName = _textureEntryName(sourceName);
    final width = appliedWidth ?? 1.0;
    final height = appliedHeight ?? 1.0;
    if (!width.isFinite || !height.isFinite) {
      throw SkpWriteError("a texture's applied size must be finite");
    }
    if (width <= 0.0 || height <= 0.0) {
      throw SkpWriteError("a texture's applied size must be positive");
    }
    final alpha = opacity ?? 1.0;
    if (!alpha.isFinite) {
      throw SkpWriteError('texture opacity must be finite');
    }
    VffRgb average;
    if (averageColor != null) {
      final (r, g, b, _) = _validatedRgba(averageColor);
      average = (r, g, b);
    } else {
      average = averageTextureRgb(imageBytes);
    }
    try {
      final id = _template.addTextureMaterial(
        name,
        imageBytes,
        entryName,
        width,
        height,
        alpha,
        average,
        storedFilename,
        attributeDicts: resolvedAttrs,
      );
      materialsByName[name] = id;
      return id;
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Register a tag/layer and return its handle for [addFace] / [addInstance].
  int addLayer(
    String name, {
    List<int>? color,
    bool hidden = false,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
  }) {
    final existing = layersByName[name];
    if (existing != null) return existing;
    VffRgb? rgb;
    if (color != null) {
      final (r, g, b, _) = _validatedRgba(color);
      rgb = (r, g, b);
    }
    final resolvedAttrs = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    try {
      final id = _template.addLayer(
        name,
        color: rgb,
        hidden: hidden,
        attributeDicts: resolvedAttrs,
      );
      layersByName[name] = id;
      return id;
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  // -- validation ---------------------------------------------------------

  void _validateMaterial(int? material) {
    if (material != null &&
        material != 0 &&
        !_template.materialIds.containsKey(material)) {
      throw SkpWriteError('unknown material handle: $material');
    }
  }

  void _validateLayer(int? layer) {
    if (layer != null &&
        layer != 0 &&
        !_template.layerIds.containsKey(layer)) {
      throw SkpWriteError('unknown layer handle: $layer');
    }
  }

  void _checkPlacement(
    VffComponentDefinitionBuilder definition,
    Point3 translation,
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
  ) {
    if (!identical(definition._builder, this)) {
      throw SkpWriteError('the definition belongs to a different builder');
    }
    if (!definition._closed) {
      throw SkpWriteError('close the definition before placing instances');
    }
    _validateMaterial(material);
    _validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
  }

  // -- geometry & curves --------------------------------------------------

  VffCurveHandle _writeCircleCurve(
    VffEntityEditor editor,
    Point3 center,
    Point3 normal,
    double radius,
    int numSegments, {
    int flags = 0x06,
  }) {
    final (centre, unitN, u, w, points) =
        _curvePoints(center, normal, radius, numSegments);
    final frame = _arcFrame(centre, unitN, radius, u, w, 0.0, 2.0 * pi);
    try {
      final (curveId, edgeIds) = editor.addCurveEdges(
        points,
        closed: true,
        arcFrame: frame,
        flags: flags,
      );
      return VffCurveHandle(points, curveId, edgeIds);
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  void _addCircleTo(
    VffEntityEditor editor,
    Point3 center,
    Point3 normal,
    double radius, {
    required int numSegments,
    required int? material,
    required int? layer,
    required int? backMaterial,
    required bool hidden,
    required List<VffUvPair>? frontUv,
    required List<VffUvPair>? backUv,
    required List<VffAttributeDict> attributes,
    required List<Object> holes,
  }) {
    _validateMaterial(material);
    _validateMaterial(backMaterial);
    _validateLayer(layer);
    final (_, unitN, _, _, points) =
        _curvePoints(center, normal, radius, numSegments);
    final rings = <List<Point3>>[
      for (final h in holes) _extractHolePoints(h),
    ];
    for (final ring in rings) {
      if (ring.length < 3) {
        throw SkpWriteError('a hole needs at least 3 points');
      }
    }
    final (nx, ny, nz, planeD) = _planeFromPolygon(points);
    final span = _spanOf(points);
    final tol = (span > 1.0 ? span : 1.0) * 1e-6;
    for (final ring in rings) {
      for (final p in ring) {
        final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - planeD;
        if (dist.abs() > tol) {
          throw SkpWriteError(
            "hole point $p is ${dist.abs()} units off the face's own plane - "
            'a hole must lie on the same plane as the outer boundary',
          );
        }
      }
    }
    editor.validateFaceAttributes(
      attributes,
      frontUv,
      backUv,
      material,
      backMaterial,
      unitN,
    );
    final curve = _writeCircleCurve(editor, center, normal, radius, numSegments);
    _addFaceTo(
      editor,
      curve.points,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      softEdges: false,
      smoothEdges: false,
      hiddenEdges: false,
      frontUv: frontUv,
      backUv: backUv,
      attributes: attributes,
      autoTriangulate: false,
      holes: holes,
    );
  }

  void _addArcTo(
    VffEntityEditor editor,
    Point3 center,
    Point3 normal,
    double radius,
    double startAngle,
    double endAngle, {
    required int numSegments,
    required bool hiddenEdges,
    required bool softEdges,
    required bool smoothEdges,
  }) {
    if (startAngle == endAngle) {
      throw SkpWriteError(
        'startAngle and endAngle must differ - use addCircle for a full circle',
      );
    }
    final (centre, unitN, u, w, points) = _curvePoints(
      center,
      normal,
      radius,
      numSegments,
      startAngle,
      endAngle,
    );
    final frame = _arcFrame(centre, unitN, radius, u, w, startAngle, endAngle);
    try {
      editor.addCurveEdges(
        points,
        arcFrame: frame,
        flags: _edgeFlags(hiddenEdges, softEdges, smoothEdges),
      );
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  void _addPolylineTo(
    VffEntityEditor editor,
    List<Point3> points, {
    required bool closed,
    required bool hiddenEdges,
    required bool softEdges,
    required bool smoothEdges,
    required int? layer,
  }) {
    _validateLayer(layer);
    final vertices = _validatePoints(points, 'polyline');
    if (vertices.length < 2) {
      throw SkpWriteError('a polyline needs at least 2 points');
    }
    try {
      editor.addCurveEdges(
        vertices,
        closed: closed,
        layer: layer,
        flags: _edgeFlags(hiddenEdges, softEdges, smoothEdges),
      );
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  void _addFaceTo(
    VffEntityEditor editor,
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    List<VffUvPair>? frontUv,
    List<VffUvPair>? backUv,
    List<VffAttributeDict> attributes = const [],
    bool autoTriangulate = false,
    List<Object> holes = const [],
  }) {
    _validateMaterial(material);
    _validateMaterial(backMaterial);
    _validateLayer(layer);
    final outer = _validatePoints(points, 'face');
    if (outer.length < 3) {
      throw SkpWriteError('a face needs at least 3 points');
    }
    final rings = <List<Point3>>[
      for (final hole in holes) _extractHolePoints(hole),
    ];
    for (final ring in rings) {
      if (ring.length < 3) {
        throw SkpWriteError('a hole needs at least 3 points');
      }
    }
    final flags = _edgeFlags(hiddenEdges, softEdges, smoothEdges);
    if (autoTriangulate && (frontUv != null || backUv != null)) {
      throw SkpWriteError(
        'autoTriangulate cannot be combined with frontUv/backUv positioning',
      );
    }
    if (rings.isNotEmpty || !autoTriangulate) {
      final (nx, ny, nz, planeD) = _planeFromPolygon(outer);
      final span = _spanOf(outer);
      final tol = (span > 1.0 ? span : 1.0) * 1e-6;
      for (final ring in rings) {
        for (final p in ring) {
          final dist = nx * p.$1 + ny * p.$2 + nz * p.$3 - planeD;
          if (dist.abs() > tol) {
            throw SkpWriteError(
              "hole point $p is ${dist.abs()} units off the face's own plane - "
              'a hole must lie on the same plane as the outer boundary',
            );
          }
        }
      }
    }
    final coplanar = _isCoplanar(outer);
    if (rings.isNotEmpty ||
        !autoTriangulate ||
        outer.length == 3 ||
        coplanar) {
      try {
        editor.addFace(
          outer,
          material: material,
          layer: layer,
          backMaterial: backMaterial,
          hidden: hidden,
          holes: rings,
          edgeFlags: flags,
          frontUv: frontUv,
          backUv: backUv,
          attributes: attributes,
        );
      } on SkpWriteError {
        rethrow;
      } catch (exc) {
        throw SkpWriteError('$exc');
      }
      return;
    }
    for (var i = 1; i < outer.length - 1; i++) {
      final triangle = [outer[0], outer[i], outer[i + 1]];
      try {
        editor.addFace(
          triangle,
          material: material,
          layer: layer,
          backMaterial: backMaterial,
          hidden: hidden,
          edgeFlags: flags,
          frontUv: frontUv,
          backUv: backUv,
          attributes: attributes,
        );
      } on SkpWriteError {
        rethrow;
      } catch (exc) {
        throw SkpWriteError('$exc');
      }
    }
  }

  /// Add one planar face (in inches) to the model root.
  void addFace(
    List<Point3> points, {
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    bool softEdges = false,
    bool smoothEdges = false,
    bool hiddenEdges = false,
    List<VffUvPair>? frontUv,
    List<VffUvPair>? backUv,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool autoTriangulate = false,
    List<Object> holes = const [],
  }) {
    _addFaceTo(
      _root,
      points,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      hiddenEdges: hiddenEdges,
      frontUv: frontUv,
      backUv: backUv,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
      autoTriangulate: autoTriangulate,
      holes: holes,
    );
  }

  /// Add only a circle's curve and edges (useful for passing as a hole in
  /// [addFace]).
  VffCurveHandle addCircleCurve(
    Point3 center,
    Point3 normal,
    double radius, {
    int numSegments = 24,
    bool hiddenEdges = false,
    bool softEdges = false,
    bool smoothEdges = false,
  }) {
    return _writeCircleCurve(
      _root,
      center,
      normal,
      radius,
      numSegments,
      flags: _edgeFlags(hiddenEdges, softEdges, smoothEdges),
    );
  }

  /// Add one circular face to the model root.
  void addCircle(
    Point3 center,
    Point3 normal,
    double radius, {
    int numSegments = 24,
    int? material,
    int? layer,
    int? backMaterial,
    bool hidden = false,
    List<VffUvPair>? frontUv,
    List<VffUvPair>? backUv,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    List<Object> holes = const [],
  }) {
    _addCircleTo(
      _root,
      center,
      normal,
      radius,
      numSegments: numSegments,
      material: material,
      layer: layer,
      backMaterial: backMaterial,
      hidden: hidden,
      frontUv: frontUv,
      backUv: backUv,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
      holes: holes,
    );
  }

  /// Add one open arc to the model root.
  void addArc(
    Point3 center,
    Point3 normal,
    double radius,
    double startAngle,
    double endAngle, {
    int numSegments = 24,
    bool hiddenEdges = false,
    bool softEdges = false,
    bool smoothEdges = false,
  }) {
    _addArcTo(
      _root,
      center,
      normal,
      radius,
      startAngle,
      endAngle,
      numSegments: numSegments,
      hiddenEdges: hiddenEdges,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
    );
  }

  /// Add one freeform polyline curve to the model root.
  void addPolyline(
    List<Point3> points, {
    bool closed = false,
    bool hiddenEdges = false,
    bool softEdges = false,
    bool smoothEdges = false,
    int? layer,
  }) {
    _addPolylineTo(
      _root,
      points,
      closed: closed,
      hiddenEdges: hiddenEdges,
      softEdges: softEdges,
      smoothEdges: smoothEdges,
      layer: layer,
    );
  }

  // -- definitions, groups & instances ------------------------------------

  /// Create a reusable component definition, run [body] to populate its
  /// geometry, and close it before returning its handle for [addInstance].
  VffComponentDefinitionBuilder addComponentDefinition(
    String name,
    void Function(VffComponentDefinitionBuilder def) body, {
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    String? guid,
    bool isGroup = false,
  }) {
    final def = openComponentDefinition(
      name,
      attributes: attributes,
      attributeDictName: attributeDictName,
      attributeDicts: attributeDicts,
      typedAttributeDicts: typedAttributeDicts,
      alwaysFacesCamera: alwaysFacesCamera,
      shadowsFaceSun: shadowsFaceSun,
      guid: guid,
      isGroup: isGroup,
    );
    body(def);
    def.close();
    return def;
  }

  /// Open a reusable component definition for explicit [VffComponentDefinitionBuilder.close].
  VffComponentDefinitionBuilder openComponentDefinition(
    String name, {
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool alwaysFacesCamera = false,
    bool shadowsFaceSun = false,
    String? guid,
    bool isGroup = false,
  }) {
    final guidBytes =
        (guid != null && guid.isNotEmpty) ? _archiveUuid(guid) : null;
    return VffComponentDefinitionBuilder._(
      this,
      _uniqueDefinitionName(name),
      kind: isGroup ? 1 : 0,
      alwaysFacesCamera: alwaysFacesCamera,
      shadowsFaceSun: shadowsFaceSun,
      guid: guidBytes,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
    );
  }

  /// Create a root-level group (`kind == 1`), run [body], then close and place
  /// it immediately.
  VffGroupBuilder addGroup(
    void Function(VffGroupBuilder group) body, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    final grp = openGroup(
      name: name,
      translation: translation,
      matrix3x3: matrix3x3,
      rotation: rotation,
      material: material,
      layer: layer,
      attributes: attributes,
      attributeDictName: attributeDictName,
      attributeDicts: attributeDicts,
      typedAttributeDicts: typedAttributeDicts,
      hidden: hidden,
    );
    body(grp);
    grp.close();
    return grp;
  }

  /// Open a root-level group for explicit [VffComponentDefinitionBuilder.close].
  VffGroupBuilder openGroup({
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _validateMaterial(material);
    _validateLayer(layer);
    _matrix13(translation, matrix3x3, rotation);
    return VffGroupBuilder._(
      this,
      name,
      owner: _root,
      placement: _GroupPlacementSpec(
        translation: translation,
        matrix3x3: matrix3x3,
        rotation: rotation,
        material: material,
        layer: layer,
        hidden: hidden,
        attributes: _resolveAttributeDicts(
          attributes,
          attributeDictName,
          attributeDicts,
          typedAttributeDicts,
        ),
      ),
    );
  }

  /// Place one instance of a closed [definition] in the model root.
  void addInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _root.addInstance(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
    );
  }

  /// Place one root-level group instance referencing a closed [definition].
  void addGroupInstance(
    VffComponentDefinitionBuilder definition, {
    String? name,
    Point3 translation = (0.0, 0.0, 0.0),
    Matrix3x3? matrix3x3,
    Rotation? rotation,
    int? material,
    int? layer,
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
    bool hidden = false,
  }) {
    _checkPlacement(
      definition,
      translation,
      matrix3x3,
      rotation,
      material,
      layer,
    );
    _root.addGroup(
      definition.id,
      _matrix13(translation, matrix3x3, rotation),
      definitionBounds: definition._editor.bounds,
      name: name ?? definition.name,
      material: material,
      layer: layer,
      hidden: hidden,
      attributes: _resolveAttributeDicts(
        attributes,
        attributeDictName,
        attributeDicts,
        typedAttributeDicts,
      ),
    );
  }

  // -- annotations, guides & section planes -------------------------------

  /// Add a leader or screen text to the model root.
  void addText(
    String text,
    Point3 point, {
    Point3 leader = (15.0, 15.0, 15.0),
    int? layer,
    bool hidden = false,
    int leaderType = 2,
    int arrowType = 3,
    (double, double)? screenPosition,
    bool displayLeader = true,
  }) {
    _validateLayer(layer);
    final (lb, screen, effLeader, effDisplay) = _prepareText(
      text,
      point,
      leader,
      leaderType,
      arrowType,
      screenPosition,
      displayLeader,
    );
    _root.addText(
      text,
      point,
      lb,
      leaderType: effLeader,
      arrowType: arrowType,
      screenPosition: screen,
      displayLeader: effDisplay,
      layer: layer,
      hidden: hidden,
    );
  }

  /// Add a free linear dimension to the model root.
  void addDimension(
    Point3 p1,
    Point3 p2, {
    double? offset,
    Point3? offsetVector,
    int? layer,
    bool hidden = false,
    String text = '',
  }) {
    _validateLayer(layer);
    _checkValidUtf16(
      text,
      'addDimension: text contains an unpaired UTF-16 surrogate',
    );
    final (a, b, normal, xaxis, scalar, axis) = _prepareDimension(
      p1,
      p2,
      offset: offset,
      offsetVector: offsetVector,
    );
    _root.addDimension(
      a,
      b,
      normal,
      xaxis,
      scalar,
      axis: axis,
      layer: layer,
      hidden: hidden,
      text: text,
    );
  }

  /// Add a bounded or unbounded construction line to the model root.
  void addConstructionLine(
    Point3 point, {
    Point3? point2,
    Point3? direction,
    int? layer,
    bool hidden = false,
  }) {
    _validateLayer(layer);
    final (p, dirv, start, end) = _resolveConstructionLineParams(
      point,
      point2: point2,
      direction: direction,
    );
    _root.addGuideLine(p, dirv, start, end, layer: layer, hidden: hidden);
  }

  /// Add a construction point to the model root.
  void addConstructionPoint(
    Point3 position, {
    int? layer,
    bool hidden = false,
  }) {
    _validateLayer(layer);
    final p = _finitePoint3(position, 'addConstructionPoint');
    _root.addGuidePoint(p, layer: layer, hidden: hidden);
  }

  /// Add a section plane to the model root (optionally marking it active).
  void addSectionPlane(
    Point3 point,
    Point3 normal, {
    int? layer,
    bool hidden = false,
    bool locked = false,
    String name = '',
    String symbol = '',
    bool active = false,
  }) {
    _validateLayer(layer);
    final p = _finitePoint3(point, 'addSectionPlane');
    final n = _finitePoint3(normal, 'addSectionPlane');
    if (n == (0.0, 0.0, 0.0)) {
      throw SkpWriteError('addSectionPlane: normal must be nonzero');
    }
    _checkValidUtf16(
      name,
      'addSectionPlane: name contains an unpaired UTF-16 surrogate',
    );
    _checkValidUtf16(
      symbol,
      'addSectionPlane: symbol contains an unpaired UTF-16 surrogate',
    );
    _root.addSectionPlane(
      p,
      n,
      name: name,
      symbol: symbol,
      layer: layer,
      hidden: hidden,
      locked: locked,
      active: active,
    );
  }

  // -- scenes, camera & document settings ---------------------------------

  (Point3, Point3, Point3, bool, double, double) _validateCamera(
    Point3 eye,
    Point3 target,
    Point3? up,
    bool perspective,
    double fov,
    double orthoHeight,
  ) {
    if (!eye.$1.isFinite ||
        !eye.$2.isFinite ||
        !eye.$3.isFinite ||
        !target.$1.isFinite ||
        !target.$2.isFinite ||
        !target.$3.isFinite ||
        !fov.isFinite ||
        !orthoHeight.isFinite ||
        (up != null &&
            (!up.$1.isFinite || !up.$2.isFinite || !up.$3.isFinite))) {
      throw SkpWriteError('scene camera values must be finite numbers');
    }
    final dx = target.$1 - eye.$1;
    final dy = target.$2 - eye.$2;
    final dz = target.$3 - eye.$3;
    if (!dx.isFinite || !dy.isFinite || !dz.isFinite) {
      throw SkpWriteError('scene camera values must be finite numbers');
    }
    if (dx == 0.0 && dy == 0.0 && dz == 0.0) {
      throw SkpWriteError('scene camera eye and target coincide');
    }
    final corrected = up ?? _defaultCameraUp(eye, target);
    final d = (dx, dy, dz);
    final cross = _cross3(d, corrected);
    final crossLen = vffHypot3(cross.$1, cross.$2, cross.$3);
    final dLen = vffHypot3(dx, dy, dz);
    final uLen = vffHypot3(corrected.$1, corrected.$2, corrected.$3);
    if (crossLen <= 1e-9 * dLen * max(uLen, 1e-300)) {
      throw SkpWriteError(
        'scene up vector is zero or parallel to the view direction',
      );
    }
    if (!(fov > 0.0 && fov < 180.0)) {
      throw SkpWriteError(
        'scene field of view must be between 0 and 180 degrees',
      );
    }
    if (!(orthoHeight > 0.0)) {
      throw SkpWriteError('scene orthoHeight must be positive');
    }
    return (eye, target, corrected, perspective, fov, orthoHeight);
  }

  /// Add a scene (camera plus hidden tags) without changing the model camera.
  void addScene(
    String name,
    Point3 eye,
    Point3 target, {
    Point3? up,
    bool perspective = true,
    double fov = 35.0,
    double orthoHeight = 200.0,
    List<int> hiddenLayers = const [],
  }) {
    if (name.isEmpty) {
      throw SkpWriteError('a scene needs a name');
    }
    _checkValidUtf16(name, 'scene name is not valid text');
    if (name.codeUnits.length >= 0xFF) {
      throw SkpWriteError('scene name too long to encode (255 char limit)');
    }
    if (_template.scenes.any((s) => s.name == name)) {
      throw SkpWriteError("a scene named '$name' already exists");
    }
    final dedupHidden = <int>[];
    final seen = <int>{};
    final known = Set<int>.from(layersByName.values);
    final unknown = <int>[];
    for (final h in hiddenLayers) {
      if (seen.add(h)) {
        dedupHidden.add(h);
        if (!known.contains(h)) unknown.add(h);
      }
    }
    if (unknown.isNotEmpty) {
      throw SkpWriteError(
        'hiddenLayers has handles addLayer never returned: $unknown',
      );
    }
    final (e, t, u, persp, f, oh) =
        _validateCamera(eye, target, up, perspective, fov, orthoHeight);
    _template.addScene(
      name,
      e,
      t,
      u,
      perspective: persp,
      fov: f,
      orthoHeight: oh,
      hiddenLayers: dedupHidden,
    );
  }

  /// Set the model's start camera.
  void setCamera(
    Point3 eye,
    Point3 target, {
    Point3? up,
    bool perspective = true,
    double fov = 35.0,
    double orthoHeight = 200.0,
  }) {
    final (e, t, u, persp, f, oh) =
        _validateCamera(eye, target, up, perspective, fov, orthoHeight);
    _template.setCamera(
      e,
      t,
      u,
      perspective: persp,
      fov: f,
      orthoHeight: oh,
    );
  }

  /// Set the file/model UUID (canonical 32 hex digits or 8-4-4-4-12).
  void setGuid(String guid) {
    _template.options.modelGuid = _archiveUuid(guid);
  }

  /// Accept the default document settings; non-default values throw
  /// [SkpWriteError] until VFF document-option patching is implemented.
  void setDocumentOptions(DocumentOptions options) {
    if (options.lengthUnit != 0 ||
        options.lengthPrecision != 3 ||
        options.styleItems.isNotEmpty) {
      throw SkpWriteError(
        'VFF document options are not supported by the VFF writer yet',
      );
    }
  }

  /// Attach custom dictionaries to the model itself (replacing matching names
  /// in place while preserving other template dictionaries).
  void setModelAttributes({
    Map<String, Object?>? attributes,
    String attributeDictName = 'attributes',
    List<(String, Map<String, Object?>)> attributeDicts = const [],
    List<TypedAttributeDict> typedAttributeDicts = const [],
  }) {
    final resolved = _resolveAttributeDicts(
      attributes,
      attributeDictName,
      attributeDicts,
      typedAttributeDicts,
    );
    try {
      _root.addModelAttributes(resolved);
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Serialize and return the finished VFF `.skp` bytes.
  Uint8List toBytes() {
    if (_openDefinitions.isNotEmpty) {
      final openDef = _openDefinitions.first;
      throw SkpWriteError(
        "component definition '${openDef.name}' is still open - close it "
        'before saving the file',
      );
    }
    _root.finalize();
    try {
      return _template.build();
    } on SkpWriteError {
      rethrow;
    } catch (exc) {
      throw SkpWriteError('$exc');
    }
  }

  /// Write the finished VFF `.skp` file to [path].
  void save(String path) {
    File(path).writeAsBytesSync(toBytes());
  }
}

/// Start building a new SketchUp 2021+ (VFF) `.skp` file from scratch or from
/// an existing VFF [template].
VffBuilder createVff({
  Object? template,
  Map<String, Object?>? attributes,
  String attributeDictName = 'attributes',
  List<(String, Map<String, Object?>)> attributeDicts = const [],
  List<TypedAttributeDict> typedAttributeDicts = const [],
  int? guidSeed,
  int? saveTime,
  int? definitionTime,
  Object? modelGuid,
}) {
  return VffBuilder(
    template: template,
    attributes: attributes,
    attributeDictName: attributeDictName,
    attributeDicts: attributeDicts,
    typedAttributeDicts: typedAttributeDicts,
    guidSeed: guidSeed,
    saveTime: saveTime,
    definitionTime: definitionTime,
    modelGuid: modelGuid,
  );
}
