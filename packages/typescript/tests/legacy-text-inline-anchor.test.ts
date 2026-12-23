/** A classic text label anchored to an entity nothing has referenced yet carries
 * that entity inside its own record. */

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

describe('legacy text inline anchor', () => {
  it('reads an anchor face written inside the label', () => {
    const builder = create();
    builder.addFace([
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ]);
    builder.addText('Anchored', [7, 8, 9], [1, 2, 3]);
    const raw = builder.toBytes();

    const faceSlot = parse(raw).root.faces[0].id;

    const start = find(raw, new TextEncoder().encode('\x05\x00CFace')) - 4;
    const face = raw.slice(start, find(raw, new TextEncoder().encode('\x05\x00CText')) - 4);
    // Each edge use names its loop, two slots after the face. In the copy the
    // loop is 13 slots later: the first face's three class declarations, face,
    // loop and four edge uses, then the text's and font's declarations and
    // objects. Every edge use has a zero sense byte before the loop.
    const oldBytes = new Uint8Array(new Uint16Array([faceSlot + 2]).buffer);
    const newBytes = new Uint8Array(new Uint16Array([faceSlot + 2 + 13]).buffer);
    const uses: number[] = [];
    for (let i = 0; i <= face.length - 3; i++) {
      if (face[i] === 0 && face[i + 1] === oldBytes[0] && face[i + 2] === oldBytes[1]) uses.push(i);
    }
    expect(uses.length).toBe(4);
    for (const i of uses) {
      face[i + 1] = newBytes[0];
      face[i + 2] = newBytes[1];
    }

    // The writer's free connection block: kind 1, 4, the point, then a null
    // entity ref and two empty paths. Make it a face anchor (kind 7) at the
    // middle of the face, with the face written in place of the null ref.
    const block = new Uint8Array(4 + 4 + 8 * 3);
    const bv = new DataView(block.buffer);
    bv.setUint32(0, 1, true);
    bv.setUint32(4, 4, true);
    bv.setFloat64(8, 7, true);
    bv.setFloat64(16, 8, true);
    bv.setFloat64(24, 9, true);
    const at = find(raw, block);
    const connect = at + block.length;

    const out: number[] = [];
    out.push(...raw.slice(0, at));
    const hdr = new Uint8Array(4 + 4 + 8 * 3);
    const hv = new DataView(hdr.buffer);
    hv.setUint32(0, 7, true);
    hv.setUint32(4, 4, true);
    hv.setFloat64(8, 0.5, true);
    hv.setFloat64(16, 0.5, true);
    hv.setFloat64(24, 0.0, true);
    out.push(...hdr);
    out.push(...face);
    out.push(...raw.slice(connect + 2));

    const model = parse(new Uint8Array(out));
    expect(model.unreadRootEntities).toBe(0);
    expect(model.root.faces.length).toBe(1);
    expect(model.root.texts.length).toBe(1);
    expect(model.root.texts[0].text).toBe('Anchored');
    expect(model.root.texts[0].point).toEqual([5, 5, 0]);
  });
});
