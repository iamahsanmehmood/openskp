import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:archive/archive.dart';
import 'package:openskp/openskp.dart';
import 'package:test/test.dart';
import 'package:xml/xml.dart';

int _sceneTriangles(Scene scene) {
  var total = 0;
  for (final prim in scene.glbPrimitives) {
    total += prim.indices.length;
  }
  return total ~/ 3;
}

Scene _emptyScene([Map<String, bool>? layerHidden]) => Scene(
      sceneHierarchy: InstanceNode(name: 'ROOT'),
      meshIndex: <String, MeshMetadata>{},
      glbPrimitives: <GlbPrimitive>[],
      gltfMaterials: <Map<String, dynamic>>[],
      layerHidden: layerHidden,
    );

void main() {
  const textured = 'test/fixtures/instance_textured_paint_2021.skp';
  const notGeolocated = 'test/fixtures/SU_File.skp';

  group('COLLADA (.dae) export', () {
    test('produces well-formed and complete COLLADA 1.4.1', () {
      final scene = SkpFile.open(textured).buildScene();
      final doc = toDae(scene);
      final xml = XmlDocument.parse(doc.xml);
      final root = xml.rootElement;

      expect(root.getAttribute('version'), equals('1.4.1'));
      expect(
        root
            .findElements('asset')
            .first
            .findElements('up_axis')
            .first
            .innerText,
        equals('Z_UP'),
      );
      expect(
        root
            .findElements('asset')
            .first
            .findElements('unit')
            .first
            .getAttribute('meter'),
        equals('1'),
      );

      final written = root.findAllElements('triangles').fold<int>(
          0, (sum, el) => sum + int.parse(el.getAttribute('count')!));
      expect(written, equals(doc.triangleCount));
      expect(doc.triangleCount, equals(_sceneTriangles(scene)));

      for (final geom in root.findAllElements('geometry')) {
        final count = int.parse(
          geom.findAllElements('accessor').first.getAttribute('count')!,
        );
        final indices = geom
            .findAllElements('p')
            .first
            .innerText
            .trim()
            .split(RegExp(r'\s+'))
            .map(int.parse)
            .toList();
        expect(indices, isNotEmpty);
        expect(indices.reduce(math.max), lessThan(count));
      }

      final referenced = root
          .findAllElements('image')
          .map((img) => img.findElements('init_from').first.innerText)
          .toSet();
      expect(referenced, equals(doc.textures.keys.toSet()));
      expect(referenced, isNotEmpty);
      for (final data in doc.textures.values) {
        final isPng = data.length >= 4 &&
            data[0] == 0x89 &&
            data[1] == 0x50 &&
            data[2] == 0x4E &&
            data[3] == 0x47;
        final isJpeg = data.length >= 3 &&
            data[0] == 0xFF &&
            data[1] == 0xD8 &&
            data[2] == 0xFF;
        expect(isPng || isJpeg, isTrue);
      }
    });

    test('converts glTF Y-up to COLLADA Z-up', () {
      final scene = SkpFile.open(textured).buildScene();
      final doc = toDae(scene);
      final ys = <double>[];
      final zs = <double>[];
      for (final p in scene.glbPrimitives) {
        for (var i = 1; i < p.positions.length; i += 3) {
          ys.add(p.positions[i]);
        }
        for (var i = 2; i < p.positions.length; i += 3) {
          zs.add(p.positions[i]);
        }
      }
      expect(doc.bounds, isNotNull);
      final (lo, hi) = doc.bounds!;
      expect(lo.$3, closeTo(ys.reduce(math.min), 1e-5));
      expect(hi.$3, closeTo(ys.reduce(math.max), 1e-5));
      expect(lo.$2, closeTo(-zs.reduce(math.max), 1e-5));
      expect(hi.$2, closeTo(-zs.reduce(math.min), 1e-5));
    });

    test('supports include filter and writes textures on exportDae', () {
      final scene = SkpFile.open(textured).buildScene();
      final first = scene.glbPrimitives.first.geomName;
      final tmp = Directory.systemTemp.createTempSync('openskp_dae_');
      try {
        final outPath = '${tmp.path}/out/model.dae';
        final doc = exportDae(
          scene,
          outPath,
          include: (prim, _) => prim.geomName != first,
        );
        expect(
          doc.triangleCount,
          equals(
            _sceneTriangles(scene) -
                scene.glbPrimitives.first.indices.length ~/ 3,
          ),
        );
        expect(File(outPath).readAsStringSync(), equals(doc.xml));
        for (final rel in doc.textures.keys) {
          expect(File('${tmp.path}/out/$rel').existsSync(), isTrue);
        }
      } finally {
        tmp.deleteSync(recursive: true);
      }
    });

    test('escapes XML attributes, sanitizes NCNames, and omits empty libraries',
        () {
      expect(
        daeXmlAttr('a<b>&"c"\n\x01'),
        equals('a&lt;b&gt;&amp;&quot;c&quot;&#10;'),
      );
      expect(daeNcName('[0037_SandyBrown]'), equals('_0037_SandyBrown_'));
      expect(daeNcName('01 Wall\x01'), equals('_01_Wall'));
      expect(daeNcName('SketchUp model'), equals('SketchUp_model'));

      final untextured = SkpFile.open(notGeolocated).buildScene();
      final uRoot = XmlDocument.parse(toDae(untextured).xml).rootElement;
      expect(
        uRoot
            .findElements('asset')
            .first
            .findElements('created')
            .first
            .innerText,
        equals('1970-01-01T00:00:00Z'),
      );
      expect(
        uRoot
            .findElements('asset')
            .first
            .findElements('modified')
            .first
            .innerText,
        equals('1970-01-01T00:00:00Z'),
      );
      expect(uRoot.findElements('library_images'), isEmpty);

      final emptyDoc = toDae(_emptyScene());
      final emptyRoot = XmlDocument.parse(emptyDoc.xml).rootElement;
      expect(emptyDoc.triangleCount, equals(0));
      expect(emptyDoc.bounds, isNull);
      expect(emptyRoot.findElements('library_geometries'), isEmpty);
      expect(emptyRoot.findElements('scene'), isEmpty);
    });
  });

  group('Geo-location and Google Earth (.kmz) export', () {
    test('requires UsesGeoReferencing rather than template default', () {
      final model = SkpFile.open(notGeolocated).parse();
      expect(
          model.attributeDictionaries['GeoReference']?['Latitude'], isNotNull);
      expect(locationFromModel(model), isNull);
    });

    for (final flag in <Object>[true, 1, 'true', '1']) {
      test('computes heading from GeoReferenceNorthAngle ($flag)', () {
        final loc = locationFromAttributes(<String, Map<String, Object?>>{
          'GeoReference': <String, Object?>{
            'UsesGeoReferencing': flag,
            'Latitude': 39.62,
            'Longitude': 118.17,
            'GeoReferenceNorthAngle': 359.25,
          },
        });
        expect(loc, isNotNull);
        expect(loc!.latitude, closeTo(39.62, 1e-6));
        expect(loc.longitude, closeTo(118.17, 1e-6));
        expect(loc.heading, closeTo(0.75, 1e-6));
      });
    }

    test('validates GeoLocation ranges', () {
      expect(() => GeoLocation(91.0, 0.0), throwsRangeError);
      expect(() => GeoLocation(0.0, 181.0), throwsRangeError);
    });

    test('skips location ground and hidden tags in defaultKmzInclude', () {
      final scene = _emptyScene(<String, bool>{
        'Layer0': false,
        'Hidden tag': true,
      });
      final include = defaultKmzInclude(scene);
      final dummy = GlbPrimitive(
        positions: const <double>[],
        normals: const <double>[],
        uvs: const <double>[],
        indices: const <int>[],
        materialIndex: 0,
        geomName: 'g',
      );
      expect(include(dummy, MeshMetadata(layer: 'Layer0')), isTrue);
      expect(include(dummy, null), isTrue);
      for (final layer in const <String>[
        'Location Terrain',
        'Location Snapshot',
        'Google Earth Terrain',
        'Google Earth Snapshot',
        'Hidden tag',
      ]) {
        expect(include(dummy, MeshMetadata(layer: layer)), isFalse);
      }
    });

    test('throws when exporting KMZ without a geo-location', () {
      expect(
        () => toKmzBytes(SkpFile.open(notGeolocated)),
        throwsA(
          isA<ArgumentError>().having(
            (e) => e.toString(),
            'message',
            contains('not geo-located'),
          ),
        ),
      );
    });

    test('writes a KMZ archive with doc.kml first, model.dae, and all textures',
        () {
      final location = GeoLocation(39.6243, 118.1117, 0.75);
      final tmp = Directory.systemTemp.createTempSync('openskp_kmz_');
      try {
        final outPath = '${tmp.path}/model.kmz';
        exportKmz(SkpFile.open(textured), outPath, location: location);

        final zip = ZipDecoder().decodeBytes(File(outPath).readAsBytesSync());
        final names = zip.files.map((f) => f.name).toList();
        expect(names.first, equals('doc.kml'));

        final kmlBytes = zip.findFile('doc.kml')!.content;
        final kml = XmlDocument.parse(utf8.decode(kmlBytes));
        final model = kml.findAllElements('Model').first;
        expect(
          model.findElements('Link').first.findElements('href').first.innerText,
          equals('models/model.dae'),
        );
        expect(
          model.findElements('altitudeMode').first.innerText,
          equals('relativeToGround'),
        );
        expect(
          double.parse(
            model
                .findElements('Location')
                .first
                .findElements('latitude')
                .first
                .innerText,
          ),
          closeTo(39.6243, 1e-6),
        );
        expect(
          double.parse(
            model
                .findElements('Location')
                .first
                .findElements('longitude')
                .first
                .innerText,
          ),
          closeTo(118.1117, 1e-6),
        );
        expect(
          double.parse(
            model
                .findElements('Orientation')
                .first
                .findElements('heading')
                .first
                .innerText,
          ),
          closeTo(0.75, 1e-6),
        );

        final daeBytes = zip.findFile('models/model.dae')!.content;
        final collada = XmlDocument.parse(utf8.decode(daeBytes));
        for (final img in collada.findAllElements('image')) {
          final rel = img.findElements('init_from').first.innerText;
          expect(names, contains('models/$rel'));
        }
      } finally {
        tmp.deleteSync(recursive: true);
      }
    });

    test('rejects unknown altitudeMode', () {
      expect(
        () => toKml(
          'x',
          GeoLocation(0, 0),
          'models/model.dae',
          altitudeMode: 'onTheMoon',
        ),
        throwsArgumentError,
      );
    });
  });
}
