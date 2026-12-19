import { expect, it } from 'vitest';
import { create, parseSkp } from '../src/index';

it('reads a final guide followed by the definition relationship list', () => {
  const b = create();
  const def = b.addComponentDefinition('Guide', d => {
    d.addConstructionLine([1, 2, 3], { point2: [4, 6, 3] });
  });
  b.addInstance(def);
  const bytes = Buffer.from(b.toBytes());
  const name = bytes.indexOf(Buffer.from('Guide', 'utf16le')) - 4;
  // Before the name are a 16-byte GUID, a null section reference and a u32 count.
  const count = name - 22;
  expect(count).toBeGreaterThan(4);
  expect(bytes.readDoubleLE(count - 12)).toBe(5);
  // Some writers omit the four padding bytes after the guide. The relationship
  // class declaration then looks like the next entity tag at offset +4.
  const relationships = Buffer.from([
    1, 0, 0, 0,
    0xff, 0xff, 1, 0, 13, 0, ...Buffer.from('CRelationship'),
    0, 0, 0, // null attributes and empty persistent ID mask
    0, 0, 0, 0, // two null entity references
  ]);
  const file = new Uint8Array(Buffer.concat([
    bytes.subarray(0, count - 4), relationships, bytes.subarray(count + 4),
  ]));
  const model = parseSkp(file.buffer);
  const guide = [...model.definitions.values()].find(d => d.name === 'Guide');
  expect(guide?.constructionLines[0].end).toEqual([4, 6, 3]);
  expect(model.root.instances).toHaveLength(1);
});
