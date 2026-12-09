import 'dart:io';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

String _pythonFixture(String name) =>
    '${Directory.current.path}/../python/tests/fixtures/$name';

void main() {
  group('Classic CMaterial colour alpha without opacity flag (#837)', () {
    final path = _pythonFixture('material_color_alpha_without_opacity_flag.skp');

    test('parse ignores CMaterial 4th RGBA byte and follows use_opacity', () {
      final model = SkpFile.open(path).parse();
      final byName = {for (final m in model.materials) m.name: m};

      final alphaNoFlag = byName['AlphaNoFlag']!;
      expect(alphaNoFlag.color, (170, 205, 225, 255));
      expect(alphaNoFlag.transparency, closeTo(1.0, 1e-9));

      final alphaFlagOffWithTrans = byName['AlphaFlagOffWithTrans']!;
      expect(alphaFlagOffWithTrans.color, (220, 140, 80, 255));
      expect(alphaFlagOffWithTrans.transparency, closeTo(1.0, 1e-9));

      final alphaWithFlag = byName['AlphaWithFlag']!;
      expect(alphaWithFlag.color, (60, 160, 120, 255));
      expect(alphaWithFlag.transparency, closeTo(0.5, 1e-9));

      final normal = byName['NormalTranslucent']!;
      expect(normal.color, (40, 80, 200, 255));
      expect(normal.transparency, closeTo(0.4, 1e-9));
    });

    test('flat and instanced scenes match SketchUp opacity and alphaMode', () {
      final skp = SkpFile.open(path);
      final scenes = [skp.buildScene().gltfMaterials, skp.buildInstancedScene().gltfMaterials];
      for (final mats in scenes) {
        final byName = <String, Map<String, dynamic>>{};
        for (final m in mats) {
          final name = m['name'] as String?;
          if (name != null && name.isNotEmpty) {
            byName[name] = m;
          }
        }

        for (final opaqueName in ['AlphaNoFlag', 'AlphaFlagOffWithTrans']) {
          final mat = byName[opaqueName]!;
          final pbr = mat['pbrMetallicRoughness'] as Map<String, dynamic>;
          final bcf = pbr['baseColorFactor'] as List;
          expect(bcf[3], closeTo(1.0, 1e-9));
          expect(mat.containsKey('alphaMode'), isFalse);
        }

        final alphaWithFlag = byName['AlphaWithFlag']!;
        final bcfWithFlag = (alphaWithFlag['pbrMetallicRoughness']
            as Map<String, dynamic>)['baseColorFactor'] as List;
        expect(bcfWithFlag[3], closeTo(0.5, 1e-9));
        expect(alphaWithFlag['alphaMode'], 'BLEND');

        final normal = byName['NormalTranslucent']!;
        final bcfNormal = (normal['pbrMetallicRoughness']
            as Map<String, dynamic>)['baseColorFactor'] as List;
        expect(bcfNormal[3], closeTo(0.4, 1e-9));
        expect(normal['alphaMode'], 'BLEND');
      }
    });
  });
}
