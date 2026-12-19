import { expect, it } from 'vitest';
import { create, parseSkp } from '../src/index';

it('keeps root instances following a legacy radial dimension', () => {
  const builder = create();
  const leaf = builder.addComponentDefinition('Leaf', d => {
    d.addFace([[0, 0, 0], [1, 0, 0], [0, 1, 0]]);
  });
  // Declare the instance class before the insertion so the root references keep their slots.
  const holder = builder.addComponentDefinition('Holder', d => {
    d.addInstance(leaf, { translation: [0, 0, 0] });
  });
  const count = 3;
  for (let i = 0; i < count; i++) builder.addInstance(holder, { translation: [2 * i, 0, 0] });

  // The writer has no radial dimension API. Insert a record using the SketchUp 8 layout
  // after the last definition's null thumbnail pointer and the root entity count.
  const bytes = Buffer.from(builder.toBytes());
  const name = bytes.indexOf(Buffer.from('Holder', 'utf16le'));
  expect(name).toBeGreaterThan(0);
  const at = bytes.indexOf(Buffer.from([0, 0, count, 0, 0, 0]), name);
  expect(at).toBeGreaterThan(name);
  const radial = Buffer.from([
    0xff, 0xff, 1, 0, 16, 0, ...Buffer.from('CDimensionRadial'),
    0, 0, 0, // null attributes and empty persistent ID mask
    ...Buffer.alloc(10), // drawbase and layer
    0xff, 0xfe, 0xff, 0, // empty text
    0, 0, // null font
    0, 3, 0, 0, 0,
    0, 0, // null target
    ...Buffer.alloc(16), 0, // two leader parameters and a flag
  ]);
  bytes.writeUInt32LE(count + 1, at + 2);
  const file = new Uint8Array(Buffer.concat([bytes.subarray(0, at + 6), radial, bytes.subarray(at + 6)]));
  const model = parseSkp(file.buffer);
  expect(model.root.instances).toHaveLength(count);
  expect(model.definitions.size).toBe(2);
});
