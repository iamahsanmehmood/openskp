import fs from 'fs';
import path from 'path';
import { describe, it, expect } from 'vitest';
import { parseSkp } from '../src/index';

const FIXTURES = path.join(__dirname, 'fixtures');

function findBytes(haystack: Uint8Array, needle: Uint8Array): number[] {
  const hits: number[] = [];
  outer: for (let i = 0; i <= haystack.length - needle.length; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (haystack[i + j] !== needle[j]) continue outer;
    }
    hits.push(i);
  }
  return hits;
}

/** Replace the top-level u16 back-ref to definition slot 12 (immediately
 * before root entity count 105) with the 0x7FFF + u32 big-index encoding. */
function rewriteBackrefAsBigRef(raw: Uint8Array, highBit = false): Uint8Array {
  const needle = new Uint8Array(6);
  const ndv = new DataView(needle.buffer);
  ndv.setUint16(0, 12, true);
  ndv.setUint32(2, 105, true);
  const hits = findBytes(raw, needle);
  expect(hits).toHaveLength(1);
  const pos = hits[0];

  const out = new Uint8Array(raw.length + 4);
  out.set(raw.subarray(0, pos), 0);
  const dv = new DataView(out.buffer, out.byteOffset, out.byteLength);
  dv.setUint16(pos, 0x7fff, true);
  dv.setUint32(pos + 2, highBit ? (0x80000000 | 12) >>> 0 : 12, true);
  out.set(raw.subarray(pos + 2), pos + 6);
  return out;
}

describe('classic top-level definition back-references (#923)', () => {
  it('reads u16 back-referenced definition and preserves all 100 root instances', () => {
    const buf = fs.readFileSync(path.join(FIXTURES, 'legacy_v7_def_backref.skp'));
    const model = parseSkp(buf);

    expect(model.unreadRootEntities).toBe(0);
    const defs = Array.from(model.definitions.values());
    expect(defs.map((d) => d.name).sort()).toEqual(['A', 'B']);
    for (const def of defs) {
      expect(def.faces.length).toBe(1);
      expect(def.edges.length).toBe(4);
    }
    const defA = defs.find((d) => d.name === 'A')!;
    const defB = defs.find((d) => d.name === 'B')!;
    expect(defA.instances.length).toBe(1);
    expect(defB.instances.length).toBe(0);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(100);
  });

  it('reads 0x7FFF + u32 big-index back-referenced definition', () => {
    const raw = new Uint8Array(fs.readFileSync(path.join(FIXTURES, 'legacy_v7_def_backref.skp')));
    const model = parseSkp(rewriteBackrefAsBigRef(raw, false));

    expect(model.unreadRootEntities).toBe(0);
    const defs = Array.from(model.definitions.values());
    expect(defs.map((d) => d.name).sort()).toEqual(['A', 'B']);
    for (const def of defs) {
      expect(def.faces.length).toBe(1);
      expect(def.edges.length).toBe(4);
    }
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(100);
  });

  it('does not accept a 0x7FFF + u32 tag with its class-ref high bit set as an object back-ref', () => {
    const raw = new Uint8Array(fs.readFileSync(path.join(FIXTURES, 'legacy_v7_def_backref.skp')));
    expect(() => parseSkp(rewriteBackrefAsBigRef(raw, true))).toThrow();
  });

  it('still parses the overstated definition count case (#853) with 12 root instances', () => {
    const buf = fs.readFileSync(path.join(FIXTURES, 'legacy_v7_def_overcount_r12.skp'));
    const model = parseSkp(buf);

    expect(model.unreadRootEntities).toBe(0);
    const defs = Array.from(model.definitions.values());
    expect(defs.map((d) => d.name).sort()).toEqual(['A', 'B']);
    for (const def of defs) {
      expect(def.faces.length).toBe(1);
      expect(def.edges.length).toBe(4);
    }
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    expect(model.root.instances.length).toBe(12);
  });
});
