import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const List<Point3> _square = [
  (0.0, 0.0, 0.0),
  (10.0, 0.0, 0.0),
  (10.0, 10.0, 0.0),
  (0.0, 10.0, 0.0),
];
const String _guid = '00000000-0000-4000-8000-000000000844';
const List<double> _badValues = [
  double.nan,
  double.infinity,
  double.negativeInfinity,
];
final Uint8List _png = Uint8List.fromList([
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
  0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
  0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0x00,
  0x00, 0x03, 0x01, 0x01, 0x00, 0xC9, 0xFE, 0x92, 0xEF, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,
  0x44, 0xAE, 0x42, 0x60, 0x82,
]);

List<(String, void Function(SkpBuilder), void Function(ComponentDefinitionBuilder))> _geometryCalls(
  double bad,
) {
  final face3 = [(0.0, 0.0, 0.0), (bad, 0.0, 0.0), (1.0, 1.0, 0.0)];
  final face4 = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, bad, 0.0), (0.0, 10.0, 0.0)];
  final holes = [
    [(2.0, 2.0, 0.0), (4.0, 2.0, bad), (4.0, 4.0, 0.0)],
  ];
  final poly = [(0.0, 0.0, 0.0), (0.0, bad, 0.0)];
  return [
    ('face point', (b) => b.addFace(face3), (d) => d.addFace(face3)),
    ('face point, 4 points', (b) => b.addFace(face4), (d) => d.addFace(face4)),
    (
      'face point, autoTriangulate',
      (b) => b.addFace(face3, autoTriangulate: true),
      (d) => d.addFace(face3, autoTriangulate: true),
    ),
    ('hole point', (b) => b.addFace(_square, holes: holes), (d) => d.addFace(_square, holes: holes)),
    ('polyline point', (b) => b.addPolyline(poly), (d) => d.addPolyline(poly)),
    (
      'circle center',
      (b) => b.addCircle((bad, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0),
      (d) => d.addCircle((bad, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0),
    ),
    (
      'circle normal',
      (b) => b.addCircle((0.0, 0.0, 0.0), (0.0, bad, 1.0), 5.0),
      (d) => d.addCircle((0.0, 0.0, 0.0), (0.0, bad, 1.0), 5.0),
    ),
    (
      'circle radius',
      (b) => b.addCircle((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), bad),
      (d) => d.addCircle((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), bad),
    ),
    (
      'arc center',
      (b) => b.addArc((0.0, 0.0, bad), (0.0, 0.0, 1.0), 5.0, 0.0, 1.0),
      (d) => d.addArc((0.0, 0.0, bad), (0.0, 0.0, 1.0), 5.0, 0.0, 1.0),
    ),
    (
      'arc normal',
      (b) => b.addArc((0.0, 0.0, 0.0), (bad, 0.0, 1.0), 5.0, 0.0, 1.0),
      (d) => d.addArc((0.0, 0.0, 0.0), (bad, 0.0, 1.0), 5.0, 0.0, 1.0),
    ),
    (
      'arc radius',
      (b) => b.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), bad, 0.0, 1.0),
      (d) => d.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), bad, 0.0, 1.0),
    ),
    (
      'arc startAngle',
      (b) => b.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, bad, 1.0),
      (d) => d.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, bad, 1.0),
    ),
    (
      'arc endAngle',
      (b) => b.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, 0.0, bad),
      (d) => d.addArc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, 0.0, bad),
    ),
  ];
}

void main() {
  group('create() non-finite coordinate and opacity checks (#844, #857)', () {
    test('rejects non-finite geometry on root and definitions', () {
      for (final bad in _badValues) {
        for (final (label, rootCall, defCall) in _geometryCalls(bad)) {
          final expected = label.endsWith('radius') && bad < 0 ? 'positive' : 'finite';
          expect(
            () => rootCall(create()),
            throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains(expected))),
            reason: 'root $label ($bad)',
          );
          expect(
            () => create().addComponentDefinition('Part', (part) => defCall(part)),
            throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains(expected))),
            reason: 'def $label ($bad)',
          );
        }
      }
    });

    test('rejects non-finite placements across instances, groups, and images', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_nf_');
      final imgFile = File('${tmpDir.path}/image.png')..writeAsBytesSync(_png);
      try {
        for (final bad in _badValues) {
          final cases = <(Point3, Matrix3x3?, Rotation?)>[
            ((bad, 0.0, 0.0), null, null),
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0, bad, 0.0, 0.0, 0.0, 1.0), null),
            ((0.0, 0.0, 0.0), null, ((0.0, bad, 1.0), 0.5)),
            ((0.0, 0.0, 0.0), null, ((0.0, 0.0, 1.0), bad)),
          ];
          for (final (tr, m3, rot) in cases) {
            (SkpBuilder, ComponentDefinitionBuilder) withPart() {
              final b = create();
              final part = b.addComponentDefinition('Part', (p) => p.addFace(_square));
              return (b, part);
            }

            final finiteErr = isA<SkpWriteError>().having(
              (e) => e.message,
              'message',
              contains('finite'),
            );

            {
              final (b, p) = withPart();
              expect(() => b.addInstance(p, translation: tr, matrix3x3: m3, rotation: rot), throwsA(finiteErr));
            }
            {
              final (b, p) = withPart();
              expect(() => b.addGroupInstance(p, translation: tr, matrix3x3: m3, rotation: rot), throwsA(finiteErr));
            }
            {
              final (b, p) = withPart();
              expect(
                () => b.addComponentDefinition(
                  'Assembly',
                  (a) => a.addInstance(p, translation: tr, matrix3x3: m3, rotation: rot),
                ),
                throwsA(finiteErr),
              );
            }
            {
              final (b, p) = withPart();
              expect(
                () => b.addComponentDefinition(
                  'Assembly',
                  (a) => a.addGroupInstance(p, translation: tr, matrix3x3: m3, rotation: rot),
                ),
                throwsA(finiteErr),
              );
            }
            expect(
              () => create().addGroup((g) => g.addFace(_square), name: 'Table', translation: tr, matrix3x3: m3, rotation: rot),
              throwsA(finiteErr),
            );
            expect(
              () => create().addImage(imgFile.path, 10.0, 10.0, translation: tr, matrix3x3: m3, rotation: rot),
              throwsA(finiteErr),
            );
          }
        }
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('rejects non-finite material and texture opacity', () {
      final err = isA<SkpWriteError>().having(
        (e) => e.message,
        'message',
        contains('opacity must be finite'),
      );
      for (final bad in _badValues) {
        expect(() => create().addMaterial('Red', [255, 0, 0], opacity: bad), throwsA(err));
        expect(() => create().addTextureMaterialBytes('Tex', _png, opacity: bad), throwsA(err));
      }
    });

    test('rejected calls leave the builder usable and byte-identical to a clean reference', () {
      const nan = double.nan;
      final builder = create()..setGuid(_guid);
      final red = builder.addMaterial('Red', [255, 0, 0], opacity: 0.5);
      expect(() => builder.addMaterial('Bad', [0, 255, 0], opacity: nan), throwsA(isA<SkpWriteError>()));
      builder.addFace(_square, material: red);
      for (final (_, rootCall, _) in _geometryCalls(nan)) {
        expect(() => rootCall(builder), throwsA(isA<SkpWriteError>()));
      }

      final reference = create()..setGuid(_guid);
      final refRed = reference.addMaterial('Red', [255, 0, 0], opacity: 0.5);
      reference.addFace(_square, material: refRed);
      expect(builder.toBytes(), equals(reference.toBytes()));
    });
  });
}
