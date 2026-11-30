import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const double _inch = 0.0254;

final Uint8List _png1x1 = Uint8List.fromList([
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48,
  0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
  0x00, 0x90, 0x77, 0x53, 0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78,
  0x9C, 0x63, 0x38, 0x91, 0x62, 0x04, 0x00, 0x03, 0x56, 0x01, 0x5F, 0xE8, 0x17, 0x84,
  0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
]);

double _r4(double v) => (v * 10000.0).roundToDouble() / 10000.0;

List<Point3> _quad(double x0, double y0, double z0) => [
      (x0, y0, z0),
      (x0 + 10.0, y0, z0),
      (x0 + 10.0, y0 + 10.0, z0),
      (x0, y0 + 10.0, z0),
    ];

Map<int, int> _bakedTrisByZ(Scene scene) {
  final out = <int, int>{};
  for (final prim in scene.glbPrimitives) {
    for (var t = 0; t < prim.indices.length ~/ 3; t++) {
      final vi = prim.indices[3 * t];
      final z = (prim.positions[3 * vi + 1] / _inch).round();
      out[z] = (out[z] ?? 0) + 1;
    }
  }
  return out;
}

(
  int frontTris,
  int backTris,
  int dsTris,
  Map<(int, int), (double, double)> frontUvs,
  Map<(int, int), (double, double)> backUvs,
) _bakedTexturedAtZ(Scene scene, int zTarget) {
  final frontUvs = <(int, int), (double, double)>{};
  final backUvs = <(int, int), (double, double)>{};
  var frontTris = 0, backTris = 0, dsTris = 0;
  for (final prim in scene.glbPrimitives) {
    final mat = scene.gltfMaterials[prim.materialIndex];
    if (mat['name'] != 'SignTex') continue;
    final ds = mat['doubleSided'] == true;
    final backSet = prim.backTriangles.toSet();
    for (var t = 0; t < prim.indices.length ~/ 3; t++) {
      final vi0 = prim.indices[3 * t];
      if ((prim.positions[3 * vi0 + 1] / _inch).round() != zTarget) continue;
      final isBack = backSet.contains(t);
      if (ds) dsTris++;
      if (isBack) {
        backTris++;
      } else {
        frontTris++;
      }
      final target = isBack ? backUvs : frontUvs;
      for (var k = 0; k < 3; k++) {
        final vi = prim.indices[3 * t + k];
        final x = (prim.positions[3 * vi] / _inch).round();
        final y = (-prim.positions[3 * vi + 2] / _inch).round();
        target[(x, y)] = (_r4(prim.uvs[2 * vi]), _r4(prim.uvs[2 * vi + 1]));
      }
    }
  }
  return (frontTris, backTris, dsTris, frontUvs, backUvs);
}

(
  int frontTris,
  int backTris,
  int dsTris,
  Map<(int, int), (double, double)> frontUvs,
  Map<(int, int), (double, double)> backUvs,
) _instancedResourceUvs(InstancedScene instanced, String resId) {
  final res = instanced.meshResources.firstWhere((r) => r.id == resId);
  final frontUvs = <(int, int), (double, double)>{};
  final backUvs = <(int, int), (double, double)>{};
  var frontTris = 0, backTris = 0, dsTris = 0;
  for (final prim in res.primitives) {
    final mat = instanced.gltfMaterials[prim.materialIndex];
    final ds = mat['doubleSided'] == true;
    final backSet = prim.backTriangles.toSet();
    for (var t = 0; t < prim.indices.length ~/ 3; t++) {
      final isBack = backSet.contains(t);
      if (ds) dsTris++;
      if (isBack) {
        backTris++;
      } else {
        frontTris++;
      }
      final target = isBack ? backUvs : frontUvs;
      for (var k = 0; k < 3; k++) {
        final vi = prim.indices[3 * t + k];
        final x = (prim.positions[3 * vi] / _inch).round();
        final y = (-prim.positions[3 * vi + 2] / _inch).round();
        target[(x, y)] = (_r4(prim.uvs[2 * vi]), _r4(prim.uvs[2 * vi + 1]));
      }
    }
  }
  return (frontTris, backTris, dsTris, frontUvs, backUvs);
}

SkpFile _buildWriterModel() {
  final tmpDir = Directory.systemTemp.createTempSync('openskp_754_');
  try {
    final texFile = File('${tmpDir.path}/tex.png')..writeAsBytesSync(_png1x1);
    final b = create();
    final signTex = b.addTextureMaterial(
      'SignTex',
      texFile.path,
      appliedWidth: 10.0,
      appliedHeight: 20.0,
      filename: 'tex.png',
    );

    final hiddenCompDef = b.addComponentDefinition('HiddenCompDef', (d) {
      d.addFace(_quad(0, 0, 1));
    });
    b.addGroup(
      (g) {
        g.addFace(_quad(0, 0, 1));
      },
      name: 'HiddenGroup',
      translation: (60.0, 0.0, 39.0),
      hidden: true,
    );
    final leafDef = b.addComponentDefinition('NestedLeafDef', (d) {
      d.addFace(_quad(0, 0, 1));
    });
    final outerVisDef = b.addComponentDefinition('OuterWithHiddenChildDef', (d) {
      d.addInstance(leafDef, name: 'InnerHiddenInst', hidden: true);
    });
    final outerHidDef = b.addComponentDefinition('OuterWithVisibleChildDef', (d) {
      d.addInstance(leafDef, name: 'InnerVisibleInst', hidden: false);
    });
    final mixedDef = b.addComponentDefinition('MixedFacesDef', (d) {
      d.addFace(_quad(0, 0, 1));
      d.addFace(_quad(0, 0, 6), hidden: true);
    });
    final inhDef = b.addComponentDefinition('InheritedBackDef', (d) {
      d.addFace(
        _quad(0, 0, 1),
        material: signTex,
        frontUv: [
          ((0.0, 0.0, 1.0), (0.3, 0.4)),
          ((10.0, 0.0, 1.0), (2.3, 0.4)),
          ((0.0, 10.0, 1.0), (0.3, 1.9)),
        ],
      );
    });

    b.addFace(_quad(0, 0, 10));
    b.addFace(_quad(20, 0, 20), hidden: true);
    b.addInstance(hiddenCompDef, name: 'HiddenCompInst', translation: (40.0, 0.0, 29.0), hidden: true);
    b.addInstance(outerVisDef, name: 'VisibleOuterInst', translation: (80.0, 0.0, 49.0), hidden: false);
    b.addInstance(outerHidDef, name: 'HiddenOuterInst', translation: (100.0, 0.0, 59.0), hidden: true);
    b.addInstance(mixedDef, name: 'MixedCopyA', translation: (120.0, 0.0, 69.0));
    b.addInstance(mixedDef, name: 'MixedCopyB', translation: (140.0, 0.0, 79.0));
    b.addFace(
      _quad(160, 0, 90),
      material: signTex,
      backMaterial: signTex,
      frontUv: [
        ((160.0, 0.0, 90.0), (0.0, 0.0)),
        ((170.0, 0.0, 90.0), (1.0, 0.0)),
        ((160.0, 10.0, 90.0), (0.0, 0.5)),
      ],
      backUv: [
        ((160.0, 0.0, 90.0), (0.25, 0.15)),
        ((170.0, 0.0, 90.0), (2.25, 0.15)),
        ((160.0, 10.0, 90.0), (0.25, 1.65)),
      ],
    );
    final samePins = [
      ((180.0, 0.0, 100.0), (0.1, 0.2)),
      ((190.0, 0.0, 100.0), (1.1, 0.2)),
      ((180.0, 10.0, 100.0), (0.1, 1.2)),
    ];
    b.addFace(
      _quad(180, 0, 100),
      material: signTex,
      backMaterial: signTex,
      frontUv: samePins,
      backUv: samePins,
    );
    b.addInstance(inhDef, name: 'PaintedParentInst', translation: (200.0, 0.0, 109.0), material: signTex);

    return SkpFile.fromBuffer(Uint8List.fromList(b.toBytes()));
  } finally {
    if (tmpDir.existsSync()) tmpDir.deleteSync(recursive: true);
  }
}

void _assertGroundTruth(SkpFile skp) {
  final baked = skp.buildScene();
  expect(_bakedTrisByZ(baked), {10: 4, 70: 4, 80: 4, 90: 4, 100: 2, 110: 4});
  final topBaked = {for (final n in baked.sceneHierarchy.children) n.name: n};
  expect(
    topBaked.keys.toList()..sort(),
    ['MixedCopyA', 'MixedCopyB', 'PaintedParentInst', 'VisibleOuterInst'],
  );
  expect(topBaked['VisibleOuterInst']!.children, isEmpty);

  final (ft6, bt6, ds6, fuv6, buv6) = _bakedTexturedAtZ(baked, 90);
  expect((ft6, bt6, ds6), (2, 2, 0));
  expect(fuv6, {(160, 0): (0.0, 0.0), (170, 0): (1.0, 0.0), (170, 10): (1.0, 0.5), (160, 10): (0.0, 0.5)});
  expect(buv6, {(160, 0): (0.25, 0.15), (170, 0): (2.25, 0.15), (170, 10): (2.25, 1.65), (160, 10): (0.25, 1.65)});

  final (ft7, bt7, ds7, fuv7, buv7) = _bakedTexturedAtZ(baked, 100);
  expect((ft7, bt7, ds7), (2, 0, 2));
  expect(fuv7, {(180, 0): (0.1, 0.2), (190, 0): (1.1, 0.2), (190, 10): (1.1, 1.2), (180, 10): (0.1, 1.2)});
  expect(buv7, isEmpty);

  final (ft8, bt8, ds8, fuv8, buv8) = _bakedTexturedAtZ(baked, 110);
  expect((ft8, bt8, ds8), (2, 2, 0));
  expect(fuv8, {(200, 0): (0.3, 0.4), (210, 0): (2.3, 0.4), (210, 10): (2.3, 1.9), (200, 10): (0.3, 1.9)});
  expect(buv8, {(200, 0): (0.0, 0.0), (210, 0): (1.0, 0.0), (210, 10): (1.0, 0.5), (200, 10): (0.0, 0.5)});

  final bakedAll = skp.buildScene(const ParseOptions(includeHidden: true));
  expect(_bakedTrisByZ(bakedAll), {
    10: 4, 20: 4, 30: 4, 40: 4, 50: 4, 60: 4,
    70: 4, 75: 4, 80: 4, 85: 4, 90: 4, 100: 2, 110: 4,
  });
  final topAll = {for (final n in bakedAll.sceneHierarchy.children) n.name: n};
  expect(topAll.containsKey('HiddenCompInst'), isTrue);
  expect(topAll.containsKey('HiddenGroup'), isTrue);
  expect([for (final c in topAll['VisibleOuterInst']!.children) c.name], ['InnerHiddenInst']);
  expect([for (final c in topAll['HiddenOuterInst']!.children) c.name], ['InnerVisibleInst']);

  final inst = skp.buildInstancedScene();
  final topInst = {for (final n in inst.sceneHierarchy.children) n.name: n};
  expect(topInst['HiddenCompInst']!.hidden, isTrue);
  expect(topInst['HiddenGroup']!.hidden, isTrue);
  expect(topInst['VisibleOuterInst']!.hidden, isFalse);
  expect(topInst['VisibleOuterInst']!.children.single.name, 'InnerHiddenInst');
  expect(topInst['VisibleOuterInst']!.children.single.hidden, isTrue);
  expect(topInst['HiddenOuterInst']!.hidden, isTrue);
  expect(topInst['HiddenOuterInst']!.children.single.name, 'InnerVisibleInst');
  expect(topInst['HiddenOuterInst']!.children.single.hidden, isFalse);

  expect(topInst['MixedCopyA']!.meshResourceId, topInst['MixedCopyB']!.meshResourceId);
  final mixedRes = inst.meshResources.firstWhere((r) => r.id == topInst['MixedCopyA']!.meshResourceId);
  expect(mixedRes.primitives.fold<int>(0, (s, p) => s + p.indices.length ~/ 3), 4);
  final rootRes = inst.meshResources.firstWhere((r) => r.id == inst.sceneHierarchy.meshResourceId);
  expect(rootRes.primitives.fold<int>(0, (s, p) => s + p.indices.length ~/ 3), 10);

  final (ift8, ibt8, ids8, ifuv8, ibuv8) =
      _instancedResourceUvs(inst, topInst['PaintedParentInst']!.meshResourceId!);
  expect((ift8, ibt8, ids8), (2, 2, 0));
  expect(ifuv8, {(0, 0): (0.3, 0.4), (10, 0): (2.3, 0.4), (10, 10): (2.3, 1.9), (0, 10): (0.3, 1.9)});
  expect(ibuv8, {(0, 0): (0.0, 0.0), (10, 0): (1.0, 0.0), (10, 10): (1.0, 0.5), (0, 10): (0.0, 0.5)});

  final instAll = skp.buildInstancedScene(const ParseOptions(includeHidden: true));
  final topInstAll = {for (final n in instAll.sceneHierarchy.children) n.name: n};
  final mixedResAll = instAll.meshResources.firstWhere((r) => r.id == topInstAll['MixedCopyA']!.meshResourceId);
  expect(mixedResAll.primitives.fold<int>(0, (s, p) => s + p.indices.length ~/ 3), 8);
  final rootResAll = instAll.meshResources.firstWhere((r) => r.id == instAll.sceneHierarchy.meshResourceId);
  expect(rootResAll.primitives.fold<int>(0, (s, p) => s + p.indices.length ~/ 3), 14);
}

void main() {
  group('scene hidden entities and back-side texture placement (#754)', () {
    for (final fname in [
      'sdk_scene_hidden_back_uv_2017.skp',
      'sdk_scene_hidden_back_uv_2020.skp',
      'sdk_scene_hidden_back_uv_2021.skp',
    ]) {
      test('matches SketchUp ground truth on $fname', () {
        final bytes = File('test/fixtures/$fname').readAsBytesSync();
        _assertGroundTruth(SkpFile.fromBuffer(bytes));
      });
    }

    test('matches SketchUp ground truth on classic writer output', () {
      _assertGroundTruth(_buildWriterModel());
    });
  });
}
