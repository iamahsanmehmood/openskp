import { writeFileSync } from 'node:fs';
import { basename } from 'node:path';
import { fileURLToPath } from 'node:url';
import { SkpFile, toGLB } from 'openskp';

const input = fileURLToPath(new URL('../web-viewer/samples/chair_and_table.skp', import.meta.url));
const output = input.replace(/\.skp$/, '.glb');

const file = SkpFile.open(input);
const model = file.parse();

console.log('SketchUp version:', model.version);
console.log('Component definitions:', model.definitions.size);
console.log('Tags (layers):', model.layers.length);
console.log('Materials:', model.materials.length);

console.log('Top-level components:');
for (const instance of model.root.instances) {
  const definition = model.definitions.get(instance.refIdx);
  console.log(' -', instance.name || definition?.name || '(unnamed)');
}

writeFileSync(output, toGLB(file.buildScene()));
console.log('Wrote', basename(output));
