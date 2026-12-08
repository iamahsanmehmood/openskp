import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

Uint8List _patchDefCount(Uint8List raw, [int delta = 1]) {
  final needle = 'CComponentDefinition'.codeUnits;
  var idx = -1;
  outer:
  for (var i = 0; i <= raw.length - needle.length; i++) {
    for (var j = 0; j < needle.length; j++) {
      if (raw[i + j] != needle[j]) continue outer;
    }
    idx = i;
    break;
  }
  expect(idx, greaterThanOrEqualTo(10));
  final declPos = idx - 6;
  expect(raw[declPos], equals(0xFF));
  expect(raw[declPos + 1], equals(0xFF));
  final cntPos = declPos - 4;
  final out = Uint8List.fromList(raw);
  final bd = ByteData.sublistView(out);
  bd.setUint32(cntPos, bd.getUint32(cntPos, Endian.little) + delta, Endian.little);
  return out;
}

void main() {
  final fixturesDir = '${Directory.current.path}/test/fixtures';

  group('classic CImage GUID version gate and overstated definition count (#853)', () {
    test('SketchUp 8 CImage without 16-byte GUID keeps trailing root entities', () {
      final model = SkpFile.open('$fixturesDir/legacy_v8_image.skp').parse();

      expect(model.unreadRootEntities, equals(0));
      expect(model.definitions, hasLength(2));
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(2));
      final box = model.definitions.values.firstWhere((d) => d.name == 'BoxA');
      expect(box.faces, hasLength(1));
      expect(box.edges, hasLength(4));
    });

    test('SketchUp 4 CImage without source path string or GUID parses cleanly', () {
      final model = SkpFile.open('$fixturesDir/legacy_v4_image.skp').parse();

      expect(model.unreadRootEntities, equals(0));
      expect(model.definitions, hasLength(2));
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(2));
    });

    test('definition count one higher than actual definitions stops before root count', () {
      final b = create();
      final handles = <ComponentDefinitionBuilder>[];
      for (final name in ['DefA', 'DefB', 'DefC']) {
        handles.add(
          b.addComponentDefinition(name, (def) {
            def.addFace([
              (0.0, 0.0, 0.0),
              (5.0, 0.0, 0.0),
              (5.0, 5.0, 0.0),
              (0.0, 5.0, 0.0),
            ]);
          }),
        );
      }
      b.addFace([
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
      ]);
      for (var i = 0; i < handles.length; i++) {
        b.addInstance(handles[i], translation: (i * 20.0, 0.0, 0.0));
      }

      final model = SkpFile.fromBuffer(_patchDefCount(b.toBytes(), 1)).parse();

      expect(model.unreadRootEntities, equals(0));
      final names = model.definitions.values.map((d) => d.name).toList()..sort();
      expect(names, equals(['DefA', 'DefB', 'DefC']));
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(3));
    });

    test('SketchUp 8 CImage combined with overstated definition count parses cleanly', () {
      final raw = File('$fixturesDir/legacy_v8_image.skp').readAsBytesSync();
      final model = SkpFile.fromBuffer(_patchDefCount(raw, 1)).parse();

      expect(model.unreadRootEntities, equals(0));
      expect(model.definitions, hasLength(2));
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(2));
    });
  });
}
