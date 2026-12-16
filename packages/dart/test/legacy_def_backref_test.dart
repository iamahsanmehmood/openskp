import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

Uint8List _rewriteBackrefAsBigRef(Uint8List raw, {bool highBit = false}) {
  final needle = Uint8List(6);
  final nd = ByteData.sublistView(needle);
  nd.setUint16(0, 12, Endian.little);
  nd.setUint32(2, 105, Endian.little);

  final hits = <int>[];
  outer:
  for (var i = 0; i <= raw.length - needle.length; i++) {
    for (var j = 0; j < needle.length; j++) {
      if (raw[i + j] != needle[j]) continue outer;
    }
    hits.add(i);
  }
  expect(hits, hasLength(1));
  final pos = hits.single;

  final out = Uint8List(raw.length + 4);
  out.setRange(0, pos, raw, 0);
  final bd = ByteData.sublistView(out);
  bd.setUint16(pos, 0x7FFF, Endian.little);
  bd.setUint32(pos + 2, highBit ? (0x80000000 | 12) : 12, Endian.little);
  out.setRange(pos + 6, out.length, raw, pos + 2);
  return out;
}

void main() {
  final fixturesDir = '${Directory.current.path}/test/fixtures';

  group('classic top-level definition back-references (#923)', () {
    test('reads u16 back-referenced definition and preserves all 100 root instances', () {
      final model = SkpFile.open('$fixturesDir/legacy_v7_def_backref.skp').parse();

      expect(model.unreadRootEntities, equals(0));
      final names = model.definitions.values.map((d) => d.name).toList()..sort();
      expect(names, equals(['A', 'B']));
      for (final def in model.definitions.values) {
        expect(def.faces, hasLength(1));
        expect(def.edges, hasLength(4));
      }
      final defA = model.definitions.values.firstWhere((d) => d.name == 'A');
      final defB = model.definitions.values.firstWhere((d) => d.name == 'B');
      expect(defA.instances, hasLength(1));
      expect(defB.instances, isEmpty);
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(100));
    });

    test('reads 0x7FFF + u32 big-index back-referenced definition', () {
      final raw = File('$fixturesDir/legacy_v7_def_backref.skp').readAsBytesSync();
      final model = SkpFile.fromBuffer(_rewriteBackrefAsBigRef(raw, highBit: false)).parse();

      expect(model.unreadRootEntities, equals(0));
      final names = model.definitions.values.map((d) => d.name).toList()..sort();
      expect(names, equals(['A', 'B']));
      for (final def in model.definitions.values) {
        expect(def.faces, hasLength(1));
        expect(def.edges, hasLength(4));
      }
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(100));
    });

    test('rejects 0x7FFF + u32 tag with class-ref high bit set as an object back-ref', () {
      final raw = File('$fixturesDir/legacy_v7_def_backref.skp').readAsBytesSync();
      expect(
        () => SkpFile.fromBuffer(_rewriteBackrefAsBigRef(raw, highBit: true)).parse(),
        throwsA(isA<SkpParseException>()),
      );
    });

    test('still parses overstated definition count case (#853) with 12 root instances', () {
      final model = SkpFile.open('$fixturesDir/legacy_v7_def_overcount_r12.skp').parse();

      expect(model.unreadRootEntities, equals(0));
      final names = model.definitions.values.map((d) => d.name).toList()..sort();
      expect(names, equals(['A', 'B']));
      for (final def in model.definitions.values) {
        expect(def.faces, hasLength(1));
        expect(def.edges, hasLength(4));
      }
      expect(model.root.faces, hasLength(1));
      expect(model.root.edges, hasLength(4));
      expect(model.root.instances, hasLength(12));
    });
  });
}
