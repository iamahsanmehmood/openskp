import 'dart:convert';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/blank_document_vff.dart' show buildPlainPng;
import 'package:openskp/src/vff_writer/archive.dart' show readZip;
import 'package:test/test.dart';

void main() {
  group('buildBlankVff', () {
    test('builds deterministic 2021+ VFF container with valid integrity', () {
      final doc1 = buildBlankVff();
      final doc2 = buildBlankVff();

      expect(doc1.data, equals(doc2.data));
      expect(doc1.header.length, equals(69));
      expect(doc1.zipOffset, equals(69));
      expect(doc1.headerVffOffset, equals(56));
      expect(doc1.integrityWordOffset, equals(65));
      expect(doc1.versionString, equals('{25.0.571}'));
      expect(doc1.modelRevision, equals(17));
      expect(doc1.initialNextId, equals(17));
      expect(doc1.defaultLayerName, equals('Layer0'));
      expect(doc1.defaultLayerId, equals(1));
      expect(doc1.defaultLayerMaterialId, equals(2));
      expect(doc1.defaultFontName, equals('Verdana'));
      expect(doc1.defaultFontId, equals(3));
      expect(doc1.defaultStyleName, equals('OpenSKP Default'));
      expect(doc1.defaultStyleId, equals(4));
      expect(doc1.lineStyleIds.length, equals(12));
      expect(doc1.lineStyleIds.first, equals(('Solid Basic', 5)));
      expect(doc1.lineStyleIds.last, equals(('Long-dash double-dash', 16)));

      expect(checkIntegrity(doc1.data), isTrue);
      expect(
        computeIntegrityWord(doc1.data),
        equals(readStoredIntegrityWord(doc1.data)),
      );
    });

    test('emits expected ZIP entry layout, flags, and XML content', () {
      final doc = buildBlankVff();
      final entries = readZip(doc.data, doc.zipOffset);

      expect(
        entries.map((e) => (e.name, e.flag, e.internalAttr)).toList(),
        equals([
          ('meta/model_thumbnail.png', 0x0000, 0),
          ('meta/preview_thumbnail.png', 0x0000, 0),
          ('meta/meta.dat', 0x0006, 0),
          ('materials/Layer_Layer0/material.xml', 0x0006, 1),
          ('styles/OpenSKP Default/style.xml', 0x0006, 1),
          ('styles/OpenSKP Default_1/style.xml', 0x0006, 1),
          ('model.dat', 0x0006, 0),
        ]),
      );

      final layerXml = utf8.decode(doc.layer0MaterialXml);
      expect(layerXml, contains('name="Layer_Layer0"'));
      expect(layerXml, contains('colorRed="120" colorGreen="120" colorBlue="120"'));
      expect(layerXml, contains('pbrPromoState="0"'));

      final styleXml = utf8.decode(doc.styleXml);
      expect(styleXml, contains('name="OpenSKP Default"'));
      expect(styleXml, contains('<sty:item id="2002">'));
      expect(styleXml, contains('<n0:wmlist count="0"/>'));
    });

    test('placeholder thumbnail is a valid minimal RGBA PNG', () {
      final png = buildPlainPng();
      expect(
        png.sublist(0, 8),
        equals(Uint8List.fromList([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])),
      );
      expect(ascii.decode(png.sublist(12, 16)), equals('IHDR'));
      expect(ascii.decode(png.sublist(png.length - 8, png.length - 4)), equals('IEND'));
    });

    test('round-trips cleanly through Dart SkpFile parser', () {
      final doc = buildBlankVff();
      final model = SkpFile.fromBuffer(doc.data).parse();

      expect(model.version, equals('{25.0.571}'));
      expect(model.units, equals('Inches'));
      expect(model.root.faces, isEmpty);
      expect(model.root.instances, isEmpty);
      expect(model.materials, isEmpty);
      expect(model.layers.length, equals(1));
      expect(model.layers.first.name, equals('Layer0'));
      expect(model.definitions, isEmpty);
    });
  });
}
