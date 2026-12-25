import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/vff_writer/archive.dart'
    show ZipEntry, buildZip, readZip;
import 'package:openskp/src/vff_writer/template.dart' show sanitizeFolder;
import 'package:openskp/src/vff_writer/tlv.dart'
    show
        VffRecord,
        encodeRecords,
        parseRecords,
        vffDecodeIdList,
        vffIdList,
        vffReadVarint,
        vffRecord,
        vffU32,
        vffVarint;
import 'package:test/test.dart';

const List<Point3> _unitSquare = [
  (0.0, 0.0, 0.0),
  (10.0, 0.0, 0.0),
  (10.0, 10.0, 0.0),
  (0.0, 10.0, 0.0),
];

const List<Point3> _boxPoints = [
  (0.0, 0.0, 0.0),
  (24.0, 0.0, 0.0),
  (24.0, 18.0, 0.0),
  (0.0, 18.0, 0.0),
  (0.0, 0.0, 12.0),
  (24.0, 0.0, 12.0),
  (24.0, 18.0, 12.0),
  (0.0, 18.0, 12.0),
];

const List<List<int>> _boxFaces = [
  [0, 3, 2, 1],
  [4, 5, 6, 7],
  [0, 1, 5, 4],
  [1, 2, 6, 5],
  [2, 3, 7, 6],
  [3, 0, 4, 7],
];

Uint8List _extractMetaGuid(Uint8List skpBytes) {
  final offset = _findZipStart(skpBytes);
  final entries = readZip(skpBytes, offset);
  final meta = entries.firstWhere((e) => e.name == 'meta/meta.dat').data;
  final recs = parseRecords(meta, containers: const {0x0064});
  return recs.first.child(0x0066)!.payload;
}

int _findZipStart(Uint8List data) {
  for (var i = 0; i <= data.length - 4; i++) {
    if (data[i] == 0x50 &&
        data[i + 1] == 0x4B &&
        data[i + 2] == 0x03 &&
        data[i + 3] == 0x04) {
      return i;
    }
  }
  return -1;
}

void main() {
  group('VFF TLV and archive primitives', () {
    test('varint and id list round-trip across 1..8 byte widths', () {
      const values = [0, 1, 255, 256, 65535, 65536, 0x12345678, 0x0123456789ABCDEF];
      for (final v in values) {
        final encoded = vffVarint(v);
        expect(vffReadVarint(encoded), equals(v));
      }
      expect(vffDecodeIdList(vffIdList(values)), equals(values));
    });

    test('record tree encode/decode round-trip preserves unknown leaves', () {
      final tree = [
        VffRecord(
          0x01F4,
          children: [
            vffRecord(0x0063, vffU32(0)),
            vffRecord(0x9999, Uint8List.fromList([1, 2, 3, 4, 5])),
          ],
        ),
      ];
      final raw = encodeRecords(tree);
      final reparsed = parseRecords(raw, containers: const {0x01F4});
      expect(encodeRecords(reparsed), equals(raw));
      expect(reparsed.first.child(0x9999)!.payload, equals([1, 2, 3, 4, 5]));
    });

    test('integrity helpers match genuine SketchUp desktop fixtures and detect tampering', () {
      for (final fixture in const [
        'test/fixtures/openskptestcube_1_2023.skp',
        'test/fixtures/annotation_colors_2027.skp',
        'test/fixtures/text_labels_2027.skp',
      ]) {
        final raw = File(fixture).readAsBytesSync();
        expect(checkIntegrity(raw), isTrue, reason: fixture);
        expect(
          computeIntegrityWord(raw),
          equals(readStoredIntegrityWord(raw)),
          reason: fixture,
        );
      }

      final b = createVff(guidSeed: 7, saveTime: 1700000000);
      b.addFace(_unitSquare);
      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      // Flip a bit in the stored integrity word (offset 65).
      final badHeader = Uint8List.fromList(bytes);
      badHeader[65] ^= 0x01;
      expect(checkIntegrity(badHeader), isFalse);
      expect(
        readStoredIntegrityWord(badHeader),
        isNot(equals(computeIntegrityWord(badHeader))),
      );

      // Non-VFF bytes fail cleanly with SkpWriteError.
      final classic = File('test/fixtures/legacy_empty_2020.skp').readAsBytesSync();
      expect(() => checkIntegrity(classic), throwsA(isA<SkpWriteError>()));
      expect(() => computeIntegrityWord(classic), throwsA(isA<SkpWriteError>()));
      expect(() => readStoredIntegrityWord(classic), throwsA(isA<SkpWriteError>()));
    });
  });

  group('createVff faces, materials, and tags', () {
    test('empty VFF model writes and parses cleanly', () {
      final b = createVff();
      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);
      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.faces, isEmpty);
      expect(model.layers.length, equals(1));
      expect(model.layers.first.name, equals('Layer0'));
    });

    test('the folder of a texture is not stored', () {
      final tmpDir = Directory.systemTemp.createTempSync('private-folder-');
      try {
        final pngPath = '${tmpDir.path}${Platform.pathSeparator}tex.png';
        File('../python/tests/fixtures/vff_writer/tex.png').copySync(pngPath);
        final b = createVff();
        final tex = b.addTextureMaterial('Tex', pngPath);
        b.addTextureMaterial('Chosen', pngPath, filename: 'C:/Textures/tex.png');
        b.addFace(_unitSquare, material: tex);
        final model = SkpFile.fromBuffer(b.toBytes()).parse();
        expect(
          [for (final m in model.materials) m.texture?.filename],
          equals(['tex.png', 'C:/Textures/tex.png']),
        );
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('solid materials, RGBA opacity, tags, box faces, edge flags, and hidden faces', () {
      final b = createVff(
        guidSeed: 0x12345678,
        saveTime: 1700000123,
        definitionTime: 1700000456,
      );
      final brick = b.addMaterial('BrickRed', [210, 45, 35]);
      final glass = b.addMaterial('ClearBlue', [90, 160, 230], opacity: 0.55);
      final rgbaGlass = b.addMaterial('RgbaGlass', [170, 205, 225, 90]);
      final explicitGlass =
          b.addMaterial('ExplicitGlass', [170, 205, 225, 90], opacity: 0.5);
      final backPaint = b.addMaterial('WarmBack', [240, 210, 170]);

      final walls = b.addLayer('Walls', color: [180, 60, 40]);
      final hiddenTag =
          b.addLayer('HiddenHelpers', color: [90, 90, 120], hidden: true);

      // Exact duplicate names reuse handles.
      expect(b.addMaterial('BrickRed', [0, 0, 0]), equals(brick));
      expect(b.addLayer('Walls'), equals(walls));
      // Case-insensitive tag reuse matches SketchUp's layer manager.
      expect(b.addLayer('walls'), equals(walls));

      for (var idx = 0; idx < _boxFaces.length; idx++) {
        final quad = _boxFaces[idx];
        b.addFace(
          [for (final i in quad) _boxPoints[i]],
          material: idx == 1
              ? glass
              : idx == 2
                  ? rgbaGlass
                  : idx == 3
                      ? explicitGlass
                      : brick,
          backMaterial: idx == 0 ? backPaint : null,
          layer: walls,
          softEdges: idx == 4,
          smoothEdges: idx == 4,
          hiddenEdges: idx == 5,
        );
      }
      b.addFace(
        [(40, 0, 0), (50, 0, 0), (50, 10, 0), (40, 10, 0)],
        layer: hiddenTag,
        hidden: true,
        hiddenEdges: true,
      );

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.faces.length, equals(7));
      // 8 box vertices + 4 isolated quad vertices = 12 unique vertices.
      expect(model.root.vertices.length, equals(12));
      // 12 box edges + 4 isolated quad edges = 16 unique edges.
      expect(model.root.edges.length, equals(16));

      final mats = {for (final m in model.materials) m.name: m};
      expect(mats.keys, containsAll(['BrickRed', 'ClearBlue', 'RgbaGlass', 'ExplicitGlass', 'WarmBack']));
      expect(mats['BrickRed']!.color, equals((210, 45, 35, 255)));
      expect(mats['BrickRed']!.transparency, closeTo(1.0, 1e-6));
      expect(mats['ClearBlue']!.color.$1, equals(90));
      expect(mats['ClearBlue']!.transparency, closeTo(0.55, 1e-4));
      expect(mats['RgbaGlass']!.transparency, closeTo(90.0 / 255.0, 1e-4));
      expect(mats['ExplicitGlass']!.transparency, closeTo(0.5, 1e-4));

      final layers = {for (final l in model.layers) l.name: l};
      expect(layers.keys, containsAll(['Layer0', 'Walls', 'HiddenHelpers']));
      expect(layers['Walls']!.hidden, isFalse);
      expect(layers['HiddenHelpers']!.hidden, isTrue);

      // Hidden face is flagged; back material is preserved on face 0.
      final faceList = model.root.faces.values.toList();
      expect(faceList.first.backMaterialId, equals(backPaint));
      expect(faceList.last.hidden, isTrue);

      // Edge flags preserved.
      expect(model.root.edges.values.any((e) => e.soft && e.smooth), isTrue);
      expect(model.root.edges.values.any((e) => e.hidden), isTrue);

      // Scene builds cleanly.
      final scene = SkpFile.fromBuffer(bytes).buildScene();
      expect(scene.glbPrimitives, isNotEmpty);
    });

    test('holes normalize winding and reject off-plane holes', () {
      final b = createVff();
      final mat = b.addMaterial('Panel', [200, 180, 160]);
      b.addFace(
        [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)],
        material: mat,
        holes: [
          // Same winding as outer (CCW in +Z) -> auto-reversed to CW.
          [(10, 10, 0), (30, 10, 0), (30, 30, 0), (10, 30, 0)],
          // Already opposite winding (CW in +Z).
          [(60, 10, 0), (60, 30, 0), (80, 30, 0), (80, 10, 0)],
        ],
      );
      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.faces.length, equals(1));
      // 1 outer boundary + 2 inner hole loops.
      expect(model.root.faces.values.first.loops.length, equals(3));

      expect(
        () => b.addFace(
          [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)],
          holes: [
            [(10, 10, 5), (30, 10, 5), (30, 30, 5), (10, 30, 5)],
          ],
        ),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace(
          [(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)],
          holes: [
            [(10, 10, 0), (30, 10, 0)],
          ],
        ),
        throwsA(isA<SkpWriteError>()),
      );
    });

    test('autoTriangulate splits non-planar quads and keeps planar quads intact', () {
      final b = createVff();
      final warped = <Point3>[
        (0, 0, 0),
        (20, 0, 0),
        (20, 20, 5),
        (0, 20, 0),
      ];
      expect(() => b.addFace(warped), throwsA(isA<SkpWriteError>()));

      b.addFace(warped, autoTriangulate: true);
      b.addFace(
        [(30, 0, 0), (50, 0, 0), (50, 20, 0), (30, 20, 0)],
        autoTriangulate: true,
      );

      final model = SkpFile.fromBuffer(b.toBytes()).parse();
      // 2 triangles from warped quad + 1 planar quad = 3 faces.
      expect(model.root.faces.length, equals(3));
    });

    test('material folder sanitization, truncation, and collision naming', () {
      expect(sanitizeFolder('a/b:c*d?e'), equals('a_b_c_d_e'));
      expect(sanitizeFolder(''), equals('_'));

      final b = createVff(guidSeed: 1, saveTime: 1700000000);
      // Case-insensitive material name collision -> unique material name.
      final id1 = b.addMaterial('Oak', [160, 110, 60]);
      final id2 = b.addMaterial('oak', [140, 90, 40]);
      expect(id2, isNot(equals(id1)));

      // Folder collision via unsafe characters + Windows drive prefix.
      b.addMaterial('a_b', [10, 20, 30]);
      b.addMaterial('a:b', [40, 50, 60]);

      // Very long material name (> 80 chars) triggers SketchUp's 2/3 truncation.
      final longName = 'LongMaterialName_${'X' * 100}';
      b.addMaterial(longName, [100, 150, 200]);

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);
      final entries = readZip(bytes, _findZipStart(bytes));
      final matFolders = [
        for (final e in entries)
          if (e.name.startsWith('materials/') && e.name.endsWith('/material.xml'))
            e.name.split('/')[1],
      ];
      expect(matFolders.toSet().length, equals(matFolders.length));
      for (final folder in matFolders) {
        expect(folder.length, lessThanOrEqualTo(80));
      }
      expect(matFolders, contains('b_1'));
    });

    test('rejects invalid inputs with SkpWriteError', () {
      final b = createVff();
      expect(() => b.addMaterial('Bad1', [256, 0, 0]), throwsA(isA<SkpWriteError>()));
      expect(() => b.addMaterial('Bad2', [-1, 0, 0]), throwsA(isA<SkpWriteError>()));
      expect(() => b.addMaterial('Bad3', [10, 20]), throwsA(isA<SkpWriteError>()));
      expect(
        () => b.addMaterial('Bad4', [10, 20, 30], opacity: double.nan),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addMaterial('Bad5', [10, 20, 30], opacity: double.infinity),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addMaterial('Bad\x00Name', [10, 20, 30]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addLayer('Bad\x07Tag'),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace([(0, 0, 0), (1, 0, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace([(0, 0, 0), (1, 0, 0), (2, 0, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace([(double.nan, 0, 0), (1, 0, 0), (0, 1, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace([(0, 0, 0), (0, 0, 0), (10, 0, 0), (10, 10, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace(_unitSquare, material: 99999),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace(_unitSquare, backMaterial: 99999),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addFace(_unitSquare, layer: 99999),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });

  group('createVff components, groups, and nesting', () {
    test('definitions, instances, nested groups, behaviour flags, and explicit GUIDs', () {
      final b = createVff(
        guidSeed: 0x2026,
        saveTime: 1700000123,
        definitionTime: 1700000456,
      );
      final steel = b.addMaterial('Steel', [140, 145, 152]);
      final accent = b.addMaterial('Accent', [200, 80, 40]);
      final frameTag = b.addLayer('Frame', color: [50, 90, 140]);

      final tree = b.addComponentDefinition(
        'BillboardTree',
        (def) {
          def.addFace([(0, 0, 0), (12, 0, 0), (12, 0, 24), (0, 0, 24)], material: steel);
        },
        alwaysFacesCamera: true,
        shadowsFaceSun: true,
        guid: '22222222-3333-4444-8555-666666666666',
      );
      expect(tree.isClosed, isTrue);
      expect(tree.isGroup, isFalse);
      expect(tree.bounds, equals([0.0, 0.0, 0.0, 12.0, 0.0, 24.0]));

      // Explicit open/close lifecycle works identically.
      final part = b.openComponentDefinition('Part');
      part.addFace([(0, 0, 0), (5, 0, 0), (5, 5, 0), (0, 5, 0)], material: accent);
      part.close();

      // Nested definition containing an instance, group instance, and inline nested groups.
      final bay = b.addComponentDefinition('Bay', (def) {
        def.addInstance(tree, name: 'TreeInBay', translation: (5, 0, 0));
        def.addGroupInstance(part, name: 'PartGrp', translation: (20, 0, 0));
        def.addGroup(
          (inner) {
            inner.addFace([(0, 0, 0), (8, 0, 0), (8, 8, 0), (0, 8, 0)], material: steel);
            inner.addGroup(
              (deep) {
                deep.addFace([(0, 0, 2), (4, 0, 2), (4, 4, 2), (0, 4, 2)]);
              },
              name: 'DeepGrp',
              translation: (2, 2, 0),
            );
          },
          name: 'InnerGrp',
          translation: (0, 12, 0),
          layer: frameTag,
        );
      });

      b.addInstance(
        bay,
        name: 'Bay_A',
        translation: (100, 0, 0),
        rotation: ((0, 0, 1), pi / 2),
        material: accent,
        layer: frameTag,
      );
      b.addInstance(
        bay,
        name: 'Bay_Hidden',
        translation: (200, 0, 0),
        hidden: true,
      );
      final rootGrp = b.addGroup(
        (g) {
          g.addFace([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], material: steel);
        },
        name: 'RootGrp',
        translation: (0, 60, 0),
      );
      expect(rootGrp.isGroup, isTrue);
      expect(rootGrp.instanceId, isNotNull);

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      final defsByName = {for (final d in model.definitions.values) d.name: d};
      expect(
        defsByName.keys,
        containsAll(['BillboardTree', 'Part', 'Bay', 'InnerGrp', 'DeepGrp', 'RootGrp']),
      );
      expect(defsByName['BillboardTree']!.alwaysFacesCamera, isTrue);
      expect(defsByName['BillboardTree']!.shadowsFaceSun, isTrue);
      expect(defsByName['InnerGrp']!.isGroup, isTrue);
      expect(defsByName['DeepGrp']!.isGroup, isTrue);
      expect(defsByName['RootGrp']!.isGroup, isTrue);

      final rootInstNames = [for (final i in model.root.instances) i.name];
      expect(rootInstNames, containsAll(['Bay_A', 'Bay_Hidden', 'RootGrp']));
      final hiddenInst =
          model.root.instances.firstWhere((i) => i.name == 'Bay_Hidden');
      expect(hiddenInst.hidden, isTrue);

      final scene = SkpFile.fromBuffer(bytes).buildScene();
      expect(scene.glbPrimitives, isNotEmpty);
    });

    test('definition names deduplicate case-insensitively with #1, #2', () {
      final b = createVff();
      final d0 = b.addComponentDefinition('Same', (d) => d.addFace(_unitSquare));
      final d1 = b.addComponentDefinition('Same', (d) => d.addFace(_unitSquare));
      final d2 = b.addComponentDefinition('same', (d) => d.addFace(_unitSquare));
      expect(d0.name, equals('Same'));
      expect(d1.name, equals('Same#1'));
      expect(d2.name, equals('same#2'));
    });

    test('enforces definition/group lifecycle and placement validation', () {
      final b1 = createVff();
      final b2 = createVff();

      // Open definition blocks toBytes, id access, and addInstance.
      final open = b1.openComponentDefinition('OpenDef');
      expect(() => open.id, throwsA(isA<SkpWriteError>()));
      expect(() => b1.toBytes(), throwsA(isA<SkpWriteError>()));
      expect(() => b1.addInstance(open), throwsA(isA<SkpWriteError>()));

      // Parent cannot close while child group is open.
      final childGrp = open.openGroup(name: 'ChildGrp');
      expect(() => open.close(), throwsA(isA<SkpWriteError>()));
      childGrp.close();
      open.close();

      // Closed definition rejects further edits.
      expect(() => open.addFace(_unitSquare), throwsA(isA<SkpWriteError>()));
      expect(() => open.openGroup(name: 'Late'), throwsA(isA<SkpWriteError>()));

      // Cross-builder placement rejected.
      final foreign = b2.addComponentDefinition('Foreign', (d) => d.addFace(_unitSquare));
      expect(() => b1.addInstance(foreign), throwsA(isA<SkpWriteError>()));
      expect(() => b1.addGroupInstance(foreign), throwsA(isA<SkpWriteError>()));

      // Conflicting matrix3x3 and rotation, zero axis, non-finite transform, invalid GUID.
      expect(
        () => b1.addInstance(
          open,
          matrix3x3: (1, 0, 0, 0, 1, 0, 0, 0, 1),
          rotation: ((0, 0, 1), pi / 2),
        ),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b1.addInstance(open, rotation: ((0, 0, 0), 1.0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b1.addInstance(open, translation: (double.infinity, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b1.addComponentDefinition('BadGuid', (_) {}, guid: 'not-a-guid'),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });

  group('createVff document settings, determinism, and template extension', () {
    test('seeded writes are byte-identical; unseeded writes emit distinct RFC 4122 v4 GUIDs', () {
      Uint8List buildSeeded() {
        final b = createVff(
          guidSeed: 0x12345678,
          saveTime: 1700000123,
          definitionTime: 1700000456,
        );
        final mat = b.addMaterial('Red', [255, 0, 0]);
        b.addFace(_unitSquare, material: mat);
        return b.toBytes();
      }

      expect(buildSeeded(), equals(buildSeeded()));

      final bA = createVff()..addFace(_unitSquare);
      final bB = createVff()..addFace(_unitSquare);
      final guidA = _extractMetaGuid(bA.toBytes());
      final guidB = _extractMetaGuid(bB.toBytes());
      expect(guidA, isNot(equals(guidB)));
      // Windows bytes_le order: version 4 in high nibble of byte 7, RFC 4122 variant in byte 8.
      expect(guidA[7] & 0xF0, equals(0x40));
      expect(guidA[8] & 0xC0, equals(0x80));
      expect(guidB[7] & 0xF0, equals(0x40));
      expect(guidB[8] & 0xC0, equals(0x80));
    });

    test('setGuid, setDocumentOptions, and save() work as specified', () {
      final b = createVff(guidSeed: 99, saveTime: 1700000123);
      b.setGuid('ABCDEF01-2345-4678-9ABC-DEF012345678');
      b.setDocumentOptions(const DocumentOptions(lengthUnit: 0, lengthPrecision: 3));
      expect(
        () => b.setDocumentOptions(const DocumentOptions(lengthUnit: 2)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.setGuid('bad-guid'),
        throwsA(isA<SkpWriteError>()),
      );
      b.addFace(_unitSquare);

      final tmpDir = Directory.systemTemp.createTempSync('openskp_vff_test_');
      try {
        final outPath = '${tmpDir.path}${Platform.pathSeparator}out.skp';
        b.save(outPath);
        final saved = File(outPath).readAsBytesSync();
        expect(checkIntegrity(saved), isTrue);
        // Verify Windows GUID bytes_le for ABCDEF01-2345-4678-9ABC-DEF012345678.
        expect(
          _extractMetaGuid(saved),
          equals(
            Uint8List.fromList([
              0x01, 0xEF, 0xCD, 0xAB,
              0x45, 0x23,
              0x78, 0x46,
              0x9A, 0xBC,
              0xDE, 0xF0, 0x12, 0x34, 0x56, 0x78,
            ]),
          ),
        );
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('extends existing SketchUp 2021-2025 VFF templates preserving prior entities', () {
      for (final fixturePath in const [
        'test/fixtures/sdk_saved_tag_line_styles_2025.skp',
        'test/fixtures/nesting_2021.skp',
        'test/fixtures/vff_dynamic_properties_2021.skp',
      ]) {
        final raw = File(fixturePath).readAsBytesSync();
        final before = SkpFile.fromBuffer(raw).parse();

        // Extend by path.
        final bPath = createVff(
          template: fixturePath,
          guidSeed: 42,
          saveTime: 1700000123,
          definitionTime: 1700000456,
        );
        final mat = bPath.addMaterial('AddedTeal', [20, 155, 145]);
        final tag = bPath.addLayer('AddedTag', color: [20, 155, 145]);
        bPath.addFace(
          [(500, 0, 0), (520, 0, 0), (520, 20, 0), (500, 20, 0)],
          material: mat,
          layer: tag,
        );
        final post = bPath.addComponentDefinition('AddedPost', (def) {
          def.addFace([(0, 0, 0), (6, 0, 0), (6, 6, 0), (0, 6, 0)], material: mat);
        });
        bPath.addInstance(post, translation: (530, 0, 0), layer: tag);

        final outPathBytes = bPath.toBytes();
        expect(checkIntegrity(outPathBytes), isTrue, reason: fixturePath);

        // Extend by raw bytes produces the exact same output with same seed.
        final bBuf = createVff(
          template: raw,
          guidSeed: 42,
          saveTime: 1700000123,
          definitionTime: 1700000456,
        );
        final mat2 = bBuf.addMaterial('AddedTeal', [20, 155, 145]);
        final tag2 = bBuf.addLayer('AddedTag', color: [20, 155, 145]);
        bBuf.addFace(
          [(500, 0, 0), (520, 0, 0), (520, 20, 0), (500, 20, 0)],
          material: mat2,
          layer: tag2,
        );
        final post2 = bBuf.addComponentDefinition('AddedPost', (def) {
          def.addFace([(0, 0, 0), (6, 0, 0), (6, 6, 0), (0, 6, 0)], material: mat2);
        });
        bBuf.addInstance(post2, translation: (530, 0, 0), layer: tag2);
        expect(bBuf.toBytes(), equals(outPathBytes), reason: fixturePath);

        final after = SkpFile.fromBuffer(outPathBytes).parse();
        expect(after.root.faces.length, equals(before.root.faces.length + 1));
        expect(after.root.instances.length, equals(before.root.instances.length + 1));
        expect(after.materials.length, equals(before.materials.length + 1));
        expect(after.layers.length, equals(before.layers.length + 1));
        expect(after.definitions.length, equals(before.definitions.length + 1));
      }

      // BlankDocumentVff is also accepted directly as template.
      final blank = buildBlankVff();
      final bBlank = createVff(template: blank)..addFace(_unitSquare);
      expect(checkIntegrity(bBlank.toBytes()), isTrue);
    });

    test('rejects untrusted, corrupt, or bomb templates cleanly with SkpWriteError', () {
      // Classic v2020 file (no ZIP).
      expect(
        () => createVff(template: 'test/fixtures/legacy_empty_2020.skp'),
        throwsA(isA<SkpWriteError>()),
      );
      // Missing path and unsupported type.
      expect(
        () => createVff(template: 'test/fixtures/does_not_exist_vff.skp'),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => createVff(template: 12345),
        throwsA(isA<SkpWriteError>()),
      );
      // Empty / truncated buffers.
      expect(() => createVff(template: Uint8List(0)), throwsA(isA<SkpWriteError>()));
      final valid = buildBlankVff().data;
      expect(
        () => createVff(template: valid.sublist(0, 80)),
        throwsA(isA<SkpWriteError>()),
      );

      // Corrupt CRC inside ZIP local header.
      final badCrc = Uint8List.fromList(valid);
      badCrc[69 + 14] ^= 0xFF;
      expect(() => createVff(template: badCrc), throwsA(isA<SkpWriteError>()));

      // Declared uncompressed size exceeding 2 GiB safety cap.
      final hugeDeclared = Uint8List.fromList(valid);
      ByteData.sublistView(hugeDeclared)
          .setUint32(69 + 22, 0x90000000, Endian.little);
      expect(
        () => createVff(template: hugeDeclared),
        throwsA(isA<SkpWriteError>()),
      );

      // Implausible compression ratio (> 1000:1 on >= 1 MiB declared).
      final bombRatio = Uint8List.fromList(valid);
      ByteData.sublistView(bombRatio)
          .setUint32(69 + 22, 100 * 1024 * 1024, Endian.little);
      expect(
        () => createVff(template: bombRatio),
        throwsA(isA<SkpWriteError>()),
      );

      // Lying uncompressed size: declares 4 bytes, actually inflates to 2048 bytes.
      final header = buildBlankVff().header;
      final bigData = Uint8List(2048);
      final fakeZip = buildZip([ZipEntry('model.dat', bigData, flag: 0x0006)]);
      // Patch local header's uncompressedSize field (offset 22) down to 4 bytes.
      ByteData.sublistView(fakeZip).setUint32(22, 4, Endian.little);
      final lyingBuf = Uint8List(header.length + fakeZip.length)
        ..setRange(0, header.length, header)
        ..setRange(header.length, header.length + fakeZip.length, fakeZip);
      expect(() => createVff(template: lyingBuf), throwsA(isA<SkpWriteError>()));
    });
  });
}
