import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:openskp/src/blank_document.dart';
import 'package:test/test.dart';

/// Tests for `edit.dart` - loading an existing legacy `.skp` file and
/// rebuilding it as a new [SkpBuilder] (see that library's own doc comment
/// for the exact scope and known fidelity gaps this suite exercises). The
/// Dart port of Python's `test_edit.py`.
void main() {
  final fixturesDir = '${Directory.current.path}/test/fixtures';

  const square = [
    (0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0),
  ];

  /// Build [builder]'s bytes into a temp file and hand back its path -
  /// [openExisting] needs a real path (it reads the file's own head bytes
  /// directly), not an in-memory buffer.
  String saveToTempFile(SkpBuilder builder, Directory tmpDir, [String name = 'source.skp']) {
    final path = '${tmpDir.path}${Platform.pathSeparator}$name';
    builder.save(path);
    return path;
  }

  group('openExisting', () {
    test('rejects a modern (VFF) source file', () {
      expect(
        () => openExisting('$fixturesDir/SU_File.skp'),
        throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains('not a legacy-format'))),
      );
    });

    test('rejects a nonexistent file', () {
      expect(
        () => openExisting('$fixturesDir/does_not_exist.skp'),
        throwsA(isA<FileSystemException>()),
      );
    });

    test('round-trips a simple file end to end', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final red = builder.addMaterial('Red', [255, 0, 0]);
        final roof = builder.addLayer('Roof');
        final chair = builder.addComponentDefinition('Chair', (def) {
          def.addFace([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)], material: red);
        });
        builder.addInstance(chair, translation: (0.0, 0.0, 0.0));
        builder.addInstance(chair, translation: (50.0, 0.0, 0.0));
        builder.addFace(square, material: red, layer: roof);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();

        expect(rebuilt.root.faces.length, 1);
        expect(rebuilt.root.instances.length, 2);
        expect(rebuilt.definitions.length, 1);
        final chairDefn = rebuilt.definitions.values.first;
        expect(chairDefn.name, 'Chair');
        expect(chairDefn.faces.length, 1);
        expect(rebuilt.materials.map((m) => m.name).toList(), ['Red']);
        expect(rebuilt.layers.map((l) => l.name), contains('Roof'));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('a genuinely empty instance name is preserved, not replaced', () {
      // Found via cross-language analysis (2026-08-28): addInstance's own
      // name-defaults-to-definition-name fallback and _replayInstance's
      // own `inst.name.isNotEmpty ? inst.name : null` both silently
      // replaced a genuinely empty instance name with its definition's
      // name - a real difference, not cosmetic (a later rename of the
      // definition would no longer show through). No dedicated
      // regression test for this existed for Dart specifically, unlike
      // Python/TypeScript.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final box = builder.addComponentDefinition('Box', (def) {
          def.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]);
        });
        builder.addInstance(box, name: '', translation: (0.0, 0.0, 0.0));
        final src = saveToTempFile(builder, tmpDir);

        final source = SkpFile.fromBuffer(File(src).readAsBytesSync()).parse();
        expect(source.root.instances[0].name, '');

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.root.instances[0].name, '');
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('a genuinely empty definition name is preserved, not replaced', () {
      // Found via cross-language analysis (2026-08-28), same bug class as
      // the empty instance name case above: `defn.name.isNotEmpty ?
      // defn.name : 'Definition$defId'` silently replaced a genuinely
      // empty definition name with a fabricated one. SketchUp Groups are
      // internally just unnamed component definitions (unlike
      // Components, which SketchUp auto-names), so an empty name is
      // common in real files.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final box = builder.addComponentDefinition('', (def) {
          def.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]);
        });
        builder.addInstance(box, translation: (0.0, 0.0, 0.0));
        final src = saveToTempFile(builder, tmpDir);

        final source = SkpFile.fromBuffer(File(src).readAsBytesSync()).parse();
        expect(source.definitions.values.first.name, '');

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.definitions.values.first.name, '');
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('preserves instance translation', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final post = builder.addComponentDefinition('Post', (def) {
          def.addFace([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 0.0), (0.0, 5.0, 0.0)]);
        });
        builder.addInstance(post, translation: (37.5, -12.25, 8.0));
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        final inst = rebuilt.root.instances.first;
        expect(inst.matrix[9], closeTo(37.5, 1e-9));
        expect(inst.matrix[10], closeTo(-12.25, 1e-9));
        expect(inst.matrix[11], closeTo(8.0, 1e-9));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('preserves instance hidden flag and layer color', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final roof = builder.addLayer('Roof', color: [150, 75, 30], hidden: true);
        final post = builder.addComponentDefinition('Post', (def) {
          def.addFace([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 0.0), (0.0, 5.0, 0.0)]);
        });
        builder.addInstance(post, hidden: true, layer: roof);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.root.instances.first.hidden, isTrue);
        final roofLayer = rebuilt.layers.firstWhere((l) => l.name == 'Roof');
        expect((roofLayer.colorR, roofLayer.colorG, roofLayer.colorB), (150, 75, 30));
        expect(roofLayer.hidden, isTrue);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('nested definitions replay in dependency order', () {
      // Car nests 2 instances of Wheel - Wheel must be fully built and
      // closed before Car opens (write order matters for this format).
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final wheel = builder.addComponentDefinition('Wheel', (def) {
          def.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]);
        });
        final car = builder.addComponentDefinition('Car', (def) {
          def.addFace([(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 50.0, 0.0), (0.0, 50.0, 0.0)]);
          def.addInstance(wheel, translation: (10.0, 10.0, 0.0));
          def.addInstance(wheel, translation: (80.0, 10.0, 0.0));
        });
        builder.addInstance(car);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        final byName = {for (final d in rebuilt.definitions.values) d.name: d};
        expect(byName.keys.toSet(), {'Wheel', 'Car'});
        expect(byName['Car']!.instances.length, 2);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('materials and layers are reusable on new geometry after replay', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final red = builder.addMaterial('Red', [255, 0, 0]);
        final roof = builder.addLayer('Roof');
        builder.addFace(square, material: red, layer: roof);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(result.builder.materialsByName, contains('Red'));
        expect(result.builder.layersByName, contains('Roof'));
        result.builder.addFace(
          [(300.0, 0.0, 0.0), (310.0, 0.0, 0.0), (310.0, 10.0, 0.0), (300.0, 10.0, 0.0)],
          material: result.builder.materialsByName['Red'],
          layer: result.builder.layersByName['Roof'],
        );
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.materials.length, 1); // still just "Red" - reused, not duplicated
        expect(rebuilt.root.faces.length, 2);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('definitions are returned by name and reusable for new placements', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        final wheel = builder.addComponentDefinition('Wheel', (def) {
          def.addFace([(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]);
        });
        builder.addInstance(wheel, translation: (0.0, 0.0, 0.0));
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(result.definitions, contains('Wheel'));
        result.builder.addInstance(result.definitions['Wheel']!, translation: (100.0, 0.0, 0.0));
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.definitions.length, 1); // still just one Wheel definition
        expect(rebuilt.root.instances.length, 2); // but now placed twice
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('a new material/layer/definition/group is rejected after replay', () {
      // Documented, tested constraint (not a bug): replaying a source
      // file's own root-level geometry already finalizes the writer's
      // materials/layers/definitions sections, per the same file-format
      // ordering requirement every create() builder has always had.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final builder = create();
        builder.addFace(square);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(
          () => result.builder.addMaterial('Chrome', [180, 180, 185]),
          throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains('addFace'))),
        );
        expect(
          () => result.builder.addLayer('Extra'),
          throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains('addFace'))),
        );
        expect(
          () => result.builder.addComponentDefinition('New', (def) {}),
          throwsA(isA<SkpWriteError>()),
        );
        expect(
          () => result.builder.addGroup((def) {}, name: 'NewGroup'),
          throwsA(isA<SkpWriteError>()),
        );
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('a positioned texture round-trips', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        final pngBytes = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, ...List.generate(48, (i) => i)];
        final pngPath = '${tmpDir.path}${Platform.pathSeparator}tex.png';
        File(pngPath).writeAsBytesSync(pngBytes);

        final builder = create();
        final brick = builder.addTextureMaterial('Brick', pngPath);
        builder.addFace(
          square,
          material: brick,
          frontUv: [
            ((0.0, 0.0, 0.0), (0.0, 0.0)),
            ((50.0, 0.0, 0.0), (1.0, 0.0)),
            ((0.0, 50.0, 0.0), (0.0, 1.0)),
          ],
        );
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        final face = rebuilt.root.faces.values.first;
        expect(face.uvTransform, isNotNull);
        expect(rebuilt.materials.first.texture, isNotNull);
        expect(rebuilt.materials.first.texture!.data, equals(pngBytes));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('a face with a hole round-trips', () {
      // add_face's holes support means a multi-loop face is faithfully
      // replayed, not skipped.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_test_');
      try {
        const wall = [
          (0.0, 0.0, 0.0), (200.0, 0.0, 0.0), (200.0, 100.0, 0.0), (0.0, 100.0, 0.0),
        ];
        const window = [
          (80.0, 30.0, 0.0), (120.0, 30.0, 0.0), (120.0, 70.0, 0.0), (80.0, 70.0, 0.0),
        ];
        final builder = create();
        builder.addFace(wall, holes: [window]);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(result.warnings.any((w) => w.contains('hole')), isFalse);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        final face = rebuilt.root.faces.values.first;
        expect(face.loops.length, 2);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('an empty (blank document) source can still be saved after adding geometry', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_blank_');
      try {
        final blankPath = '${tmpDir.path}/blank.skp';
        File(blankPath).writeAsBytesSync(buildBlankV17().data);
        final result = openExisting(blankPath);
        expect(
          () => result.builder.toBytes(),
          throwsA(isA<SkpWriteError>().having((e) => e.message, 'message', contains('no geometry'))),
        );
        result.builder.addFace(square);
        final data = result.builder.toBytes();
        expect(data, isNotEmpty);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('replays nested and root construction guides (including guide-only definitions)', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_guides_');
      try {
        final builder = create();
        final nested = builder.addComponentDefinition('GuideOnly', (def) {
          def.addConstructionPoint((4.0, 5.0, 6.0));
          def.addConstructionLine((0.0, 0.0, 2.0), direction: (0.0, 1.0, 0.0));
          def.addConstructionLine((1.0, 1.0, 1.0), point2: (2.0, 2.0, 2.0));
        });
        builder.addInstance(nested);
        builder.addConstructionPoint((7.0, 8.0, 9.0));
        builder.addConstructionLine((0.0, 0.0, 0.0), point2: (10.0, 0.0, 0.0));
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(result.warnings, isEmpty);
        expect(result.definitions.containsKey('GuideOnly'), isTrue);

        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.root.constructionPoints, hasLength(1));
        expect(rebuilt.root.constructionPoints[0].position, (7.0, 8.0, 9.0));
        expect(rebuilt.root.constructionLines, hasLength(1));
        expect(rebuilt.root.constructionLines[0].end, (10.0, 0.0, 0.0));

        final group = rebuilt.definitions.values.firstWhere((d) => d.name == 'GuideOnly');
        expect(group.constructionPoints, hasLength(1));
        expect(group.constructionPoints[0].position, (4.0, 5.0, 6.0));
        expect(group.constructionLines, hasLength(2));
        expect(group.constructionLines[0].start, isNull);
        expect(group.constructionLines[0].end, isNull);
        expect(group.constructionLines[1].start!.$1, closeTo(1.0, 1e-6));
        expect(group.constructionLines[1].end!.$1, closeTo(2.0, 1e-6));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('skips definitions whose only guides cannot be replayed', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_half_');
      try {
        final builder = create();
        final half = builder.addComponentDefinition('Half', (def) {
          def.addConstructionLine((0, 0, 0), point2: (12345, 0, 0));
        });
        final zero = builder.addComponentDefinition('Zero', (def) {
          def.addConstructionLine((0, 0, 0), point2: (54321, 0, 0));
        });
        builder.addFace([(0, 0, 0), (10, 0, 0), (0, 10, 0)]);
        builder.addInstance(half);
        builder.addInstance(zero);

        final raw = Uint8List.fromList(builder.toBytes());
        final dv = ByteData.sublistView(raw);
        void patchF64(double target, double replacement) {
          final needle = ByteData(8)..setFloat64(0, target, Endian.little);
          final nb = needle.buffer.asUint8List();
          for (var i = 0; i + 8 <= raw.length; i++) {
            var match = true;
            for (var j = 0; j < 8; j++) {
              if (raw[i + j] != nb[j]) {
                match = false;
                break;
              }
            }
            if (match) {
              dv.setFloat64(i, replacement, Endian.little);
              return;
            }
          }
          throw StateError('f64 $target not found');
        }

        patchF64(12345.0, 1e30);
        patchF64(54321.0, 0.0);

        final src = '${tmpDir.path}/half_zero.skp';
        File(src).writeAsBytesSync(raw);

        final result = openExisting(src);
        expect(result.definitions.containsKey('Half'), isFalse);
        expect(result.definitions.containsKey('Zero'), isFalse);
        expect(
          result.warnings.any((w) => w.contains("definition 'Half': skipped")),
          isTrue,
        );
        expect(
          result.warnings.any((w) => w.contains("definition 'Zero': skipped")),
          isTrue,
        );
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();
        expect(rebuilt.root.faces, hasLength(1));
        expect(rebuilt.definitions, isEmpty);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('replays guide hidden flag and layer', () {
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_guide_opts_');
      try {
        final builder = create();
        final guides = builder.addLayer('Guides');
        final nested = builder.addComponentDefinition('NestedGuides', (def) {
          def.addConstructionPoint((2.0, 3.0, 4.0), layer: guides, hidden: true);
          def.addConstructionLine((0.0, 0.0, 0.0), point2: (5.0, 0.0, 0.0), layer: guides, hidden: false);
        });
        builder.addInstance(nested);
        builder.addConstructionPoint((1.0, 2.0, 3.0), hidden: true);
        builder.addConstructionLine((0.0, 0.0, 0.0), point2: (12.0, 0.0, 0.0), layer: guides, hidden: true);
        final src = saveToTempFile(builder, tmpDir);

        final result = openExisting(src);
        expect(result.warnings, isEmpty);
        final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();

        expect(rebuilt.root.constructionPoints[0].hidden, isTrue);
        expect(rebuilt.root.constructionPoints[0].layer, '');
        expect(rebuilt.root.constructionLines[0].hidden, isTrue);
        expect(rebuilt.root.constructionLines[0].layer, 'Guides');

        final defn = rebuilt.definitions.values.firstWhere((d) => d.name == 'NestedGuides');
        expect(defn.constructionPoints[0].layer, 'Guides');
        expect(defn.constructionPoints[0].hidden, isTrue);
        expect(defn.constructionLines[0].layer, 'Guides');
        expect(defn.constructionLines[0].hidden, isFalse);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });
  });

  group('RealWorldFixtures', () {
    // Round-trip real, non-writer-authored files - the true stress test
    // for this module, since every other test above only exercises
    // content this project's own writer already produces (a much
    // narrower subset of what real SketchUp files contain).
    for (final fixtureName in ['capilla_quiroz_v17.skp', 'gondola_v20.skp']) {
      test('$fixtureName round-trips without crashing', () {
        final path = '$fixturesDir/$fixtureName';
        if (!File(path).existsSync()) {
          markTestSkipped('fixture $fixtureName not present');
          return;
        }
        final result = openExisting(path);
        final data = result.builder.toBytes();
        // self-parses without throwing - the authoritative "is this
        // structurally valid" check for a file this large/real.
        SkpFile.fromBuffer(data).parse();
      }, timeout: const Timeout.factor(4));
    }

    test('capilla_quiroz_v17.skp preserves almost all geometry', () {
      final path = '$fixturesDir/capilla_quiroz_v17.skp';
      if (!File(path).existsSync()) {
        markTestSkipped('fixture not present');
        return;
      }
      final orig = SkpFile.open(path).parse();
      final result = openExisting(path);
      final rebuilt = SkpFile.fromBuffer(result.builder.toBytes()).parse();

      final origTotal = orig.definitions.values.fold(0, (a, d) => a + d.faces.length) + orig.root.faces.length;
      final rebuiltTotal =
          rebuilt.definitions.values.fold(0, (a, d) => a + d.faces.length) + rebuilt.root.faces.length;
      // At most a handful of faces (e.g. a degenerate UV correspondence)
      // are expected to be skipped, never a large fraction - a big drop
      // would indicate silent corruption, not a legitimately-scoped gap.
      expect(rebuiltTotal, greaterThanOrEqualTo(origTotal - 5));
      expect(rebuilt.root.instances.length, orig.root.instances.length);
      expect(rebuilt.definitions.length, orig.definitions.length);
    }, timeout: const Timeout.factor(4));

    test('preserves texture filenames (including empty) and embeds no temp folder', () {
      bool containsBytes(Uint8List haystack, List<int> needle) {
        if (needle.isEmpty || haystack.length < needle.length) return false;
        for (var i = 0; i <= haystack.length - needle.length; i++) {
          var ok = true;
          for (var j = 0; j < needle.length; j++) {
            if (haystack[i + j] != needle[j]) {
              ok = false;
              break;
            }
          }
          if (ok) return true;
        }
        return false;
      }

      final tempRoot = Directory.systemTemp.path.replaceAll(RegExp(r'[/\\]+$'), '');
      final asciiNeedle = tempRoot.codeUnits;
      final utf16Needle = <int>[
        for (final unit in tempRoot.codeUnits) ...[unit & 0xff, (unit >> 8) & 0xff],
      ];

      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_667_');
      try {
        final pngPath = '${tmpDir.path}/staged.png';
        File(pngPath).writeAsBytesSync([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 1, 2, 3, 4]);

        final defBuilder = create();
        final defMat = defBuilder.addTextureMaterial('DefaultMat', pngPath);
        defBuilder.addFace(square, material: defMat);
        final defModel = SkpFile.fromBuffer(defBuilder.toBytes()).parse();
        expect(defModel.materials.single.texture!.filename, 'staged.png');

        final srcBuilder = create();
        final m1 = srcBuilder.addTextureMaterial(
          'Concrete',
          pngPath,
          filename: 'Polished Concrete Old.jpg',
        );
        final m2 = srcBuilder.addTextureMaterial('Nameless', pngPath, filename: '');
        srcBuilder.addImage(pngPath, 20.0, 10.0, filename: 'Poster.png');
        srcBuilder.addFace(square, material: m1);
        srcBuilder.addFace(
          [(200.0, 0.0, 0.0), (300.0, 0.0, 0.0), (300.0, 100.0, 0.0), (200.0, 100.0, 0.0)],
          material: m2,
        );
        final srcPath = saveToTempFile(srcBuilder, tmpDir);
        final orig = SkpFile.open(srcPath).parse();
        expect(
          orig.materials.firstWhere((m) => m.name == '__openskp_image_2').texture!.filename,
          'Poster.png',
        );
        expect(
          orig.materials.firstWhere((m) => m.name == 'Nameless').texture!.filename,
          'Nameless.png',
        );

        final edited = openExisting(srcPath);
        final savedBytes = edited.builder.toBytes();
        expect(containsBytes(savedBytes, asciiNeedle), isFalse);
        expect(containsBytes(savedBytes, utf16Needle), isFalse);
        final rebuilt = SkpFile.fromBuffer(savedBytes).parse();
        expect(
          {for (final m in rebuilt.materials) m.name: m.texture!.filename},
          {for (final m in orig.materials) m.name: m.texture!.filename},
        );
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('openExisting preserves the opened file defaults rather than OpenSKP defaults', () {
      // 1. Real classic v17 fixture preserves its own face colours, Layer0 colour,
      // camera, geo-location, fonts, and style instead of OpenSKP's blank defaults.
      final capPath = '$fixturesDir/capilla_quiroz_v17.skp';
      final capRaw = File(capPath).readAsBytesSync();
      final capOrig = SkpFile.fromBuffer(capRaw).parse();
      final capOrigDef = extractClassicDefaults(capRaw, capOrig);

      final capEdited = openExisting(capPath);
      final capOut = capEdited.builder.toBytes();
      final capRebuilt = SkpFile.fromBuffer(capOut).parse();
      final capRebuiltDef = extractClassicDefaults(capOut, capRebuilt);

      expect(capRebuilt.faceFrontColor, capOrig.faceFrontColor);
      expect(capRebuilt.faceBackColor, capOrig.faceBackColor);
      expect(capRebuiltDef.layer0Color, capOrigDef.layer0Color);
      expect(capRebuiltDef.city, capOrigDef.city);
      expect(capRebuiltDef.country, capOrigDef.country);
      expect(capRebuiltDef.latitude, closeTo(capOrigDef.latitude, 1e-6));
      expect(capRebuiltDef.longitude, closeTo(capOrigDef.longitude, 1e-6));
      expect(capRebuiltDef.savedStyleName, capOrigDef.savedStyleName);
      expect(capRebuiltDef.dimFontName, capOrigDef.dimFontName);
      expect(capRebuiltDef.textFontName, capOrigDef.textFontName);
      expect(capRebuiltDef.cameraEye.$1, closeTo(capOrigDef.cameraEye.$1, 1e-6));
      expect(capRebuiltDef.cameraEye.$2, closeTo(capOrigDef.cameraEye.$2, 1e-6));
      expect(capRebuiltDef.cameraEye.$3, closeTo(capOrigDef.cameraEye.$3, 1e-6));
      expect(capRebuiltDef.cameraPerspective, capOrigDef.cameraPerspective);

      // 2. Synthetic classic file with custom non-OpenSKP defaults keeps them on reopen.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_defaults_');
      try {
        final custom = ClassicDefaults()
          ..city = 'Zurich'
          ..country = 'Switzerland'
          ..latitude = 47.3769
          ..longitude = 8.5417
          ..tzOffset = 1.0
          ..shadowTime = 1700000000
          ..cameraEye = (42.0, -84.0, 63.0)
          ..cameraTarget = (1.0, 2.0, 3.0)
          ..cameraPerspective = false
          ..cameraOrthoHeight = 88.0
          ..layer0Color = (33, 66, 99, 255)
          ..dimFontName = 'Courier New'
          ..dimFontPointSize = 14
          ..textFontName = 'Georgia'
          ..textFontPointSize = 11
          ..savedStyleName = 'Custom Blueprint'
          ..savedStyleDescription = 'Preserved across openExisting.'
          ..workingStyleName = 'Custom Blueprint'
          ..workingStyleDescription = 'Preserved across openExisting.';
        final frontAbgr = packAbgr(210, 220, 230, 255).toDouble();
        final backAbgr = packAbgr(40, 50, 60, 255).toDouble();
        custom.savedStyleItems[2002] = frontAbgr;
        custom.workingStyleItems[2002] = frontAbgr;
        custom.savedStyleItems[2003] = backAbgr;
        custom.workingStyleItems[2003] = backAbgr;

        final customBuilder = SkpBuilder(buildBlankV17(custom))..addFace(square);
        final srcPath = saveToTempFile(customBuilder, tmpDir, 'custom.skp');
        final reopened = openExisting(srcPath);
        final outBytes = reopened.builder.toBytes();
        final outModel = SkpFile.fromBuffer(outBytes).parse();
        final outDef = extractClassicDefaults(outBytes, outModel);

        expect(outModel.faceFrontColor, (210, 220, 230));
        expect(outModel.faceBackColor, (40, 50, 60));
        expect(outDef.layer0Color, (33, 66, 99, 255));
        expect(outDef.city, 'Zurich');
        expect(outDef.country, 'Switzerland');
        expect(outDef.latitude, closeTo(47.3769, 1e-6));
        expect(outDef.longitude, closeTo(8.5417, 1e-6));
        expect(outDef.tzOffset, closeTo(1.0, 1e-6));
        expect(outDef.shadowTime, 1700000000);
        expect(outDef.dimFontName, 'Courier New');
        expect(outDef.dimFontPointSize, 14);
        expect(outDef.textFontName, 'Georgia');
        expect(outDef.textFontPointSize, 11);
        expect(outDef.savedStyleName, 'Custom Blueprint');
        expect(outDef.savedStyleDescription, 'Preserved across openExisting.');
        expect(outDef.cameraPerspective, isFalse);
        expect(outDef.cameraOrthoHeight, closeTo(88.0, 1e-6));
        expect(outDef.cameraEye, (42.0, -84.0, 63.0));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });

    test('preserves pre-2020 derived units, SU3-SU8 settings, DisplayShadows, GeoReference, and TIFF textures', () {
      // 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
      final capOut = openExisting('$fixturesDir/capilla_quiroz_v17.skp').builder.toBytes();
      final capModel = SkpFile.fromBuffer(capOut).parse();
      final capDef = extractClassicDefaults(capOut, capModel);
      expect(capDef.lengthUnit, 4);
      expect(capDef.areaUnit, 4);
      expect(capDef.volumeUnit, 4);
      expect(capDef.areaPrecision, 2);
      expect(capDef.volumePrecision, 2);
      expect(capDef.displayShadows, isTrue);

      // 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and CRenderingOptions.
      final v3Out = openExisting('$fixturesDir/legacy_v3_synthetic.skp').builder.toBytes();
      final v3Model = SkpFile.fromBuffer(v3Out).parse();
      final v3Def = extractClassicDefaults(v3Out, v3Model);
      expect(v3Def.cameraEye.$1, closeTo(100.0, 1e-6));
      expect(v3Def.cameraEye.$2, closeTo(-100.0, 1e-6));
      expect(v3Def.cameraEye.$3, closeTo(100.0, 1e-6));
      expect(v3Def.cameraPerspective, isFalse);
      expect(v3Def.savedStyleName, 'Style');
      expect(v3Def.savedStyleDescription, '');
      expect(v3Def.city, 'Boulder (CO)');
      expect(v3Def.country, 'USA');
      expect(v3Def.shadowTime, 1782048600);
      expect(v3Def.savedStyleItems[1009], closeTo(4.0, 1e-6));
      expect(v3Def.savedStyleItems[1011], closeTo(5.0, 1e-6));
      expect(v3Def.lengthFormat, 1);
      expect(v3Def.lengthPrecision, 4);
      expect(v3Def.areaPrecision, 2);
      expect(v3Def.volumePrecision, 2);

      // 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
      for (final fname in ['color_by_tag_v4.skp', 'color_by_tag_v6.skp']) {
        final oldOut = openExisting('$fixturesDir/$fname').builder.toBytes();
        final oldModel = SkpFile.fromBuffer(oldOut).parse();
        final oldDef = extractClassicDefaults(oldOut, oldModel);
        expect(oldModel.colorByTag, isTrue);
        expect(oldDef.savedStyleName, 'Style');
        expect(oldDef.savedStyleDescription, '');
        expect(oldDef.lengthFormat, 1);
        expect(oldDef.lengthPrecision, 4);
        expect(oldDef.areaPrecision, 2);
        expect(oldDef.volumePrecision, 2);
        expect(oldDef.transitionTime, closeTo(1.5, 1e-6));
        expect(oldDef.loopSlideshow, isTrue);
        expect(oldDef.slideTime, closeTo(1.0, 1e-6));
        expect(oldDef.savedStyleItems[1009], closeTo(4.0, 1e-6));
        expect(oldDef.savedStyleItems[1011], closeTo(5.0, 1e-6));
      }

      // 2c, 3, 4 & 5. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32),
      // non-style CRenderingOptions, GeoReference dictionary, and TIFF textures.
      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_classic_559_');
      try {
        final savedFront = packAbgr(212, 188, 140, 255).toDouble();
        final workFront = packAbgr(195, 175, 130, 255).toDouble();
        final savedBg = packAbgr(235, 240, 245, 255).toDouble();
        final su8Defaults = ClassicDefaults()
          ..savedStyleName = 'SU8 Architectural'
          ..savedStyleDescription = 'SketchUp 8 style with kind=5 colours.'
          ..workingStyleName = 'SU8 Working'
          ..workingStyleDescription = 'Modified SU8 working style.'
          ..displayShadows = true
          ..displayFog = true
          ..fogColor = (180, 190, 200, 255)
          ..fogUseBkColor = false
          ..fogStartDist = 25.0
          ..fogEndDist = 250.0
          ..inactiveFade = 0.4
          ..instanceFade = 0.6
          ..inactiveHidden = true
          ..displayDims = false
          ..showViewName = false
          ..geoReferenceEntries = [
            ('Latitude', 0x06, 37.7749),
            ('LocationSource', 0x0A, 'Google Earth'),
            ('Longitude', 0x06, -122.4194),
            ('UsesGeoReferencing', 0x07, true),
          ];
        su8Defaults.savedStyleItems[1002] = 1.0;
        su8Defaults.savedStyleItems[2001] = 2.0;
        su8Defaults.savedStyleItems[2002] = savedFront;
        su8Defaults.savedStyleItems[4000] = savedBg;
        su8Defaults.workingStyleItems[1002] = 1.0;
        su8Defaults.workingStyleItems[2001] = 2.0;
        su8Defaults.workingStyleItems[2002] = workFront;
        su8Defaults.workingStyleItems[4000] = savedBg;

        final su8Builder = SkpBuilder(buildBlankV17(su8Defaults))..addFace(square);
        final rawSu8 = Uint8List.fromList(su8Builder.toBytes());
        final dvSu8 = ByteData.sublistView(rawSu8);
        const marker = [0xFF, 0xFE, 0xFF, 0x00, 0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF];
        const colorPids = {1014, 2002, 2003, 4000, 4001, 4003, 7000, 7001, 7002, 7003, 7004, 7005};
        var sPos = 0;
        var patched = 0;
        while (sPos + marker.length <= rawSu8.length) {
          var idx = -1;
          for (var i = sPos; i + marker.length <= rawSu8.length; i++) {
            var ok = true;
            for (var j = 0; j < marker.length; j++) {
              if (rawSu8[i + j] != marker[j]) {
                ok = false;
                break;
              }
            }
            if (ok) {
              idx = i;
              break;
            }
          }
          if (idx < 0) break;
          rawSu8[idx + 4] = 1; // fmt_ver = 1 (SketchUp 8)
          var p = idx + 8;
          for (var s = 0; s < 2; s++) {
            p += 4 + rawSu8[p + 3] * 2;
          }
          final cnt = dvSu8.getUint32(p, Endian.little);
          p += 4;
          for (var k = 0; k < cnt; k++) {
            final pid = dvSu8.getUint32(p, Endian.little);
            final valid = dvSu8.getUint32(p + 4, Endian.little);
            p += 8;
            if (valid == 0) continue;
            final kind = dvSu8.getUint32(p, Endian.little);
            if (colorPids.contains(pid) && kind == 4) {
              dvSu8.setUint32(p, 5, Endian.little);
            } else if ((pid == 1002 || pid == 2001) && kind == 4) {
              dvSu8.setUint32(p, 3, Endian.little);
            }
            p += 4 + (kind == 1 ? 1 : (kind == 7 ? 8 : 4));
          }
          patched++;
          sPos = p;
        }
        expect(patched, 2);

        final su8Path = '${tmpDir.path}/su8.skp';
        File(su8Path).writeAsBytesSync(rawSu8);
        final su8ReOut = openExisting(su8Path).builder.toBytes();
        final su8Model = SkpFile.fromBuffer(su8ReOut).parse();
        final su8Def = extractClassicDefaults(su8ReOut, su8Model);
        expect(su8Def.savedStyleName, 'SU8 Architectural');
        expect(su8Def.workingStyleName, 'SU8 Working');
        expect(su8Def.savedStyleItems[2002], savedFront);
        expect(su8Def.workingStyleItems[2002], workFront);
        expect(su8Def.savedStyleItems[4000], savedBg);
        expect(su8Model.faceFrontColor, (195, 175, 130));
        expect(su8Def.displayShadows, isTrue);
        expect(su8Def.displayFog, isTrue);
        expect(su8Def.fogColor, (180, 190, 200, 255));
        expect(su8Def.fogUseBkColor, isFalse);
        expect(su8Def.fogStartDist, closeTo(25.0, 1e-6));
        expect(su8Def.fogEndDist, closeTo(250.0, 1e-6));
        expect(su8Def.inactiveFade, closeTo(0.4, 1e-6));
        expect(su8Def.instanceFade, closeTo(0.6, 1e-6));
        expect(su8Def.inactiveHidden, isTrue);
        expect(su8Def.displayDims, isFalse);
        expect(su8Def.showViewName, isFalse);
        final geoMap = {for (final e in su8Def.geoReferenceEntries) e.$1: e.$3};
        expect(geoMap['UsesGeoReferencing'], isTrue);
        expect(geoMap['LocationSource'], 'Google Earth');
        expect(geoMap['Latitude'] as double, closeTo(37.7749, 1e-6));

        final tifPath = '$fixturesDir/texture_tiff_2017.skp';
        final tifOrig = SkpFile.open(tifPath).parse();
        final tifRebuilt = SkpFile.fromBuffer(openExisting(tifPath).builder.toBytes()).parse();
        expect(tifRebuilt.materials, hasLength(1));
        expect(tifRebuilt.materials[0].name, 'Tex_TIF');
        expect(tifRebuilt.materials[0].texture!.filename, 'C:/tx/tex.tif');
        expect(tifRebuilt.materials[0].texture!.data, tifOrig.materials[0].texture!.data);
        expect(tifRebuilt.materials[0].texture!.width, closeTo(100.0, 1e-6));
        expect(tifRebuilt.materials[0].texture!.height, closeTo(100.0, 1e-6));

        final leTif = '${tmpDir.path}/le.tif';
        final beTif = '${tmpDir.path}/be.tif';
        File(leTif).writeAsBytesSync([0x49, 0x49, 0x2A, 0x00, 8, 0, 0, 0, 0, 0, 0, 0]);
        File(beTif).writeAsBytesSync([0x4D, 0x4D, 0x00, 0x2A, 0, 0, 0, 8, 0, 0, 0, 0]);
        final tb = create();
        final mLe = tb.addTextureMaterial('TiffLE', leTif, filename: '');
        final mBe = tb.addTextureMaterial('TiffBE', beTif, filename: 'custom_be.tiff');
        tb.addFace(square, material: mLe);
        tb.addFace([(200.0, 0.0, 0.0), (300.0, 0.0, 0.0), (300.0, 100.0, 0.0)], material: mBe);
        final tbParsed = SkpFile.fromBuffer(tb.toBytes()).parse();
        final leTex = tbParsed.materials.firstWhere((m) => m.name == 'TiffLE').texture!;
        final beTex = tbParsed.materials.firstWhere((m) => m.name == 'TiffBE').texture!;
        expect(leTex.filename, 'TiffLE.tif');
        expect(leTex.data!.sublist(0, 4), [0x49, 0x49, 0x2A, 0x00]);
        expect(beTex.filename, 'custom_be.tiff');
        expect(beTex.data!.sublist(0, 4), [0x4D, 0x4D, 0x00, 0x2A]);
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    }, timeout: const Timeout.factor(4));

    test('preserves all model and entity attribute dictionaries and all 13 typed values across openExisting', () {
      const allThirteenEntries = <(String, Object)>[
        ('k_null', AttrNull()),
        ('k_byte', AttrByte(200)),
        ('k_short', AttrShort(-1234)),
        ('k_int32', AttrInt32(-100000)),
        ('k_float', AttrFloat(1.25)),
        ('k_double', AttrDouble(25.0)),
        ('k_bool_t', AttrBool(true)),
        ('k_bool_f', AttrBool(false)),
        ('k_color', AttrColor(12, 34, 56, 200)),
        ('k_time', AttrTimestamp(1700000123)),
        ('k_str', AttrString('hello world')),
        ('k_str_empty', AttrString('')),
        ('k_len', AttrLength(42.5)),
        ('k_pt', AttrPoint3d(1.5, -2.5, 3.5)),
        ('k_vec', AttrVector3d(0.0, 0.0, 1.0)),
        (
          'k_arr',
          AttrArray([
            AttrNull(),
            AttrByte(7),
            AttrShort(-9),
            AttrInt32(42),
            AttrFloat(0.5),
            AttrDouble(3.0),
            AttrBool(true),
            AttrColor(1, 2, 3, 4),
            AttrTimestamp(99),
            AttrString('nested'),
            AttrLength(12.0),
            AttrPoint3d(4.0, 5.0, 6.0),
            AttrVector3d(1.0, 0.0, 0.0),
            AttrArray([AttrString('inner'), AttrArray([])]),
          ]),
        ),
      ];

      final tmpDir = Directory.systemTemp.createTempSync('openskp_edit_attrs_559_');
      try {
        final pngPath = '${tmpDir.path}/synth_tex.png';
        File(pngPath).writeAsBytesSync([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 1, 2, 3, 4]);

        final customDefaults = ClassicDefaults()
          ..modelAttributeDicts = [
            const TypedAttributeDict('SyntheticSuite', allThirteenEntries),
            const TypedAttributeDict('', [('blank_dict_key', AttrString('kept'))]),
            const TypedAttributeDict('EmptyBag', []),
            const TypedAttributeDict('GeoReference', [
              ('Latitude', AttrDouble(35.0)),
              ('LocationSource', AttrString('SyntheticMap')),
              ('UsesGeoReferencing', AttrBool(true)),
            ]),
          ]
          ..layer0AttributeDicts = [
            const TypedAttributeDict('Layer0Meta', [
              ('builtin_tag', AttrBool(true)),
              ('weight', AttrLength(1.5)),
            ]),
          ];

        final src = SkpBuilder(buildBlankV17(customDefaults));
        final solidMat = src.addMaterial(
          'SynthSolid',
          [80, 120, 160, 255],
          typedAttributeDicts: const [
            TypedAttributeDict('MatDictA', [
              ('roughness', AttrFloat(0.375)),
              ('tint', AttrColor(80, 120, 160, 255)),
            ]),
            TypedAttributeDict('MatEmpty', []),
          ],
        );
        final texMat = src.addTextureMaterial(
          'SynthTex',
          pngPath,
          filename: 'synth_tex.png',
          typedAttributeDicts: const [
            TypedAttributeDict('TexDict', [
              ('uv_scale', AttrLength(18.0)),
              ('repeat', AttrByte(4)),
            ]),
          ],
        );
        final customLayer = src.addLayer(
          'SynthTag',
          color: [220, 90, 40],
          typedAttributeDicts: const [
            TypedAttributeDict('TagDict', [
              ('discipline', AttrString('structural')),
              ('code', AttrShort(301)),
            ]),
          ],
        );

        final compDef = src.addComponentDefinition(
          'SynthWidget',
          (def) {
            def.addFace(
              square,
              material: solidMat,
              typedAttributeDicts: const [
                TypedAttributeDict('DefFaceDict', [
                  ('panel_id', AttrInt32(101)),
                  ('normal_vec', AttrVector3d(0.0, 0.0, 1.0)),
                ]),
              ],
            );
          },
          typedAttributeDicts: const [
            TypedAttributeDict('DefDict', allThirteenEntries),
            TypedAttributeDict('DefSecond', [('rev', AttrByte(2))]),
          ],
        );

        src.addGroup(
          (grp) {
            grp.addFace(square, material: texMat);
          },
          name: 'SynthGroup',
          translation: (150.0, 0.0, 0.0),
          layer: customLayer,
          typedAttributeDicts: const [
            TypedAttributeDict('GroupDict', [
              ('zone', AttrString('north')),
              ('anchor', AttrPoint3d(150.0, 0.0, 0.0)),
              ('locked_flag', AttrBool(false)),
            ]),
          ],
        );

        src.addInstance(
          compDef,
          name: 'SynthInst',
          translation: (300.0, 0.0, 0.0),
          layer: customLayer,
          typedAttributeDicts: const [
            TypedAttributeDict('InstDict', allThirteenEntries),
            TypedAttributeDict('dynamic_attributes', [
              ('_name', AttrString('SynthWidget')),
              ('lenx', AttrLength(25.0)),
            ]),
          ],
        );

        src.addFace(
          [(0.0, 200.0, 0.0), (80.0, 200.0, 0.0), (80.0, 280.0, 0.0), (0.0, 280.0, 0.0)],
          material: solidMat,
          typedAttributeDicts: const [
            TypedAttributeDict('RootFaceDict', allThirteenEntries),
          ],
        );

        final srcPath = saveToTempFile(src, tmpDir, 'attr_owners_src.skp');
        final orig = SkpFile.open(srcPath).parse();
        final reopened = openExisting(srcPath);
        final rebuiltBytes = reopened.builder.toBytes();
        final rebuilt = SkpFile.fromBuffer(rebuiltBytes).parse();

        // 1. Model attribute dictionaries (all 13 typed values + "" name + 0-key EmptyBag + GeoReference)
        expect(rebuilt.typedAttributeDictionaries, orig.typedAttributeDictionaries);
        expect(rebuilt.typedAttributeDictionaries.map((d) => d.name).toList(), [
          'SyntheticSuite',
          '',
          'EmptyBag',
          'GeoReference',
        ]);

        // 2. Layers: Layer0 is not duplicated, and both Layer0 and SynthTag preserve their dictionaries
        expect(rebuilt.layers.where((l) => l.name == 'Layer0'), hasLength(1));
        final rebuiltLayer0 = rebuilt.layers.singleWhere((l) => l.name == 'Layer0');
        final rebuiltTag = rebuilt.layers.singleWhere((l) => l.name == 'SynthTag');
        expect(rebuiltLayer0.typedAttributeDictionaries, customDefaults.layer0AttributeDicts);
        expect(
          rebuiltTag.typedAttributeDictionaries,
          orig.layers.singleWhere((l) => l.name == 'SynthTag').typedAttributeDictionaries,
        );

        // 3. Solid and textured materials preserve their attribute dictionaries
        expect(
          rebuilt.materials.singleWhere((m) => m.name == 'SynthSolid').typedAttributeDictionaries,
          orig.materials.singleWhere((m) => m.name == 'SynthSolid').typedAttributeDictionaries,
        );
        expect(
          rebuilt.materials.singleWhere((m) => m.name == 'SynthTex').typedAttributeDictionaries,
          orig.materials.singleWhere((m) => m.name == 'SynthTex').typedAttributeDictionaries,
        );

        // 4. Component definition and its inner face preserve their attribute dictionaries
        final origComp = orig.definitions.values.singleWhere((d) => d.name == 'SynthWidget');
        final rebuiltComp = rebuilt.definitions.values.singleWhere((d) => d.name == 'SynthWidget');
        expect(rebuiltComp.isGroup, isFalse);
        expect(rebuiltComp.typedAttributeDictionaries, origComp.typedAttributeDictionaries);
        expect(
          rebuiltComp.faces.values.single.typedAttributeDictionaries,
          origComp.faces.values.single.typedAttributeDictionaries,
        );

        // 5. Group remains a true CGroup (isGroup == true on both instance and backing definition)
        final origGrp = orig.root.instances.singleWhere((i) => i.name == 'SynthGroup');
        final rebuiltGrp = rebuilt.root.instances.singleWhere((i) => i.name == 'SynthGroup');
        expect(rebuiltGrp.isGroup, isTrue);
        expect(rebuilt.definitions[rebuiltGrp.refIdx]!.isGroup, isTrue);
        expect(rebuiltGrp.typedAttributeDictionaries, origGrp.typedAttributeDictionaries);

        // 6. Component instance preserves all 13 typed values and dynamic_attributes
        final origInst = orig.root.instances.singleWhere((i) => i.name == 'SynthInst');
        final rebuiltInst = rebuilt.root.instances.singleWhere((i) => i.name == 'SynthInst');
        expect(rebuiltInst.isGroup, isFalse);
        expect(rebuiltInst.typedAttributeDictionaries, origInst.typedAttributeDictionaries);

        // 7. Root face preserves all 13 typed values
        expect(
          rebuilt.root.faces.values.single.typedAttributeDictionaries,
          orig.root.faces.values.single.typedAttributeDictionaries,
        );
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });
  });
}
