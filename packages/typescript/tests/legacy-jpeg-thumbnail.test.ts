import { expect, it } from 'vitest';
import { create, parseSkp } from '../src/index';

it('reads root instances after a definition with a JPEG thumbnail', () => {
  const builder = create();
  const leaf = builder.addComponentDefinition('Leaf', d => {
    d.addFace([[0, 0, 0], [1, 0, 0], [0, 1, 0]]);
  });
  // Declare the instance class before inserting the CDib so later references keep their slots.
  const holder = builder.addComponentDefinition('Holder', d => {
    d.addInstance(leaf, { translation: [0, 0, 0] });
  });
  const count = 3;
  for (let i = 0; i < count; i++) builder.addInstance(holder, { translation: [2 * i, 0, 0] });

  // Replace the final thumbnail's null image pointer immediately before the root count.
  const bytes = Buffer.from(builder.toBytes());
  const name = bytes.indexOf(Buffer.from('Holder', 'utf16le'));
  expect(name).toBeGreaterThan(0);
  const at = bytes.indexOf(Buffer.from([0, 0, count, 0, 0, 0]), name);
  expect(at).toBeGreaterThan(name);
  const image = Buffer.from([
    0xff, 0xff, 3, 0, 4, 0, ...Buffer.from('CDib'),
    1, 0, 0, 0, 4, 0, 0, 0, // JPEG subtype and byte length
    0xff, 0xd8, 0xff, 0xd9,
    70, 0, 0, 0, // quality
  ]);
  const file = new Uint8Array(Buffer.concat([bytes.subarray(0, at), image, bytes.subarray(at + 2)]));
  const model = parseSkp(file.buffer);
  expect(model.definitions.size).toBe(2);
  expect(model.root.instances).toHaveLength(count);
});
