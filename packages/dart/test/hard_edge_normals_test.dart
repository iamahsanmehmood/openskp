import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const _axisNormals = <(double, double, double)>[
  (1.0, 0.0, 0.0),
  (-1.0, 0.0, 0.0),
  (0.0, 1.0, 0.0),
  (0.0, -1.0, 0.0),
  (0.0, 0.0, 1.0),
  (0.0, 0.0, -1.0),
];

bool _isAxisNormal(double nx, double ny, double nz) => _axisNormals.any(
      (a) => (nx - a.$1).abs() < 1e-5 && (ny - a.$2).abs() < 1e-5 && (nz - a.$3).abs() < 1e-5,
    );

Uint8List _buildPlainBoxBytes() {
  final b = create();
  final mat = b.addMaterial('Box', [200, 200, 200]);
  b.addFace(
    [(0.0, 0.0, 0.0), (0.0, 10.0, 0.0), (10.0, 10.0, 0.0), (10.0, 0.0, 0.0)],
    material: mat,
    backMaterial: mat,
  );
  b.addFace(
    [(0.0, 0.0, 10.0), (10.0, 0.0, 10.0), (10.0, 10.0, 10.0), (0.0, 10.0, 10.0)],
    material: mat,
    backMaterial: mat,
  );
  b.addFace(
    [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 0.0, 10.0), (0.0, 0.0, 10.0)],
    material: mat,
    backMaterial: mat,
  );
  b.addFace(
    [(0.0, 10.0, 0.0), (0.0, 10.0, 10.0), (10.0, 10.0, 10.0), (10.0, 10.0, 0.0)],
    material: mat,
    backMaterial: mat,
  );
  b.addFace(
    [(0.0, 0.0, 0.0), (0.0, 0.0, 10.0), (0.0, 10.0, 10.0), (0.0, 10.0, 0.0)],
    material: mat,
    backMaterial: mat,
  );
  b.addFace(
    [(10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (10.0, 10.0, 10.0), (10.0, 0.0, 10.0)],
    material: mat,
    backMaterial: mat,
  );
  return b.toBytes();
}

Uint8List _buildRightAngleTrianglesBytes() {
  final b = create();
  final mat = b.addMaterial('Corner', [200, 200, 200]);
  // Face A in XY plane (+Z normal -> glTF +Y) and Face B in XZ plane (-Y normal -> glTF +Z).
  b.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)], material: mat, backMaterial: mat);
  b.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 0.0, 10.0)], material: mat, backMaterial: mat);
  return b.toBytes();
}

void main() {
  group('hard-edge vertex normals (#850)', () {
    test('plain box at the origin has 24 vertices with single-face normals', () {
      final bytes = _buildPlainBoxBytes();

      final baked = SkpFile.fromBuffer(bytes).buildScene();
      expect(baked.glbPrimitives, hasLength(1));
      final bp = baked.glbPrimitives.first;
      expect(bp.positions.length ~/ 3, equals(24));
      for (var i = 0; i < bp.normals.length; i += 3) {
        expect(_isAxisNormal(bp.normals[i], bp.normals[i + 1], bp.normals[i + 2]), isTrue);
      }

      final inst = SkpFile.fromBuffer(bytes).buildInstancedScene();
      expect(inst.meshResources, hasLength(1));
      expect(inst.meshResources.first.primitives, hasLength(1));
      final ip = inst.meshResources.first.primitives.first;
      expect(ip.positions.length ~/ 3, equals(24));
      for (var i = 0; i < ip.normals.length; i += 3) {
        expect(_isAxisNormal(ip.normals[i], ip.normals[i + 1], ip.normals[i + 2]), isTrue);
      }
    });

    test('two 90-degree triangles at the origin split into 6 vertices', () {
      final bytes = _buildRightAngleTrianglesBytes();

      void checkPrimitive(List<double> positions, List<double> normals) {
        expect(positions.length ~/ 3, equals(6));
        final originNormals = <(double, double, double)>[];
        for (var i = 0; i < positions.length; i += 3) {
          if (positions[i].abs() < 1e-6 &&
              positions[i + 1].abs() < 1e-6 &&
              positions[i + 2].abs() < 1e-6) {
            originNormals.add((normals[i], normals[i + 1], normals[i + 2]));
          }
        }
        expect(originNormals, hasLength(2));
        expect(
          originNormals.any((n) => n.$1.abs() < 1e-5 && (n.$2 - 1.0).abs() < 1e-5 && n.$3.abs() < 1e-5),
          isTrue,
        );
        expect(
          originNormals.any((n) => n.$1.abs() < 1e-5 && n.$2.abs() < 1e-5 && (n.$3 - 1.0).abs() < 1e-5),
          isTrue,
        );
      }

      final bp = SkpFile.fromBuffer(bytes).buildScene().glbPrimitives.first;
      checkPrimitive(bp.positions, bp.normals);

      final ip = SkpFile.fromBuffer(bytes).buildInstancedScene().meshResources.first.primitives.first;
      checkPrimitive(ip.positions, ip.normals);
    });

    test('coplanar faces still share vertices', () {
      final b = create();
      final mat = b.addMaterial('Flat', [200, 200, 200]);
      b.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0)], material: mat, backMaterial: mat);
      b.addFace([(0.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)], material: mat, backMaterial: mat);
      final bytes = b.toBytes();

      expect(SkpFile.fromBuffer(bytes).buildScene().glbPrimitives.first.positions.length ~/ 3, equals(4));
      expect(
        SkpFile.fromBuffer(bytes).buildInstancedScene().meshResources.first.primitives.first.positions.length ~/ 3,
        equals(4),
      );
    });
  });
}
