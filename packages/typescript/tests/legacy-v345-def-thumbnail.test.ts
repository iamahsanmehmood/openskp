import fs from 'fs';
import path from 'path';
import { describe, it, expect } from 'vitest';
import { create } from '../src/create';
import { SkpParseError } from '../src/errors';
import { buildInstancedScene, buildScene, parseSkp } from '../src/index';

const FIXTURES = path.join(__dirname, 'fixtures');

function findAscii(data: Uint8Array, needle: string): number {
  const bytes = Array.from(needle, (c) => c.charCodeAt(0));
  outer: for (let i = 0; i <= data.length - bytes.length; i++) {
    for (let j = 0; j < bytes.length; j++) {
      if (data[i + j] !== bytes[j]) continue outer;
    }
    return i;
  }
  return -1;
}

describe('SketchUp 3/4/5 definition thumbnails and unreadable root error (#831)', () => {
  const cases: Array<[string, string]> = [
    ['legacy_v3_def_thumbnail.skp', '{3.0.1}'],
    ['legacy_v4_def_thumbnail.skp', '{4.0.1}'],
    ['legacy_v5_def_thumbnail.skp', '{5.0.1}'],
  ];

  for (const [filename, expectedVersion] of cases) {
    it(`reads root geometry after rendered definition thumbnail in ${filename}`, () => {
      const buf = fs.readFileSync(path.join(FIXTURES, filename));
      const model = parseSkp(buf);

      expect(model.version).toBe(expectedVersion);
      expect(model.unreadRootEntities).toBe(0);
      expect(model.definitions.size).toBe(1);
      const tile = Array.from(model.definitions.values())[0];
      expect(tile.name).toBe('Tile');
      expect(tile.faces.length).toBe(1);
      expect(tile.edges.length).toBe(4);
      expect(model.root.faces.length).toBe(6);
      expect(model.root.edges.length).toBe(24);
      expect(model.root.vertices.length).toBe(24);
      expect(model.root.instances.length).toBe(1);

      const scene = buildScene(buf);
      expect(scene.unreadRootEntities).toBe(0);
      expect(scene.surfacePrimitives.length).toBeGreaterThan(0);

      const instanced = buildInstancedScene(buf);
      expect(instanced.unreadRootEntities).toBe(0);
      expect(instanced.meshResources.length).toBeGreaterThan(0);
    });
  }

  it('throws SkpParseError instead of returning an empty model when root entity 0 fails', () => {
    const builder = create();
    builder.addFace([
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ]);
    const raw = new Uint8Array(builder.toBytes());
    const idx = findAscii(raw, 'CEdge');
    expect(idx).toBeGreaterThanOrEqual(6);
    expect(raw[idx - 6]).toBe(0xff);
    expect(raw[idx - 5]).toBe(0xff);
    raw[idx - 6] = 0xfe;
    raw[idx - 5] = 0x7e;

    expect(() => parseSkp(raw)).toThrow(SkpParseError);
    expect(() => parseSkp(raw)).toThrow(/root entity list unreadable/);
    expect(() => buildScene(raw)).toThrow(SkpParseError);
    expect(() => buildInstancedScene(raw)).toThrow(SkpParseError);
  });
});
