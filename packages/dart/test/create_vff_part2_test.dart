import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/blank_document_vff.dart' show buildPlainPng;
import 'package:openskp/src/vff_writer/jpeg_average.dart'
    show averageTextureRgb;
import 'package:test/test.dart';

// 4x4 RGB baseline 4:2:0 JPEG (exact RGB average = (116, 117, 87)).
final Uint8List _baselineJpg = base64Decode(
  '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wAARCAAEAAQDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDb+Ev/ACBL7/r8H/oiGiiivxzPv9+l6Q/9IietQ+D5v82f/9k=',
);

// 4x4 RGB progressive JPEG (exact RGB average = (116, 117, 87)).
final Uint8List _progressiveJpg = base64Decode(
  '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wgARCAAEAAQDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAT/xAAVAQEBAAAAAAAAAAAAAAAAAAAEBv/aAAwDAQACEAMQAAABtEav/8QAFRABAQAAAAAAAAAAAAAAAAAABTP/2gAIAQEAAQUCJj//xAAWEQADAAAAAAAAAAAAAAAAAAAAAjH/2gAIAQMBAT8BSH//xAAZEQABBQAAAAAAAAAAAAAAAAABAAQzgbH/2gAIAQIBAT8BfzmsC//EABgQAAIDAAAAAAAAAAAAAAAAAAABAnLB/9oACAEBAAY/Ap3xH//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAT8hd//aAAwDAQACAAMAAAAQ+//EABYRAQEBAAAAAAAAAAAAAAAAAAGxAP/aAAgBAwEBPxC7Xf/EABURAQEAAAAAAAAAAAAAAAAAAACh/9oACAECAQE/EIG//8QAFRABAQAAAAAAAAAAAAAAAAAAAKH/2gAIAQEAAT8QiL//2Q==',
);

// 2x2 16-bit non-interlaced greyscale PNG (exact RGB average = (113, 113, 113)).
final Uint8List _grey16Png = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACEAAAAAAHTY67AAAAEklEQVR4nGMQMmlgYPjA4JoOAAp9AmNYwT9ZAAAAAElFTkSuQmCC',
);

void main() {
  group('VFF textured materials & positioned UVs', () {
    test('averageTextureRgb matches Pillow on PNG, 16-bit greyscale PNG, baseline & progressive JPEG', () {
      final plainPng = buildPlainPng(rgba: (64, 128, 220, 255), width: 4, height: 4);
      expect(averageTextureRgb(plainPng), equals((64, 128, 220)));
      expect(averageTextureRgb(_grey16Png), equals((113, 113, 113)));
      expect(averageTextureRgb(_baselineJpg), equals((116, 117, 87)));
      expect(averageTextureRgb(_progressiveJpg), equals((116, 117, 87)));
    });

    test('addTextureMaterial and addTextureMaterialBytes round-trip with UVs and attributes', () {
      final pngBytes = buildPlainPng(rgba: (200, 90, 40, 255), width: 8, height: 8);
      final tmp = Directory.systemTemp.createTempSync('openskp_vff_tex_');
      try {
        final pngPath = '${tmp.path}${Platform.pathSeparator}wood.png';
        File(pngPath).writeAsBytesSync(pngBytes);

        final b = createVff(guidSeed: 101, saveTime: 1700000100);
        final pngMat = b.addTextureMaterial(
          'WoodPanel',
          pngPath,
          appliedWidth: 12.0,
          appliedHeight: 8.0,
          opacity: 0.85,
          filename: 'textures/wood.png',
          typedAttributeDicts: const [
            TypedAttributeDict('tex_meta', [
              ('grade', 'A'),
              ('tile_in', AttrLength(12.0)),
            ]),
            TypedAttributeDict('empty_meta', []),
          ],
        );
        final jpgMat = b.addTextureMaterialBytes(
          'StoneJpg',
          _baselineJpg,
          appliedWidth: 16.0,
          appliedHeight: 10.0,
          filename: 'textures/stone.jpg',
          imageName: 'stone_tile.jpg',
        );
        final overrideMat = b.addTextureMaterialBytes(
          'OverrideAvg',
          _progressiveJpg,
          appliedWidth: 4.0,
          appliedHeight: 4.0,
          averageColor: [10, 20, 30],
        );

        b.addFace(
          const [(0, 0, 0), (48, 0, 0), (48, 0, 36), (0, 0, 36)],
          material: pngMat,
          backMaterial: jpgMat,
          holes: const [
            [(14, 0, 10), (34, 0, 10), (34, 0, 26), (14, 0, 26)],
          ],
          frontUv: const [
            ((0, 0, 0), (0, 0)),
            ((24, 0, 0), (2, 0)),
            ((0, 0, 16), (0, 2)),
          ],
          backUv: const [
            ((0, 0, 0), (0, 0)),
            ((16, 0, 0), (1, 0)),
            ((0, 0, 10), (0, 1)),
          ],
        );
        b.addFace(
          const [(60, 0, 0), (72, 0, 0), (72, 12, 0), (60, 12, 0)],
          material: overrideMat,
        );

        final bytes = b.toBytes();
        expect(checkIntegrity(bytes), isTrue);

        final model = SkpFile.fromBuffer(bytes).parse();
        final wood = model.materials.firstWhere((m) => m.name == 'WoodPanel');
        expect(wood.color.$1, equals(200));
        expect(wood.color.$2, equals(90));
        expect(wood.color.$3, equals(40));
        expect(wood.transparency, closeTo(0.85, 1e-6));
        expect(wood.texture, isNotNull);
        expect(wood.texture!.width, closeTo(12.0, 1e-9));
        expect(wood.texture!.height, closeTo(8.0, 1e-9));
        expect(wood.texture!.data, equals(pngBytes));
        expect(wood.attributeDictionaries['tex_meta']?['grade'], equals('A'));
        expect(wood.attributeDictionaries['tex_meta']?['tile_in'], equals(12.0));
        expect(wood.attributeDictionaries['empty_meta'], isEmpty);

        final stone = model.materials.firstWhere((m) => m.name == 'StoneJpg');
        expect(stone.color.$1, equals(116));
        expect(stone.color.$2, equals(117));
        expect(stone.color.$3, equals(87));
        expect(stone.texture!.data, equals(_baselineJpg));

        final ov = model.materials.firstWhere((m) => m.name == 'OverrideAvg');
        expect((ov.color.$1, ov.color.$2, ov.color.$3), equals((10, 20, 30)));

        final wall = model.root.faces.values.firstWhere((f) => f.loops.length == 2);
        expect(wall.uvTransform, isNotNull);
        expect(wall.uvTransformBack, isNotNull);

        final scene = SkpFile.fromBuffer(bytes).buildScene();
        expect(scene.glbPrimitives, isNotEmpty);
      } finally {
        tmp.deleteSync(recursive: true);
      }
    });

    test('texture and UV validation rejects bad inputs', () {
      final png = buildPlainPng(rgba: (100, 100, 100, 255), width: 2, height: 2);
      final b = createVff(guidSeed: 102);
      expect(
        () => b.addTextureMaterialBytes('Empty', Uint8List(0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addTextureMaterialBytes('BadMagic', Uint8List.fromList([1, 2, 3, 4])),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addTextureMaterialBytes('ZeroW', png, appliedWidth: 0.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addTextureMaterialBytes('NegH', png, appliedHeight: -2.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addTextureMaterialBytes('BadName', png, imageName: '..'),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addTextureMaterialBytes('NaNOp', png, opacity: double.nan),
        throwsA(isA<SkpWriteError>()),
      );

      final mat = b.addTextureMaterialBytes('ValidTex', png, appliedWidth: 10.0, appliedHeight: 10.0);
      // Wrong pin count
      expect(
        () => b.addFace(
          const [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
          material: mat,
          frontUv: const [((0, 0, 0), (0, 0)), ((10, 0, 0), (1, 0))],
        ),
        throwsA(isA<SkpWriteError>()),
      );
      // Collinear UV pins
      expect(
        () => b.addFace(
          const [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
          material: mat,
          frontUv: const [
            ((0, 0, 0), (0, 0)),
            ((5, 0, 0), (0.5, 0)),
            ((10, 0, 0), (1, 0)),
          ],
        ),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });

  group('VFF curves, arcs, polylines & curve holes', () {
    test('circles, arcs, polylines, shared-edge run splitting, and circle-curve holes round-trip', () {
      final b = createVff(guidSeed: 201, saveTime: 1700000200);
      final mat = b.addMaterial('Gold', [220, 180, 40]);
      final tag = b.addLayer('Curves', color: [30, 100, 200]);

      b.addCircle(
        (20, 20, 0),
        (0, 0, 1),
        12.0,
        numSegments: 8,
        material: mat,
        layer: tag,
        holes: const [
          [(17, 17, 0), (23, 17, 0), (23, 23, 0), (17, 23, 0)],
        ],
      );

      final holeCurve = b.addCircleCurve((60, 20, 0), (0, 0, 1), 4.0, numSegments: 8);
      expect(holeCurve.points.length, equals(8));
      expect(holeCurve.edgeIds.length, equals(8));
      b.addFace(
        const [(48, 8, 0), (72, 8, 0), (72, 32, 0), (48, 32, 0)],
        material: mat,
        layer: tag,
        holes: [holeCurve],
      );

      b.addArc((20, 55, 0), (0, 0, 1), 10.0, 0.0, pi / 2, numSegments: 6, smoothEdges: true);
      b.addPolyline(
        const [(45, 50, 0), (55, 60, 4), (68, 52, 8)],
        layer: tag,
      );
      b.addPolyline(
        const [(90, 45, 0), (104, 45, 0), (104, 59, 0), (90, 59, 0)],
        closed: true,
        layer: tag,
      );
      // Overlaps existing face edge (48,8,0)-(72,8,0), splits into new curve run
      b.addPolyline(
        const [(48, 8, 0), (72, 8, 0), (84, 8, 0), (84, 20, 0)],
        layer: tag,
      );

      final comp = b.addComponentDefinition('ProfileUnit', (def) {
        def.addCircle((0, 0, 0), (1, 0, 0), 5.0, numSegments: 6, material: mat);
        def.addArc((0, 16, 0), (1, 0, 0), 5.0, 0.0, pi / 3, numSegments: 5);
        def.addPolyline(const [(0, 26, 0), (0, 34, 5), (0, 42, 0)], layer: tag);
      });
      b.addInstance(comp, translation: (120, 0, 0));

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.faces.length, equals(2));
      for (final f in model.root.faces.values) {
        expect(f.loops.length, equals(2));
      }
      // 3 ArcCurves in root: addCircle, addCircleCurve, addArc
      expect(model.root.arcs.length, equals(3));
      // 2 ArcCurves inside ProfileUnit: addCircle + addArc
      final prof = model.definitions.values.firstWhere((d) => d.name == 'ProfileUnit');
      expect(prof.arcs.length, equals(2));
      // Verify smooth edges on the arc
      final smoothEdges = model.root.edges.values.where((e) => e.smooth).toList();
      expect(smoothEdges.length, equals(6));
    });

    test('curve validation rejects bad parameters', () {
      final b = createVff(guidSeed: 202);
      expect(
        () => b.addCircle((0, 0, 0), (0, 0, 1), 10.0, numSegments: 2),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addCircle((0, 0, 0), (0, 0, 1), 10.0, numSegments: 256),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addCircle((0, 0, 0), (0, 0, 1), 0.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addCircle((0, 0, 0), (0, 0, 0), 5.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addArc((0, 0, 0), (0, 0, 1), 5.0, 1.0, 1.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addPolyline(const [(0, 0, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addPolyline(const [(0, 0, 0), (double.nan, 0, 0)]),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });

  group('VFF attribute dictionaries across all entities & types', () {
    test('all 10 types, multi-dict ordering, CDATA splitting, and template dict preservation round-trip', () {
      final b = createVff(
        guidSeed: 301,
        saveTime: 1700000300,
        typedAttributeDicts: const [
          TypedAttributeDict('openskp_project', [
            ('title', AttrString('Dart VFF Test')),
            ('revision', AttrInt32(42)),
            ('scale', AttrDouble(1.5)),
            ('floatVal', AttrFloat(0.25)),
            ('metric', AttrBool(true)),
            ('notes', AttrNull()),
            ('moduleLen', AttrLength(48.0)),
            ('origin', AttrPoint3d(1.0, 2.0, 3.0)),
            ('upAxis', AttrVector3d(0.0, 0.0, 1.0)),
            ('exportedAt', AttrTimestamp(1700000500)),
            ('tags', AttrArray(['a', 2, [false, null]])),
          ]),
        ],
      );
      b.setModelAttributes(
        attributes: const {'author': 'OpenSKP', 'verified': true},
        attributeDictName: 'openskp_audit',
      );
      // Replacing an existing model dict in place preserves others
      b.setModelAttributes(
        attributes: const {'author': 'OpenSKP-v2', 'verified': false},
        attributeDictName: 'openskp_audit',
      );

      final mat = b.addMaterial(
        'AttrGold',
        [230, 185, 45],
        typedAttributeDicts: const [
          TypedAttributeDict('attributes', [
            ('finish', 'satin ]]> <bright>'),
            ('reflectance', 0.75),
            ('coatCount', 2),
            ('metallic', true),
            ('notes', AttrNull()),
            ('thickness', AttrLength(0.125)),
            ('anchor', AttrPoint3d(1.0, 2.0, 3.0)),
            ('grain', AttrVector3d(0.0, 1.0, 0.0)),
            ('ratedAt', AttrTimestamp(1700000500)),
            ('layers', ['primer', 1, [false, null]]),
            ('emptyList', []),
          ]),
          TypedAttributeDict('extra_mat', [('sku', 'AU-99')]),
        ],
      );
      final tag = b.addLayer(
        'AttrTag',
        color: [20, 100, 180],
        attributeDicts: const [
          ('layer_z', {'discipline': 'A-WALL'}),
          ('layer_a', {'level': 3}),
        ],
      );
      b.addFace(
        const [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
        material: mat,
        layer: tag,
        attributeDicts: const [
          ('face_meta', {'cutout': false, 'count': 4}),
          ('face_extra', {'code': 'F-10'}),
        ],
      );
      final comp = b.addComponentDefinition(
        'AttrComp',
        (def) {
          def.addFace(const [(0, 0, 0), (6, 0, 0), (6, 6, 0), (0, 6, 0)], material: mat);
        },
        typedAttributeDicts: const [
          TypedAttributeDict('dynamic_attributes', [('lenx', AttrLength(6.0))]),
          TypedAttributeDict('def_extra', [('part', 'C-1')]),
        ],
      );
      b.addInstance(
        comp,
        name: 'AttrInst',
        translation: (20, 0, 0),
        typedAttributeDicts: const [
          TypedAttributeDict('dynamic_attributes', [('copies', 2)]),
          TypedAttributeDict('inst_extra', [('mark', 'I-1')]),
        ],
      );
      b.addGroup(
        (grp) {
          grp.addFace(const [(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)], material: mat);
        },
        name: 'AttrGrp',
        translation: (40, 0, 0),
        attributeDicts: const [
          ('attributes', {'bay': 7}),
          ('grp_extra', {'zone': 'B'}),
        ],
      );

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.attributeDictionaries.keys.toList(), equals(['openskp_project', 'openskp_audit']));
      final proj = model.attributeDictionaries['openskp_project']!;
      expect(proj['title'], equals('Dart VFF Test'));
      expect(proj['revision'], equals(42));
      expect(proj['scale'], equals(1.5));
      expect(proj['floatVal'], closeTo(0.25, 1e-6));
      expect(proj['metric'], isTrue);
      expect(proj['notes'], isNull);
      expect(proj['moduleLen'], equals(48.0));
      expect(proj['origin'], equals([1.0, 2.0, 3.0]));
      expect(proj['upAxis'], equals([0.0, 0.0, 1.0]));
      expect(proj['exportedAt'], equals(1700000500));
      expect(proj['tags'], equals(['a', 2, [false, null]]));
      expect(model.attributeDictionaries['openskp_audit']?['author'], equals('OpenSKP-v2'));
      expect(model.attributeDictionaries['openskp_audit']?['verified'], isFalse);

      final gm = model.materials.firstWhere((m) => m.name == 'AttrGold');
      expect(gm.attributeDictionaries['attributes']?['finish'], equals('satin ]]> <bright>'));
      expect(gm.attributeDictionaries['attributes']?['coatCount'], equals(2));
      expect(gm.attributeDictionaries['attributes']?['metallic'], isTrue);
      expect(gm.attributeDictionaries['attributes']?['notes'], isNull);
      expect(gm.attributeDictionaries['attributes']?['thickness'], equals(0.125));
      expect(gm.attributeDictionaries['attributes']?['anchor'], equals([1.0, 2.0, 3.0]));
      expect(gm.attributeDictionaries['attributes']?['grain'], equals([0.0, 1.0, 0.0]));
      expect(gm.attributeDictionaries['attributes']?['ratedAt'], equals(1700000500));
      expect(gm.attributeDictionaries['attributes']?['layers'], equals(['primer', 1, [false, null]]));
      expect(gm.attributeDictionaries['attributes']?['emptyList'], equals([]));
      expect(gm.attributeDictionaries['extra_mat']?['sku'], equals('AU-99'));

      final face = model.root.faces.values.single;
      expect(face.attributeDictionaries.keys.toList(), equals(['face_meta', 'face_extra']));
      expect(face.attributeDictionaries['face_extra']?['code'], equals('F-10'));

      final defn = model.definitions.values.firstWhere((d) => d.name == 'AttrComp');
      expect(defn.attributeDictionaries.keys.toList(), equals(['dynamic_attributes', 'def_extra']));

      final inst = model.root.instances.firstWhere((i) => i.name == 'AttrInst');
      expect(inst.attributeDictionaries.keys.toList(), equals(['dynamic_attributes', 'inst_extra']));

      final grpInst = model.root.instances.firstWhere((i) => i.name == 'AttrGrp');
      expect(grpInst.attributeDictionaries.keys.toList(), equals(['attributes', 'grp_extra']));
    });

    test('attribute validation rejects conflicting sources, out-of-range ints, and excessive nesting', () {
      final b = createVff(guidSeed: 302);
      expect(
        () => b.addMaterial(
          'Conflict',
          [100, 100, 100],
          attributes: const {'a': 1},
          attributeDicts: const [('b', {'c': 2})],
        ),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.setModelAttributes(attributes: const {'huge': 0x100000000}),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.setModelAttributes(attributes: const {'badDouble': double.infinity}),
        throwsA(isA<SkpWriteError>()),
      );
      Object deep = 'leaf';
      for (var i = 0; i < 70; i++) {
        deep = [deep];
      }
      expect(
        () => b.setModelAttributes(attributes: {'deep': deep}),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });

  group('VFF annotations, guides, section planes, scenes & camera', () {
    test('texts, dimensions, guides, section planes, scenes, and camera round-trip across root/def/group', () {
      final b = createVff(guidSeed: 401, saveTime: 1700000400);
      final mat = b.addMaterial('Concrete', [180, 185, 190]);
      final dimTag = b.addLayer('Dimensions', color: [200, 40, 40]);
      final secTag = b.addLayer('Sections', color: [40, 90, 200]);
      final hideTag = b.addLayer('Furniture', color: [120, 170, 60]);

      b.addFace(const [(0, 0, 0), (60, 0, 0), (60, 40, 0), (0, 40, 0)], material: mat);
      b.addText('North Corner', (0, 40, 0), leader: (8, 10, 12), layer: dimTag);
      b.addText(
        'HUD Note',
        (0, 0, 0),
        leader: (0, 0, 0),
        screenPosition: (0.2, 0.8),
        displayLeader: false,
        layer: dimTag,
      );
      b.addDimension(
        (0, 0, 0),
        (60, 0, 0),
        offsetVector: (0, -10, 0),
        layer: dimTag,
        text: 'Wall A (60")',
      );
      b.addDimension((60, 0, 0), (60, 40, 0), offset: 8.0, layer: dimTag);
      b.addConstructionLine((0, 20, 0), point2: (60, 20, 0), layer: dimTag);
      b.addConstructionLine((30, 0, 0), direction: (0, 1, 0), layer: dimTag, hidden: true);
      b.addConstructionPoint((30, 20, 6), layer: dimTag);
      b.addSectionPlane((0, 0, 12), (0, 0, -1), name: 'Plan Cut', symbol: 'P1', layer: secTag);
      b.addSectionPlane(
        (30, 0, 0),
        (-1, 0, 0),
        name: 'Active Cross',
        symbol: 'S1',
        layer: secTag,
        active: true,
        locked: true,
      );

      final room = b.addComponentDefinition('RoomModule', (def) {
        def.addFace(const [(0, 0, 0), (24, 0, 0), (24, 24, 0), (0, 24, 0)], material: mat);
        def.addText('Room Origin', (0, 0, 0), leader: (4, 4, 8), layer: dimTag);
        def.addDimension((0, 0, 0), (24, 0, 0), offsetVector: (0, -6, 0), layer: dimTag, text: 'Stud A');
        def.addConstructionLine((0, 12, 0), point2: (24, 12, 0), layer: dimTag);
        def.addConstructionPoint((12, 12, 4), layer: dimTag);
        def.addSectionPlane((0, 12, 0), (0, 1, 0), name: 'Room Sec', symbol: 'R1', layer: secTag, hidden: true);
      });
      b.addInstance(room, translation: (80, 0, 0), layer: hideTag);

      b.addGroup(
        (grp) {
          grp.addFace(const [(0, 0, 0), (16, 0, 0), (16, 16, 0), (0, 16, 0)], material: mat);
          grp.addText('Core Tag', (8, 8, 0), leader: (4, 4, 6));
          grp.addDimension((0, 0, 0), (16, 0, 0), offset: 5.0);
          grp.addConstructionLine((0, 0, 0), point2: (16, 16, 0));
          grp.addConstructionPoint((8, 8, 8));
          grp.addSectionPlane((0, 0, 6), (0, 0, 1), name: 'Core Cut', symbol: 'C1');
        },
        name: 'ServiceCore',
        translation: (80, 32, 0),
      );

      b.setCamera((130, -100, 90), (40, 20, 10), perspective: true, fov: 38.0);
      b.addScene('Iso Overview', (130, -150, 100), (40, 20, 10), perspective: true, fov: 40.0);
      b.addScene(
        'Top Plan',
        (40, 20, 200),
        (40, 20, 0),
        up: (0, 1, 0),
        perspective: false,
        orthoHeight: 140.0,
        hiddenLayers: [hideTag, hideTag],
      );

      final bytes = b.toBytes();
      expect(checkIntegrity(bytes), isTrue);

      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.texts.length, equals(2));
      expect(model.root.texts.map((t) => t.text).toSet(), equals({'North Corner', 'HUD Note'}));

      expect(model.root.dimensions.length, equals(2));
      expect(model.root.dimensions.first.text, equals('Wall A (60")'));
      expect(model.root.dimensions.first.layer, equals('Dimensions'));

      expect(model.root.constructionLines.length, equals(2));
      expect(model.root.constructionLines[0].start, isNotNull);
      expect(model.root.constructionLines[0].end, isNotNull);
      expect(model.root.constructionLines[1].start, isNull);
      expect(model.root.constructionLines[1].hidden, isTrue);
      expect(model.root.constructionPoints.length, equals(1));

      expect(model.root.sectionPlanes.length, equals(2));
      expect(model.root.sectionPlanes[0].name, equals('Plan Cut'));
      expect(model.root.sectionPlanes[0].label, equals('P1'));
      expect(model.root.sectionPlanes[0].layer, equals('Sections'));
      expect(model.root.sectionPlanes[0].plane, equals([0.0, 0.0, -1.0, 12.0]));
      expect(model.root.sectionPlanes[1].name, equals('Active Cross'));
      expect(model.root.sectionPlanes[1].label, equals('S1'));
      expect(model.root.sectionPlanes[1].plane, equals([-1.0, 0.0, 0.0, 30.0]));

      final roomDef = model.definitions.values.firstWhere((d) => d.name == 'RoomModule');
      expect(roomDef.texts.single.text, equals('Room Origin'));
      expect(roomDef.dimensions.single.text, equals('Stud A'));
      expect(roomDef.constructionLines.length, equals(1));
      expect(roomDef.constructionPoints.length, equals(1));
      expect(roomDef.sectionPlanes.single.name, equals('Room Sec'));
      expect(roomDef.sectionPlanes.single.hidden, isTrue);

      expect(model.camera, isNotNull);
      expect(model.camera!.eye, equals((130.0, -100.0, 90.0)));
      expect(model.camera!.target, equals((40.0, 20.0, 10.0)));
      expect(model.camera!.fov, closeTo(38.0, 1e-9));
      expect(model.camera!.parallel, isFalse);

      expect(model.pages.length, equals(2));
      expect(model.pages[0].name, equals('Iso Overview'));
      expect(model.pages[0].parallel, isFalse);
      expect(model.pages[0].fov, closeTo(40.0, 1e-9));
      expect(model.pages[1].name, equals('Top Plan'));
      expect(model.pages[1].parallel, isTrue);
      expect(model.pages[1].orthoHeight, closeTo(140.0, 1e-9));
      expect(model.pages[1].hiddenLayers, equals(['Furniture']));
    });

    test('a dimension with a scalar offset is not constrained to an axis', () {
      // Constrained to its frame's X axis, the second one would measure 0.
      const ends = <Point3>[(10, 0, 0), (0, 10, 0), (3, 4, 0)];
      final classic = create();
      classic.addComponentDefinition('Unit', (def) {
        for (final end in ends) {
          def.addDimension((0, 0, 0), end, offset: 5);
        }
      });
      final vff = createVff();
      vff.addComponentDefinition('Unit', (def) {
        for (final end in ends) {
          def.addDimension((0, 0, 0), end, offset: 5);
        }
      });
      for (final end in ends) {
        classic.addDimension((0, 0, 0), end, offset: -2);
        vff.addDimension((0, 0, 0), end, offset: -2);
      }
      classic.addDimension((0, 0, 0), (10, 0, 0), offsetVector: (0, 5, 0));
      vff.addDimension((0, 0, 0), (10, 0, 0), offsetVector: (0, 5, 0));

      for (final data in [classic.toBytes(), vff.toBytes()]) {
        // The reader gives an offset vector only for a dimension constrained to an axis.
        final model = SkpFile.fromBuffer(data).parse();
        expect(
          model.definitions.values.single.dimensions.map((d) => d.offsetVector),
          equals([null, null, null]),
        );
        expect(
          model.root.dimensions.map((d) => d.offsetVector),
          equals([null, null, null, (0.0, 5.0, 0.0)]),
        );
        expect(model.root.dimensions.map((d) => d.offset), equals([-2.0, -2.0, -2.0, 5.0]));
      }
    });

    test('annotation, guide, section plane, scene, and camera validation rejects bad inputs', () {
      final b = createVff(guidSeed: 402);
      // Dimension validation
      expect(
        () => b.addDimension((0, 0, 0), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addDimension((0, 0, 0), (10, 0, 0), offset: 5.0, offsetVector: (0, 5, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      // Construction line validation
      expect(
        () => b.addConstructionLine((0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addConstructionLine((0, 0, 0), point2: (10, 0, 0), direction: (1, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addConstructionLine((0, 0, 0), direction: (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      // Section plane validation
      expect(
        () => b.addSectionPlane((0, 0, 0), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      // Scene & camera validation
      expect(
        () => b.addScene('', (10, 10, 10), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('x' * 255, (10, 10, 10), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('Coincide', (5, 5, 5), (5, 5, 5)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('ParallelUp', (0, 0, 10), (0, 0, 0), up: (0, 0, -1)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('BadFov', (10, 0, 0), (0, 0, 0), fov: 180.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('BadOrtho', (10, 0, 0), (0, 0, 0), orthoHeight: 0.0),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.addScene('BadLayer', (10, 0, 0), (0, 0, 0), hiddenLayers: [999999]),
        throwsA(isA<SkpWriteError>()),
      );
      b.addScene('UniqueScene', (10, 10, 10), (0, 0, 0));
      expect(
        () => b.addScene('UniqueScene', (20, 10, 10), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
      expect(
        () => b.setCamera((double.nan, 0, 0), (0, 0, 0)),
        throwsA(isA<SkpWriteError>()),
      );
    });
  });
}
