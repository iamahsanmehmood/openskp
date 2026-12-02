import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:path/path.dart' as p;
import 'package:test/test.dart';

String _fixture(String name) => p.join('test', 'fixtures', name);

Style? _displayed(SkpModel model) {
  for (final s in model.styles) {
    if (s.workingCopy) return s;
  }
  return null;
}

void main() {
  group('LegacyStyles', () {
    test('reads Material Transparency of a classic file', () {
      for (final year in ['2017', '2020']) {
        for (final on in [false, true]) {
          final name = 'style_transparency_${on ? 'on' : 'off'}_$year.skp';
          final model = SkpFile.open(_fixture(name)).parse();

          expect(model.styles.length, 2, reason: name);
          expect(model.styles[0].name, '[Simple Style]', reason: name);
          expect(model.styles[0].active, isTrue, reason: name);
          expect(model.styles[0].workingCopy, isFalse, reason: name);
          expect(model.styles[0].modified, isFalse, reason: name);
          expect(model.styles[1].active, isFalse, reason: name);
          expect(model.styles[1].workingCopy, isTrue, reason: name);

          final style = _displayed(model);
          expect(style, isNotNull, reason: name);
          expect(style!.items.containsKey(2005), isTrue, reason: name);
          expect(style.items[2005]!.type, 1, reason: name);
          expect(style.items[2005]!.value, on ? '1' : '0', reason: name);
        }
      }
    });

    test('spells option values like a style.xml', () {
      final model =
          SkpFile.open(_fixture('style_transparency_on_2020.skp')).parse();
      expect(model.styles, isNotEmpty);
      final style = model.styles[0];
      expect(style.description,
          '[Default face colors. Blue sky and gray background color.]');
      expect(style.frontColor, (255, 255, 255));
      expect(style.backColor, (162, 183, 198));
      expect(style.items[1007]!.type, 4);
      expect(style.items[1007]!.value, '2');
      expect(style.items[2003]!.value, '-3754078');
      expect(style.items[2008]!.type, 7);
      expect(style.items[2008]!.value, '0.65');
      expect(style.items.containsKey(5001), isFalse);
    });

    test('agrees with the current format', () {
      for (final on in [false, true]) {
        final name = on
            ? 'style_transparency_on_2021.skp'
            : 'style_transparency_off_2021.skp';
        final model = SkpFile.open(_fixture(name)).parse();
        final style = _displayed(model);
        expect(style, isNotNull);
        expect(style!.items[2005]!.type, 1);
        expect(style.items[2005]!.value, on ? '1' : '0');
      }
    });

    test('finds a style stored in a scene', () {
      final model = SkpFile.open(_fixture('gondola_v20.skp')).parse();
      expect(model.styles.length, 2);
      expect(model.styles[0].name, '[Architectural Design Style]');
      expect(model.styles[0].active, isTrue);
      expect(model.styles[1].workingCopy, isTrue);
      expect(model.styles[1].items[2005]!.value, '1');
    });

    test('reads styles of older versions', () {
      for (final name in [
        'nesting_v6.skp',
        'nesting_2013.skp',
        'capilla_quiroz_v17.skp',
        'zero_material_custom_layer_v18.skp',
        'legacy_v2019_synthetic.skp',
      ]) {
        final model = SkpFile.open(_fixture(name)).parse();
        expect(model.styles.length, 2, reason: name);
        expect(model.styles[0].active, isTrue, reason: name);
        expect(model.styles[1].workingCopy, isTrue, reason: name);
        expect(model.styles[1].items.containsKey(2005), isTrue, reason: name);
      }
    });

    test('ignores style-like bytes outside a style object', () {
      final orig =
          File(_fixture('style_transparency_off_2017.skp')).readAsBytesSync();
      const emptyString = [0xFF, 0xFE, 0xFF, 0x00];
      final fake = List<int>.filled(16, 0x41, growable: true);
      for (var i = 0; i < 3; i++) {
        fake.addAll(emptyString);
        if (i == 0) fake.addAll(const [3, 0, 0, 0]);
      }
      fake.addAll(const [8, 0, 0, 0]);
      for (var id = 0; id < 8; id++) {
        fake.addAll([id, 0x10, 0, 0, 0, 0, 0, 0]);
      }
      final combined = Uint8List(orig.length + fake.length)
        ..setAll(0, orig)
        ..setAll(orig.length, fake);

      final model = SkpFile.fromBuffer(combined).parse();
      expect(model.styles.length, 2);
      expect(model.styles[1].workingCopy, isTrue);
      expect(model.styles[1].items[2005]!.value, '0');
    });

    test('scans a tail of oversized string headers quickly', () {
      final orig =
          File(_fixture('style_transparency_off_2017.skp')).readAsBytesSync();
      final header = Uint8List.fromList([
        0x80, 0x00, 0x00, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41,
        0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0xFF,
        0xFE, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x10, 0x00,
      ]);
      final combined = Uint8List(orig.length + header.length * 40000)
        ..setAll(0, orig);
      for (var i = 0; i < 40000; i++) {
        combined.setAll(orig.length + i * header.length, header);
      }

      final model = SkpFile.fromBuffer(combined).parse();
      expect(model.styles.length, 2);
    });

    test('leaves styles empty without any', () {
      final model = SkpFile.open(_fixture('legacy_v5_synthetic.skp')).parse();
      expect(model.styles, isEmpty);
    });
  });
}
