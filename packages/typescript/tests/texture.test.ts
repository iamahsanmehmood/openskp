import fs from 'node:fs';
import path from 'node:path';
import { describe, it, expect } from 'vitest';
import { zipSync } from 'fflate';
import { buildScene, parseSkp } from '../src/index';

const EXPECTED_ALBEDO_PNG = new Uint8Array([
  137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 4,
  0, 0, 0, 2, 8, 6, 0, 0, 0, 127, 168, 125, 99, 0, 0, 0, 43, 73, 68, 65, 84,
  120, 156, 99, 188, 20, 239, 248, 255, 227, 183, 223, 12, 31, 127, 254, 102,
  208, 144, 22, 100, 96, 186, 251, 242, 51, 3, 23, 59, 11, 131, 178, 24, 47,
  195, 131, 151, 159, 24, 0, 29, 184, 14, 95, 70, 184, 40, 1, 0, 0, 0, 0, 73,
  69, 78, 68, 174, 66, 96, 130,
]);

function buildSyntheticSkp(entries: Record<string, Uint8Array>): ArrayBuffer {
  const allEntries: Record<string, Uint8Array> = {
    'model.dat': new Uint8Array(0),
    ...entries,
  };
  const zipBytes = zipSync(allEntries);
  const header = new Uint8Array(32); // VFF magic + padding
  header.set([0xff, 0xfe, 0xff, 0x0e], 0);
  const result = new Uint8Array(header.length + zipBytes.length);
  result.set(header, 0);
  result.set(zipBytes, header.length);
  return result.buffer.slice(result.byteOffset, result.byteOffset + result.byteLength) as ArrayBuffer;
}

const texturedMaterialXml = (name: string, filename: string) =>
  new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns="http://sketchup.google.com/schemas/sketchup/1.0/material"
                  xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="${name}" type="1" colorRed="10" colorGreen="20"
                colorBlue="30" trans="1" hasTexture="1">
    <mat:texture textureFilename="${filename}" xScale="24" yScale="12"/>
  </mat:material>
</materialDocument>
`);

const plainMaterialXml = new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns="http://sketchup.google.com/schemas/sketchup/1.0/material"
                  xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="Plain" type="0" colorRed="1" colorGreen="2"
                colorBlue="3" trans="1" hasTexture="0"/>
</materialDocument>
`);

describe('Texture extraction', () => {
  it('extracts a textured material (filename, tile size, image bytes)', () => {
    const jpeg = new Uint8Array([0xff, 0xd8, ...Array.from(new TextEncoder().encode('syntheticjpegbytes'))]);
    const buf = buildSyntheticSkp({
      'materials/Wood/material.xml': texturedMaterialXml('Wood', 'wood.jpg'),
      'materials/Wood/wood.jpg': jpeg,
      'materials/Plain/material.xml': plainMaterialXml,
    });
    const model = parseSkp(buf);

    const byName = new Map(model.materials.map((m) => [m.name, m]));
    const wood = byName.get('Wood');
    expect(wood).toBeDefined();
    expect(wood!.texture).not.toBeNull();
    expect(wood!.texture!.filename).toBe('wood.jpg');
    expect(wood!.texture!.width).toBe(24);
    expect(wood!.texture!.height).toBe(12);
    expect(wood!.texture!.data).toEqual(jpeg);
    expect(byName.get('Plain')!.texture).toBeNull();
  });

  it('falls back to the folder sibling when the stored image name mismatches textureFilename', () => {
    // Observed in real files: XML says "..._Safety.jpg" while the stored
    // image is "..._Saftey.jpg" - the folder sibling must win.
    const jpeg = new Uint8Array([0xff, 0xd8, ...Array.from(new TextEncoder().encode('siblingbytes'))]);
    const buf = buildSyntheticSkp({
      'materials/Glass/material.xml': texturedMaterialXml('Glass', 'glass_safety.jpg'),
      'materials/Glass/glass_saftey.jpg': jpeg,
    });
    const model = parseSkp(buf);

    const glass = model.materials.find((m) => m.name === 'Glass');
    expect(glass).toBeDefined();
    expect(glass!.texture).not.toBeNull();
    expect(glass!.texture!.data).toEqual(jpeg);
  });

  it('resolves a colourized copy sharing the source material image', () => {
    // A colourized copy ("[Name]1", type="2") stores no image of its own -
    // its <mat:image path> points into the SOURCE material's folder.
    const png = new Uint8Array([0x89, ...Array.from(new TextEncoder().encode('PNGsharedchainlink'))]);
    const colorizedXml = new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns="http://sketchup.google.com/schemas/sketchup/1.0/material"
                  xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="[Fence]1" type="2" colorRed="27" colorGreen="135"
                colorBlue="59" colorizeType="0" trans="1" hasTexture="1">
    <mat:texture textureFilename="fence.png" xScale="2.75" yScale="2.75">
      <mat:images>
        <mat:image id="1" path="materials/Fence/fence.png" file_name="fence.png"/>
      </mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>
`);
    const buf = buildSyntheticSkp({
      'materials/Fence/material.xml': texturedMaterialXml('Fence', 'fence.png'),
      'materials/Fence/fence.png': png,
      'materials/[Fence]1/material.xml': colorizedXml,
    });
    const model = parseSkp(buf);

    const byName = new Map(model.materials.map((m) => [m.name, m]));
    const copy = byName.get('[Fence]1');
    expect(copy).toBeDefined();
    expect(copy!.texture).not.toBeNull();
    expect(copy!.texture!.data).toEqual(png); // borrowed from materials/Fence/
    expect(copy!.colorized).toBe(true);
    expect(copy!.colorizeType).toBe(0);
    expect(copy!.color).toEqual({ r: 27, g: 135, b: 59, a: 255 });

    const base = byName.get('Fence');
    expect(base!.colorized).toBe(false);
  });

  it('resolves writer PBR shared-image fixture to colour image instead of PBR maps or thumbnail', () => {
    const skpBytes = new Uint8Array(
      fs.readFileSync(path.join(__dirname, 'fixtures', 'writer_pbr_shared_image_2025.skp'))
    );
    const model = parseSkp(skpBytes);
    const byName = new Map(model.materials.map((m) => [m.name, m]));
    expect(byName.get('StoneBase')?.texture?.data).toEqual(EXPECTED_ALBEDO_PNG);
    expect(byName.get('StonePolishedPbr')?.texture?.data).toEqual(EXPECTED_ALBEDO_PNG);

    const scene = buildScene(skpBytes);
    const sceneTexByName = new Map<string, Uint8Array>();
    for (const gmat of scene.gltfMaterials) {
      const bct = gmat.pbrMetallicRoughness.baseColorTexture;
      if (bct) {
        sceneTexByName.set(gmat.name, scene.textures[bct.index].data);
      }
    }
    expect(sceneTexByName.get('StoneBase')).toEqual(EXPECTED_ALBEDO_PNG);
    expect(sceneTexByName.get('StonePolishedPbr')).toEqual(EXPECTED_ALBEDO_PNG);
  });

  it('prefers <mat:images><mat:image path> over folder siblings and excludes <mat:pbrMR> and thumbnail.*', () => {
    const enc = new TextEncoder();
    const sameColor = enc.encode('same_folder_color');
    const sharedColor = enc.encode('other_folder_color');
    const typoColor = enc.encode('typo_sibling_color');
    const wrongBytes = enc.encode('wrong_pbr_or_thumb');

    const sameXml = enc.encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="SameDotSlash" type="1" colorRed="10" colorGreen="20" colorBlue="30" hasTexture="1">
    <mat:texture textureFilename="orig.png" xScale="10" yScale="10">
      <mat:images><mat:image id="1" path="./actual.png" file_name="actual.png"/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>`);

    const otherXml = enc.encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OtherShared" type="1" colorRed="40" colorGreen="50" colorBlue="60" hasTexture="1">
    <mat:texture textureFilename="shared.png" xScale="12" yScale="12">
      <mat:images><mat:image id="1" path="materials/SourceMat/SourceMat.png" file_name="SourceMat.png"/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>`);

    const fallbackXml = enc.encode(`<?xml version="1.0" encoding="UTF-8"?>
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
</materialDocument>`);

    const onlyPbrXml = enc.encode(`<?xml version="1.0" encoding="UTF-8"?>
<materialDocument xmlns:mat="http://sketchup.google.com/schemas/sketchup/1.0/material">
  <mat:material name="OnlyPbrAndThumb" type="1" colorRed="80" colorGreen="80" colorBlue="80" hasTexture="1">
    <mat:texture textureFilename="missing.png" xScale="8" yScale="8"/>
    <mat:pbrMR xScale="8" yScale="8">
      <mat:normal_texture id="2" path="./normal.png" file_name="normal.png"/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>`);

    const buf = buildSyntheticSkp({
      'materials/SameDotSlash/00_wrong.png': wrongBytes,
      'materials/SameDotSlash/actual.png': sameColor,
      'materials/SameDotSlash/material.xml': sameXml,
      'materials/SourceMat/SourceMat.png': sharedColor,
      'materials/OtherShared/00_wrong.png': wrongBytes,
      'materials/OtherShared/material.xml': otherXml,
      'materials/FallbackSkipsPbr/Thumbnail.JPG': wrongBytes,
      'materials/FallbackSkipsPbr/01_metallic.png': wrongBytes,
      'materials/FallbackSkipsPbr/02_roughness.png': wrongBytes,
      'materials/FallbackSkipsPbr/.png': wrongBytes,
      'materials/FallbackSkipsPbr/04_occlusion.png': wrongBytes,
      'materials/FallbackSkipsPbr/zz_brick_saftey.jpg': typoColor,
      'materials/FallbackSkipsPbr/material.xml': fallbackXml,
      'materials/OnlyPbrAndThumb/thumbnail.png': wrongBytes,
      'materials/OnlyPbrAndThumb/normal.png': wrongBytes,
      'materials/OnlyPbrAndThumb/material.xml': onlyPbrXml,
    });

    const model = parseSkp(buf);
    const byName = new Map(model.materials.map((m) => [m.name, m]));
    expect(byName.get('SameDotSlash')!.texture!.data).toEqual(sameColor);
    expect(byName.get('OtherShared')!.texture!.data).toEqual(sharedColor);
    expect(byName.get('FallbackSkipsPbr')!.texture!.data).toEqual(typoColor);
    expect(byName.get('OnlyPbrAndThumb')!.texture!.data).toBeNull();
  });
});
