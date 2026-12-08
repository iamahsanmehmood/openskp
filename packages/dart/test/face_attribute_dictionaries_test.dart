import 'dart:io';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

String _pythonFixture(String name) =>
    '${Directory.current.path}/../python/tests/fixtures/$name';

void main() {
  group('Face attribute dictionaries (2021+ VFF and classic MFC, #285)', () {
    test('reads every VFF value type and multiple dicts on SketchUp 2025 face', () {
      final model =
          SkpFile.open(_pythonFixture('attribute_bool_time_2025.skp')).parse();

      expect(model.root.faces.length, 1);
      final face = model.root.faces.values.single;
      final dictNames = face.attributeDictionaries.keys.toList()..sort();
      expect(dictNames, ['stage3', 'stage3_other']);

      final stage3 = face.attributeDictionaries['stage3']!;
      expect(stage3['string'], 'hello');
      expect(stage3['int'], 42);
      expect(stage3['float'], 1.5);
      expect(stage3['bool_true'], true);
      expect(stage3['bool_false'], false);
      expect(stage3['nothing'], isNull);
      expect(stage3.containsKey('nothing'), isTrue);
      expect(stage3['length'], 60.0);
      expect(stage3['point'], [1.0, 2.0, 3.0]);
      expect(stage3['vector'], [4.0, 5.0, 6.0]);
      expect(stage3['timestamp'], 1700000000);
      expect(stage3['array'], [1, 'two', 3.5, true]);
      expect(stage3['nested'], [
        1,
        [
          2,
          [3, 4],
        ],
      ]);
      expect(face.attributeDictionaries['stage3_other'], {'key': 'value'});

      for (final defn in model.definitions.values) {
        expect(defn.faces, isNotEmpty);
        for (final defFace in defn.faces.values) {
          expect(defFace.attributeDictionaries, isEmpty);
        }
      }
    });

    test('reads face dicts alongside UV transforms, empty dicts, and component faces', () {
      final model =
          SkpFile.open(_pythonFixture('face_attribute_dictionaries_vff.skp'))
              .parse();

      expect(model.root.faces.length, 2);
      final attributed = model.root.faces.values
          .where((f) => f.attributeDictionaries.isNotEmpty)
          .toList();
      final plain = model.root.faces.values
          .where((f) => f.attributeDictionaries.isEmpty)
          .toList();
      expect(attributed.length, 1);
      expect(plain.length, 1);

      final uvFace = attributed.single;
      expect(uvFace.uvTransform, isNotNull);
      final names = uvFace.attributeDictionaries.keys.toList()..sort();
      expect(names, ['empty_bag', 'panel_info', 'qa_notes']);
      expect(uvFace.attributeDictionaries['panel_info'], {
        'code': 'P-101',
        'count': 7,
        'ratio': 0.75,
        'flag': true,
        'span': 12.5,
        'origin': [1.0, 2.0, 3.0],
        'axis': [0.0, 0.0, 1.0],
        'stamp': 1700000100,
        'tags': ['a', 2, false],
        'empty_val': null,
      });
      expect(uvFace.attributeDictionaries['qa_notes'], {'grade': 'A'});
      expect(uvFace.attributeDictionaries['empty_bag'], isEmpty);

      final panelDef =
          model.definitions.values.singleWhere((d) => d.name == 'PanelDef');
      final compFace = panelDef.faces.values.single;
      expect(compFace.attributeDictionaries, {
        'comp_face': {'side': 'front', 'index': 3},
      });
    });

    test('keeps classic MFC face attribute dictionaries unchanged', () {
      final model =
          SkpFile.open(_pythonFixture('legacy_attribute_dictionaries_2017.skp'))
              .parse();

      final sree =
          model.definitions.values.singleWhere((d) => d.name == 'Sree');
      expect(sree.faces.length, 110);
      final marked = sree.faces.values
          .where((f) => f.attributeDictionaries.isNotEmpty)
          .toList();
      expect(marked.length, 76);
      for (final f in marked) {
        expect(f.attributeDictionaries.keys.toList(), ['TT_Vertex2']);
        expect(f.attributeDictionaries['TT_Vertex2']!.keys.toList(),
            ['uv_marker']);
      }

      final box = model.definitions.values
          .singleWhere((d) => d.name == 'dc_fixture_box');
      expect(box.faces.length, 6);
      expect(
          box.faces.values.every((f) => f.attributeDictionaries.isEmpty),
          isTrue);
    });
  });
}
