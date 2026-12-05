import { crc32, deflateSync } from 'node:zlib';
import { createVff, SkpFile } from 'openskp';
import type { Point3 } from 'openskp';

// All lengths are in inches, and Z is up.
const output = 'room.skp';

// A 2x2 checkerboard PNG, built here so the example needs no image file.
function checkerPng(): Uint8Array {
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), body.length + 4);
    return out;
  };
  const header = Buffer.from([0, 0, 0, 2, 0, 0, 0, 2, 8, 2, 0, 0, 0]); // 2x2, 8-bit RGB
  const light = [222, 196, 158];
  const dark = [150, 111, 76];
  // Each row starts with its filter type (0: none).
  const pixels = Buffer.from([0, ...light, ...dark, 0, ...dark, ...light]);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(pixels)),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

const builder = createVff();
// The texture repeats every 24 x 24 inches.
const tiles = builder.addTextureMaterial('Tiles', checkerPng(), { appliedWidth: 24, appliedHeight: 24 });
const blue = builder.addMaterial('Blue', [70, 110, 170]);
const furniture = builder.addLayer('Furniture');

// A floor and two walls.
builder.addFace([[0, 0, 0], [144, 0, 0], [144, 96, 0], [0, 96, 0]], { material: tiles });
builder.addFace([[0, 96, 0], [144, 96, 0], [144, 96, 48], [0, 96, 48]]);
builder.addFace([[0, 0, 0], [0, 96, 0], [0, 96, 48], [0, 0, 48]]);

// A box-shaped bench, defined once.
const bench = builder.addComponentDefinition('Bench', (def) => {
  const [w, d, h] = [48, 16, 18];
  const sides: Point3[][] = [
    [[0, 0, 0], [0, d, 0], [w, d, 0], [w, 0, 0]], // bottom
    [[0, 0, h], [w, 0, h], [w, d, h], [0, d, h]], // top
    [[0, 0, 0], [w, 0, 0], [w, 0, h], [0, 0, h]], // front
    [[w, 0, 0], [w, d, 0], [w, d, h], [w, 0, h]], // right
    [[w, d, 0], [0, d, 0], [0, d, h], [w, d, h]], // back
    [[0, d, 0], [0, 0, 0], [0, 0, h], [0, d, h]], // left
  ];
  for (const side of sides) def.addFace(side, { material: blue });
});

// Place it twice on the Furniture tag, the second one turned 90 degrees
// (rotation angles are in radians).
builder.addInstance(bench, { translation: [48, 68, 0], layer: furniture });
builder.addInstance(bench, { translation: [28, 12, 0], rotation: [[0, 0, 1], Math.PI / 2], layer: furniture });

builder.save(output);
console.log('Wrote', output);

// Read the file back.
const model = SkpFile.open(output).parse();
const definitions = [...model.definitions.values()];

console.log('SketchUp version:', model.version);
console.log('Faces in the model:', model.root.faces.length);
console.log('Component definitions:', definitions.length);
for (const definition of definitions) {
  console.log(' -', `${definition.name}: ${definition.faces.length} faces`);
}
console.log('Component instances:', model.root.instances.length);
console.log('Materials:', model.materials.map((m) => (m.texture ? `${m.name} (textured)` : m.name)).join(', '));
console.log('Tags (layers):', model.layers.map((layer) => layer.name).join(', '));
