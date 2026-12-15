import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const List<Point3> _square = [
  (0.0, 0.0, 0.0),
  (100.0, 0.0, 0.0),
  (100.0, 100.0, 0.0),
  (0.0, 100.0, 0.0),
];

(SkpBuilder, int, int) _twoLayerModel() {
  final b = create();
  final wood = b.addMaterial('Wood', [200, 160, 120]);
  final roof = b.addLayer('Roof');
  final plan = b.addLayer('Plan', hidden: true);
  b.addGroup((g) => g.addFace(_square, material: wood), name: 'Roof', layer: roof);
  b.addGroup(
    (g) => g.addFace(
      [for (final p in _square) (p.$1 + 300.0, p.$2, p.$3)],
      material: wood,
    ),
    name: 'Plan',
    layer: plan,
  );
  return (b, roof, plan);
}

void main() {
  group('classic writer addScene', () {
    test('round-trips perspective, parallel, custom up, hidden layers, and selection', () {
      final (b, roof, plan) = _twoLayerModel();
      b.addScene('Roof', (-200.0, -400.0, 150.0), (50.0, 50.0, 0.0), hiddenLayers: [plan]);
      b.addScene(
        'Plan',
        (350.0, 50.0, 1000.0),
        (350.0, 50.0, 0.0),
        perspective: false,
        orthoHeight: 150.0,
        hiddenLayers: [roof, plan, roof],
      );
      b.addScene('Both', (0.0, -500.0, 300.0), (150.0, 50.0, 0.0), up: (0.0, 0.0, 1.0), fov: 50.0);

      final model = SkpFile.fromBuffer(b.toBytes()).parse();
      expect([for (final p in model.pages) p.name], ['Roof', 'Plan', 'Both']);
      expect([for (final p in model.pages) p.selected], [true, false, false]);

      final roofScene = model.pages[0];
      expect(roofScene.eye, (-200.0, -400.0, 150.0));
      expect(roofScene.target, (50.0, 50.0, 0.0));
      expect(roofScene.parallel, isFalse);
      expect(roofScene.fov, closeTo(35.0, 1e-9));
      expect(roofScene.hiddenLayers, ['Plan']);
      expect(roofScene.up, isNotNull);
      final up = roofScene.up!;
      final dot = 250.0 * up.$1 + 450.0 * up.$2 - 150.0 * up.$3;
      expect(dot.abs(), lessThan(1e-9));
      expect(up.$3, greaterThan(0.0));

      final planScene = model.pages[1];
      expect(planScene.parallel, isTrue);
      expect(planScene.orthoHeight, closeTo(150.0, 1e-9));
      expect(planScene.up, (0.0, 1.0, 0.0));
      expect(planScene.hiddenLayers, ['Roof', 'Plan']);

      final bothScene = model.pages[2];
      expect(bothScene.parallel, isFalse);
      expect(bothScene.fov, closeTo(50.0, 1e-9));
      expect(bothScene.up, (0.0, 0.0, 1.0));
      expect(bothScene.hiddenLayers, isEmpty);
    });

    test('handles scene slots past 0x7FFF short reference boundary', () {
      final (b, roof, plan) = _twoLayerModel();
      for (var k = 0; k < 2400; k++) {
        final ox = 150.0 * (k % 60);
        final oy = 150.0 * (k ~/ 60);
        b.addFace([for (final p in _square) (p.$1 + ox, p.$2 + oy, p.$3 - 50.0)]);
      }
      b.addScene('A', (-200.0, -400.0, 150.0), (50.0, 50.0, 0.0), hiddenLayers: [plan]);
      b.addScene('B', (0.0, -500.0, 300.0), (150.0, 50.0, 0.0), hiddenLayers: [roof]);
      final model = SkpFile.fromBuffer(b.toBytes()).parse();
      expect(model.pages.length, 2);
      expect(model.pages[0].name, 'A');
      expect(model.pages[0].hiddenLayers, ['Plan']);
      expect(model.pages[1].name, 'B');
      expect(model.pages[1].hiddenLayers, ['Roof']);
    });

    test('carries setDocumentOptions style items into scene rendering options', () {
      Uint8List build(Map<int, double> items) {
        final b = create();
        b.addFace(_square);
        b.setDocumentOptions(DocumentOptions(styleItems: items));
        b.addScene('One', (0.0, -50.0, 20.0), (5.0, 5.0, 0.0));
        return b.toBytes();
      }

      final plain = build({});
      final changed = build({1006: 0.0, 1007: 5.0});
      expect(plain, isNot(equals(changed)));
      final model = SkpFile.fromBuffer(changed).parse();
      expect([for (final p in model.pages) p.name], ['One']);
    });

    test('rejects bad scene names, duplicates, unknown layers, and invalid cameras', () {
      final (b, _, _) = _twoLayerModel();
      final mBuilder = create();
      final red = mBuilder.addMaterial('Red', [255, 0, 0]);
      mBuilder.addFace(_square);

      expect(() => b.addScene('', (0, -100, 50), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('x' * 255, (0, -100, 50), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('\u{1F3E0}' * 128, (0, -100, 50), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene(String.fromCharCode(0xD800), (0, -100, 50), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (1, 2, 3), (1, 2, 3)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (1, 2, 3), (1, 2, 3), up: (0, 0, 1)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (double.nan, 0, 0), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), up: (0, 0, 0)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), up: (0, 100, -50)), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), fov: 0.0), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), fov: 180.0), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), orthoHeight: 0.0), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), hiddenLayers: [9999]), throwsA(isA<SkpWriteError>()));
      expect(() => b.addScene('S', (0, -100, 50), (0, 0, 0), hiddenLayers: [0]), throwsA(isA<SkpWriteError>()));
      expect(() => mBuilder.addScene('BadMat', (0, -100, 50), (0, 0, 0), hiddenLayers: [red]), throwsA(isA<SkpWriteError>()));

      b.addScene('Dup', (0, -100, 50), (0, 0, 0));
      expect(() => b.addScene('Dup', (0, -200, 50), (0, 0, 0)), throwsA(isA<SkpWriteError>()));
    });
  });
}
