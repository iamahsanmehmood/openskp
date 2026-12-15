import 'dart:io';
import 'dart:math';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/legacy.dart';
import 'package:test/test.dart';

/// Real-file regression test for the classic (pre-2021) MFC .skp reader.
///
/// Fixture: fixtures/capilla_quiroz_v17.skp - a small chapel authored in
/// SketchUp 2017 (v17.0.18899, ~212 KB), the same real-file fixture Marco
/// Sumari contributed for the Python legacy reader (PR #14), also used by
/// the TypeScript and C# ports' equivalent tests. Every assertion here
/// mirrors those tests' byte-for-byte-matched values against Python ground
/// truth.
void main() {
  final fixturePath =
      '${Directory.current.path}/test/fixtures/capilla_quiroz_v17.skp';

  test('detects a legacy container', () {
    final bytes = File(fixturePath).readAsBytesSync();
    expect(Legacy.isLegacy(bytes), isTrue);
  });

  test('parses a real v17 file matching Python ground truth exactly', () {
    final model = SkpFile.open(fixturePath).parse();

    expect(model.version, '{17.0.18899}');

    // Units - legacy (pre-2021 MFC) files carry no meta/meta.dat
    // container, so there is no known source for this.
    expect(model.units, isNull);

    // Definitions - ROOT is exposed separately via model.root, so only the
    // two named component definitions show up here.
    expect(model.definitions.length, 2);

    final puerta = model.definitions[40];
    expect(puerta, isNotNull);
    expect(puerta!.name, 'puerta');
    expect(puerta.faces.length, 24);
    expect(puerta.edges.length, 95);
    expect(puerta.vertices.length, 64);

    final grada = model.definitions[395];
    expect(grada, isNotNull);
    expect(grada!.name, 'grada');
    expect(grada.faces.length, 11);
    expect(grada.edges.length, 30);
    expect(grada.vertices.length, 20);

    final v45 = puerta.vertices[45];
    expect(v45, isNotNull);
    expect(v45!.x, closeTo(60.671292283583, 1e-9));
    expect((v45.y - 8.526512829121202e-14).abs(), lessThan(1e-18));
    expect(v45.z, closeTo(109.03580700984524, 1e-9));

    expect(model.materials.length, 16);
    final materialNames = model.materials.map((m) => m.name).toList()..sort();
    final expectedNames = [
      '*1',
      '[0037_SandyBrown]',
      '[0048_PaleGoldenrod]',
      '[0050_LemonChiffon]',
      '[0062_YellowGreen]',
      '[0064_Chartreuse]',
      '[0069_LimeGreen]',
      '[0070_SpringGreen]',
      '[0097_DeepSkyBlue]',
      '[0102_RoyalBlue]',
      '[Color G03]',
      '[Polished Concrete New]',
      '[Polished Concrete Old]',
      '[Roofing Tile Spanish]',
      '[Translucent Glass Blue]',
      '[Translucent Glass Safety]',
    ]..sort();
    expect(materialNames, expectedNames);

    expect(model.layers.length, 1);
    expect(model.layers[0].name, 'Layer0');
    expect(model.layers[0].hidden, false);

    double minX = double.infinity,
        minY = double.infinity,
        minZ = double.infinity;
    double maxX = -double.infinity,
        maxY = -double.infinity,
        maxZ = -double.infinity;
    for (final d in model.definitions.values) {
      for (final v in d.vertices.values) {
        minX = min(minX, v.x);
        maxX = max(maxX, v.x);
        minY = min(minY, v.y);
        maxY = max(maxY, v.y);
        minZ = min(minZ, v.z);
        maxZ = max(maxZ, v.z);
      }
    }
    expect(minX, closeTo(0.0, 1e-2));
    expect(minY, closeTo(0.0, 1e-2));
    expect(minZ, closeTo(0.0, 1e-2));
    expect(maxX, closeTo(77.402, 1e-2));
    expect(maxY, closeTo(51.969, 1e-2));
    expect(maxZ, closeTo(133.071, 1e-2));

    // Root-level placements: 3 instances (2x grada, 1x puerta). ref_idx on
    // the legacy path is the definition's slot id (legacy instances carry
    // no guid, matching Python/TS/C#'s ref_guid = "" for this path).
    expect(model.root.instances.length, 3);
    final byRefIdx = model.root.instances
        .map((i) => model.definitions[i.refIdx]?.name)
        .toList()
      ..sort();
    expect(byRefIdx, ['grada', 'grada', 'puerta']);
    for (final inst in model.root.instances) {
      expect(inst.hidden, isFalse);
    }
    for (final def in model.definitions.values) {
      for (final face in def.faces.values) {
        expect(face.hidden, isFalse);
      }
    }

    // Regression: CFace's attribute container (which carries any
    // positioned/photo-fitted CFaceTextureCoords record) was read and then
    // silently discarded, so uvTransform never got populated for legacy
    // files at all - every legacy face fell back to the default
    // face-plane projection even when the SketchUp author had explicitly
    // positioned a texture. 32 matches Python's/TS's/C++'s independently-
    // verified count of faces with a real uvTransform on this exact
    // fixture (0 have uvProjected - this file has no PROJECTED/
    // terrain-drape textures).
    var withUvTransform = 0;
    var withUvProjected = 0;
    for (final def in model.definitions.values) {
      for (final face in def.faces.values) {
        if (face.uvTransform != null) withUvTransform++;
        if (face.uvProjected) withUvProjected++;
      }
    }
    for (final face in model.root.faces.values) {
      if (face.uvTransform != null) withUvTransform++;
      if (face.uvProjected) withUvProjected++;
    }
    expect(withUvTransform, 32);
    expect(withUvProjected, 0);
  });

  test('uses the first CFaceTextureCoords record when a classic face carries two',
      () {
    final dualPath =
        '${Directory.current.path}/../python/tests/fixtures/legacy_attribute_dictionaries_2017.skp';
    final model = SkpFile.open(dualPath).parse();
    final sree =
        model.definitions.values.singleWhere((d) => d.name == 'Sree');

    final face12 =
        sree.faces.values.singleWhere((f) => f.persistentId == 44886);
    final face4 =
        sree.faces.values.singleWhere((f) => f.persistentId == 45773);

    expect(face12.loops.length, 1);
    expect(face12.loops[0].length, 12);
    expect(face4.loops.length, 1);
    expect(face4.loops[0].length, 4);
    for (final face in [face12, face4]) {
      expect(face.normal, isNotNull);
      final (nx, ny, nz) = face.normal!;
      expect(nx, closeTo(0.0, 1e-6));
      expect(ny, closeTo(-1.0, 1e-6));
      expect(nz, closeTo(0.0, 1e-6));
    }

    // 12-corner face: first record starts ~(0, -0.834765), not ~(0, -0.95).
    expect(face12.uvTransform, isNotNull);
    expect(face12.uvTransformBack, isNotNull);
    expect(face12.uvTransform![0], closeTo(0.0, 1e-6));
    expect(face12.uvTransform![1], closeTo(-0.834765, 1e-5));
    expect(face12.uvTransformBack![0], closeTo(0.0, 1e-6));
    expect(face12.uvTransformBack![1], closeTo(-0.834765, 1e-5));
    expect(face12.uvProjected, isTrue);
    expect(face12.uvProjectedBack, isTrue);

    // 4-corner face: first record has identity front (unprojected) and ~(0, -0.834765) back.
    expect(face4.uvTransform, isNotNull);
    expect(face4.uvTransformBack, isNotNull);
    expect(face4.uvTransform![0], closeTo(1.0, 1e-6));
    expect(face4.uvTransform![1], closeTo(0.0, 1e-6));
    expect(face4.uvTransform![4], closeTo(1.0, 1e-6));
    expect(face4.uvTransformBack![0], closeTo(0.0, 1e-6));
    expect(face4.uvTransformBack![1], closeTo(-0.834765, 1e-5));
    expect(face4.uvProjected, isFalse);
    expect(face4.uvProjectedBack, isTrue);

    for (final face in sree.faces.values) {
      for (final mat in [face.uvTransform, face.uvTransformBack]) {
        if (mat != null) {
          expect(mat[0].abs() < 1e-3 && (mat[1] + 0.95).abs() < 0.02, isFalse);
        }
      }
    }
  });
}
