import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as zlib from 'zlib';
import * as openskp from '../src/index';
import {
  DEFAULT_VFF_TEMPLATE,
  SkpWriteError,
  VffBuilder,
  VffComponentDefinitionBuilder,
  attrArray,
  attrBool,
  attrDouble,
  attrInt32,
  attrLength,
  attrNull,
  attrPoint3d,
  attrString,
  attrTime,
  attrVector3d,
  checkIntegrity,
  computeFaceUv,
  computeIntegrityWord,
  create,
  createVff,
  faceUvBasis,
  parseSkp,
  readStoredIntegrityWord,
  type Definition,
  type Point3,
  type UvPair,
} from '../src/index';
import { extractSkpContents } from '../src/vff';
import { CONTAINER_TAGS, parseTlvRecursive, type TlvNode } from '../src/parser';
import { parseMaterialXml } from '../src/geometry';
import {
  ZIP_LOCAL,
  ZipEntry,
  _crcRegister,
  _historyConstant,
  buildZip,
  crc32Bytes,
  entriesOf,
  findSubarray,
  readZip,
} from '../src/vff-writer/archive';
import { VffRecord, encodeRecords, parseRecords, readVarint, record } from '../src/vff-writer/tlv';
import {
  MODEL_CONTAINERS,
  T_ACTIVE_SECTION,
  T_CAMERA,
  T_CAMERA_EYE,
  T_CAMERA_FOV,
  T_CAMERA_HEIGHT,
  T_CAMERA_MODEL,
  T_CAMERA_TARGET,
  T_CAMERA_UP,
  T_DEFINITION,
  T_DEFINITIONS,
  T_DEFINITION_LIST,
  T_DEFINITION_NAME,
  T_DEFINITION_SECTION,
  T_DEFINITION_THUMBNAIL,
  T_DRAWING,
  T_ENTITY_BASE,
  T_ENTITY_ID,
  T_MATERIAL,
  T_MATERIALS,
  T_MATERIAL_LIST,
  T_MATERIAL_SECTION,
  T_SECTION,
  T_SECTION_PLANES,
  T_THUMBNAIL,
  T_THUMBNAIL_CAMERA,
} from '../src/vff-writer/template';

const PY_FIXTURES = path.resolve(__dirname, '..', '..', 'python', 'tests', 'fixtures');
const NESTING_TEMPLATE = path.join(PY_FIXTURES, 'nesting_2021.skp');
const WRITER_FIXTURES = path.join(PY_FIXTURES, 'vff_writer');

const BOX_POINTS: Point3[] = [
  [0.0, 0.0, 0.0],
  [10.0, 0.0, 0.0],
  [10.0, 10.0, 0.0],
  [0.0, 10.0, 0.0],
  [0.0, 0.0, 10.0],
  [10.0, 0.0, 10.0],
  [10.0, 10.0, 10.0],
  [0.0, 10.0, 10.0],
];

const BOX_FACES: Array<[number, number, number, number]> = [
  [0, 3, 2, 1],
  [4, 5, 6, 7],
  [0, 1, 5, 4],
  [1, 2, 6, 5],
  [2, 3, 7, 6],
  [3, 0, 4, 7],
];

const BOX_NORMALS = new Set([
  '0,0,-1',
  '0,0,1',
  '0,-1,0',
  '1,0,0',
  '0,1,0',
  '-1,0,0',
]);

const SQUARE: Point3[] = [
  [0, 0, 0],
  [10, 0, 0],
  [10, 10, 0],
  [0, 10, 0],
];

const RED: [number, number, number] = [220, 30, 40];
const TAG_COLOR: [number, number, number] = [0, 153, 135];

interface Spike {
  data: Uint8Array;
  materialId: number;
  layerId: number;
  definitionId: number;
}

function buildSpike(template?: string | Uint8Array): Spike {
  const builder = new VffBuilder(template);
  const material = builder.addMaterial('SpikeRed', RED);
  const tag = builder.addLayer('SpikeTag', TAG_COLOR);
  BOX_FACES.forEach((quad, index) => {
    builder.addFace(
      quad.map((i) => BOX_POINTS[i]),
      { material: index < 4 ? material : undefined, layer: tag }
    );
  });
  const definition = builder.addComponentDefinition('SpikeBox', (def) => {
    BOX_FACES.forEach((quad, index) => {
      def.addFace(
        quad.map((i) => BOX_POINTS[i]),
        { material: index < 2 ? material : undefined, layer: tag }
      );
    });
  });
  builder.addInstance(definition, { translation: [20.0, 0.0, 0.0], layer: tag });
  builder.addInstance(definition, {
    translation: [0.0, 30.0, 0.0],
    rotation: { axis: [0.0, 0.0, 1.0], angleRadians: Math.PI / 4.0 },
    layer: tag,
  });
  return {
    data: builder.toBytes(),
    materialId: material,
    layerId: tag,
    definitionId: definition.id,
  };
}

function metaGuid(data: Uint8Array): Uint8Array {
  const entries = readZip(data, findSubarray(data, ZIP_LOCAL));
  const meta = entries.find((e) => e.name === 'meta/meta.dat')!.data;
  const root = parseRecords(meta, [0x0064])[0];
  return root.child(0x0066)!.payload;
}

function normalKey(n: readonly number[]): string {
  return n.map((v) => {
    const r = Number(v.toFixed(6));
    return Object.is(r, -0) ? '0' : String(r);
  }).join(',');
}

function assertBoxGeometry(definition: Definition): void {
  const gotVerts = definition.vertices
    .map((v) => [v.x, v.y, v.z] as [number, number, number])
    .sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
  const wantVerts = [...BOX_POINTS].sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
  expect(gotVerts).toEqual(wantVerts);
  expect(definition.edges.length).toBe(12);
  expect(new Set(definition.faces.map((f) => normalKey(f.normal)))).toEqual(BOX_NORMALS);
  for (const face of definition.faces) {
    expect(face.loops.length).toBe(1);
    expect(face.loops[0].length).toBe(4);
  }
}

function expectedInstances(): number[][] {
  const c = Math.cos(Math.PI / 4.0);
  const s = Math.sin(Math.PI / 4.0);
  return [
    [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 20.0, 0.0, 0.0, 1.0],
    [c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0, 0.0, 30.0, 0.0, 1.0],
  ];
}

function solveHistoryConstant(data: Uint8Array): [number, number] {
  const offset = findSubarray(data, ZIP_LOCAL);
  const entries = readZip(data, offset);
  const metaIndex = entries.findIndex((e) => e.name === 'meta/meta.dat');
  const meta = entries[metaIndex].data;
  const count = entries.length;
  const halves = Math.floor((count + 1) / 2);
  const crcs = entries.map((e) => crc32Bytes(e.data));
  const words = crcs.map((crc, idx) => (idx % 2 === 0 ? crc >>> 0 : (crc - 42) >>> 0));

  const wordFor = (slot: number): number => {
    const candidate = [...words];
    candidate[metaIndex] = slot >>> 0;
    const evens = candidate.filter((_, idx) => idx % 2 === 0);
    const odds = candidate.filter((_, idx) => idx % 2 === 1);
    const ordered = [...evens, ...odds];
    const table = new Uint8Array(ordered.length * 4);
    const view = new DataView(table.buffer);
    ordered.forEach((val, idx) => view.setUint32(idx * 4, val >>> 0, true));
    const buf = new Uint8Array(meta.length - 4 + table.length);
    buf.set(meta.subarray(0, meta.length - 4), 0);
    buf.set(table, meta.length - 4);
    return crc32Bytes(buf);
  };

  const base = wordFor(0);
  const target = (base ^ readStoredIntegrityWord(data)) >>> 0;
  const deltas = Array.from({ length: 32 }, (_, i) => (wordFor((1 << i) >>> 0) ^ base) >>> 0);
  const rows: Array<[number, number]> = Array.from({ length: 32 }, (_, row) => {
    let mask = 0;
    for (let i = 0; i < 32; i++) {
      if (((deltas[i] >>> row) & 1) !== 0) {
        mask = (mask | ((1 << i) >>> 0)) >>> 0;
      }
    }
    return [mask >>> 0, (target >>> row) & 1];
  });

  const pivots: Array<[number, number]> = [];
  let current = 0;
  for (let col = 31; col >= 0; col--) {
    let selected = -1;
    for (let i = current; i < rows.length; i++) {
      if (((rows[i][0] >>> col) & 1) !== 0) {
        selected = i;
        break;
      }
    }
    if (selected < 0) continue;
    [rows[current], rows[selected]] = [rows[selected], rows[current]];
    for (let i = 0; i < rows.length; i++) {
      if (i !== current && ((rows[i][0] >>> col) & 1) !== 0) {
        rows[i][0] = (rows[i][0] ^ rows[current][0]) >>> 0;
        rows[i][1] ^= rows[current][1];
      }
    }
    pivots.push([col, current]);
    current += 1;
  }
  for (let i = current; i < rows.length; i++) {
    expect(rows[i][0]).toBe(0);
    expect(rows[i][1]).toBe(0);
  }
  let slot = 0;
  for (const [col, row] of pivots) {
    if (rows[row][1]) {
      slot = (slot | ((1 << col) >>> 0)) >>> 0;
    }
  }
  return [halves, (slot ^ _crcRegister(meta.subarray(meta.length - 4))) >>> 0];
}

function sketchupFolderMap(data: Uint8Array): Map<string, string> {
  const entries = readZip(data, findSubarray(data, ZIP_LOCAL));
  const found = new Map<string, string>();
  const decoder = new TextDecoder('utf-8');
  for (const entry of entries) {
    if (!entry.name.startsWith('materials/') || !entry.name.endsWith('/material.xml')) {
      continue;
    }
    const folder = entry.name.split('/')[1];
    const parsed = parseMaterialXml(decoder.decode(entry.data));
    expect(parsed).not.toBeNull();
    const name = parsed!.name;
    if (name.startsWith('Layer_')) {
      found.set(`tag:${name.slice('Layer_'.length)}`, folder);
    } else {
      found.set(`material:${name}`, folder);
    }
  }
  return found;
}

describe('VFF writer exports and primitives', () => {
  it('exposes public VFF writer exports on package root', () => {
    expect(typeof openskp.create).toBe('function');
    expect(typeof openskp.createVff).toBe('function');
    expect(openskp.create()).toBeInstanceOf(openskp.SkpBuilder);
    expect(openskp.createVff()).toBeInstanceOf(openskp.VffBuilder);
    expect(openskp.SkpVffBuilder).toBe(openskp.VffBuilder);
    expect(openskp.VffComponentDefinitionBuilder).toBeDefined();
  });

  it('round-trips TLV record trees and deterministic ZIP archives', () => {
    const tree = new VffRecord(0x01f4, new Uint8Array(0), [
      record(0x01f5, new Uint8Array([0x61, 0x62, 0x63])),
      new VffRecord(0x01f6, new Uint8Array(0), [record(0x05de, new Uint8Array([0x01]))]),
    ]);
    const payload = encodeRecords([tree]);
    const parsed = parseRecords(payload, [0x01f4, 0x01f6]);
    expect(parsed.length).toBe(1);
    expect(parsed[0].tag).toBe(0x01f4);
    expect(parsed[0].children![0].tag).toBe(0x01f5);
    expect(Buffer.from(parsed[0].children![0].payload)).toEqual(Buffer.from('abc'));

    const zipEntries = [
      new ZipEntry('a.txt', new Uint8Array(Buffer.from('hello')), 0x0006),
      new ZipEntry('b.bin', new Uint8Array([0x00, 0x01, 0x02]), 0x0000),
    ];
    const zipBytes = buildZip(zipEntries);
    const parsedZip = readZip(zipBytes, 0);
    expect(parsedZip.map((e) => e.name)).toEqual(['a.txt', 'b.bin']);
    expect(parsedZip.map((e) => Buffer.from(e.data))).toEqual([
      Buffer.from('hello'),
      Buffer.from([0x00, 0x01, 0x02]),
    ]);
  });

  it('matches integrity word and history constant on genuine SketchUp 2025 saves', () => {
    for (const file of ['SU_File.skp', 'Untitled.skp']) {
      const data = new Uint8Array(fs.readFileSync(path.join(PY_FIXTURES, file)));
      expect(readStoredIntegrityWord(data)).toBe(computeIntegrityWord(data));
      expect(checkIntegrity(data)).toBe(true);
    }

    const covered = new Set<number>();
    const countFiles = fs
      .readdirSync(WRITER_FIXTURES)
      .filter((f) => f.startsWith('genuine_count_') && f.endsWith('.skp'))
      .sort();
    for (const file of countFiles) {
      const data = new Uint8Array(fs.readFileSync(path.join(WRITER_FIXTURES, file)));
      expect(checkIntegrity(data)).toBe(true);
      const [k, solved] = solveHistoryConstant(data);
      expect(solved).toBe(_historyConstant(k));
      covered.add(k);
    }
    for (const k of [4, 5, 6, 7, 8]) {
      expect(covered.has(k)).toBe(true);
    }
  });
});

describe('Core VFF (2021+) writer round-trip', () => {
  it('damaged templates raise SkpWriteError rather than raw uncaught errors', () => {
    const blank = DEFAULT_VFF_TEMPLATE.readBytes();
    let state = 1234;
    const nextRand = (max: number): number => {
      state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
      return state % max;
    };
    for (let index = 0; index < 200; index++) {
      let data = blank.slice();
      if (index % 4 === 0) {
        data = data.subarray(0, 1 + nextRand(data.length - 1));
      } else {
        const flips = 1 + nextRand(20);
        for (let f = 0; f < flips; f++) {
          data[nextRand(data.length)] = nextRand(256);
        }
      }
      try {
        createVff({ template: data }).toBytes();
      } catch (err) {
        expect(err).toBeInstanceOf(SkpWriteError);
      }
    }
  });

  it('a new builder round-trips the blank template with a fresh model GUID', () => {
    const builder = createVff();
    const data = builder.toBytes();
    expect(checkIntegrity(data)).toBe(true);
    const zipOffset = findSubarray(data, ZIP_LOCAL);
    const vffMarker = new Uint8Array([0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00]);
    const revOffset = findSubarray(data.subarray(0, zipOffset), vffMarker) + 7;
    const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
    expect(view.getUint16(revOffset, true)).toBe(17);

    const names = readZip(data, zipOffset).map((e) => e.name);
    expect(names[names.length - 1]).toBe('model.dat');
    expect(names[2]).toBe('meta/meta.dat');
    expect(Buffer.from(metaGuid(data))).not.toEqual(
      Buffer.from(metaGuid(DEFAULT_VFF_TEMPLATE.readBytes()))
    );

    const model = parseSkp(data);
    expect(model.version).toBe('{25.0.571}');
    expect(model.root.faces).toEqual([]);
    expect(model.definitions.size).toBe(0);
  });

  it('supports faces with holes, edge flags, autoTriangulate, and error checks', () => {
    const holeBuilder = createVff();
    holeBuilder.addFace(
      [
        [0, 0, 0],
        [20, 0, 0],
        [20, 20, 0],
        [0, 20, 0],
      ],
      {
        holes: [
          [
            [5, 5, 0],
            [15, 5, 0],
            [15, 15, 0],
            [5, 15, 0],
          ],
        ],
      }
    );
    const holeModel = parseSkp(holeBuilder.toBytes());
    expect(holeModel.root.faces.length).toBe(1);
    expect(holeModel.root.faces[0].loops.length).toBe(2);

    const flagBuilder = createVff();
    flagBuilder.addFace(SQUARE, { softEdges: true, smoothEdges: true });
    const flagModel = parseSkp(flagBuilder.toBytes());
    expect(flagModel.root.edges.length).toBe(4);
    expect(flagModel.root.edges.every((e) => e.soft && e.smooth)).toBe(true);

    const triBuilder = createVff();
    triBuilder.addFace(
      [
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 1],
        [0, 10, 0],
      ],
      { autoTriangulate: true }
    );
    const triModel = parseSkp(triBuilder.toBytes());
    expect(triModel.root.faces.length).toBe(2);
    expect(triModel.root.faces.every((f) => f.loops[0].length === 3)).toBe(true);

    expect(() =>
      createVff().addFace(SQUARE, {
        holes: [
          [
            [2, 2, 1],
            [4, 2, 1],
            [4, 4, 1],
            [2, 4, 1],
          ],
        ],
      })
    ).toThrow(SkpWriteError);

    expect(() =>
      createVff().addFace(
        [
          [0, 0, 0],
          [10, 0, 0],
          [10, 10, 3],
          [0, 10, 0],
        ],
        {
          autoTriangulate: true,
          holes: [
            [
              [2, 2, 0],
              [4, 2, 0],
              [4, 4, 0],
              [2, 4, 0],
            ],
          ],
        }
      )
    ).toThrow(SkpWriteError);

    expect(() =>
      createVff().addFace([
        [0, 0, 0],
        [1, 0, 0],
      ])
    ).toThrow(SkpWriteError);
    expect(() =>
      createVff().addFace([
        [0, 0, 0],
        [1, 0, 0],
        [2, 0, 0],
      ])
    ).toThrow(SkpWriteError);
    expect(() =>
      createVff().addFace([
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 1],
        [0, 10, 0],
      ])
    ).toThrow(SkpWriteError);
    expect(() => createVff().addFace(SQUARE, { material: 123456 })).toThrow(SkpWriteError);
    expect(() => createVff().addFace(SQUARE, { layer: 123456 })).toThrow(SkpWriteError);
  });

  it('shares material and tag handles and matches SketchUp 2025 folder naming rules', () => {
    const builder = createVff();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    expect(builder.addMaterial('Red', [0, 255, 0])).toBe(red);
    const tag = builder.addLayer('Roof', { color: [10, 20, 30], hidden: true });
    expect(builder.addLayer('Roof')).toBe(tag);
    expect(builder.materialsByName.get('Red')).toBe(red);
    expect(builder.layersByName.get('Roof')).toBe(tag);
    builder.addFace(SQUARE, { material: red, layer: tag });

    const model = parseSkp(builder.toBytes());
    expect(model.materials.map((m) => m.name)).toEqual(['Red']);
    const roof = model.layers.find((l) => l.name === 'Roof')!;
    expect(roof.color).toEqual({ r: 10, g: 20, b: 30 });
    expect(roof.hidden).toBe(true);

    // Exact SketchUp 2025 folder map parity against material_folder_names_2025.skp
    const materialNames = [
      '1/2" plywood',
      'a/b',
      'a_b',
      'a:b',
      'a*b',
      'a?b',
      'x'.repeat(200),
      'Ünïcødé 木材',
      '.',
      'Layer_Foo',
    ];
    const tagNames = [
      '1/2" tag',
      'a/b',
      'a_b',
      'a:b',
      'a*b',
      'a?b',
      'x'.repeat(200),
      'Ünïcødé 木材',
      '.',
      'Foo',
    ];
    const expectedFolders = sketchupFolderMap(
      new Uint8Array(fs.readFileSync(path.join(WRITER_FIXTURES, 'material_folder_names_2025.skp')))
    );
    const folderBuilder = createVff();
    materialNames.forEach((name, idx) => {
      const m = folderBuilder.addMaterial(name, [100, 150, 200]);
      folderBuilder.addFace(
        [
          [idx * 30, 0, 0],
          [idx * 30 + 10, 0, 0],
          [idx * 30 + 10, 10, 0],
          [idx * 30, 10, 0],
        ],
        { material: m }
      );
    });
    tagNames.forEach((name, idx) => {
      const t = folderBuilder.addLayer(name);
      folderBuilder.addFace(
        [
          [idx * 30, 200, 0],
          [idx * 30 + 10, 200, 0],
          [idx * 30 + 10, 210, 0],
          [idx * 30, 210, 0],
        ],
        { layer: t }
      );
    });
    const actualFolders = sketchupFolderMap(folderBuilder.toBytes());
    expect(actualFolders).toEqual(expectedFolders);

    // Special-character truncation table
    const specialExpected: Record<string, string> = {
      'p\\q': 'p_q',
      'r<s>': 'r_s_',
      't|u': 't_u',
      'v?w': 'v_w',
      ['A'.repeat(90)]: 'A'.repeat(60),
      ['B'.repeat(120)]: 'B'.repeat(53),
      ['C'.repeat(200)]: 'C'.repeat(58),
    };
    const specialBuilder = createVff();
    for (const name of Object.keys(specialExpected)) {
      specialBuilder.addMaterial(name, [10, 20, 30]);
    }
    const specialMap = sketchupFolderMap(specialBuilder.toBytes());
    for (const [name, folder] of Object.entries(specialExpected)) {
      expect(specialMap.get(`material:${name}`)).toBe(folder);
    }

    // Case-variant materials & tags
    const ciBuilder = createVff();
    const m1 = ciBuilder.addMaterial('Wood', [10, 20, 30]);
    const m2 = ciBuilder.addMaterial('wood', [40, 50, 60]);
    expect(m1).not.toBe(m2);
    const l1 = ciBuilder.addLayer('Wood', [1, 2, 3]);
    expect(ciBuilder.addLayer('wood', [4, 5, 6])).toBe(l1);
    const ciModel = parseSkp(ciBuilder.toBytes());
    expect(ciModel.materials.map((m) => m.name)).toEqual(['Wood', 'wood1']);
    expect(ciModel.layers.filter((l) => l.name === 'Wood').length).toBe(1);

    // Control characters and invalid colours
    expect(() => createVff().addMaterial('bad\x01', [1, 2, 3])).toThrow(SkpWriteError);
    expect(() => createVff().addLayer('bad\x02')).toThrow(SkpWriteError);
    expect(() => createVff().addMaterial('bad', [300, 0, 0])).toThrow(SkpWriteError);
    expect(() => createVff().addMaterial('bad', [1, 2], 0.5)).toThrow(SkpWriteError);
    expect(() => createVff().addLayer('bad', [1, 2, 300])).toThrow(SkpWriteError);
  });

  it('keys existing template materials by material.xml name rather than folder name', () => {
    const builder = createVff();
    builder.addFace(SQUARE, { material: builder.addMaterial('a/b', [200, 0, 0]) });
    builder.addFace(
      SQUARE.map(([x, y, z]): Point3 => [x + 20, y, z]),
      { material: builder.addMaterial('1/2" ply', [0, 200, 0]) }
    );
    const templateBytes = builder.toBytes();

    const reopened = createVff({ template: templateBytes });
    expect(reopened.materialsByName.has('a/b')).toBe(true);
    expect(reopened.materialsByName.has('1/2" ply')).toBe(true);
    expect(reopened.materialsByName.has('a_b')).toBe(false);
    const aOverB = reopened.materialsByName.get('a/b')!;
    expect(reopened.addMaterial('a/b', [200, 0, 0])).toBe(aOverB);
    const newMat = reopened.addMaterial('a_b', [0, 0, 200]);
    expect(newMat).not.toBe(aOverB);
    reopened.addFace(
      SQUARE.map(([x, y, z]): Point3 => [x + 40, y, z]),
      { material: newMat }
    );
    const reopenedModel = parseSkp(reopened.toBytes());
    expect(reopenedModel.materials.map((m) => m.name).sort()).toEqual(['1/2" ply', 'a/b', 'a_b']);
  });

  it('round-trips spike model on both the code-built blank document and an existing 2021 template', () => {
    const spike = buildSpike();
    expect(checkIntegrity(spike.data)).toBe(true);
    expect(readStoredIntegrityWord(spike.data)).toBe(computeIntegrityWord(spike.data));
    const model = parseSkp(spike.data);
    assertBoxGeometry(model.root);
    expect(model.materials.length).toBe(1);
    expect(model.materials[0].name).toBe('SpikeRed');
    expect([model.materials[0].color.r, model.materials[0].color.g, model.materials[0].color.b]).toEqual(
      RED
    );
    expect(model.materials[0].id).toBe(spike.materialId);
    expect(model.root.faces.filter((f) => f.materialId === spike.materialId).length).toBe(4);
    expect(model.root.faces.filter((f) => f.materialId === null).length).toBe(2);

    const spikeTag = model.layers.find((l) => l.name === 'SpikeTag')!;
    expect(spikeTag.color).toEqual({ r: TAG_COLOR[0], g: TAG_COLOR[1], b: TAG_COLOR[2] });
    expect(new Set(model.root.faces.map((f) => f.layer))).toEqual(new Set(['SpikeTag']));
    expect(new Set(model.root.edges.map((e) => e.layer))).toEqual(new Set(['SpikeTag']));

    const def = model.definitions.get(spike.definitionId)!;
    expect(def.name).toBe('SpikeBox');
    assertBoxGeometry(def);
    expect(model.root.instances.length).toBe(2);
    expectedInstances().forEach((want, idx) => {
      const inst = model.root.instances[idx];
      expect(inst.refIdx).toBe(spike.definitionId);
      expect(inst.layer).toBe('SpikeTag');
      want.forEach((v, k) => expect(inst.matrix[k]).toBeCloseTo(v, 12));
    });

    // Extending nesting_2021.skp
    const extSpike = buildSpike(NESTING_TEMPLATE);
    expect(checkIntegrity(extSpike.data)).toBe(true);
    const extModel = parseSkp(extSpike.data);
    assertBoxGeometry(extModel.root);
    expect(extModel.root.instances.length).toBe(3);
    const defNames = new Set(Array.from(extModel.definitions.values()).map((d) => d.name));
    for (const wanted of ['Group', 'Shelf', 'Group2', 'SpikeBox']) {
      expect(defNames.has(wanted)).toBe(true);
    }

    // Preserves template revision
    const revOf = (bytes: Uint8Array): number => {
      const off = findSubarray(bytes, new Uint8Array([0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00]));
      return new DataView(bytes.buffer, bytes.byteOffset + off + 7, 2).getUint16(0, true);
    };
    const nestingBytes = new Uint8Array(fs.readFileSync(NESTING_TEMPLATE));
    expect(revOf(createVff(nestingBytes).toBytes())).toBe(revOf(nestingBytes));
  });

  it('supports component flags, explicit GUIDs, nested groups, and lifecycle checks', () => {
    const guid = '01234567-89AB-CDEF-0123-456789ABCDEF';
    const b1 = createVff();
    const camDef = b1.addComponentDefinition(
      'Cam',
      (def) => {
        def.addFace(SQUARE);
      },
      { alwaysFacesCamera: true, shadowsFaceSun: true, guid }
    );
    b1.addInstance(camDef);
    const m1 = parseSkp(b1.toBytes());
    const parsedCam = Array.from(m1.definitions.values()).find((d) => d.name === 'Cam')!;
    expect(parsedCam.guid).toBe(guid.replace(/-/g, '').toUpperCase());
    expect(parsedCam.alwaysFacesCamera).toBe(true);
    expect(parsedCam.shadowsFaceSun).toBe(true);

    // Groups and nested groups
    const b2 = createVff();
    const red = b2.addMaterial('GroupRed', [200, 20, 20]);
    const tag = b2.addLayer('GroupTag', [200, 120, 40]);
    b2.addGroup(
      'RootBox',
      (grp) => {
        grp.addFace(SQUARE);
      },
      { material: red, layer: tag }
    );
    const outer = b2.addComponentDefinition('Outer', (def) => {
      def.addGroup(
        'InnerBox',
        (inner) => {
          inner.addFace(SQUARE);
        },
        { material: red, layer: tag }
      );
    });
    b2.addInstance(outer, { translation: [0, 40, 0], layer: tag });
    b2.addInstance(outer, {
      translation: [40, 40, 0],
      rotation: { axis: [0, 0, 1], angleRadians: Math.PI / 6 },
      layer: tag,
    });
    const m2 = parseSkp(b2.toBytes());
    const grpInst = m2.root.instances.find((i) => i.name === 'RootBox')!;
    const grpDef = m2.definitions.get(grpInst.refIdx)!;
    expect(grpDef.isGroup).toBe(true);
    expect(grpInst.layer).toBe('GroupTag');
    expect(grpInst.materialId).toBe(red);

    const outerDef = Array.from(m2.definitions.values()).find((d) => d.name === 'Outer')!;
    expect(outerDef.isGroup).toBe(false);
    expect(outerDef.instances.length).toBe(1);
    expect(outerDef.instances[0].name).toBe('InnerBox');
    expect(m2.definitions.get(outerDef.instances[0].refIdx)!.isGroup).toBe(true);

    // Case-insensitive #N renaming
    const b3 = createVff();
    for (let i = 0; i < 4; i++) {
      b3.addComponentDefinition('Same', (d) => d.addFace(SQUARE));
    }
    b3.addComponentDefinition('same', (d) => d.addFace(SQUARE));
    const names = new Set(Array.from(parseSkp(b3.toBytes()).definitions.values()).map((d) => d.name));
    expect(names).toEqual(new Set(['Same', 'Same#1', 'Same#2', 'Same#3', 'same#4']));

    // Explicit lifecycle errors
    const bOpen = createVff();
    const openDef = bOpen.addComponentDefinition('Open');
    openDef.addFace(SQUARE);
    expect(() => bOpen.toBytes()).toThrow(SkpWriteError);
    expect(() => bOpen.addInstance(openDef)).toThrow(SkpWriteError);
    openDef.close();
    expect(() => openDef.addFace(SQUARE)).toThrow(SkpWriteError);

    const otherDef = createVff().addComponentDefinition('Other', (d) => d.addFace(SQUARE));
    expect(() => bOpen.addInstance(otherDef)).toThrow(SkpWriteError);

    const bChild = createVff();
    const parentDef = bChild.addComponentDefinition('Parent');
    const childGrp = parentDef.addGroup('Child');
    childGrp.addFace(SQUARE);
    expect(() => parentDef.close()).toThrow(SkpWriteError);
  });

  it('encodes all 9 attribute dictionary value types across faces, definitions, instances, groups, and model', () => {
    const attrs = {
      string: 'hello',
      int: 42,
      float: 1.5,
      floatWhole: attrDouble(2.0),
      bool: true,
      nothing: null,
      length: attrLength(2.0),
      point: attrPoint3d(1, 2, 3),
      vector: attrVector3d(0, 0, 1),
      time: attrTime(1700000000),
      array: [1, [2, 'x'], false, null],
    };
    const builder = createVff({ attributes: { modelInit: 10 }, attributeDictName: 'initDict' });
    const def = builder.addComponentDefinition(
      'D',
      (d) => {
        d.addFace(SQUARE, { attributes: { face: 2 } });
      },
      { attributes: { def: 1 } }
    );
    builder.addInstance(def, { attributes: { instance: 3 } });
    builder.addGroup(
      'G',
      (g) => {
        g.addFace([
          [0, 0, 20],
          [10, 0, 20],
          [10, 10, 20],
          [0, 10, 20],
        ]);
      },
      { attributes: { group: 4 } }
    );
    builder.addFace(
      SQUARE.map(([x, y, z]): Point3 => [x + 40, y, z]),
      { attributes: attrs }
    );
    builder.addFace(
      SQUARE.map(([x, y, z]): Point3 => [x + 80, y, z]),
      {
        attributeDicts: [
          ['first', { a: 1 }],
          ['second', { b: 'two' }],
        ],
      }
    );
    builder.setModelAttributes({ a: 1 }, 'D1');
    builder.setModelAttributes({ b: 2 }, 'D2');
    builder.setModelAttributes({ a: 3 }, 'D1');

    const data = builder.toBytes();
    const model = parseSkp(data);
    const parsedDef = Array.from(model.definitions.values()).find((d) => d.name === 'D')!;
    expect(parsedDef.attributeDictionaries).toEqual({ attributes: { def: 1 } });
    expect(model.root.instances.map((i) => i.attributeDictionaries)).toEqual([
      { attributes: { instance: 3 } },
      { attributes: { group: 4 } },
    ]);
    expect(model.attributeDictionaries).toEqual({
      initDict: { modelInit: 10 },
      D1: { a: 3 },
      D2: { b: 2 },
    });

    const typedFace = model.root.faces[0];
    expect(typedFace.attributeDictionaries.attributes).toEqual({
      string: 'hello',
      int: 42,
      float: 1.5,
      floatWhole: 2.0,
      bool: true,
      nothing: null,
      length: 2.0,
      point: [1, 2, 3],
      vector: [0, 0, 1],
      time: 1700000000,
      array: [1, [2, 'x'], false, null],
    });
    expect(model.root.faces[1].attributeDictionaries).toEqual({
      first: { a: 1 },
      second: { b: 'two' },
    });

    // Error cases
    expect(() =>
      createVff().addFace(SQUARE, { attributes: { bad: {} as unknown as number } })
    ).toThrow(SkpWriteError);
    expect(() =>
      createVff().addFace(SQUARE, {
        attributes: { a: 1 },
        attributeDicts: [['d', { b: 2 }]],
      })
    ).toThrow(SkpWriteError);
    expect(() => createVff().addFace(SQUARE, { attributes: { time: attrTime(-1) } })).toThrow(
      SkpWriteError
    );
    expect(() =>
      createVff().addFace(SQUARE, { attributes: { int: attrInt32(2 ** 31) } })
    ).toThrow(SkpWriteError);
    expect(() => createVff().addFace(SQUARE, { attributes: { float: Number.NaN } })).toThrow(
      SkpWriteError
    );
  });

  it('does not store the folder of a texture', () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-private-folder-'));
    try {
      const pngPath = path.join(tmp, 'tex.png');
      fs.copyFileSync(path.join(WRITER_FIXTURES, 'tex.png'), pngPath);
      const builder = createVff();
      const tex = builder.addTextureMaterial('Tex', pngPath);
      builder.addTextureMaterial('Chosen', pngPath, { filename: 'C:/Textures/tex.png' });
      builder.addFace(SQUARE, { material: tex });
      const bytes = builder.toBytes();
      const names = parseSkp(bytes).materials.map((m) => m.texture?.filename);
      expect(names).toEqual(['tex.png', 'C:/Textures/tex.png']);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });

  it('round-trips PNG/JPEG textures, 16-bit greyscale PNG average colour, and positioned UVs', () => {
    const pngPath = path.join(WRITER_FIXTURES, 'tex.png');
    const jpgPath = path.join(WRITER_FIXTURES, 'tex.jpg');
    const png = new Uint8Array(fs.readFileSync(pngPath));
    const jpg = new Uint8Array(fs.readFileSync(jpgPath));

    const builder = createVff();
    const pngHandle = builder.addTextureMaterial('TexPNG', pngPath, 10.0, 5.0);
    builder.addTextureMaterial('TexJPEG', jpg, {
      appliedWidth: 8.0,
      appliedHeight: 4.0,
      imageName: 'tex.jpg',
    });
    builder.addTextureMaterialBytes('TexBytes', png, {
      appliedWidth: 6.0,
      appliedHeight: 3.0,
      filename: 'C:/Textures/custom.png',
      imageName: 'té#xt ure.png',
    });

    // 16-bit greyscale PNG average colour (v >> 8 == 114)
    const makeChunk = (ctype: string, payload: Buffer): Buffer => {
      const head = Buffer.alloc(4);
      head.writeUInt32BE(payload.length, 0);
      const body = Buffer.concat([Buffer.from(ctype, 'ascii'), payload]);
      const crc = Buffer.alloc(4);
      crc.writeUInt32BE(crc32Bytes(body), 0);
      return Buffer.concat([head, body, crc]);
    };
    const ihdr = Buffer.alloc(13);
    ihdr.writeUInt32BE(2, 0);
    ihdr.writeUInt32BE(2, 4);
    ihdr[8] = 16;
    const scan = Buffer.from([
      0x00, 0x10, 0x20, 0x40, 0x80,
      0x00, 0x84, 0xff, 0xf6, 0x10,
    ]);
    const pngGrey16 = new Uint8Array(
      Buffer.concat([
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
        makeChunk('IHDR', ihdr),
        makeChunk('IDAT', zlib.deflateSync(scan)),
        makeChunk('IEND', Buffer.alloc(0)),
      ])
    );
    builder.addTextureMaterial('Grey16', pngGrey16, { imageName: 'grey16.png' });

    const pins: UvPair[] = [
      [[20, 0, 0], [0.0, 0.0]],
      [[30, 0, 0], [1.0, 0.0]],
      [[20, 10, 0], [0.0, 1.0]],
    ];
    builder.addFace(
      [
        [20, 0, 0],
        [30, 0, 0],
        [30, 10, 0],
        [20, 10, 0],
      ],
      {
        material: pngHandle,
        frontUv: pins,
        attributeDicts: [
          ['attributes', { d: 1 }],
          ['second', { label: 'ok' }],
        ],
      }
    );

    const data = builder.toBytes();
    const model = parseSkp(data);
    const mats = new Map(model.materials.map((m) => [m.name, m]));
    expect(Buffer.from(mats.get('TexPNG')!.texture!.data!)).toEqual(Buffer.from(png));
    expect(mats.get('TexPNG')!.texture!.width).toBe(10.0);
    expect(mats.get('TexPNG')!.texture!.height).toBe(5.0);
    expect(Buffer.from(mats.get('TexJPEG')!.texture!.data!)).toEqual(Buffer.from(jpg));
    expect(mats.get('TexJPEG')!.texture!.filename).toBe('tex.jpg');
    expect(mats.get('TexBytes')!.texture!.filename).toBe('C:/Textures/custom.png');
    expect(mats.get('Grey16')!.color).toEqual({ r: 114, g: 114, b: 114, a: 255 });

    const zipNames = readZip(data, findSubarray(data, ZIP_LOCAL)).map((e) => e.name);
    expect(zipNames.some((n) => n.endsWith('/té#xt ure.png'))).toBe(true);

    const face = model.root.faces[0];
    expect(face.uvTransform).not.toBeNull();
    const { xr, yr } = faceUvBasis(face.normal);
    for (const [pt, uv] of pins) {
      const gotUv = computeFaceUv(pt, xr, yr, face.uvTransform, 10.0, 5.0);
      expect(gotUv[0]).toBeCloseTo(uv[0], 9);
      expect(gotUv[1]).toBeCloseTo(uv[1], 9);
    }

    // Verify B236 child order: attribute dicts precede 0x2710 ("1027") UV record
    const modelData = extractSkpContents(data).modelData;
    const tags = new Set([...CONTAINER_TAGS, 'D007', 'DC05', 'DD05', 'B136', 'B236']);
    const roots = parseTlvRecursive(modelData, 0, modelData.length, tags);
    const b236Orders: string[][] = [];
    const walkNodes = (nodes: TlvNode[]): void => {
      for (const n of nodes) {
        if (n.tag === 'B236') {
          b236Orders.push(n.children.map((c) => c.tag));
        }
        if (n.children.length > 0) walkNodes(n.children);
      }
    };
    walkNodes(roots);
    expect(b236Orders).toContainEqual(['B336', 'B336', '1027']);

    // Back UV without backMaterial uses 1x1 scale, matching classic create()
    const frontPins: UvPair[] = [
      [[0, 0, 0], [0, 0]],
      [[10, 0, 0], [1, 0]],
      [[0, 10, 0], [0, 1]],
    ];
    const backPins: UvPair[] = [
      [[0, 0, 0], [0, 0]],
      [[5, 0, 0], [1, 0]],
      [[0, 5, 0], [0, 1]],
    ];
    const cBuilder = create();
    const cTex = cBuilder.addTextureMaterial('Tex', png, 'tex.png', 10.0, 10.0);
    cBuilder.addFace(SQUARE, { material: cTex, frontUv: frontPins, backUv: backPins });
    const vBuilder = createVff();
    const vTex = vBuilder.addTextureMaterial('Tex', png, 'tex.png', 10.0, 10.0);
    vBuilder.addFace(SQUARE, { material: vTex, frontUv: frontPins, backUv: backPins });
    const cFace = parseSkp(cBuilder.toBytes()).root.faces[0];
    const vFace = parseSkp(vBuilder.toBytes()).root.faces[0];
    expect(vFace.uvTransformBack).not.toBeNull();
    cFace.uvTransformBack!.forEach((val, idx) =>
      expect(vFace.uvTransformBack![idx]).toBeCloseTo(val, 9)
    );

    // Texture validation errors
    expect(() => createVff().addTextureMaterial('Missing', '/nonexistent/texture.png')).toThrow();
    expect(() =>
      createVff().addTextureMaterial('Bad', new Uint8Array(Buffer.from('not an image')))
    ).toThrow(SkpWriteError);
    expect(() => createVff().addTextureMaterial('Bad', png, { imageName: '.' })).toThrow(
      SkpWriteError
    );
    expect(() => createVff().addTextureMaterial('Bad', png, { imageName: '..' })).toThrow(
      SkpWriteError
    );
    expect(() => createVff().addTextureMaterial('Bad', png, { imageName: 'bad\n.png' })).toThrow(
      SkpWriteError
    );
    expect(() =>
      createVff().addFace(SQUARE, {
        frontUv: [...frontPins, [[10, 10, 0], [1, 1]]],
      })
    ).toThrow(/texture positioning needs exactly 3/);
  });

  it('supports circles, circle-curve holes, arcs, polylines, and partial-run curve splitting', () => {
    const builder = createVff();
    const tag = builder.addLayer('CurveLayer');
    builder.addCircle([0, 0, 0], [0, 0, 1], 10, 12);
    builder.addArc([30, 0, 0], [0, 0, 1], 10, 0.0, Math.PI / 2, 8);
    builder.addPolyline(
      [
        [60, 0, 0],
        [70, 0, 0],
        [70, 10, 0],
      ],
      { layer: tag }
    );
    const hole = builder.addCircleCurve([5, 45, 0], [0, 0, 1], 2, 8);
    builder.addFace(
      [
        [0, 40, 0],
        [10, 40, 0],
        [10, 50, 0],
        [0, 50, 0],
      ],
      { holes: [hole] }
    );
    builder.addComponentDefinition('Curves', (def) => {
      def.addCircle([0, 0, 0], [1, 0, 0], 5, 6);
      def.addArc([20, 0, 0], [1, 0, 0], 5, 0.5, 1.5, 4);
      def.addPolyline([
        [0, 10, 0],
        [0, 20, 0],
        [10, 20, 0],
      ]);
    });

    const model = parseSkp(builder.toBytes());
    expect(model.root.arcs.size).toBe(3); // circle + arc + circle hole
    expect(model.root.faces.length).toBe(2);
    expect(model.root.faces[1].loops.length).toBe(2);
    const polyEdges = model.root.edges.filter((e) => e.layer === 'CurveLayer');
    expect(polyEdges.length).toBe(2);

    const curvesDef = Array.from(model.definitions.values()).find((d) => d.name === 'Curves')!;
    expect(curvesDef.arcs.size).toBe(2);
    expect(curvesDef.faces.length).toBe(1);
    expect(curvesDef.edges.length).toBe(12);

    // Partial-run curve splitting over existing edges
    const splitBuilder = createVff();
    splitBuilder.addFace(SQUARE);
    splitBuilder.addPolyline([
      [0, 0, 0],
      [10, 0, 0],
      [20, 0, 0],
      [30, 0, 0],
    ]);
    const splitBytes = splitBuilder.toBytes();
    expect(parseSkp(splitBytes).root.edges.length).toBe(6);
    const md = extractSkpContents(splitBytes).modelData;
    const recs = parseRecords(
      md,
      new Set([...MODEL_CONTAINERS, 0x0dac, 0x0bb8, 0x4a38, 0x4c2c, 0x07d0, 0x05dc])
    );
    const curves: VffRecord[] = [];
    const collectCurves = (n: VffRecord): void => {
      if (n.tag === 0x4a38) curves.push(n);
      for (const c of n.children ?? []) collectCurves(c);
    };
    recs.forEach(collectCurves);
    expect(curves.length).toBe(1);
    expect(new DataView(curves[0].child(0x4a39)!.payload.buffer).getUint32(0, true)).toBe(2);

    // Curve validation errors
    expect(() => createVff().addCircle([0, 0, 0], [0, 0, 1], 1, 2)).toThrow(/num_segments/);
    expect(() => createVff().addCircle([0, 0, 0], [0, 0, 1], 1, 256)).toThrow(/num_segments/);
    expect(() => createVff().addCircle([0, 0, 0], [0, 0, 0], 1)).toThrow(/zero vector/);
    expect(() => createVff().addArc([0, 0, 0], [0, 0, 1], 1, 0.5, 0.5)).toThrow(/must differ/);
    expect(() => createVff().addPolyline([[0, 0, 0]])).toThrow(/at least 2 points/);
  });

  it('round-trips annotations, active section planes, scenes, and camera matching SketchUp 2025 child layout', () => {
    const builder = createVff();
    const tag = builder.addLayer('Annotations', [10, 20, 30]);
    builder.addText('Corner label', [0, 0, 0], [1, 2, 3], {
      layer: tag,
      hidden: true,
      screenPosition: [0.25, 0.75],
      displayLeader: false,
    });
    builder.addDimension([0, 0, 0], [10, 0, 0], [0, 5, 0], {
      layer: tag,
      hidden: true,
      text: '10 in',
    });
    builder.addConstructionLine([0, 0, 0], { point2: [4, 0, 0], layer: tag, hidden: true });
    builder.addConstructionLine([0, 0, 0], { direction: [0, 0, 1], layer: tag });
    builder.addConstructionPoint([1, 2, 3], { layer: tag, hidden: true });
    builder.addSectionPlane([0, 0, 5], [0, 0, 1], {
      name: 'Section A',
      symbol: 'A',
      hidden: true,
      layer: tag,
    });
    builder.addSectionPlane([0, 0, 8], [0, 0, 1], {
      name: 'Section B',
      symbol: 'B',
      active: true,
    });

    builder.addComponentDefinition('Annotated', (def) => {
      def.addText('In component', [0, 0, 0], { layer: tag });
      def.addDimension([0, 0, 0], [5, 0, 0], { layer: tag });
      def.addConstructionLine([0, 0, 0], { point2: [1, 1, 1], layer: tag });
      def.addConstructionPoint([2, 2, 2], { layer: tag });
      def.addSectionPlane([0, 0, 1], [1, 0, 0], { name: 'Inner', symbol: 'I' });
    });

    builder.addGroup('Annotated Group', (grp) => {
      grp.addText('Group text', [1, 2, 3], [4, 5, 6]);
      grp.addDimension([0, 0, 0], [4, 0, 0]);
      grp.addConstructionLine([0, 0, 0], { point2: [2, 2, 2] });
      grp.addConstructionPoint([3, 3, 3]);
      grp.addSectionPlane([0, 0, 2], [0, 0, 1], { name: 'Group section' });
    });

    const hiddenTag = builder.addLayer('Hidden Tag', [1, 2, 3]);
    builder.addScene('Perspective', [40, -40, 30], [0, 0, 0], {
      perspective: true,
      fov: 45.0,
    });
    builder.addScene('Parallel', [0, -60, 0], [0, 0, 0], [0, 0, 1], {
      perspective: false,
      orthoHeight: 80.0,
    });
    builder.addScene('Hide B', [10, -10, 10], [0, 0, 0], {
      hiddenLayers: [hiddenTag],
    });
    builder.setCamera([50, -50, 50], [0, 0, 0], { perspective: true, fov: 30.0 });

    const data = builder.toBytes();
    const model = parseSkp(data);
    expect(model.root.texts.length).toBe(1);
    expect(model.root.texts[0].text).toBe('Corner label');
    expect(model.root.texts[0].layer).toBe('Annotations');
    expect(model.root.texts[0].hidden).toBe(true);
    expect(model.root.texts[0].screenPosition).toEqual([0.25, 0.75]);
    expect(model.root.texts[0].displayLeader).toBe(false);

    expect(model.root.dimensions.length).toBe(1);
    expect(model.root.dimensions[0].text).toBe('10 in');
    expect(model.root.dimensions[0].layer).toBe('Annotations');
    expect(model.root.constructionLines.length).toBe(2);
    expect(model.root.constructionPoints.length).toBe(1);
    expect(model.root.sectionPlanes.map((s) => [s.name, s.label, s.hidden, s.layer])).toEqual([
      ['Section A', 'A', true, 'Annotations'],
      ['Section B', 'B', false, ''],
    ]);
    expect(model.root.sectionPlanes[0].plane).toEqual([0, 0, 1, -5]);

    const annDef = Array.from(model.definitions.values()).find((d) => d.name === 'Annotated')!;
    expect(annDef.texts[0].text).toBe('In component');
    expect(annDef.dimensions.length).toBe(1);
    expect(annDef.constructionLines.length).toBe(1);
    expect(annDef.constructionPoints.length).toBe(1);
    expect(annDef.sectionPlanes[0].name).toBe('Inner');
    [1, 0, 0, 0].forEach((val, idx) =>
      expect(annDef.sectionPlanes[0].plane[idx]).toBeCloseTo(val, 9)
    );

    const grpDef = Array.from(model.definitions.values()).find(
      (d) => d.name === 'Annotated Group'
    )!;
    expect(grpDef.texts[0].text).toBe('Group text');
    expect(grpDef.dimensions.length).toBe(1);
    expect(grpDef.constructionLines.length).toBe(1);
    expect(grpDef.constructionPoints.length).toBe(1);
    expect(grpDef.sectionPlanes[0].name).toBe('Group section');

    expect(model.pages.map((p) => p.name)).toEqual(['Perspective', 'Parallel', 'Hide B']);
    expect(model.pages[0].parallel).toBe(false);
    expect(model.pages[0].fov).toBeCloseTo(45.0);
    expect(model.pages[1].parallel).toBe(true);
    expect(model.pages[1].orthoHeight).toBeCloseTo(80.0);
    expect(model.pages[2].hiddenLayers).toEqual(['Hidden Tag']);
    expect(model.camera!.eye).toEqual([50, -50, 50]);
    expect(model.camera!.fov).toBeCloseTo(30.0);

    // Active section plane tag 0x1394 points to second section plane's entity ID
    const md = extractSkpContents(data).modelData;
    const doc = parseRecords(
      md,
      new Set([...MODEL_CONTAINERS, T_ENTITY_BASE, T_DRAWING, T_SECTION, T_ACTIVE_SECTION])
    )[0];
    const findNode = (node: VffRecord, tagId: number): VffRecord | null => {
      if (node.tag === tagId) return node;
      for (const c of node.children ?? []) {
        const found = findNode(c, tagId);
        if (found) return found;
      }
      return null;
    };
    const rootNode = findNode(doc, 0x1388)!;
    const secPool = rootNode.children!.find((c) => c.tag === T_SECTION_PLANES)!;
    const secIds = secPool.children!.map((sec) => {
      const base = findNode(sec, T_ENTITY_BASE)!;
      return readVarint(base.child(T_ENTITY_ID)!.payload);
    });
    const activeRec = rootNode.children!.find((c) => c.tag === T_ACTIVE_SECTION)!;
    expect(readVarint(activeRec.payload)).toBe(secIds[1]);

    // Child-tag layout parity against genuine SketchUp 2025 saves
    const firstChildTags = (skp: Uint8Array, targetTag: number): number[] => {
      const m = extractSkpContents(skp).modelData;
      const parsed = parseRecords(
        m,
        new Set([
          ...MODEL_CONTAINERS,
          0x55f0,
          0x55f1,
          0x55f4,
          0x55f5,
          0x5208,
          0x5bcc,
          0x59d8,
          0x5bcd,
          0x5bce,
          0x4269,
          0x4268,
          0x426c,
          0x445c,
          0x7148,
          0x6f54,
          0x34bc,
        ])
      );
      let out: number[] | null = null;
      const walk = (n: VffRecord): void => {
        if (n.tag === targetTag && out === null) {
          out = (n.children ?? []).map((c) => c.tag);
          return;
        }
        for (const c of n.children ?? []) walk(c);
      };
      parsed.forEach(walk);
      return out!;
    };
    const genuineAnn = new Uint8Array(
      fs.readFileSync(path.join(WRITER_FIXTURES, 'genuine_annotations_2025.skp'))
    );
    const genuineScenes = new Uint8Array(
      fs.readFileSync(path.join(WRITER_FIXTURES, 'genuine_scenes_2025.skp'))
    );
    for (const tagId of [0x55f0, 0x5bcc, 0x4269, 0x426c, 0x445c]) {
      expect(firstChildTags(data, tagId)).toEqual(firstChildTags(genuineAnn, tagId));
    }
    expect(firstChildTags(data, 0x7148)).toEqual(firstChildTags(genuineScenes, 0x7148));
  });

  it('writes valid 275-byte 0x1585 definition thumbnails and preserves existing template thumbnails', () => {
    const extractDefThumbs = (skpBytes: Uint8Array): Map<string, Uint8Array> => {
      const md = extractSkpContents(skpBytes).modelData;
      const doc = parseRecords(md, [
        0x01f4,
        T_DEFINITIONS,
        T_DEFINITION_SECTION,
        T_DEFINITION_LIST,
        T_DEFINITION,
      ])[0];
      const f901 = doc.child(T_DEFINITIONS)!;
      const sec = f901.child(T_DEFINITION_SECTION)!;
      const lst = sec.child(T_DEFINITION_LIST)!;
      const out = new Map<string, Uint8Array>();
      const dec = new TextDecoder('utf-8');
      for (const d of lst.children ?? []) {
        if (d.tag !== T_DEFINITION) continue;
        const name = dec.decode(d.child(T_DEFINITION_NAME)!.payload);
        const thumb = d.child(T_DEFINITION_THUMBNAIL)!;
        expect(thumb).not.toBeNull();
        expect(d.children![d.children!.length - 1].tag).toBe(T_DEFINITION_THUMBNAIL);
        out.set(name, thumb.payload);
      }
      return out;
    };

    const refThumbs = extractDefThumbs(
      new Uint8Array(fs.readFileSync(path.join(WRITER_FIXTURES, 'genuine_annotations_2025.skp')))
    );
    const refPayload = refThumbs.values().next().value as Uint8Array;
    expect(refPayload.length).toBe(275);
    const refCam = parseRecords(refPayload, [T_THUMBNAIL, T_THUMBNAIL_CAMERA, T_CAMERA])[0]
      .children![0].children![0];

    const builder = createVff();
    const leaf = builder.addComponentDefinition('LeafComp', (d) => d.addFace(SQUARE));
    const mid = builder.addComponentDefinition('MidComp', (d) => {
      d.addFace(SQUARE);
      d.addInstance(leaf, { translation: [15, 0, 0] });
      d.addGroup('NestedGroup', (g) => g.addFace(SQUARE), { translation: [0, 15, 0] });
    });
    const top = builder.addComponentDefinition('TopComp', (d) => {
      d.addInstance(mid, { translation: [30, 0, 0] });
    });
    builder.addInstance(top);
    builder.addGroup('RootGroup', (g) => g.addFace(SQUARE), { translation: [0, 40, 0] });

    const written = builder.toBytes();
    const gotThumbs = extractDefThumbs(written);
    expect(new Set(gotThumbs.keys())).toEqual(
      new Set(['LeafComp', 'MidComp', 'NestedGroup', 'TopComp', 'RootGroup'])
    );
    for (const payload of gotThumbs.values()) {
      expect(payload.length).toBe(275);
      const gotCam = parseRecords(payload, [T_THUMBNAIL, T_THUMBNAIL_CAMERA, T_CAMERA])[0]
        .children![0].children![0];
      expect(gotCam.children!.map((c) => c.tag)).toEqual(refCam.children!.map((c) => c.tag));
      expect(gotCam.child(T_CAMERA_EYE)!.payload.length).toBe(24);
      expect(gotCam.child(T_CAMERA_TARGET)!.payload.length).toBe(24);
      expect(gotCam.child(T_CAMERA_UP)!.payload.length).toBe(24);
      expect(gotCam.child(T_CAMERA_FOV)!.payload.length).toBe(8);
      expect(gotCam.child(T_CAMERA_HEIGHT)!.payload.length).toBe(8);
    }

    // Preserves existing 342-byte JPEG thumbnail on definition_attribute_dictionaries_2026.skp
    const tmplPath = path.join(PY_FIXTURES, 'definition_attribute_dictionaries_2026.skp');
    const tmplBytes = new Uint8Array(fs.readFileSync(tmplPath));
    const origThumbs = extractDefThumbs(tmplBytes);
    expect(origThumbs.get('dc_fixture_box')!.length).toBe(342);
    const origJpg = readZip(tmplBytes, findSubarray(tmplBytes, ZIP_LOCAL)).find(
      (e) => e.name === 'thumbnails/dc_fixture_box.jpg'
    )!.data;

    const extBuilder = createVff(tmplPath);
    const added = extBuilder.addComponentDefinition('AddedComp', (d) => d.addFace(SQUARE));
    extBuilder.addInstance(added, { translation: [25, 0, 0] });
    extBuilder.addGroup('AddedGroup', (g) => g.addFace(SQUARE), { translation: [0, 25, 0] });
    const outBytes = extBuilder.toBytes();
    expect(checkIntegrity(outBytes)).toBe(true);
    const outThumbs = extractDefThumbs(outBytes);
    expect(Buffer.from(outThumbs.get('dc_fixture_box')!)).toEqual(
      Buffer.from(origThumbs.get('dc_fixture_box')!)
    );
    expect(outThumbs.get('AddedComp')!.length).toBe(275);
    expect(outThumbs.get('AddedGroup')!.length).toBe(275);
    const outJpg = readZip(outBytes, findSubarray(outBytes, ZIP_LOCAL)).find(
      (e) => e.name === 'thumbnails/dc_fixture_box.jpg'
    )!.data;
    expect(Buffer.from(outJpg)).toEqual(Buffer.from(origJpg));

    // Also verify save(path)
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-vff-save-'));
    try {
      const savePath = path.join(tmpDir, 'saved.skp');
      extBuilder.save(savePath);
      expect(checkIntegrity(fs.readFileSync(savePath))).toBe(true);
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('keeps model camera untouched when addScene is called and keeps last setCamera call', () => {
    const modelCamBytes = (skp: Uint8Array): Uint8Array => {
      const md = extractSkpContents(skp).modelData;
      const doc = parseRecords(md, [0x01f4, T_CAMERA_MODEL])[0];
      return doc.child(T_CAMERA_MODEL)!.encode();
    };

    const plain = createVff();
    const withScene = createVff();
    withScene.addScene('S', [10, -10, 10], [0, 0, 0]);
    expect(Buffer.from(modelCamBytes(withScene.toBytes()))).toEqual(
      Buffer.from(modelCamBytes(plain.toBytes()))
    );

    const camBuilder = createVff();
    camBuilder.setCamera([10, -10, 10], [0, 0, 0]);
    camBuilder.setCamera([20, -20, 20], [0, 0, 0], { perspective: false, orthoHeight: 50 });
    const camBefore = modelCamBytes(camBuilder.toBytes());
    camBuilder.addScene('S', [10, -10, 10], [0, 0, 0]);
    expect(Buffer.from(modelCamBytes(camBuilder.toBytes()))).toEqual(Buffer.from(camBefore));
  });

  it('parses SketchUp-accepted written_spike.skp and keeps zero empty attribute blocks when unattributed', () => {
    const spikeBytes = new Uint8Array(
      fs.readFileSync(path.join(WRITER_FIXTURES, 'written_spike.skp'))
    );
    expect(checkIntegrity(spikeBytes)).toBe(true);
    const spikeModel = parseSkp(spikeBytes);
    expect(spikeModel.root.faces.length).toBe(6);
    expect(spikeModel.root.edges.length).toBe(12);
    assertBoxGeometry(spikeModel.root);
    const [def] = Array.from(spikeModel.definitions.values());
    expect(def.name).toBe('SpikeBox');
    expect(def.faces.length).toBe(6);
    expect(spikeModel.root.instances.length).toBe(2);

    // Model without attributes emits zero empty 0x05DD attribute containers
    const plain = createVff();
    plain.addFace(SQUARE);
    const plainDef = plain.addComponentDefinition('D', (d) => d.addFace(SQUARE));
    plain.addInstance(plainDef, { translation: [20, 0, 0] });
    plain.addGroup((g) => g.addFace(SQUARE), { translation: [0, 20, 0] });
    const md = extractSkpContents(plain.toBytes()).modelData;
    const records = parseRecords(
      md,
      new Set([
        ...MODEL_CONTAINERS,
        0x07d0,
        0x05dc,
        0x05dd,
        0x36b1,
        0x36b2,
        0x36b3,
        0x2710,
        0x2711,
        0x2712,
        0x2713,
      ])
    );
    const hasDict = (node: VffRecord): boolean =>
      node.tag === 0x36b3 || (node.children ?? []).some(hasDict);
    let emptyBlocks = 0;
    const walk = (node: VffRecord): void => {
      if (node.tag === 0x05dd && !hasDict(node)) emptyBlocks += 1;
      for (const c of node.children ?? []) walk(c);
    };
    records.forEach(walk);
    expect(emptyBlocks).toBe(0);
  });

  it('leaves builder state completely clean when a geometry, annotation, or scene call fails', () => {
    const pngPath = path.join(WRITER_FIXTURES, 'tex.png');
    const badNanPins: UvPair[] = [
      [[0, 0, 0], [0.0, 0.0]],
      [[10, 0, 0], [Number.NaN, 0.0]],
      [[0, 10, 0], [0.0, 1.0]],
    ];
    const badGeometryCalls: Array<(b: VffBuilder) => void> = [
      (b) => b.addFace(SQUARE, { attributes: { x: {} as unknown as number } }),
      (b) => b.addFace(SQUARE, { attributes: { x: attrInt32(2 ** 40) } }),
      (b) =>
        b.addCircle([0, 0, 0], [0, 0, 1], 5, {
          holes: [
            [
              [1, 1, 1],
              [2, 1, 1],
              [2, 2, 1],
            ],
          ],
        }),
      (b) => b.addCircle([0, 0, 0], [0, 0, 1], 5, { attributes: { x: {} as unknown as number } }),
      (b) =>
        b.addFace(SQUARE, {
          material: b.addTextureMaterial('Tex', pngPath),
          frontUv: badNanPins,
        }),
      (b) =>
        b.addCircle([0, 0, 0], [0, 0, 1], 5, {
          material: b.addTextureMaterial('Tex2', pngPath),
          frontUv: badNanPins,
        }),
    ];
    const triangle: Point3[] = [
      [20, 0, 0],
      [30, 0, 0],
      [20, 10, 0],
    ];
    for (const bad of badGeometryCalls) {
      const builder = createVff();
      expect(() => bad(builder)).toThrow(SkpWriteError);
      builder.addFace(triangle);
      const model = parseSkp(builder.toBytes());
      expect(model.root.faces.length).toBe(1);
      expect(model.root.edges.length).toBe(3);
      expect(model.root.vertices.length).toBe(3);
    }

    const badAnnotationAndSceneCalls: Array<(b: VffBuilder) => void> = [
      (b) => b.addText('x', [0, 0, 0], [15, 15, 15], { leaderType: 9 }),
      (b) => b.addDimension([0, 0, 0], [0, 0, 0]),
      (b) => b.addConstructionLine([0, 0, 0]),
      (b) => b.addConstructionPoint([Number.NaN, 0, 0]),
      (b) => b.addSectionPlane([0, 0, 0], [0, 0, 0]),
      (b) => b.addSectionPlane([0, 0, 0], [0, 0, 1], { name: '\ud800' }),
      (b) => b.addSectionPlane([0, 0, 0], [0, 0, 1], { symbol: '\ud800' }),
      (b) => b.addScene('S', [1, 0, 0], [1, 0, 0]),
    ];
    for (const bad of badAnnotationAndSceneCalls) {
      const builder = createVff();
      expect(() => bad(builder)).toThrow(SkpWriteError);
      builder.addFace(triangle);
      const model = parseSkp(builder.toBytes());
      expect(model.root.faces.length).toBe(1);
      expect(model.root.texts).toEqual([]);
      expect(model.root.dimensions).toEqual([]);
      expect(model.root.constructionLines).toEqual([]);
      expect(model.root.constructionPoints).toEqual([]);
      expect(model.root.sectionPlanes).toEqual([]);
      expect(model.pages).toEqual([]);
    }
  });

  it('handles extreme finite coordinates, special Unicode/XML names, and BINARY_FORMAT.md tag coverage', () => {
    // Huge finite construction lines & section plane normals
    const b1 = createVff();
    b1.addConstructionLine([0, 0, 0], { direction: [1e200, 0, 0] });
    b1.addConstructionLine([0, 0, 0], { point2: [1e200, 0, 0] });
    b1.addSectionPlane([3, 4, 5], [1e200, 0, 0]);
    b1.addSectionPlane([3, 4, 5], [1e-200, 0, 0]);
    const m1 = parseSkp(b1.toBytes());
    for (const cl of m1.root.constructionLines) {
      expect(cl.direction[0]).toBeCloseTo(1.0);
      expect(cl.direction[1]).toBeCloseTo(0.0);
      expect(cl.direction[2]).toBeCloseTo(0.0);
    }
    for (const sp of m1.root.sectionPlanes) {
      expect(sp.plane[0]).toBeCloseTo(1.0);
      expect(Number.isFinite(sp.plane[3])).toBe(true);
    }
    expect(() =>
      createVff().addSectionPlane([1.7e308, 1.7e308, 1.7e308], [1, 1, 1])
    ).toThrow(/offset must be finite/);

    // Special text and scene layer names
    const b2 = createVff();
    const specialText = 'Quoted "label" ü 木材\t\n';
    const specialTag = b2.addLayer('Tag "quoted" / ü 木材');
    b2.addText(specialText, [0, 0, 0], { layer: specialTag });
    b2.addScene('Special scene', [10, -10, 10], [0, 0, 0], { hiddenLayers: [specialTag] });
    const m2 = parseSkp(b2.toBytes());
    expect(m2.root.texts[0].text).toBe(specialText);
    expect(m2.root.texts[0].layer).toBe('Tag "quoted" / ü 木材');
    expect(m2.pages[0].hiddenLayers).toEqual(['Tag "quoted" / ü 木材']);

    // BINARY_FORMAT.md §7 tag coverage in TypeScript VFF writer sources
    const repoRoot = path.resolve(__dirname, '..', '..', '..');
    const tsSources =
      fs.readFileSync(path.join(repoRoot, 'packages/typescript/src/blank-document-vff.ts'), 'utf8') +
      fs.readFileSync(path.join(repoRoot, 'packages/typescript/src/vff-writer/template.ts'), 'utf8') +
      fs.readFileSync(path.join(repoRoot, 'packages/typescript/src/vff-writer/uv.ts'), 'utf8');
    const allowed = new Set<string>();
    const tagRe = /\bT_[A-Z0-9_]+\s*=\s*0x([0-9A-Fa-f]+)/g;
    let m: RegExpExecArray | null;
    while ((m = tagRe.exec(tsSources)) !== null) {
      const val = parseInt(m[1], 16);
      const leHex =
        (val & 0xff).toString(16).padStart(2, '0').toUpperCase() +
        ((val >> 8) & 0xff).toString(16).padStart(2, '0').toUpperCase();
      allowed.add(leHex);
    }
    const section7 = fs
      .readFileSync(path.join(repoRoot, 'docs/BINARY_FORMAT.md'), 'utf8')
      .split('## 7.')[1];
    const docTags = Array.from(section7.matchAll(/`([0-9A-F]{4})`/g)).map((hit) => hit[1]);
    for (const tag of new Set(docTags)) {
      expect(allowed.has(tag)).toBe(true);
    }
  });

  it('seeds component-definition GUIDs deterministically when guidSeed is set', () => {
    const build = (opts: Record<string, unknown>) => {
      const b = createVff(opts);
      const mat = b.addMaterial('Red', [200, 40, 40]);
      const widget = b.addComponentDefinition('Widget', (def) => {
        def.addFace(SQUARE, { material: mat });
      });
      const assembly = b.addComponentDefinition('Assembly', (def) => {
        def.addInstance(widget, { translation: [10, 0, 0] });
        def.addGroup(
          'SubGroup',
          (grp) => {
            grp.addFace(SQUARE, { material: mat });
          },
          { translation: [0, 10, 0] }
        );
      });
      b.addInstance(widget, { translation: [20, 0, 0] });
      b.addInstance(assembly, { translation: [40, 0, 0] });
      return b.toBytes();
    };

    const seedA = { guidSeed: 0x12345678, saveTime: 1700000123, definitionTime: 1700000456 };
    const seedB = { guidSeed: 0x87654321, saveTime: 1700000123, definitionTime: 1700000456 };
    const run1 = build(seedA);
    const run2 = build(seedA);
    const runOther = build(seedB);
    const unseeded1 = build({});
    const unseeded2 = build({});

    expect(Buffer.from(run1).equals(Buffer.from(run2))).toBe(true);
    expect(checkIntegrity(run1)).toBe(true);

    const guidsOf = (buf: Uint8Array) => {
      const m = parseSkp(buf);
      const map: Record<string, string> = {};
      for (const d of m.definitions.values()) map[d.name] = d.guid;
      return map;
    };
    const g1 = guidsOf(run1);
    const gOther = guidsOf(runOther);
    const gu1 = guidsOf(unseeded1);
    const gu2 = guidsOf(unseeded2);
    expect(g1.Widget).not.toBe(gOther.Widget);
    expect(g1.Assembly).not.toBe(gOther.Assembly);
    expect(gu1.Widget).not.toBe(gu2.Widget);
  });

  it('writes and reads back material attribute dictionaries via material.xml', () => {
    const b = createVff();
    const solid = b.addMaterial('AttrSolid', [210, 120, 60], {
      attributeDicts: [
        [
          'all_types',
          {
            null_v: attrNull(),
            bool_t: attrBool(true),
            bool_f: attrBool(false),
            int_v: attrInt32(-42),
            dbl_v: attrDouble(1.2345678901234567),
            len_v: attrLength(48.25),
            time_v: attrTime(1700000500),
            str_v: attrString('before ]]> <mid> & "quotes" \'apos\' café'),
            pt_v: attrPoint3d(1.5, -2.25, 3.75),
            vec_v: attrVector3d(0.0, 1.0, -0.5),
            arr_v: attrArray(['x', 7, [true, null, attrLength(2.5), attrPoint3d(1.0, 2.0, 3.0)]]),
            empty_arr: [],
          },
        ],
        ['dict<&>"\'name', { 'key<&>"\'name': 'ok' }],
        ['empty_dict', {}],
      ],
    });
    const textured = b.addTextureMaterial('AttrTex', path.join(WRITER_FIXTURES, 'tex.png'), 12.0, 8.0, 1.0, {
      attributes: { grade: 'A', tile_in: attrLength(12.0) },
      attributeDictName: 'tex_meta',
    });
    b.addFace(SQUARE, { material: solid, backMaterial: textured });
    const data = b.toBytes();
    expect(checkIntegrity(data)).toBe(true);

    const entries = new Map(entriesOf(data).map((e) => [e.name, e.data]));
    const solidXml = new TextDecoder().decode(entries.get('materials/AttrSolid/material.xml')!);
    const texXml = new TextDecoder().decode(entries.get('materials/AttrTex/material.xml')!);
    expect(solidXml).toContain('xmlns:n0="http://sketchup.google.com/schemas/1.0/types"');
    expect(solidXml).toContain('<n0:AttributeDictionaries ');
    expect(solidXml).toContain(']]]]><![CDATA[>');
    expect(texXml).toContain('<n0:AttributeDictionaries ');

    // No 0x05DD attribute block inside model.dat 0x32C8 material records
    const top = parseRecords(entries.get('model.dat')!, [
      ...MODEL_CONTAINERS,
      T_MATERIAL,
      T_ENTITY_BASE,
    ]);
    const matList = top[0].child(T_MATERIALS)!.child(T_MATERIAL_SECTION)!.child(T_MATERIAL_LIST)!;
    for (const mrec of matList.children!) {
      const ebase = mrec.child(T_ENTITY_BASE)!;
      expect(ebase.child(0x05dd)).toBeNull();
    }

    const model = parseSkp(data);
    const byName = new Map(model.materials.map((m) => [m.name, m]));
    expect(byName.get('AttrSolid')?.attributeDictionaries).toEqual({
      all_types: {
        null_v: null,
        bool_t: true,
        bool_f: false,
        int_v: -42,
        dbl_v: 1.2345678901234567,
        len_v: 48.25,
        time_v: 1700000500,
        str_v: 'before ]]> <mid> & "quotes" \'apos\' café',
        pt_v: [1.5, -2.25, 3.75],
        vec_v: [0.0, 1.0, -0.5],
        arr_v: ['x', 7, [true, null, 2.5, [1.0, 2.0, 3.0]]],
        empty_arr: [],
      },
      'dict<&>"\'name': { 'key<&>"\'name': 'ok' },
      empty_dict: {},
    });
    expect(byName.get('AttrTex')?.attributeDictionaries).toEqual({
      tex_meta: { grade: 'A', tile_in: 12.0 },
    });

    // Invalid material attributes fail cleanly without registering the material
    const bad = createVff();
    expect(() => bad.addMaterial('BadFloat', [10, 20, 30], { attributes: { x: Number.NaN } })).toThrow(SkpWriteError);
    expect(() => bad.addMaterial('BadCtrl', [10, 20, 30], { attributes: { x: 'bad\x00char' } })).toThrow(SkpWriteError);
    expect(bad.materialsByName.has('BadFloat')).toBe(false);
    expect(bad.materialsByName.has('BadCtrl')).toBe(false);
  });
});
