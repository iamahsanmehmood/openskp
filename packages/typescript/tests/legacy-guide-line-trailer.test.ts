/** The length of a classic construction line's trailer is found from what
 * follows it, which can be a back-reference to an entity already written. */

import { describe, expect, it } from 'vitest';
import { create, SkpFile } from '../src';

function find(data: Uint8Array, needle: Uint8Array): number {
  outer: for (let i = 0; i <= data.length - needle.length; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (data[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  throw new Error('record not found');
}

function parse(data: Uint8Array) {
  return SkpFile.fromBuffer(data).parse();
}

function square(x: number): [number, number, number][] {
  return [
    [x, 0, 0],
    [x + 10, 0, 0],
    [x + 10, 10, 0],
    [x, 10, 0],
  ];
}

describe('legacy guide line trailer', () => {
  it('keeps the rest of the list when followed by a back-reference', () => {
    const builder = create();
    builder.addFace(square(0));
    builder.addConstructionLine([0, 0, 0], { point2: [12, 0, 0] });
    builder.addFace(square(20));
    const raw = builder.toBytes();

    const base = parse(raw);
    const edge = base.root.edges[0].id;

    // Point, direction, start and end: the writer's trailer follows.
    const doubles = new Uint8Array(8 * 8);
    const dv = new DataView(doubles.buffer);
    [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 12.0].forEach((v, i) => dv.setFloat64(i * 8, v, true));
    const end = find(raw, doubles) + doubles.length;
    expect(Array.from(raw.slice(end, end + 4))).toEqual([0, 0, 0, 0]);
    // The root entity count sits just before the first edge's class record.
    const countAt = find(raw, new TextEncoder().encode('\x05\x00CEdge')) - 8;
    const count = new DataView(raw.buffer, raw.byteOffset, raw.byteLength).getUint32(countAt, true);
    // Two faces, their eight edges and the guide line.
    expect(count).toBe(11);

    for (const trailer of [
      [0, 0, 0, 0],
      [0xff, 0xff, 0, 0],
    ]) {
      // List the first edge again, right after the guide line.
      const data = Array.from(raw.slice(0, end));
      data.push(...trailer);
      const ref = new Uint8Array(2);
      new DataView(ref.buffer).setUint16(0, edge, true);
      data.push(...ref);
      data.push(...raw.slice(end + 4));
      const out = new Uint8Array(data);
      new DataView(out.buffer).setUint32(countAt, count + 1, true);

      const model = parse(out);
      expect(model.unreadRootEntities).toBe(0);
      expect(model.root.constructionLines.length).toBe(1);
      expect(model.root.faces.length).toBe(2);
      expect(model.root.edges.length).toBe(8);
    }
  });
});
