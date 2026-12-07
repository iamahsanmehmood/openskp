import 'dart:convert';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

final Uint8List _expectedAlbedoPng = Uint8List.fromList(<int>[
  137,
  80,
  78,
  71,
  13,
  10,
  26,
  10,
  0,
  0,
  0,
  13,
  73,
  72,
  68,
  82,
  0,
  0,
  0,
  4,
  0,
  0,
  0,
  2,
  8,
  6,
  0,
  0,
  0,
  127,
  168,
  125,
  99,
  0,
  0,
  0,
  43,
  73,
  68,
  65,
  84,
  120,
  156,
  99,
  188,
  20,
  239,
  248,
  255,
  227,
  183,
  223,
  12,
  31,
  127,
  254,
  102,
  208,
  144,
  22,
  100,
  96,
  186,
  251,
  242,
  51,
  3,
  23,
  59,
  11,
  131,
  178,
  24,
  47,
  195,
  131,
  151,
  159,
  24,
  0,
  29,
  184,
  14,
  95,
  70,
  184,
  40,
  1,
  0,
  0,
  0,
  0,
  73,
  69,
  78,
  68,
  174,
  66,
  96,
  130,
]);

Uint8List _syntheticVff(List<(String, List<int>)> entries) {
  final archive = Archive()
    ..addFile(ArchiveFile.noCompress('model.dat', 0, Uint8List(0)));
  for (final (name, data) in entries) {
    archive.addFile(ArchiveFile.noCompress(name, data.length, data));
  }
  final zipBytes = Uint8List.fromList(ZipEncoder().encode(archive));
  final out = Uint8List(32 + zipBytes.length);
  out[0] = 0xFF;
  out[1] = 0xFE;
  out[2] = 0xFF;
  out[3] = 0x0E;
  out.setRange(32, out.length, zipBytes);
  return out;
}

void main() {
  group('2021+ VFF texture image lookup (#285)', () {
    test('resolves writer PBR shared-image fixture to colour image', () {
      final skp =
          SkpFile.open('test/fixtures/writer_pbr_shared_image_2025.skp');
      final model = skp.parse();
      final byName = <String, Material>{
        for (final m in model.materials) m.name: m,
      };

      expect(byName['StoneBase']!.texture!.data, equals(_expectedAlbedoPng));
      expect(
        byName['StonePolishedPbr']!.texture!.data,
        equals(_expectedAlbedoPng),
      );

      final scene = skp.buildScene();
      final sceneTex = <String, List<int>>{};
      for (final gmat in scene.gltfMaterials) {
        final pbr = gmat['pbrMetallicRoughness'] as Map<String, Object?>;
        final bct = pbr['baseColorTexture'] as Map<String, Object?>?;
        if (bct != null) {
          sceneTex[gmat['name'] as String] =
              scene.textures[bct['index'] as int].data;
        }
      }
      expect(sceneTex['StoneBase'], equals(_expectedAlbedoPng));
      expect(sceneTex['StonePolishedPbr'], equals(_expectedAlbedoPng));
    });

    test(
      'prefers <mat:images><mat:image path> over siblings and excludes <mat:pbrMR> and thumbnail.*',
      () {
        final sameColor = utf8.encode('same_folder_color');
        final sharedColor = utf8.encode('other_folder_color');
        final typoColor = utf8.encode('typo_sibling_color');
        final wrongBytes = utf8.encode('wrong_pbr_or_thumb');

        final sameXml = utf8.encode('''<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="SameDotSlash" type="1" colorRed="10" colorGreen="20" colorBlue="30" hasTexture="1">
    <mat:texture textureFilename="orig.png" xScale="10" yScale="10">
      <mat:images><mat:image id="1" path="./actual.png" file_name="actual.png"/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>''');

        final otherXml = utf8.encode('''<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OtherShared" type="1" colorRed="40" colorGreen="50" colorBlue="60" hasTexture="1">
    <mat:texture textureFilename="shared.png" xScale="12" yScale="12">
      <mat:images><mat:image id="1" path="materials/SourceMat/SourceMat.png" file_name="SourceMat.png"/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>''');

        final fallbackXml =
            utf8.encode('''<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="FallbackSkipsPbr" type="1" colorRed="80" colorGreen="90" colorBlue="100" hasTexture="1">
    <mat:texture textureFilename="brick_safety.jpg" xScale="20" yScale="10"/>
    <mat:pbrMR xScale="20" yScale="10">
      <mat:metallic_texture id="2" path="./01_metallic.png" file_name="01_metallic.png"/>
      <mat:roughness_texture id="3" path="./02_roughness.png" file_name="02_roughness.png"/>
      <mat:normal_texture id="4" path="./.png" file_name=".png"/>
      <mat:occlusion_texture id="5" path="./04_occlusion.png" file_name="04_occlusion.png"/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>''');

        final onlyPbrXml = utf8.encode('''<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OnlyPbrAndThumb" type="1" colorRed="80" colorGreen="80" colorBlue="80" hasTexture="1">
    <mat:texture textureFilename="missing.png" xScale="8" yScale="8"/>
    <mat:pbrMR xScale="8" yScale="8">
      <mat:normal_texture id="2" path="./normal.png" file_name="normal.png"/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>''');

        final skpBytes = _syntheticVff(<(String, List<int>)>[
          ('materials/SameDotSlash/00_wrong.png', wrongBytes),
          ('materials/SameDotSlash/actual.png', sameColor),
          ('materials/SameDotSlash/material.xml', sameXml),
          ('materials/SourceMat/SourceMat.png', sharedColor),
          ('materials/OtherShared/00_wrong.png', wrongBytes),
          ('materials/OtherShared/material.xml', otherXml),
          ('materials/FallbackSkipsPbr/Thumbnail.JPG', wrongBytes),
          ('materials/FallbackSkipsPbr/01_metallic.png', wrongBytes),
          ('materials/FallbackSkipsPbr/02_roughness.png', wrongBytes),
          ('materials/FallbackSkipsPbr/.png', wrongBytes),
          ('materials/FallbackSkipsPbr/04_occlusion.png', wrongBytes),
          ('materials/FallbackSkipsPbr/zz_brick_saftey.jpg', typoColor),
          ('materials/FallbackSkipsPbr/material.xml', fallbackXml),
          ('materials/OnlyPbrAndThumb/thumbnail.png', wrongBytes),
          ('materials/OnlyPbrAndThumb/normal.png', wrongBytes),
          ('materials/OnlyPbrAndThumb/material.xml', onlyPbrXml),
        ]);

        final model = SkpFile.fromBuffer(skpBytes).parse();
        final byName = <String, Material>{
          for (final m in model.materials) m.name: m,
        };
        expect(byName['SameDotSlash']!.texture!.data, equals(sameColor));
        expect(byName['OtherShared']!.texture!.data, equals(sharedColor));
        expect(byName['FallbackSkipsPbr']!.texture!.data, equals(typoColor));
        expect(byName['OnlyPbrAndThumb']!.texture!.data, isNull);
      },
    );
  });
}
