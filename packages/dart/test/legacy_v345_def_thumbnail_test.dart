import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

int _findAscii(Uint8List data, String needle) {
  final bytes = needle.codeUnits;
  outer:
  for (var i = 0; i <= data.length - bytes.length; i++) {
    for (var j = 0; j < bytes.length; j++) {
      if (data[i + j] != bytes[j]) continue outer;
    }
    return i;
  }
  return -1;
}

void main() {
  final fixturesDir = '${Directory.current.path}/test/fixtures';

  group('SketchUp 3/4/5 definition thumbnails and unreadable root error (#831)', () {
    const cases = [
      ('legacy_v3_def_thumbnail.skp', '{3.0.1}'),
      ('legacy_v4_def_thumbnail.skp', '{4.0.1}'),
      ('legacy_v5_def_thumbnail.skp', '{5.0.1}'),
    ];

    for (final (filename, expectedVersion) in cases) {
      test('reads root geometry after rendered definition thumbnail in $filename', () {
        final skp = SkpFile.open('$fixturesDir/$filename');
        final model = skp.parse();

        expect(model.version, equals(expectedVersion));
        expect(model.unreadRootEntities, equals(0));
        expect(model.definitions, hasLength(1));
        final tile = model.definitions.values.single;
        expect(tile.name, equals('Tile'));
        expect(tile.faces, hasLength(1));
        expect(tile.edges, hasLength(4));
        expect(model.root.faces, hasLength(6));
        expect(model.root.edges, hasLength(24));
        expect(model.root.vertices, hasLength(24));
        expect(model.root.instances, hasLength(1));

        final scene = skp.buildScene();
        expect(scene.unreadRootEntities, equals(0));
        expect(scene.surfacePrimitives, isNotEmpty);

        final instanced = skp.buildInstancedScene();
        expect(instanced.unreadRootEntities, equals(0));
        expect(instanced.meshResources, isNotEmpty);
      });
    }

    test('throws SkpParseException instead of returning an empty model when root entity 0 fails', () {
      final b = create();
      b.addFace([
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
      ]);
      final raw = Uint8List.fromList(b.toBytes());
      final idx = _findAscii(raw, 'CEdge');
      expect(idx, greaterThanOrEqualTo(6));
      expect(raw[idx - 6], equals(0xFF));
      expect(raw[idx - 5], equals(0xFF));
      raw[idx - 6] = 0xFE;
      raw[idx - 5] = 0x7E;

      final skp = SkpFile.fromBuffer(raw);
      expect(
        () => skp.parse(),
        throwsA(
          isA<SkpParseException>().having(
            (e) => e.message,
            'message',
            contains('root entity list unreadable'),
          ),
        ),
      );
      expect(() => skp.buildScene(), throwsA(isA<SkpParseException>()));
      expect(() => skp.buildInstancedScene(), throwsA(isA<SkpParseException>()));
    });
  });
}
