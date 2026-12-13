import 'dart:math';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/triangulator.dart';
import 'package:test/test.dart';

/// Direct tests of Triangulator/Earcut against known shapes where a naive
/// fan triangulation (this project's earlier approach) gives the wrong
/// answer: a concave outline, and a polygon with a hole. Earcut (ported
/// from the same library the TypeScript port already depends on) must
/// handle both correctly.
double _trianglesArea(List<List<int>> triangles, Map<int, (double, double, double)> vertices) {
  double total = 0;
  for (final tri in triangles) {
    final (ax, ay, _) = vertices[tri[0]]!;
    final (bx, by, _) = vertices[tri[1]]!;
    final (cx, cy, _) = vertices[tri[2]]!;
    total += 0.5 * ((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)).abs();
  }
  return total;
}

void main() {
  test('concave L-shape covers exact area with no overlap', () {
    // (0,0) (4,0) (4,2) (2,2) (2,4) (0,4) - area = 4*4 - 2*2 = 12.
    final vertices = <int, (double, double, double)>{
      0: (0, 0, 0),
      1: (4, 0, 0),
      2: (4, 2, 0),
      3: (2, 2, 0),
      4: (2, 4, 0),
      5: (0, 4, 0),
    };
    final loops = [
      [0, 1, 2, 3, 4, 5],
    ];

    final triangles = Triangulator.triangulateFace3D(vertices, loops, (0, 0, 1));

    expect(triangles.length, 4); // n-2 triangles for a 6-gon
    expect(_trianglesArea(triangles, vertices), closeTo(12.0, 1e-6));

    for (final tri in triangles) {
      expect(tri.toSet().length, 3);
      for (final v in tri) {
        expect(vertices.containsKey(v), isTrue);
      }
    }
  });

  test('concave quad splits along the diagonal inside it', () {
    // A dart of area 4 whose reflex corner is vertex 1: the 0-2 diagonal
    // runs outside it.
    final vertices = <int, (double, double, double)>{
      0: (4, 0, 0),
      1: (1, 1, 0),
      2: (0, 4, 0),
      3: (0, 0, 0),
    };
    final loops = [
      [0, 1, 2, 3],
    ];

    final triangles = Triangulator.triangulateFace3D(vertices, loops, (0, 0, 1));

    expect(triangles.length, 2);
    expect(_trianglesArea(triangles, vertices), closeTo(4.0, 1e-6));
  });

  test('square with hole excludes hole area', () {
    // Outer 10x10 square (0..10), inner 2x2 hole square (4..6) - area must
    // be 100 - 4 = 96, and no triangle may cover the hole's interior.
    final vertices = <int, (double, double, double)>{
      0: (0, 0, 0),
      1: (10, 0, 0),
      2: (10, 10, 0),
      3: (0, 10, 0),
      10: (4, 4, 0),
      11: (6, 4, 0),
      12: (6, 6, 0),
      13: (4, 6, 0),
    };
    final loops = [
      [0, 1, 2, 3],
      [10, 11, 12, 13],
    ];

    final triangles = Triangulator.triangulateFace3D(vertices, loops, (0, 0, 1));

    expect(triangles, isNotEmpty);
    expect(_trianglesArea(triangles, vertices), closeTo(96.0, 1e-6));

    for (final tri in triangles) {
      final cx = (vertices[tri[0]]!.$1 + vertices[tri[1]]!.$1 + vertices[tri[2]]!.$1) / 3.0;
      final cy = (vertices[tri[0]]!.$2 + vertices[tri[1]]!.$2 + vertices[tri[2]]!.$2) / 3.0;
      final centroidInHole = cx > 4 && cx < 6 && cy > 4 && cy < 6;
      expect(centroidInHole, isFalse);
    }
  });

  test('concave and multi-hole faces cover exact area', () {
    const sqInPerSqM = 1.0 / (0.0254 * 0.0254);
    final s2 = 1.0 / sqrt(2.0);
    final s6 = 1.0 / sqrt(6.0);
    Point3 tilted(double x, double y) =>
        (150.0 + x * s2 + y * s6, 150.0 - x * s2 + y * s6, 30.0 - 2.0 * y * s6);

    final cases = <(String, List<Point3>, List<List<Point3>>, int, double)>[
      (
        'L_shape',
        [
          (0, 0, 0),
          (20, 0, 0),
          (20, 10, 0),
          (10, 10, 0),
          (10, 20, 0),
          (0, 20, 0)
        ],
        [],
        4,
        300.0,
      ),
      (
        'U_shape',
        [
          (0, 0, 0),
          (30, 0, 0),
          (30, 20, 0),
          (23, 20, 0),
          (23, 5, 0),
          (7, 5, 0),
          (7, 20, 0),
          (0, 20, 0)
        ],
        [],
        6,
        360.0,
      ),
      (
        'Comb_5tooth',
        [
          (0, 0, 0),
          (54, 0, 0),
          (54, 20, 0),
          (48, 20, 0),
          (48, 6, 0),
          (42, 6, 0),
          (42, 20, 0),
          (36, 20, 0),
          (36, 6, 0),
          (30, 6, 0),
          (30, 20, 0),
          (24, 20, 0),
          (24, 6, 0),
          (18, 6, 0),
          (18, 20, 0),
          (12, 20, 0),
          (12, 6, 0),
          (6, 6, 0),
          (6, 20, 0),
          (0, 20, 0),
        ],
        [],
        18,
        744.0,
      ),
      (
        'Rect_3holes',
        [(0, 0, 0), (100, 0, 0), (100, 60, 0), (0, 60, 0)],
        [
          [(8, 8, 0), (28, 8, 0), (28, 23, 0), (8, 23, 0)],
          [(40, 12, 0), (58, 12, 0), (58, 32, 0), (40, 32, 0)],
          [(72, 38, 0), (87, 38, 0), (87, 50, 0), (72, 50, 0)],
        ],
        20,
        5160.0,
      ),
      (
        'L_3holes',
        [
          (0, 0, 0),
          (100, 0, 0),
          (100, 50, 0),
          (50, 50, 0),
          (50, 100, 0),
          (0, 100, 0)
        ],
        [
          [(10, 10, 0), (20, 10, 0), (20, 20, 0), (10, 20, 0)],
          [(65, 15, 0), (77, 15, 0), (77, 23, 0), (65, 23, 0)],
          [(15, 65, 0), (25, 65, 0), (25, 77, 0), (15, 77, 0)],
        ],
        22,
        7184.0,
      ),
      (
        'U_3holes',
        [
          (0, 0, 0),
          (100, 0, 0),
          (100, 80, 0),
          (70, 80, 0),
          (70, 30, 0),
          (30, 30, 0),
          (30, 80, 0),
          (0, 80, 0)
        ],
        [
          [(10, 45, 0), (20, 45, 0), (20, 65, 0), (10, 65, 0)],
          [(40, 10, 0), (60, 10, 0), (60, 20, 0), (40, 20, 0)],
          [(80, 45, 0), (90, 45, 0), (90, 65, 0), (80, 65, 0)],
        ],
        24,
        5400.0,
      ),
      (
        'Tilted_U_hole',
        [
          tilted(0, 0),
          tilted(40, 0),
          tilted(40, 30),
          tilted(28, 30),
          tilted(28, 12),
          tilted(12, 12),
          tilted(12, 30),
          tilted(0, 30),
        ],
        [
          [tilted(4, 3), tilted(10, 3), tilted(10, 9), tilted(4, 9)],
        ],
        12,
        876.0,
      ),
    ];

    for (final (name, outer, holes, expectedTris, expectedArea) in cases) {
      final builder = create();
      builder.addFace(outer, holes: holes);
      final scene = SkpFile.fromBuffer(builder.toBytes()).buildScene();

      int tris = 0;
      double areaM2 = 0.0;
      for (final prim in scene.surfacePrimitives) {
        final a = prim.positions;
        tris += prim.indices.length ~/ 3;
        for (int t = 0; t < prim.indices.length; t += 3) {
          final ia = prim.indices[t] * 3;
          final ib = prim.indices[t + 1] * 3;
          final ic = prim.indices[t + 2] * 3;
          final ux = a[ib] - a[ia];
          final uy = a[ib + 1] - a[ia + 1];
          final uz = a[ib + 2] - a[ia + 2];
          final vx = a[ic] - a[ia];
          final vy = a[ic + 1] - a[ia + 1];
          final vz = a[ic + 2] - a[ia + 2];
          final cx = uy * vz - uz * vy;
          final cy = uz * vx - ux * vz;
          final cz = ux * vy - uy * vx;
          areaM2 += 0.5 * sqrt(cx * cx + cy * cy + cz * cz);
        }
      }

      expect(tris, expectedTris, reason: '$name: triangle count mismatch');
      expect(areaM2 * sqInPerSqM, closeTo(expectedArea, 1e-2),
          reason: '$name: area mismatch');
    }
  });
}
