import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import { buildInstancedScene, buildScene, parseSkp } from '../src/index';

const pythonFixture = (name: string): Uint8Array => {
  const full = path.resolve(__dirname, '../../python/tests/fixtures', name);
  const buf = fs.readFileSync(full);
  return new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
};

describe('Classic CMaterial colour alpha without opacity flag (#837)', () => {
  const bytes = pythonFixture('material_color_alpha_without_opacity_flag.skp');

  it('ignores CMaterial 4th RGBA byte and follows use_opacity in parseSkp', () => {
    const model = parseSkp(bytes);
    const byName = new Map(model.materials.map((m) => [m.name, m]));

    const alphaNoFlag = byName.get('AlphaNoFlag')!;
    expect(alphaNoFlag.color).toEqual({ r: 170, g: 205, b: 225, a: 255 });
    expect(alphaNoFlag.transparency).toBeCloseTo(1.0, 9);

    const alphaFlagOffWithTrans = byName.get('AlphaFlagOffWithTrans')!;
    expect(alphaFlagOffWithTrans.color).toEqual({ r: 220, g: 140, b: 80, a: 255 });
    expect(alphaFlagOffWithTrans.transparency).toBeCloseTo(1.0, 9);

    const alphaWithFlag = byName.get('AlphaWithFlag')!;
    expect(alphaWithFlag.color).toEqual({ r: 60, g: 160, b: 120, a: 255 });
    expect(alphaWithFlag.transparency).toBeCloseTo(0.5, 9);

    const normal = byName.get('NormalTranslucent')!;
    expect(normal.color).toEqual({ r: 40, g: 80, b: 200, a: 255 });
    expect(normal.transparency).toBeCloseTo(0.4, 9);
  });

  it('matches SketchUp opacity and alphaMode in flat and instanced scenes', () => {
    for (const scene of [buildScene(bytes), buildInstancedScene(bytes)]) {
      const byName = new Map<string, any>();
      for (const m of scene.gltfMaterials as any[]) {
        if (m.name) byName.set(m.name, m);
      }

      for (const opaqueName of ['AlphaNoFlag', 'AlphaFlagOffWithTrans']) {
        const mat = byName.get(opaqueName);
        expect(mat).toBeDefined();
        expect(mat.pbrMetallicRoughness.baseColorFactor[3]).toBeCloseTo(1.0, 9);
        expect(mat.alphaMode).toBeUndefined();
      }

      const alphaWithFlag = byName.get('AlphaWithFlag');
      expect(alphaWithFlag.pbrMetallicRoughness.baseColorFactor[3]).toBeCloseTo(0.5, 9);
      expect(alphaWithFlag.alphaMode).toBe('BLEND');

      const normal = byName.get('NormalTranslucent');
      expect(normal.pbrMetallicRoughness.baseColorFactor[3]).toBeCloseTo(0.4, 9);
      expect(normal.alphaMode).toBe('BLEND');
    }
  });
});
