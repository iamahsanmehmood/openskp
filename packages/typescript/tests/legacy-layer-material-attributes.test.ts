import { expect, it } from 'vitest';
import { create, parseSkp } from '../src/index';

it('walks attribute dictionaries on the inline layer colour material', () => {
  const b = create();
  b.addLayer('Tagged', { hidden: true, attributeDicts: [['Extension', { key: 1 }]] });
  const plain = b.addLayer('Plain');
  b.addEdges([[0, 0, 0], [1, 2, 3]], { layer: plain });
  const bytes = Buffer.from(b.toBytes());

  // Move the writer's attribute container from the layer to its colour material.
  // Swap it with the null reference so all subsequent archive slots stay valid.
  const name = bytes.indexOf(Buffer.from('Tagged', 'utf16le')) - 4;
  const start = bytes.indexOf(Buffer.from('Extension', 'utf16le')) - 4 - 14;
  const pid = name - 2;
  const material = name + 4 + 2 * 'Tagged'.length + 1;
  expect(start).toBeGreaterThan(0);
  expect(bytes[pid]).toBe(1);
  expect(bytes.readUInt16LE(material)).toBe(0);
  const file = new Uint8Array(Buffer.concat([
    bytes.subarray(0, start), bytes.subarray(material, material + 2),
    bytes.subarray(pid, material), bytes.subarray(start, pid), bytes.subarray(material + 2),
  ]));
  const model = parseSkp(file.buffer);
  expect(model.layers.map(l => l.name)).toEqual(['Layer0', 'Tagged', 'Plain']);
  expect(model.layers[1].hidden).toBe(true);
  expect(model.root.edges[0].layer).toBe('Plain');
});
