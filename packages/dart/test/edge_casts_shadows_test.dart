import 'package:openskp/openskp.dart';
import 'package:path/path.dart' as p;
import 'package:test/test.dart';

String _fixture(String name) => p.join('test', 'fixtures', name);

void _assertTwoCubeCastsShadows(String filename) {
  final model = SkpFile.open(_fixture(filename)).parse();
  final qftDef =
      model.definitions.values.firstWhere((d) => d.name == 'QFT_Quad_Cube');
  final softDef =
      model.definitions.values.firstWhere((d) => d.name == 'SoftenSmooth_Cube');

  final qftEdges = qftDef.edges.values.toList();
  final softEdges = softDef.edges.values.toList();

  final qftDiags =
      qftEdges.where((e) => e.soft && e.smooth && !e.castsShadows).toList();
  final softDiags =
      softEdges.where((e) => e.soft && e.smooth && e.castsShadows).toList();

  expect(qftDiags.length, 6);
  expect(softDiags.length, 6);
  expect(softEdges.every((e) => e.castsShadows), isTrue);
}

void main() {
  group('Edge.castsShadows (#835)', () {
    test('reads castsShadows on VFF 2023 cube fixture', () {
      _assertTwoCubeCastsShadows('openskptestcube_1_2023.skp');
    });

    test('reads castsShadows on classic 2020 cube fixture', () {
      _assertTwoCubeCastsShadows('openskptestcube_1_2020.skp');
    });

    test('defaults castsShadows to true on SketchUp 3 (< V4) files', () {
      final model = SkpFile.open(_fixture('legacy_v3_textured.skp')).parse();
      final allEdges = <Edge>[
        ...model.root.edges.values,
        for (final d in model.definitions.values) ...d.edges.values,
      ];
      expect(allEdges, isNotEmpty);
      expect(allEdges.every((e) => e.castsShadows), isTrue);
    });

    test('reads back castsShadows as true on writer output', () {
      final builder = create();
      builder.addFace([
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
      ]);
      final model = SkpFile.fromBuffer(builder.toBytes()).parse();
      expect(model.root.edges.length, 4);
      expect(model.root.edges.values.every((e) => e.castsShadows), isTrue);
    });
  });
}
