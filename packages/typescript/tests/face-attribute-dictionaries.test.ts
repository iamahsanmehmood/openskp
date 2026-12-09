import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import { parseSkp } from '../src/index';

const pythonFixture = (name: string): Uint8Array => {
  const full = path.resolve(__dirname, '../../python/tests/fixtures', name);
  const buf = fs.readFileSync(full);
  return new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
};

describe('Face attribute dictionaries (2021+ VFF and classic MFC, #285)', () => {
  it('reads every VFF value type and multiple dictionaries on a SketchUp 2025 face', () => {
    const model = parseSkp(pythonFixture('attribute_bool_time_2025.skp'));

    expect(model.root.faces).toHaveLength(1);
    const face = model.root.faces[0];
    const dicts = face.attributeDictionaries ?? {};
    expect(Object.keys(dicts).sort()).toEqual(['stage3', 'stage3_other']);

    const stage3 = dicts['stage3'];
    expect(stage3['string']).toBe('hello');
    expect(stage3['int']).toBe(42);
    expect(stage3['float']).toBe(1.5);
    expect(stage3['bool_true']).toBe(true);
    expect(stage3['bool_false']).toBe(false);
    expect(stage3['nothing']).toBeNull();
    expect(stage3['length']).toBe(60.0);
    expect(stage3['point']).toEqual([1.0, 2.0, 3.0]);
    expect(stage3['vector']).toEqual([4.0, 5.0, 6.0]);
    expect(stage3['timestamp']).toBe(1700000000);
    expect(stage3['array']).toEqual([1, 'two', 3.5, true]);
    expect(stage3['nested']).toEqual([1, [2, [3, 4]]]);
    expect(dicts['stage3_other']).toEqual({ key: 'value' });

    for (const defn of model.definitions.values()) {
      expect(defn.faces.length).toBeGreaterThanOrEqual(1);
      for (const defFace of defn.faces) {
        expect(defFace.attributeDictionaries ?? {}).toEqual({});
      }
    }
  });

  it('reads face dictionaries alongside UV transforms, empty dicts, and component faces', () => {
    const model = parseSkp(pythonFixture('face_attribute_dictionaries_vff.skp'));

    expect(model.root.faces).toHaveLength(2);
    const attributed = model.root.faces.filter(
      (f) => Object.keys(f.attributeDictionaries ?? {}).length > 0
    );
    const plain = model.root.faces.filter(
      (f) => Object.keys(f.attributeDictionaries ?? {}).length === 0
    );
    expect(attributed).toHaveLength(1);
    expect(plain).toHaveLength(1);

    const uvFace = attributed[0];
    expect(uvFace.uvTransform).not.toBeNull();
    const dicts = uvFace.attributeDictionaries!;
    expect(Object.keys(dicts).sort()).toEqual(['empty_bag', 'panel_info', 'qa_notes']);
    expect(dicts['panel_info']).toEqual({
      code: 'P-101',
      count: 7,
      ratio: 0.75,
      flag: true,
      span: 12.5,
      origin: [1.0, 2.0, 3.0],
      axis: [0.0, 0.0, 1.0],
      stamp: 1700000100,
      tags: ['a', 2, false],
      empty_val: null,
    });
    expect(dicts['qa_notes']).toEqual({ grade: 'A' });
    expect(dicts['empty_bag']).toEqual({});

    const panelDefs = [...model.definitions.values()].filter((d) => d.name === 'PanelDef');
    expect(panelDefs).toHaveLength(1);
    expect(panelDefs[0].faces).toHaveLength(1);
    expect(panelDefs[0].faces[0].attributeDictionaries).toEqual({
      comp_face: { side: 'front', index: 3 },
    });
  });

  it('keeps classic MFC face attribute dictionaries unchanged', () => {
    const model = parseSkp(pythonFixture('legacy_attribute_dictionaries_2017.skp'));

    const sree = [...model.definitions.values()].find((d) => d.name === 'Sree');
    expect(sree).toBeDefined();
    expect(sree!.faces).toHaveLength(110);
    const marked = sree!.faces.filter(
      (f) => Object.keys(f.attributeDictionaries ?? {}).length > 0
    );
    expect(marked).toHaveLength(76);
    for (const f of marked) {
      expect(Object.keys(f.attributeDictionaries!)).toEqual(['TT_Vertex2']);
      expect(Object.keys(f.attributeDictionaries!['TT_Vertex2'])).toEqual(['uv_marker']);
    }

    const box = [...model.definitions.values()].find((d) => d.name === 'dc_fixture_box');
    expect(box).toBeDefined();
    expect(box!.faces).toHaveLength(6);
    for (const f of box!.faces) {
      expect(f.attributeDictionaries ?? {}).toEqual({});
    }
  });
});
