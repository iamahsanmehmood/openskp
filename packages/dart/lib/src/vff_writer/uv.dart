/// Per-face texture placement for the VFF writer.
///
/// Ported from `openskp._vff_writer.uv`. Turns three model-point / tile-space
/// UV pin pairs into the stored 3x3 projective matrix SketchUp 2025 writes
/// inside `0x05DD > 0x36B1 > 0x36B2 > 0x2710 > 0x2711/0x2712 > 0x2713 > 0x2715`.
library;

import 'dart:math' show sqrt;
import 'dart:typed_data';

import '../create.dart' show Point3;
import 'tlv.dart' show VffRecord, vffF64s, vffRecord, vffU32;

/// Row-major 3x3 identity UV matrix used for an unpositioned face side.
const List<double> identityUvMatrix = [
  1.0, 0.0, 0.0, //
  0.0, 1.0, 0.0, //
  0.0, 0.0, 1.0,
];

const int tUvAttr = 0x05DD;
const int tUvList = 0x36B1;
const int tUvSet = 0x36B2;
const int tUvCoords = 0x2710;
const int tUvEmpty = 0x36B0;
const int tUvFront = 0x2711;
const int tUvBack = 0x2712;
const int tUvSide = 0x2713;
const int tUvFlags = 0x2714;
const int tUvMatrix = 0x2715;
const int tUvOffset = 0x2716;
const int tUvPins = 0x2717;

double _normZero(double v) => v == 0.0 ? 0.0 : v;

/// The `(xr, yr)` plane basis SketchUp projects textures with.
(Point3, Point3) vffFaceUvBasis(Point3 normal) {
  final (nx, ny, nz) = normal;
  final cx = -ny;
  final cy = nx;
  final length = sqrt(cx * cx + cy * cy);
  if (length < 1e-3) {
    final xr = (nz >= 0.0 ? 1.0 : -1.0, 0.0, 0.0);
    const yr = (0.0, 1.0, 0.0);
    return (xr, yr);
  }
  final xr = (cx / length, cy / length, 0.0);
  final yr = (
    ny * xr.$3 - nz * xr.$2,
    nz * xr.$1 - nx * xr.$3,
    nx * xr.$2 - ny * xr.$1,
  );
  return (xr, yr);
}

/// Inverse of a row-major 3x3 matrix; throws [FormatException] when singular.
List<double> invert3(List<double> matrix) {
  final a = matrix[0], b = matrix[1], c = matrix[2];
  final d = matrix[3], e = matrix[4], f = matrix[5];
  final g = matrix[6], h = matrix[7], i = matrix[8];
  final det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
  if (det.abs() < 1e-15) {
    throw const FormatException('texture placement is degenerate (singular matrix)');
  }
  return [
    _normZero((e * i - f * h) / det),
    _normZero((c * h - b * i) / det),
    _normZero((b * f - c * e) / det),
    _normZero((f * g - d * i) / det),
    _normZero((a * i - c * g) / det),
    _normZero((c * d - a * f) / det),
    _normZero((d * h - e * g) / det),
    _normZero((b * g - a * h) / det),
    _normZero((a * e - b * d) / det),
  ];
}

(double, double, double) _solveAffine(
  List<(double, double)> points,
  List<double> values,
) {
  if (points.length != 3 || values.length != 3) {
    throw const FormatException(
      'texture positioning needs exactly 3 (point, uv) pairs',
    );
  }
  final (x0, y0) = points[0];
  final (x1, y1) = points[1];
  final (x2, y2) = points[2];
  final det = x0 * (y1 - y2) - y0 * (x1 - x2) + (x1 * y2 - x2 * y1);
  if (det.abs() < 1e-15) {
    throw const FormatException('texture pins must not be collinear');
  }
  final v0 = values[0], v1 = values[1], v2 = values[2];
  final a = (v0 * (y1 - y2) - y0 * (v1 - v2) + (v1 * y2 - v2 * y1)) / det;
  final b = (x0 * (v1 - v2) - v0 * (x1 - x2) + (x1 * v2 - x2 * v1)) / det;
  final c = (x0 * (y1 * v2 - y2 * v1) -
          y0 * (x1 * v2 - x2 * v1) +
          v0 * (x1 * y2 - x2 * y1)) /
      det;
  return (_normZero(a), _normZero(b), _normZero(c));
}

/// Compute the stored 9-double matrix for three model-point/UV pins (UV in tiles).
List<double> uvMatrixFromPins(
  List<(Point3, (double, double))> pins,
  Point3 normal,
  double tileWidth,
  double tileHeight,
) {
  if (!tileWidth.isFinite || !tileHeight.isFinite) {
    throw const FormatException('a textured material needs a finite applied size');
  }
  if (tileWidth.abs() < 1e-12 || tileHeight.abs() < 1e-12) {
    throw const FormatException('a textured material needs a non-zero applied size');
  }
  if (pins.length != 3) {
    throw const FormatException(
      'texture positioning needs exactly 3 (point, uv) pairs',
    );
  }
  for (final (point, uv) in pins) {
    if (!point.$1.isFinite ||
        !point.$2.isFinite ||
        !point.$3.isFinite ||
        !uv.$1.isFinite ||
        !uv.$2.isFinite) {
      throw const FormatException('texture pins must contain only finite numbers');
    }
  }
  if (!normal.$1.isFinite || !normal.$2.isFinite || !normal.$3.isFinite) {
    throw const FormatException('face normal must contain only finite numbers');
  }
  final (xr, yr) = vffFaceUvBasis(normal);
  final planePoints = <(double, double)>[];
  final qx = <double>[];
  final qy = <double>[];
  for (final (point, (u, v)) in pins) {
    final x = point.$1 * xr.$1 + point.$2 * xr.$2 + point.$3 * xr.$3;
    final y = point.$1 * yr.$1 + point.$2 * yr.$2 + point.$3 * yr.$3;
    planePoints.add((x, y));
    qx.add(u * tileWidth);
    qy.add(v * tileHeight);
  }
  final (a, b, e) = _solveAffine(planePoints, qx);
  final (c, d, f) = _solveAffine(planePoints, qy);
  return invert3([a, c, 0.0, b, d, 0.0, e, f, 1.0]);
}

VffRecord _uvSide(List<double> matrix, bool positioned) {
  return VffRecord(
    tUvSide,
    children: [
      vffRecord(tUvFlags, vffU32(positioned ? 1 : 0)),
      vffRecord(tUvMatrix, vffF64s(matrix)),
      vffRecord(tUvOffset, vffF64s([0.0, 0.0, 0.0])),
      vffRecord(tUvPins, Uint8List(0)),
    ],
  );
}

/// Build the `0x2710` coordinates record holding a face's texture placement.
VffRecord uvAttribute({List<double>? front, List<double>? back}) {
  return VffRecord(
    tUvCoords,
    children: [
      vffRecord(tUvEmpty, Uint8List(0)),
      VffRecord(
        tUvFront,
        children: [_uvSide(front ?? identityUvMatrix, front != null)],
      ),
      VffRecord(
        tUvBack,
        children: [_uvSide(back ?? identityUvMatrix, back != null)],
      ),
    ],
  );
}
