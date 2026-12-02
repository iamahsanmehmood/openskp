import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import { parseSkp } from '../src/index';
import { buildBlankV17 } from '../src/blank-document';
import { isLegacy } from '../src/legacy';

describe('Legacy MFC reader - fewer than 2 materials', () => {
  const singleMatPath = path.join(__dirname, 'fixtures', 'single_material_v17.skp');

  function load(filePath: string) {
    const buf = fs.readFileSync(filePath);
    const data = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
    const arrayBuffer = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer;
    return { data, arrayBuffer };
  }

  it('detects both inputs as legacy containers', () => {
    const blankBytes = buildBlankV17().data;
    expect(isLegacy(blankBytes)).toBe(true);
    expect(isLegacy(load(singleMatPath).data)).toBe(true);
  });

  it('parses a zero-material legacy file (no CMaterial record in the file at all)', () => {
    const blankBytes = buildBlankV17().data;
    const ab = blankBytes.buffer.slice(
      blankBytes.byteOffset,
      blankBytes.byteOffset + blankBytes.byteLength
    ) as ArrayBuffer;
    const model = parseSkp(ab);
    expect(model.version).toBe('{17.0.1}');
    expect(model.materials.length).toBe(0);
    expect(model.layers.map((l) => l.name)).toEqual(['Layer0']);
    expect(model.definitions.size).toBe(0);
    expect(model.root.instances.length).toBe(0);
  });

  it('parses a single-material legacy file', () => {
    const model = parseSkp(load(singleMatPath).arrayBuffer);
    expect(model.version).toBe('{17.0.1}');
    expect(model.materials.length).toBe(1);
    expect(model.materials[0].name).toBe('RedMat');
    expect(model.layers.map((l) => l.name)).toEqual(['Layer0']);
  });
});
