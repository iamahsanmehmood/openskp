import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { openExisting } from '../src/edit';
import { toTypeScriptCode } from '../src/codegen';
import { create, SkpWriteError, Point3 } from '../src/create';
import { parseSkp } from '../src/index';
import { SkpModel, faceUvBasis, computeFaceUv } from '../src/model';
import { reconstructLoopVertices } from '../src/geometry';

/**
 * Tests for edit.ts - loading an existing legacy .skp file and rebuilding
 * it as a new SkpBuilder, ported from Python's test_edit.py (see edit.ts's
 * own docstring for the exact scope and known fidelity gaps this suite
 * exercises).
 */

const FIXTURES = path.join(__dirname, 'fixtures');
const SQUARE: Point3[] = [
  [0.0, 0.0, 0.0],
  [100.0, 0.0, 0.0],
  [100.0, 100.0, 0.0],
  [0.0, 100.0, 0.0],
];

function toBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

describe('openExisting', () => {
  it('rejects a VFF (modern) source', () => {
    expect(() => openExisting(path.join(FIXTURES, 'SU_File.skp'))).toThrow(/not a legacy-format/);
  });

  it('rejects a nonexistent file', () => {
    expect(() => openExisting(path.join(FIXTURES, 'does_not_exist.skp'))).toThrow();
  });

  it('round-trips a simple file (materials, layers, a definition, 2 instances, a root face)', () => {
    const builder = create();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    const roof = builder.addLayer('Roof');
    const chair = builder.addComponentDefinition('Chair', (def) => {
      def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]], { material: red });
    });
    builder.addInstance(chair, { translation: [0, 0, 0] });
    builder.addInstance(chair, { translation: [50, 0, 0] });
    builder.addFace(SQUARE, { material: red, layer: roof });

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    expect(rebuilt.root.faces.length).toBe(1);
    expect(rebuilt.root.instances.length).toBe(2);
    expect(rebuilt.definitions.size).toBe(1);
    const chairDefn = [...rebuilt.definitions.values()][0];
    expect(chairDefn.name).toBe('Chair');
    expect(chairDefn.faces.length).toBe(1);
    expect(rebuilt.materials.map((m) => m.name)).toEqual(['Red']);
    expect(rebuilt.layers.map((l) => l.name)).toContain('Roof');
  });

  it('preserves instance translation', () => {
    const builder = create();
    const post = builder.addComponentDefinition('Post', (def) => {
      def.addFace([[0, 0, 0], [5, 0, 0], [5, 5, 0], [0, 5, 0]]);
    });
    builder.addInstance(post, { translation: [37.5, -12.25, 8.0] });

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    const inst = rebuilt.root.instances[0];
    expect(inst.matrix[9]).toBeCloseTo(37.5, 9);
    expect(inst.matrix[10]).toBeCloseTo(-12.25, 9);
    expect(inst.matrix[11]).toBeCloseTo(8.0, 9);
  });

  it('preserves instance hidden state and layer color', () => {
    const builder = create();
    const roof = builder.addLayer('Roof', { color: [150, 75, 30], hidden: true });
    const post = builder.addComponentDefinition('Post', (def) => {
      def.addFace([[0, 0, 0], [5, 0, 0], [5, 5, 0], [0, 5, 0]]);
    });
    builder.addInstance(post, { hidden: true, layer: roof });

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    expect(rebuilt.root.instances[0].hidden).toBe(true);
    const roofLayer = rebuilt.layers.find((l) => l.name === 'Roof')!;
    expect(roofLayer.color).toEqual({ r: 150, g: 75, b: 30 });
    expect(roofLayer.hidden).toBe(true);
  });

  it('replays nested definitions in dependency order (Wheel before Car)', () => {
    const builder = create();
    const wheel = builder.addComponentDefinition('Wheel', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    });
    const car = builder.addComponentDefinition('Car', (def) => {
      def.addFace([[0, 0, 0], [100, 0, 0], [100, 50, 0], [0, 50, 0]]);
      def.addInstance(wheel, { translation: [10, 10, 0] });
      def.addInstance(wheel, { translation: [80, 10, 0] });
    });
    builder.addInstance(car);

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    const byName = new Map([...rebuilt.definitions.values()].map((d) => [d.name, d]));
    expect(new Set(byName.keys())).toEqual(new Set(['Wheel', 'Car']));
    expect(byName.get('Car')!.instances.length).toBe(2);
  });

  it('materials and layers are reusable (not duplicated) after replay', () => {
    const builder = create();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    const roof = builder.addLayer('Roof');
    builder.addFace(SQUARE, { material: red, layer: roof });

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    expect(newBuilder.materialsByName.has('Red')).toBe(true);
    expect(newBuilder.layersByName.has('Roof')).toBe(true);
    newBuilder.addFace(
      [[300, 0, 0], [310, 0, 0], [310, 10, 0], [300, 10, 0]],
      { material: newBuilder.materialsByName.get('Red'), layer: newBuilder.layersByName.get('Roof') }
    );
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.materials.length).toBe(1); // still just "Red" - reused, not duplicated
    expect(rebuilt.root.faces.length).toBe(2);
  });

  it('returns definitions by name, directly usable for a new placement', () => {
    const builder = create();
    const wheel = builder.addComponentDefinition('Wheel', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    });
    builder.addInstance(wheel, { translation: [0, 0, 0] });

    const { builder: newBuilder, definitions } = openExisting(toBuffer(builder.toBytes()));
    expect(definitions.has('Wheel')).toBe(true);
    newBuilder.addInstance(definitions.get('Wheel')!, { translation: [100, 0, 0] });
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.definitions.size).toBe(1); // still just one Wheel definition
    expect(rebuilt.root.instances.length).toBe(2); // but now placed twice
  });

  it('replays nested and root construction guides (including guide-only definitions)', () => {
    const builder = create();
    const nested = builder.addComponentDefinition('GuideOnly', (def) => {
      def.addConstructionPoint([4, 5, 6]);
      def.addConstructionLine([0, 0, 2], { direction: [0, 1, 0] });
      def.addConstructionLine([1, 1, 1], { point2: [2, 2, 2] });
    });
    builder.addInstance(nested);
    builder.addConstructionPoint([7, 8, 9]);
    builder.addConstructionLine([0, 0, 0], { point2: [10, 0, 0] });

    const { builder: newBuilder, warnings, definitions } = openExisting(toBuffer(builder.toBytes()));
    expect(warnings).toEqual([]);
    expect(definitions.has('GuideOnly')).toBe(true);

    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.root.constructionPoints).toHaveLength(1);
    expect(rebuilt.root.constructionPoints[0].position).toEqual([7, 8, 9]);
    expect(rebuilt.root.constructionLines).toHaveLength(1);
    expect(rebuilt.root.constructionLines[0].end).toEqual([10, 0, 0]);

    const group = [...rebuilt.definitions.values()].find((d) => d.name === 'GuideOnly')!;
    expect(group).toBeDefined();
    expect(group.constructionPoints).toHaveLength(1);
    expect(group.constructionPoints[0].position).toEqual([4, 5, 6]);
    expect(group.constructionLines).toHaveLength(2);
    expect(group.constructionLines[0].start).toBeNull();
    expect(group.constructionLines[0].end).toBeNull();
    expect(group.constructionLines[1].start![0]).toBeCloseTo(1, 6);
    expect(group.constructionLines[1].end![0]).toBeCloseTo(2, 6);
  });

  it('replays guide hidden flag and layer', () => {
    const builder = create();
    const guides = builder.addLayer('Guides');
    const nested = builder.addComponentDefinition('NestedGuides', (def) => {
      def.addConstructionPoint([2, 3, 4], { layer: guides, hidden: true });
      def.addConstructionLine([0, 0, 0], { point2: [5, 0, 0], layer: guides, hidden: false });
    });
    builder.addInstance(nested);
    builder.addConstructionPoint([1, 2, 3], { hidden: true });
    builder.addConstructionLine([0, 0, 0], { point2: [12, 0, 0], layer: guides, hidden: true });

    const { builder: newBuilder, warnings } = openExisting(toBuffer(builder.toBytes()));
    expect(warnings).toEqual([]);
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    expect(rebuilt.root.constructionPoints[0].hidden).toBe(true);
    expect(rebuilt.root.constructionPoints[0].layer).toBe('');
    expect(rebuilt.root.constructionLines[0].hidden).toBe(true);
    expect(rebuilt.root.constructionLines[0].layer).toBe('Guides');

    const defn = [...rebuilt.definitions.values()].find((d) => d.name === 'NestedGuides')!;
    expect(defn.constructionPoints[0].layer).toBe('Guides');
    expect(defn.constructionPoints[0].hidden).toBe(true);
    expect(defn.constructionLines[0].layer).toBe('Guides');
    expect(defn.constructionLines[0].hidden).toBe(false);
  });

  it('a genuinely new material/layer/definition/group is rejected after replay', () => {
    const builder = create();
    builder.addFace(SQUARE);

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    expect(() => newBuilder.addMaterial('Chrome', [180, 180, 185])).toThrow(SkpWriteError);
    expect(() => newBuilder.addLayer('Extra')).toThrow(SkpWriteError);
    expect(() => newBuilder.addComponentDefinition('New', () => {})).toThrow(SkpWriteError);
    expect(() => newBuilder.addGroup(() => {}, { name: 'NewGroup' })).toThrow(SkpWriteError);
  });

  // Minimal 4x4 solid-color PNG (same generator as create.test.ts's Textures
  // suite - kept local here to avoid a cross-file test dependency). Shared
  // by every test in this describe block that needs a real texture.
  function makeTestPng(): Uint8Array {
    function crc32(buf: number[]): number {
      const table: number[] = [];
      for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
      }
      let crc = 0xffffffff;
      for (const b of buf) crc = table[(crc ^ b) & 0xff] ^ (crc >>> 8);
      return (crc ^ 0xffffffff) >>> 0;
    }
    function u32be(v: number): number[] {
      return [(v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];
    }
    function chunk(tag: number[], data: number[]): number[] {
      return [...u32be(data.length), ...tag, ...data, ...u32be(crc32([...tag, ...data]))];
    }
    const size = 4;
    const rgb = [200, 50, 50];
    const rawRows: number[][] = [];
    for (let y = 0; y < size; y++) {
      const row = [0];
      for (let x = 0; x < size; x++) row.push(...rgb);
      rawRows.push(row);
    }
    const rawData = rawRows.flat();
    let adler1 = 1;
    let adler2 = 0;
    for (const b of rawData) {
      adler1 = (adler1 + b) % 65521;
      adler2 = (adler2 + adler1) % 65521;
    }
    const deflate: number[] = [];
    deflate.push(1, rawData.length & 0xff, (rawData.length >> 8) & 0xff, ~rawData.length & 0xff, (~rawData.length >> 8) & 0xff, ...rawData);
    const zlibStream = [0x78, 0x01, ...deflate, (adler2 >> 8) & 0xff, adler2 & 0xff, (adler1 >> 8) & 0xff, adler1 & 0xff];
    const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    const ihdr = chunk([0x49, 0x48, 0x44, 0x52], [...u32be(size), ...u32be(size), 8, 2, 0, 0, 0]);
    const idat = chunk([0x49, 0x44, 0x41, 0x54], zlibStream);
    const iend = chunk([0x49, 0x45, 0x4e, 0x44], []);
    return Uint8Array.from([...sig, ...ihdr, ...idat, ...iend]);
  }

  it('a positioned texture round-trips', () => {
    const builder = create();
    const png = makeTestPng();
    const brick = builder.addTextureMaterial('Brick', png, 'brick.png');
    builder.addFace(SQUARE, {
      material: brick,
      frontUv: [
        [[0.0, 0.0, 0.0], [0.0, 0.0]],
        [[50.0, 0.0, 0.0], [1.0, 0.0]],
        [[0.0, 50.0, 0.0], [0.0, 1.0]],
      ],
    });

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    const face = rebuilt.root.faces[0];
    expect(face.uvTransform).not.toBeNull();
    expect(rebuilt.materials[0].texture).not.toBeNull();
    expect(Array.from(rebuilt.materials[0].texture!.data as Uint8Array)).toEqual(Array.from(png));
  });

  it('a face with a hole round-trips without a "hole" warning', () => {
    const wall: Point3[] = [[0, 0, 0], [200, 0, 0], [200, 100, 0], [0, 100, 0]];
    const window: Point3[] = [[80, 30, 0], [120, 30, 0], [120, 70, 0], [80, 70, 0]];
    const builder = create();
    builder.addFace(wall, { holes: [window] });

    const { builder: newBuilder, warnings } = openExisting(toBuffer(builder.toBytes()));
    expect(warnings.some((w) => w.includes('hole'))).toBe(false);
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.root.faces[0].loops.length).toBe(2);
  });

  it('an empty source can still be saved after adding geometry', async () => {
    const { buildBlankV17 } = await import('../src/blank-document');
    const { builder: newBuilder } = openExisting(buildBlankV17().data);
    expect(() => newBuilder.toBytes()).toThrow(/no geometry/);
    newBuilder.addFace(SQUARE);
    expect(newBuilder.toBytes().length).toBeGreaterThan(0);
  });

  it('preserves the opened classic file defaults instead of substituting OpenSKP defaults', async () => {
    const fs = await import('fs');
    const { buildBlankV17, extractClassicDefaults, packAbgr } = await import('../src/blank-document');
    const { SkpBuilder } = await import('../src/create');

    const capillaPath = path.join(FIXTURES, 'capilla_quiroz_v17.skp');
    if (fs.existsSync(capillaPath)) {
      const origRaw = new Uint8Array(fs.readFileSync(capillaPath));
      const origModel = parseSkp(toBuffer(origRaw));
      const origDef = extractClassicDefaults(origRaw, origModel);

      const { builder: rebBuilder } = openExisting(capillaPath);
      const rebBytes = rebBuilder.toBytes();
      const rebModel = parseSkp(toBuffer(rebBytes));
      const rebDef = extractClassicDefaults(rebBytes, rebModel);

      expect(rebModel.faceFrontColor).toEqual(origModel.faceFrontColor);
      expect(rebModel.faceBackColor).toEqual(origModel.faceBackColor);
      expect(rebModel.colorByTag).toBe(origModel.colorByTag);
      expect(rebModel.layers[0].color).toEqual(origModel.layers[0].color);
      expect(rebDef.city).toBe('Barcelona');
      expect(rebDef.country).toBe(origDef.country);
      expect(rebDef.savedStyleName).toBe(origDef.savedStyleName);
      expect(rebDef.cameraEye[0]).toBeCloseTo(origDef.cameraEye[0], 6);
      expect(rebDef.cameraEye[1]).toBeCloseTo(origDef.cameraEye[1], 6);
      expect(rebDef.cameraEye[2]).toBeCloseTo(origDef.cameraEye[2], 6);
      expect(rebDef.lengthUnit).toBe(origDef.lengthUnit);
      expect(rebDef.dimFontName).toBe(origDef.dimFontName);
      expect(rebDef.textFontName).toBe(origDef.textFontName);
    }

    const customItems = new Map<number, number>([
      [2002, packAbgr(210, 200, 190, 255)],
      [2003, packAbgr(90, 100, 110, 255)],
      [7011, 1.0],
    ]);
    const customBuilder = new SkpBuilder(
      buildBlankV17({
        modelGuid: '11223344-5566-4777-8899-aabbccddeeff',
        hasModelGuid: true,
        lengthUnit: 2,
        lengthPrecision: 1,
        cameraEye: [12, -34, 56],
        cameraPerspective: false,
        cameraOrthoHeight: 222,
        layer0Color: [10, 20, 30, 255],
        layer0Hidden: true,
        city: 'Zurich',
        country: 'Switzerland',
        dimFontName: 'Georgia',
        dimFontPointSize: 14,
        textFontName: 'Courier New',
        textFontPointSize: 11,
        savedStyleName: 'Custom Studio',
        savedStyleDescription: 'Opened file style.',
        savedStyleItems: customItems,
        workingStyleName: 'Custom Studio',
        workingStyleDescription: 'Opened file style.',
        workingStyleItems: new Map(customItems),
      })
    );
    customBuilder.addFace(SQUARE);
    const { builder: reopened } = openExisting(customBuilder.toBytes());
    const outBytes = reopened.toBytes();
    const outModel = parseSkp(toBuffer(outBytes));
    const got = extractClassicDefaults(outBytes, outModel);
    expect(got.modelGuid).toBe('11223344-5566-4777-8899-aabbccddeeff');
    expect(got.lengthUnit).toBe(2);
    expect(got.cameraPerspective).toBe(false);
    expect(outModel.faceFrontColor).toEqual([210, 200, 190]);
    expect(outModel.faceBackColor).toEqual([90, 100, 110]);
    expect(outModel.colorByTag).toBe(true);
    expect(outModel.layers[0].color).toEqual({ r: 10, g: 20, b: 30 });
    expect(outModel.layers[0].hidden).toBe(true);
    expect(got.city).toBe('Zurich');
    expect(got.dimFontName).toBe('Georgia');
    expect(got.textFontName).toBe('Courier New');
    expect(got.savedStyleName).toBe('Custom Studio');
  });

  it('per-edge flags collapse to a per-face approximation (documented gap)', () => {
    const builder = create();
    builder.addFace(SQUARE, { hiddenEdges: true, softEdges: true, smoothEdges: true });
    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.root.edges.every((e) => e.hidden && e.soft && e.smooth)).toBe(true);
  });

  it('a default-projected texture UV matches the source (not left corrupted)', () => {
    // Found via cross-language analysis (2026-08-28): replayMaterials wrote
    // every rebuilt texture material with the library's (until now)
    // corrupted default applied height, and replayUv only replayed a
    // face's UV when it already had an explicit uvTransform - leaving a
    // DEFAULT-projected textured face's material (and thus its real
    // SketchUp rendering) corrupted end to end. Both are fixed; this
    // checks the actual rendered UV at every vertex matches, not just
    // "some texture data round-tripped".
    const png = makeTestPng();
    const builder = create();
    const brick = builder.addTextureMaterial('Brick', png, 'brick.png');
    builder.addFace(SQUARE, { material: brick }); // no frontUv - default projection

    const source = parseSkp(toBuffer(builder.toBytes()));
    const { builder: newBuilder, warnings } = openExisting(toBuffer(builder.toBytes()));
    expect(warnings.some((w) => w.includes('tile size'))).toBe(false);
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    function faceUvs(model: SkpModel): [number, number][] {
      const mat = model.materials[0];
      const face = model.root.faces[0];
      const edges = new Map<number, [number | null, number | null]>();
      for (const e of model.root.edges) edges.set(e.id, [e.v1Id, e.v2Id]);
      const vids = reconstructLoopVertices(face.loops[0], edges);
      const verticesById = new Map(model.root.vertices.map((v) => [v.id, v]));
      const pts: Point3[] = vids.map((v) => {
        const vertex = verticesById.get(v)!;
        return [vertex.x, vertex.y, vertex.z];
      });
      const { xr, yr } = faceUvBasis(face.normal as [number, number, number]);
      const tileW = mat.texture!.width || 1.0;
      const tileH = mat.texture!.height || 1.0;
      return pts.map((p) => computeFaceUv(p, xr, yr, face.uvTransform, tileW, tileH));
    }

    const sourceUvs = faceUvs(source);
    const rebuiltUvs = faceUvs(rebuilt);
    expect(rebuiltUvs.length).toBe(sourceUvs.length);
    for (let i = 0; i < sourceUvs.length; i++) {
      expect(rebuiltUvs[i][0]).toBeCloseTo(sourceUvs[i][0], 6);
      expect(rebuiltUvs[i][1]).toBeCloseTo(sourceUvs[i][1], 6);
    }
  });

  it('a genuinely empty instance name is preserved, not replaced', () => {
    // Found via cross-language analysis (2026-08-28): addInstance's own
    // `name ?? definition.name` fallback and replayInstance's
    // `inst.name || undefined` both silently replaced a genuinely empty
    // instance name with its definition's name - a real difference, not
    // cosmetic (a later rename of the definition would no longer show
    // through).
    const builder = create();
    const box = builder.addComponentDefinition('Box', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    });
    builder.addInstance(box, { name: '', translation: [0, 0, 0] });

    const source = parseSkp(toBuffer(builder.toBytes()));
    expect(source.root.instances[0].name).toBe('');

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.root.instances[0].name).toBe('');
  });

  it('a genuinely empty definition name is preserved, not replaced', () => {
    // Found via cross-language analysis (2026-08-28), same bug class as
    // the empty instance name case above: `defn.name || \`Definition${defId}\`
    // silently replaced a genuinely empty definition name with a
    // fabricated one. SketchUp Groups are internally just unnamed
    // component definitions (unlike Components, which SketchUp
    // auto-names), so an empty name is common in real files.
    const builder = create();
    const box = builder.addComponentDefinition('', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    });
    builder.addInstance(box, { translation: [0, 0, 0] });

    const source = parseSkp(toBuffer(builder.toBytes()));
    expect(Array.from(source.definitions.values())[0].name).toBe('');

    const { builder: newBuilder } = openExisting(toBuffer(builder.toBytes()));
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(Array.from(rebuilt.definitions.values())[0].name).toBe('');
  });

  it('skips definitions whose only guides cannot be replayed', () => {
    const builder = create();
    const half = builder.addComponentDefinition('Half', (def) => {
      def.addConstructionLine([0, 0, 0], { point2: [12345, 0, 0] });
    });
    const zero = builder.addComponentDefinition('Zero', (def) => {
      def.addConstructionLine([0, 0, 0], { point2: [54321, 0, 0] });
    });
    builder.addFace([[0, 0, 0], [10, 0, 0], [0, 10, 0]]);
    builder.addInstance(half);
    builder.addInstance(zero);

    const raw = new Uint8Array(builder.toBytes());
    const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
    const patchF64 = (target: number, replacement: number) => {
      const needle = new Uint8Array(8);
      new DataView(needle.buffer).setFloat64(0, target, true);
      for (let i = 0; i + 8 <= raw.length; i++) {
        let match = true;
        for (let j = 0; j < 8; j++) {
          if (raw[i + j] !== needle[j]) {
            match = false;
            break;
          }
        }
        if (match) {
          dv.setFloat64(i, replacement, true);
          return;
        }
      }
      throw new Error(`f64 ${target} not found`);
    };
    patchF64(12345, 1e30);
    patchF64(54321, 0);

    const { builder: newBuilder, warnings, definitions } = openExisting(toBuffer(raw));
    expect(definitions['Half']).toBeUndefined();
    expect(definitions['Zero']).toBeUndefined();
    expect(warnings.some((w) => w.includes('definition "Half": skipped'))).toBe(true);
    expect(warnings.some((w) => w.includes('definition "Zero": skipped'))).toBe(true);
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));
    expect(rebuilt.root.faces.length).toBe(1);
    expect(rebuilt.definitions.size).toBe(0);
  });
});

describe('Real-world fixtures (non-writer-authored)', () => {
  // The true stress test for edit.ts, since every test above only
  // exercises content this package's own writer already produces (a much
  // narrower subset of what real SketchUp files contain).
  const fixtures = ['capilla_quiroz_v17.skp', 'gondola_v20.skp'];

  for (const fixtureName of fixtures) {
    it(`round-trips ${fixtureName} without crashing`, () => {
      const fixturePath = path.join(FIXTURES, fixtureName);
      if (!fs.existsSync(fixturePath)) return; // skip if not present, same as Python's suite
      const { builder: newBuilder } = openExisting(fixturePath);
      const data = newBuilder.toBytes();
      // Self-parses without throwing - the authoritative "is this
      // structurally valid" check for a file this large/real.
      expect(() => parseSkp(toBuffer(data))).not.toThrow();
    }, 30000);
  }

  it('capilla_quiroz_v17.skp preserves almost all geometry', () => {
    const fixturePath = path.join(FIXTURES, 'capilla_quiroz_v17.skp');
    if (!fs.existsSync(fixturePath)) return;
    const origBuf = fs.readFileSync(fixturePath);
    const orig = parseSkp(toBuffer(new Uint8Array(origBuf.buffer, origBuf.byteOffset, origBuf.byteLength)));
    const { builder: newBuilder } = openExisting(fixturePath);
    const rebuilt = parseSkp(toBuffer(newBuilder.toBytes()));

    let origTotal = orig.root.faces.length;
    for (const d of orig.definitions.values()) origTotal += d.faces.length;
    let rebuiltTotal = rebuilt.root.faces.length;
    for (const d of rebuilt.definitions.values()) rebuiltTotal += d.faces.length;

    // At most a handful of faces (e.g. a degenerate UV correspondence) are
    // expected to be skipped, never a large fraction - a big drop would
    // indicate silent corruption, not a legitimately-scoped gap.
    expect(rebuiltTotal).toBeGreaterThanOrEqual(origTotal - 5);
    expect(rebuilt.root.instances.length).toBe(orig.root.instances.length);
    expect(rebuilt.definitions.size).toBe(orig.definitions.size);
  }, 30000);

  it('preserves texture filenames (including empty) and writes no temp path in edit or codegen', () => {
    const tmpDir = os.tmpdir().replace(/[/\\]+$/, '');
    const assertNoTempDir = (bytes: Uint8Array) => {
      const buf = Buffer.from(bytes);
      expect(buf.indexOf(Buffer.from(tmpDir, 'utf8'))).toBe(-1);
      expect(buf.indexOf(Buffer.from(tmpDir, 'utf16le'))).toBe(-1);
    };

    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2, 3]);
    const srcBuilder = create();
    const m1 = srcBuilder.addTextureMaterial('Concrete', png, 'Polished Concrete Old.jpg');
    const m2 = srcBuilder.addTextureMaterial('Nameless', png, '');
    srcBuilder.addImage(png, 20, 10, { texturePath: 'Poster.png' });
    srcBuilder.addFace(SQUARE, { material: m1 });
    srcBuilder.addFace(
      [
        [200, 0, 0],
        [300, 0, 0],
        [300, 100, 0],
        [200, 100, 0],
      ],
      { material: m2 }
    );
    const srcPath = path.join(os.tmpdir(), `openskp_ts_667_${process.pid}.skp`);
    fs.writeFileSync(srcPath, srcBuilder.toBytes());
    try {
      const orig = parseSkp(toBuffer(fs.readFileSync(srcPath)));
      expect(orig.materials.find((m) => m.name === '__openskp_image_2')!.texture!.filename).toBe('Poster.png');
      const origNamelessName = orig.materials.find((m) => m.name === 'Nameless')!.texture!.filename;
      expect(origNamelessName).toBe('Nameless.png');

      const { builder: edited } = openExisting(srcPath);
      const savedBytes = edited.toBytes();
      assertNoTempDir(savedBytes);
      const rebuilt = parseSkp(toBuffer(savedBytes));
      expect(rebuilt.materials.find((m) => m.name === 'Concrete')!.texture!.filename).toBe(
        'Polished Concrete Old.jpg'
      );
      expect(rebuilt.materials.find((m) => m.name === 'Nameless')!.texture!.filename).toBe(origNamelessName);

      // Also test when a material in the model has an empty filename string ("").
      orig.materials.find((m) => m.name === 'Nameless')!.texture!.filename = '';
      const code = toTypeScriptCode(orig);
      const body = code.replace(/^import .*;\n/m, '').replace(/export function build/, 'function build');
      const factory = new Function('create', 'atob', `${body}\nreturn build();`);
      const regenBytes: Uint8Array = factory(create, atob);
      assertNoTempDir(regenBytes);
      const regen = parseSkp(toBuffer(regenBytes));
      expect(regen.materials.find((m) => m.name === 'Concrete')!.texture!.filename).toBe(
        'Polished Concrete Old.jpg'
      );
      expect(regen.materials.find((m) => m.name === 'Nameless')!.texture!.filename).toBe('Nameless.png');
    } finally {
      if (fs.existsSync(srcPath)) fs.unlinkSync(srcPath);
    }
  });

  it('preserves pre-2020 derived units, SU3-SU8 settings, DisplayShadows, GeoReference, and TIFF textures', async () => {
    const {
      SkpBuilder,
    } = await import('../src/create');
    const {
      buildBlankV17,
      defaultClassicDefaults,
      extractClassicDefaults,
      packAbgr,
    } = await import('../src/blank-document');

    // 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
    const capPath = path.join(FIXTURES, 'capilla_quiroz_v17.skp');
    const { builder: capBuilder } = openExisting(capPath);
    const capBytes = capBuilder.toBytes();
    const capModel = parseSkp(toBuffer(capBytes));
    const capDef = extractClassicDefaults(capBytes, capModel);
    expect(capDef.lengthUnit).toBe(4);
    expect(capDef.areaUnit).toBe(4);
    expect(capDef.volumeUnit).toBe(4);
    expect(capDef.areaPrecision).toBe(2);
    expect(capDef.volumePrecision).toBe(2);
    expect(capDef.displayShadows).toBe(true);

    // 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and CRenderingOptions.
    const v3Path = path.join(FIXTURES, 'legacy_v3_synthetic.skp');
    const { builder: v3Builder } = openExisting(v3Path);
    const v3Bytes = v3Builder.toBytes();
    const v3Model = parseSkp(toBuffer(v3Bytes));
    const v3Def = extractClassicDefaults(v3Bytes, v3Model);
    expect(v3Def.cameraEye[0]).toBeCloseTo(100.0, 6);
    expect(v3Def.cameraEye[1]).toBeCloseTo(-100.0, 6);
    expect(v3Def.cameraEye[2]).toBeCloseTo(100.0, 6);
    expect(v3Def.cameraPerspective).toBe(false);
    expect(v3Def.savedStyleName).toBe('Style');
    expect(v3Def.savedStyleDescription).toBe('');
    expect(v3Def.city).toBe('Boulder (CO)');
    expect(v3Def.country).toBe('USA');
    expect(v3Def.shadowTime).toBe(1782048600);
    expect(v3Def.savedStyleItems.get(1009)).toBe(4);
    expect(v3Def.savedStyleItems.get(1011)).toBe(5);
    expect(v3Def.lengthFormat).toBe(1);
    expect(v3Def.lengthPrecision).toBe(4);
    expect(v3Def.areaPrecision).toBe(2);
    expect(v3Def.volumePrecision).toBe(2);

    // 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
    for (const fname of ['color_by_tag_v4.skp', 'color_by_tag_v6.skp']) {
      const { builder: oldBuilder } = openExisting(path.join(FIXTURES, fname));
      const oldBytes = oldBuilder.toBytes();
      const oldModel = parseSkp(toBuffer(oldBytes));
      const oldDef = extractClassicDefaults(oldBytes, oldModel);
      expect(oldModel.colorByTag).toBe(true);
      expect(oldDef.savedStyleName).toBe('Style');
      expect(oldDef.savedStyleDescription).toBe('');
      expect(oldDef.lengthFormat).toBe(1);
      expect(oldDef.lengthPrecision).toBe(4);
      expect(oldDef.areaPrecision).toBe(2);
      expect(oldDef.volumePrecision).toBe(2);
      expect(oldDef.transitionTime).toBeCloseTo(1.5, 6);
      expect(oldDef.loopSlideshow).toBe(true);
      expect(oldDef.slideTime).toBeCloseTo(1.0, 6);
      expect(oldDef.savedStyleItems.get(1009)).toBe(4);
      expect(oldDef.savedStyleItems.get(1011)).toBe(5);
    }

    // 2c, 3 & 4. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32),
    // non-style CRenderingOptions, and GeoReference dictionary.
    const savedFront = packAbgr(212, 188, 140, 255);
    const workFront = packAbgr(195, 175, 130, 255);
    const savedBg = packAbgr(235, 240, 245, 255);
    const su8Defaults = defaultClassicDefaults();
    su8Defaults.savedStyleName = 'SU8 Architectural';
    su8Defaults.savedStyleDescription = 'SketchUp 8 style with kind=5 colours.';
    su8Defaults.workingStyleName = 'SU8 Working';
    su8Defaults.workingStyleDescription = 'Modified SU8 working style.';
    su8Defaults.savedStyleItems.set(1002, 1);
    su8Defaults.savedStyleItems.set(2001, 2);
    su8Defaults.savedStyleItems.set(2002, savedFront);
    su8Defaults.savedStyleItems.set(4000, savedBg);
    su8Defaults.workingStyleItems.set(1002, 1);
    su8Defaults.workingStyleItems.set(2001, 2);
    su8Defaults.workingStyleItems.set(2002, workFront);
    su8Defaults.workingStyleItems.set(4000, savedBg);
    su8Defaults.displayShadows = true;
    su8Defaults.displayFog = true;
    su8Defaults.fogColor = [180, 190, 200, 255];
    su8Defaults.fogUseBkColor = false;
    su8Defaults.fogStartDist = 25.0;
    su8Defaults.fogEndDist = 250.0;
    su8Defaults.inactiveFade = 0.4;
    su8Defaults.instanceFade = 0.6;
    su8Defaults.inactiveHidden = true;
    su8Defaults.displayDims = false;
    su8Defaults.showViewName = false;
    su8Defaults.geoReferenceEntries = [
      ['Latitude', 0x06, 37.7749],
      ['LocationSource', 0x0a, 'Google Earth'],
      ['Longitude', 0x06, -122.4194],
      ['UsesGeoReferencing', 0x07, true],
    ];

    const su8Builder = new SkpBuilder(buildBlankV17(su8Defaults));
    su8Builder.addFace(SQUARE);
    const rawSu8 = new Uint8Array(su8Builder.toBytes());
    const dvSu8 = new DataView(rawSu8.buffer, rawSu8.byteOffset, rawSu8.byteLength);
    const marker = [0xff, 0xfe, 0xff, 0x00, 0x03, 0x00, 0x00, 0x00, 0xff, 0xfe, 0xff];
    const colorPids = new Set([1014, 2002, 2003, 4000, 4001, 4003, 7000, 7001, 7002, 7003, 7004, 7005]);
    let sPos = 0;
    let patched = 0;
    while (sPos + marker.length <= rawSu8.length) {
      let idx = -1;
      for (let i = sPos; i + marker.length <= rawSu8.length; i++) {
        let ok = true;
        for (let j = 0; j < marker.length; j++) {
          if (rawSu8[i + j] !== marker[j]) {
            ok = false;
            break;
          }
        }
        if (ok) {
          idx = i;
          break;
        }
      }
      if (idx < 0) break;
      rawSu8[idx + 4] = 1; // fmt_ver = 1 (SketchUp 8)
      let p = idx + 8;
      for (let s = 0; s < 2; s++) p += 4 + rawSu8[p + 3] * 2;
      const cnt = dvSu8.getUint32(p, true);
      p += 4;
      for (let k = 0; k < cnt; k++) {
        const pid = dvSu8.getUint32(p, true);
        const valid = dvSu8.getUint32(p + 4, true);
        p += 8;
        if (valid === 0) continue;
        const kind = dvSu8.getUint32(p, true);
        if (colorPids.has(pid) && kind === 4) dvSu8.setUint32(p, 5, true);
        else if ((pid === 1002 || pid === 2001) && kind === 4) dvSu8.setUint32(p, 3, true);
        p += 4 + (kind === 1 ? 1 : kind === 7 ? 8 : 4);
      }
      patched++;
      sPos = p;
    }
    expect(patched).toBe(2);

    const { builder: su8ReBuilder } = openExisting(toBuffer(rawSu8));
    const su8ReBytes = su8ReBuilder.toBytes();
    const su8Model = parseSkp(toBuffer(su8ReBytes));
    const su8Def = extractClassicDefaults(su8ReBytes, su8Model);
    expect(su8Def.savedStyleName).toBe('SU8 Architectural');
    expect(su8Def.workingStyleName).toBe('SU8 Working');
    expect(su8Def.savedStyleItems.get(2002)).toBe(savedFront);
    expect(su8Def.workingStyleItems.get(2002)).toBe(workFront);
    expect(su8Def.savedStyleItems.get(4000)).toBe(savedBg);
    expect(su8Model.faceFrontColor).toEqual([195, 175, 130]);
    expect(su8Def.displayShadows).toBe(true);
    expect(su8Def.displayFog).toBe(true);
    expect(su8Def.fogColor).toEqual([180, 190, 200, 255]);
    expect(su8Def.fogUseBkColor).toBe(false);
    expect(su8Def.fogStartDist).toBeCloseTo(25.0, 6);
    expect(su8Def.fogEndDist).toBeCloseTo(250.0, 6);
    expect(su8Def.inactiveFade).toBeCloseTo(0.4, 6);
    expect(su8Def.instanceFade).toBeCloseTo(0.6, 6);
    expect(su8Def.inactiveHidden).toBe(true);
    expect(su8Def.displayDims).toBe(false);
    expect(su8Def.showViewName).toBe(false);
    const geoMap = new Map(su8Def.geoReferenceEntries.map(([k, , v]) => [k, v]));
    expect(geoMap.get('UsesGeoReferencing')).toBe(true);
    expect(geoMap.get('LocationSource')).toBe('Google Earth');
    expect(geoMap.get('Latitude') as number).toBeCloseTo(37.7749, 6);

    const provPath = path.join(__dirname, '..', '..', 'python', 'tests', 'fixtures', 'provenance_traces_2017.skp');
    if (fs.existsSync(provPath)) {
      const { builder: provBuilder } = openExisting(provPath);
      const provBytes = provBuilder.toBytes();
      const provDef = extractClassicDefaults(provBytes, parseSkp(toBuffer(provBytes)));
      const provGeo = new Map(provDef.geoReferenceEntries.map(([k, , v]) => [k, v]));
      expect(provGeo.get('UsesGeoReferencing')).toBe(true);
      expect(provGeo.get('LocationSource')).toBe('Google Earth');
    }

    // 5. TIFF texture carry-through on texture_tiff_2017.skp + LE/BE TIFF addTextureMaterial.
    const tifPath = path.join(FIXTURES, 'texture_tiff_2017.skp');
    const tifOrig = parseSkp(toBuffer(fs.readFileSync(tifPath)));
    const { builder: tifBuilder } = openExisting(tifPath);
    const tifRebuilt = parseSkp(toBuffer(tifBuilder.toBytes()));
    expect(tifRebuilt.materials.length).toBe(1);
    expect(tifRebuilt.materials[0].name).toBe('Tex_TIF');
    expect(tifRebuilt.materials[0].texture!.filename).toBe('C:/tx/tex.tif');
    expect(Array.from(tifRebuilt.materials[0].texture!.data as Uint8Array)).toEqual(
      Array.from(tifOrig.materials[0].texture!.data as Uint8Array)
    );
    expect(tifRebuilt.materials[0].texture!.width).toBeCloseTo(100.0, 6);
    expect(tifRebuilt.materials[0].texture!.height).toBeCloseTo(100.0, 6);

    const leTif = new Uint8Array([0x49, 0x49, 0x2a, 0x00, 8, 0, 0, 0, 0, 0, 0, 0]);
    const beTif = new Uint8Array([0x4d, 0x4d, 0x00, 0x2a, 0, 0, 0, 8, 0, 0, 0, 0]);
    const tb = create();
    const mLe = tb.addTextureMaterial('TiffLE', leTif, '');
    const mBe = tb.addTextureMaterial('TiffBE', beTif, 'custom_be.tiff');
    tb.addFace(SQUARE, { material: mLe });
    tb.addFace([[200, 0, 0], [300, 0, 0], [300, 100, 0]], { material: mBe });
    const tbParsed = parseSkp(toBuffer(tb.toBytes()));
    const leMat = tbParsed.materials.find((m) => m.name === 'TiffLE')!.texture!;
    const beMat = tbParsed.materials.find((m) => m.name === 'TiffBE')!.texture!;
    expect(leMat.filename).toBe('TiffLE.tif');
    expect(Array.from((leMat.data as Uint8Array).slice(0, 4))).toEqual([0x49, 0x49, 0x2a, 0x00]);
    expect(beMat.filename).toBe('custom_be.tiff');
    expect(Array.from((beMat.data as Uint8Array).slice(0, 4))).toEqual([0x4d, 0x4d, 0x00, 0x2a]);
  }, 30000);

  it('preserves all attribute dictionaries and all 13 typed-value kinds across all 7 owner kinds', async () => {
    const {
      SkpBuilder,
      attrNull,
      attrByte,
      attrShort,
      attrInt32,
      attrFloat,
      attrDouble,
      attrBool,
      attrColor,
      attrTime,
      attrString,
      attrArray,
      attrLength,
      attrPoint3d,
      attrVector3d,
    } = await import('../src/create');
    const { buildBlankV17, encodeClassicAttrDicts } = await import('../src/blank-document');

    const png = Uint8Array.from([
      0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
      0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
      0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53, 0xde,
      0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0xf8, 0xcf, 0xc0, 0x00, 0x00, 0x03, 0x01, 0x01, 0x00, 0xc9, 0xfe, 0x92, 0xef,
      0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
    ]);

    const studioDict = {
      null_v: attrNull(),
      byte_v: attrByte(42),
      short_v: attrShort(-1234),
      int_v: attrInt32(-123456789),
      float_v: attrFloat(3.25),
      double_v: attrDouble(-42.125),
      whole_double: attrDouble(25.0),
      bool_t: attrBool(true),
      bool_f: attrBool(false),
      color_v: attrColor(12, 34, 56, 200),
      time_v: attrTime(1700000123),
      str_v: attrString('made-up-text'),
      empty_str: attrString(''),
      len_v: attrLength(18.5),
      pt_v: attrPoint3d(1.0, 2.0, 3.0),
      vec_v: attrVector3d(0.0, -1.0, 0.5),
      nested_arr: attrArray([
        attrInt32(1),
        attrString('two'),
        attrArray([attrBool(true), attrColor(1, 2, 3, 255)]),
      ]),
      empty_arr: attrArray([]),
    };

    const doc = buildBlankV17({
      modelAttributeDicts: encodeClassicAttrDicts([
        ['StudioConfig', studioDict],
        ['RenderPreset', { quality: attrString('draft'), samples: attrInt32(16) }],
        ['', { unnamed_dict_key: attrString('present') }],
        ['EmptyBag', {}],
      ]),
      layer0AttributeDicts: encodeClassicAttrDicts([
        ['BaseTagInfo', { default_zone: attrString('core'), locked_flag: attrBool(false) }],
      ]),
    });

    const src = new SkpBuilder(doc);
    const matSolid = src.addMaterial('PaintA', [180, 90, 40], {
      attributeDicts: [['FinishSpec', { coat: 'matte', layers: 2, tint: attrColor(180, 90, 40, 255) }]],
    });
    const matTex = src.addTextureMaterial('TileB', png, 'tile_b.png', 10.0, 10.0, undefined, {
      attributeDicts: [['TileSpec', { grout_mm: attrFloat(2.5), sealed: attrBool(true) }]],
    });
    const tagZone = src.addLayer('ZoneNorth', {
      color: [30, 120, 200],
      attributeDicts: [['ZoneMeta', { code: attrShort(7), label: 'north' }]],
    });

    const widgetDef = src.addComponentDefinition(
      'WidgetDef',
      (def) => {
        def.addFace(SQUARE, {
          material: matSolid,
          attributeDicts: [['CompFaceMeta', { panel_index: attrByte(3) }]],
        });
      },
      {
        attributeDicts: [
          ['PartCatalog', { sku: 'WDG-01', mass_kg: attrDouble(4.0), origin: attrPoint3d(0.0, 0.0, 1.0) }],
          ['PartAudit', { checked: attrBool(true), stamp: attrTime(1710000000) }],
        ],
      }
    );

    src.addGroup(
      (grp) => {
        grp.addFace(SQUARE, { material: matTex });
      },
      {
        name: 'CrateGroup',
        translation: [0.0, 150.0, 0.0],
        attributeDicts: [
          ['GroupNote', { role: 'crate', axis: attrVector3d(1.0, 0.0, 0.0) }],
          ['GroupExtra', { tags: attrArray([attrString('fragile'), attrString('top')]) }],
        ],
      }
    );

    src.addInstance(widgetDef, {
      name: 'WidgetPlacement',
      translation: [120.0, 0.0, 0.0],
      layer: tagZone,
      attributeDicts: [['InstanceNote', { bay: 'B2', active: attrBool(true), offset: attrLength(6.0) }]],
    });

    src.addFace(
      [[0.0, -120.0, 0.0], [80.0, -120.0, 0.0], [80.0, -40.0, 0.0], [0.0, -40.0, 0.0]],
      {
        material: matTex,
        frontUv: [
          [[0.0, -120.0, 0.0], [0.0, 0.0]],
          [[80.0, -120.0, 0.0], [2.0, 0.0]],
          [[0.0, -40.0, 0.0], [0.0, 2.0]],
        ],
        attributeDicts: [['RootFaceMeta', { uv_pinned: attrBool(true), area_hint: attrDouble(6400.0) }]],
      }
    );

    const { builder: rebBuilder, warnings } = openExisting(toBuffer(src.toBytes()));
    expect(warnings).toEqual([]);
    rebBuilder.addFace([[300, 0, 0], [320, 0, 0], [320, 20, 0], [300, 20, 0]]);
    const rebuilt = parseSkp(toBuffer(rebBuilder.toBytes()));

    // 1. Model attribute dictionaries & exact typed-value kinds.
    const modelTyped = new Map(rebuilt.typedAttributeDictionaries ?? []);
    expect([...modelTyped.keys()]).toEqual(['StudioConfig', 'RenderPreset', '', 'EmptyBag']);
    expect(modelTyped.get('StudioConfig')).toEqual(studioDict);
    expect(modelTyped.get('StudioConfig')!.whole_double).toEqual(attrDouble(25.0));
    expect(modelTyped.get('RenderPreset')).toEqual({ quality: attrString('draft'), samples: attrInt32(16) });
    expect(modelTyped.get('')).toEqual({ unnamed_dict_key: attrString('present') });
    expect(modelTyped.get('EmptyBag')).toEqual({});

    // 2. Layers (single Layer0 + ZoneNorth, both preserving dictionaries).
    expect(rebuilt.layers.map((l) => l.name)).toEqual(['Layer0', 'ZoneNorth']);
    const layer0 = rebuilt.layers.find((l) => l.name === 'Layer0')!;
    const zoneNorth = rebuilt.layers.find((l) => l.name === 'ZoneNorth')!;
    expect(layer0.typedAttributeDictionaries).toEqual([
      ['BaseTagInfo', { default_zone: attrString('core'), locked_flag: attrBool(false) }],
    ]);
    expect(zoneNorth.typedAttributeDictionaries).toEqual([
      ['ZoneMeta', { code: attrShort(7), label: attrString('north') }],
    ]);

    // 3. Materials (solid and textured).
    const paintA = rebuilt.materials.find((m) => m.name === 'PaintA')!;
    const tileB = rebuilt.materials.find((m) => m.name === 'TileB')!;
    expect(paintA.typedAttributeDictionaries).toEqual([
      ['FinishSpec', { coat: attrString('matte'), layers: attrInt32(2), tint: attrColor(180, 90, 40, 255) }],
    ]);
    expect(tileB.typedAttributeDictionaries).toEqual([
      ['TileSpec', { grout_mm: attrFloat(2.5), sealed: attrBool(true) }],
    ]);

    // 4. Component definition + nested face.
    const wdef = [...rebuilt.definitions.values()].find((d) => d.name === 'WidgetDef')!;
    expect(wdef.isGroup).toBe(false);
    expect(wdef.typedAttributeDictionaries).toEqual([
      ['PartCatalog', { sku: attrString('WDG-01'), mass_kg: attrDouble(4.0), origin: attrPoint3d(0.0, 0.0, 1.0) }],
      ['PartAudit', { checked: attrBool(true), stamp: attrTime(1710000000) }],
    ]);
    expect(wdef.faces[0].typedAttributeDictionaries).toEqual([
      ['CompFaceMeta', { panel_index: attrByte(3) }],
    ]);

    // 5. Component instance vs group instance.
    const widgetInst = rebuilt.root.instances.find((i) => i.name === 'WidgetPlacement')!;
    const crateInst = rebuilt.root.instances.find((i) => i.name === 'CrateGroup')!;
    expect(widgetInst.isGroup).toBe(false);
    expect(widgetInst.typedAttributeDictionaries).toEqual([
      ['InstanceNote', { bay: attrString('B2'), active: attrBool(true), offset: attrLength(6.0) }],
    ]);
    expect(crateInst.isGroup).toBe(true);
    expect(rebuilt.definitions.get(crateInst.refIdx)!.isGroup).toBe(true);
    expect(crateInst.typedAttributeDictionaries).toEqual([
      ['GroupNote', { role: attrString('crate'), axis: attrVector3d(1.0, 0.0, 0.0) }],
      ['GroupExtra', { tags: attrArray([attrString('fragile'), attrString('top')]) }],
    ]);

    // 6. Root textured face with frontUv + attributes.
    const attributedRootFaces = rebuilt.root.faces.filter(
      (f) => (f.typedAttributeDictionaries ?? []).length > 0
    );
    expect(attributedRootFaces.map((f) => f.typedAttributeDictionaries)).toEqual([
      [['RootFaceMeta', { uv_pinned: attrBool(true), area_hint: attrDouble(6400.0) }]],
    ]);
  });
});
