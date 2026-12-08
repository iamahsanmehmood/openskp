import fs from 'fs';
import path from 'path';
import { describe, it, expect } from 'vitest';
import { create } from '../src/create';
import { parseSkp } from '../src/index';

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

/** Increment the u32 definition count immediately before the first
 * CComponentDefinition class declaration. */
function patchDefCount(raw: Uint8Array, delta = 1): Uint8Array {
  const idx = findAscii(raw, 'CComponentDefinition');
  expect(idx).toBeGreaterThanOrEqual(10);
  const declPos = idx - 6;
  expect(raw[declPos]).toBe(0xff);
  expect(raw[declPos + 1]).toBe(0xff);
  const cntPos = declPos - 4;
  const out = new Uint8Array(raw);
  const dv = new DataView(out.buffer, out.byteOffset, out.byteLength);
  dv.setUint32(cntPos, dv.getUint32(cntPos, true) + delta, true);
  return out;
}

describe('classic CImage GUID version gate and overstated definition count (#853)', () => {
  it('parses SketchUp 8 CImage without 16-byte GUID and keeps trailing root entities', () => {
    const buf = fs.readFileSync(path.join(FIXTURES, 'legacy_v8_image.skp'));
    const model = parseSkp(buf);

    expect(model.unreadRootEntities).toBe(0);
    const defs = Array.from(model.definitions.values());
    expect(defs.length).toBe(2);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(2);
    const box = defs.find((d) => d.name === 'BoxA');
    expect(box).toBeDefined();
    expect(box!.faces.length).toBe(1);
    expect(box!.edges.length).toBe(4);
  });

  it('parses SketchUp 4 CImage without source path string or GUID', () => {
    const buf = fs.readFileSync(path.join(FIXTURES, 'legacy_v4_image.skp'));
    const model = parseSkp(buf);

    expect(model.unreadRootEntities).toBe(0);
    expect(model.definitions.size).toBe(2);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(2);
  });

  it('stops the definition loop when def_count is one higher than actual definitions', () => {
    const b = create();
    const handles = ['DefA', 'DefB', 'DefC'].map((name) =>
      b.addComponentDefinition(name, (def) => {
        def.addFace([[0, 0, 0], [5, 0, 0], [5, 5, 0], [0, 5, 0]]);
      })
    );
    b.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    handles.forEach((h, i) => b.addInstance(h, { translation: [i * 20, 0, 0] }));

    const patched = patchDefCount(b.toBytes(), 1);
    const model = parseSkp(patched);

    expect(model.unreadRootEntities).toBe(0);
    expect(Array.from(model.definitions.values()).map((d) => d.name).sort()).toEqual([
      'DefA',
      'DefB',
      'DefC',
    ]);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(3);
  });

  it('handles both a SketchUp 8 CImage and an overstated definition count together', () => {
    const raw = new Uint8Array(fs.readFileSync(path.join(FIXTURES, 'legacy_v8_image.skp')));
    const model = parseSkp(patchDefCount(raw, 1));

    expect(model.unreadRootEntities).toBe(0);
    expect(model.definitions.size).toBe(2);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(2);
  });
});
