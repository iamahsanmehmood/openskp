import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as zlib from 'zlib';
import { describe, it, expect } from 'vitest';
import { create } from '../src/create';
import { main as cliMain } from '../src/cli';
import {
  buildInstancedScene,
  buildScene,
  fromFragments,
  toFragments,
  toGLB,
  toInstancedGLB,
  type InstancedNode,
} from '../src/index';

const FIXTURES_DIR = path.join(__dirname, 'fixtures');
const FAR_LOOSE_EDGES = path.join(FIXTURES_DIR, 'far_loose_edges_2017.skp');

function makeSolidPng(r: number, g: number, b: number, width = 2, height = 2): Uint8Array {
  const crcTable = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = (c & 1) !== 0 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crcTable[n] = c >>> 0;
  }
  const crc32 = (buf: Uint8Array): number => {
    let c = 0xffffffff;
    for (let i = 0; i < buf.length; i++) c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (tag: string, data: Uint8Array): Uint8Array => {
    const out = new Uint8Array(12 + data.length);
    const dv = new DataView(out.buffer);
    dv.setUint32(0, data.length, false);
    for (let i = 0; i < 4; i++) out[4 + i] = tag.charCodeAt(i);
    out.set(data, 8);
    dv.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)), false);
    return out;
  };

  const ihdr = new Uint8Array(13);
  const ihdrDv = new DataView(ihdr.buffer);
  ihdrDv.setUint32(0, width, false);
  ihdrDv.setUint32(4, height, false);
  ihdr[8] = 8;
  ihdr[9] = 2;

  const raw = new Uint8Array((1 + width * 3) * height);
  for (let y = 0; y < height; y++) {
    const rowOff = y * (1 + width * 3);
    raw[rowOff] = 0;
    for (let x = 0; x < width; x++) {
      raw[rowOff + 1 + x * 3] = r;
      raw[rowOff + 2 + x * 3] = g;
      raw[rowOff + 3 + x * 3] = b;
    }
  }
  const idat = new Uint8Array(zlib.deflateSync(Buffer.from(raw)));
  const sig = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const parts = [sig, chunk('IHDR', ihdr), chunk('IDAT', idat), chunk('IEND', new Uint8Array(0))];
  const total = parts.reduce((acc, p) => acc + p.length, 0);
  const out = new Uint8Array(total);
  let off = 0;
  for (const p of parts) {
    out.set(p, off);
    off += p.length;
  }
  return out;
}

function parseGlb(bytes: Uint8Array): { json: any; binary: Uint8Array } {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  expect(new TextDecoder().decode(bytes.subarray(0, 4))).toBe('glTF');
  expect(view.getUint32(4, true)).toBe(2);
  expect(view.getUint32(8, true)).toBe(bytes.length);
  const jsonLen = view.getUint32(12, true);
  const json = JSON.parse(new TextDecoder().decode(bytes.subarray(20, 20 + jsonLen)));
  const binOff = 20 + jsonLen;
  let binary = new Uint8Array(0);
  if (binOff + 8 <= bytes.length) {
    const binLen = view.getUint32(binOff, true);
    binary = bytes.subarray(binOff + 8, binOff + 8 + binLen);
  }
  return { json, binary };
}

function mat4Mul(a: readonly number[], b: readonly number[]): number[] {
  const out = new Array<number>(16).fill(0);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = s;
    }
  }
  return out;
}

function nodeLocalMatrix(node: any): number[] {
  if (Array.isArray(node.matrix)) return node.matrix.map(Number);
  const m = [
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    0, 0, 0, 1,
  ];
  if (Array.isArray(node.translation)) {
    m[12] = Number(node.translation[0]);
    m[13] = Number(node.translation[1]);
    m[14] = Number(node.translation[2]);
  }
  return m;
}

function readAccessor(json: any, binary: Uint8Array, accIdx: number): number[] {
  const acc = json.accessors[accIdx];
  const bv = json.bufferViews[acc.bufferView];
  const base = (bv.byteOffset ?? 0) + (acc.byteOffset ?? 0);
  const dv = new DataView(binary.buffer, binary.byteOffset, binary.byteLength);
  const ncomp = acc.type === 'VEC3' ? 3 : acc.type === 'VEC2' ? 2 : 1;
  const compSize = acc.componentType === 5123 ? 2 : 4;
  const stride = bv.byteStride ?? compSize * ncomp;
  const out: number[] = [];
  for (let i = 0; i < acc.count; i++) {
    const off = base + i * stride;
    for (let c = 0; c < ncomp; c++) {
      if (acc.componentType === 5126) out.push(dv.getFloat32(off + c * 4, true));
      else if (acc.componentType === 5125) out.push(dv.getUint32(off + c * 4, true));
      else if (acc.componentType === 5123) out.push(dv.getUint16(off + c * 2, true));
    }
  }
  return out;
}

function extractWorldTriangles(bytes: Uint8Array): string[] {
  const { json, binary } = parseGlb(bytes);
  const nodes: any[] = json.nodes ?? [];
  const meshes: any[] = json.meshes ?? [];
  const rootIndices: number[] = json.scenes?.[json.scene ?? 0]?.nodes ?? [];
  const ident = [
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    0, 0, 0, 1,
  ];
  const tris: string[] = [];
  const fmt = (v: number): string => {
    const r = Math.round(v * 1e4) / 1e4;
    return Object.is(r, -0) ? '0' : r.toFixed(4);
  };

  const walk = (nodeIdx: number, parentM: number[]): void => {
    const node = nodes[nodeIdx];
    const world = mat4Mul(parentM, nodeLocalMatrix(node));
    if (node.mesh !== undefined) {
      const mesh = meshes[node.mesh];
      for (const prim of mesh.primitives ?? []) {
        const pos = readAccessor(json, binary, prim.attributes.POSITION);
        const idx = prim.indices !== undefined
          ? readAccessor(json, binary, prim.indices)
          : Array.from({ length: pos.length / 3 }, (_, i) => i);
        const wpts: string[] = [];
        for (let i = 0; i < pos.length; i += 3) {
          const x = pos[i];
          const y = pos[i + 1];
          const z = pos[i + 2];
          const wx = world[0] * x + world[4] * y + world[8] * z + world[12];
          const wy = world[1] * x + world[5] * y + world[9] * z + world[13];
          const wz = world[2] * x + world[6] * y + world[10] * z + world[14];
          wpts.push(`${fmt(wx)},${fmt(wy)},${fmt(wz)}`);
        }
        for (let i = 0; i + 2 < idx.length; i += 3) {
          const a = wpts[idx[i]];
          const b = wpts[idx[i + 1]];
          const c = wpts[idx[i + 2]];
          const rots = [`${a}|${b}|${c}`, `${b}|${c}|${a}`, `${c}|${a}|${b}`];
          rots.sort();
          tris.push(rots[0]);
        }
      }
    }
    for (const childIdx of node.children ?? []) {
      walk(childIdx, world);
    }
  };

  for (const rIdx of rootIndices) walk(rIdx, ident);
  tris.sort();
  return tris;
}

function collectNames(node: InstancedNode): string[] {
  const names = [node.name];
  for (const child of node.children) names.push(...collectNames(child));
  return names;
}

describe('instanced hidden node export filtering', () => {
  for (const fixture of ['instanced_hidden_vff.skp', 'instanced_hidden_classic.skp']) {
    it(`matches flat GLB triangles and omits hidden meshes/nodes on ${fixture}`, () => {
      const buf = fs.readFileSync(path.join(FIXTURES_DIR, fixture));
      const flatGlb = toGLB(buildScene(buf));
      const instScene = buildInstancedScene(buf);

      // buildInstancedScene() keeps hidden nodes intact.
      const sceneNames = collectNames(instScene.sceneHierarchy);
      expect(sceneNames).toContain('HiddenComp');
      expect(sceneNames).toContain('HiddenGroup');
      expect(sceneNames).toContain('NestedHidden');
      expect(sceneNames).toContain('NestedHiddenGroup');

      const instGlb = toInstancedGLB(instScene);
      const instAllGlb = toInstancedGLB(instScene, { includeHidden: true });

      const flatTris = extractWorldTriangles(flatGlb);
      const instTris = extractWorldTriangles(instGlb);
      const instAllTris = extractWorldTriangles(instAllGlb);

      expect(flatTris.length).toBe(12);
      expect(instTris).toEqual(flatTris);
      expect(instAllTris.length).toBe(28);

      const visJson = parseGlb(instGlb).json;
      const allJson = parseGlb(instAllGlb).json;
      expect(visJson.meshes.length).toBe(2);
      expect(allJson.meshes.length).toBe(4);
      const visNodeNames = (visJson.nodes ?? []).map((n: any) => n.name);
      expect(visNodeNames).not.toContain('HiddenComp');
      expect(visNodeNames).not.toContain('HiddenGroup');
      expect(visNodeNames).not.toContain('NestedHidden');
      expect(visNodeNames).not.toContain('NestedHiddenGroup');
      // No invalid empty children arrays per glTF 2.0 spec.
      for (const n of visJson.nodes ?? []) {
        if (n.children !== undefined) expect(n.children.length).toBeGreaterThan(0);
      }

      // Fragments also omits hidden nodes/subtrees by default and restores them with includeHidden.
      const fragVis = fromFragments(toFragments(instScene, { raw: true }));
      const fragAll = fromFragments(toFragments(instScene, { raw: true, includeHidden: true }));
      const fragVisNames = collectNames(fragVis.sceneHierarchy);
      const fragAllNames = collectNames(fragAll.sceneHierarchy);
      expect(fragVisNames).toContain('VisibleComp');
      expect(fragVisNames).toContain('NestedVisible');
      expect(fragVisNames).not.toContain('HiddenComp');
      expect(fragVisNames).not.toContain('HiddenGroup');
      expect(fragVisNames).not.toContain('NestedHidden');
      expect(fragVisNames).not.toContain('NestedHiddenGroup');
      expect(fragAllNames).toContain('HiddenComp');
      expect(fragAllNames).toContain('HiddenGroup');
    });
  }

  it('omits hidden-only meshes, materials, and texture images in instanced GLB and Fragments', () => {
    const b = create();
    const visMat = b.addTextureMaterial('VisibleTex', makeSolidPng(30, 180, 60), 'visible.png');
    const hidMat = b.addTextureMaterial('HiddenTex', makeSolidPng(220, 40, 40), 'hidden.png');
    const visDef = b.addComponentDefinition('VisBox', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], {
        material: visMat,
        backMaterial: visMat,
      });
    });
    const hidDef = b.addComponentDefinition('HidBox', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], {
        material: hidMat,
        backMaterial: hidMat,
      });
    });
    b.addInstance(visDef, { name: 'VisInst' });
    b.addInstance(hidDef, { name: 'HidInst', translation: [30, 0, 0], hidden: true });
    const skpBytes = b.toBytes();

    const instScene = buildInstancedScene(skpBytes);
    const glbVis = toInstancedGLB(instScene, { textures: true });
    const glbAll = toInstancedGLB(instScene, { textures: true, includeHidden: true });
    const glbFlat = toGLB(buildScene(skpBytes), { textures: true });

    const jVis = parseGlb(glbVis).json;
    const jAll = parseGlb(glbAll).json;

    expect(jVis.meshes.length).toBe(1);
    expect(jAll.meshes.length).toBe(2);
    expect(jVis.materials.length).toBe(1);
    expect(jAll.materials.length).toBe(2);
    expect(jVis.materials[0].name).toBe('VisibleTex');
    expect((jVis.images ?? []).length).toBe(1);
    expect((jAll.images ?? []).length).toBe(2);
    expect(extractWorldTriangles(glbVis)).toEqual(extractWorldTriangles(glbFlat));

    const fragVis = fromFragments(toFragments(instScene, { raw: true }));
    const fragAll = fromFragments(toFragments(instScene, { raw: true, includeHidden: true }));
    expect(fragVis.gltfMaterials.length).toBe(1);
    expect(fragAll.gltfMaterials.length).toBe(2);
    expect(fragVis.meshResources.length).toBe(1);
    expect(fragAll.meshResources.length).toBe(2);
  });

  it('keeps components on switched-off tags visible, matching flat GLB', () => {
    const b = create();
    const offTag = b.addLayer('OffTag', { hidden: true });
    const tile = b.addComponentDefinition('Tile', (def) => {
      def.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]]);
    });
    b.addInstance(tile, { name: 'OnOffTag', layer: offTag });
    const skpBytes = b.toBytes();

    const flatTris = extractWorldTriangles(toGLB(buildScene(skpBytes)));
    const instTris = extractWorldTriangles(toInstancedGLB(buildInstancedScene(skpBytes)));
    expect(flatTris.length).toBeGreaterThan(0);
    expect(instTris).toEqual(flatTris);
  });

  it('stays byte-for-byte identical on far_loose_edges_2017.skp and keeps curve origins', () => {
    const buf = fs.readFileSync(FAR_LOOSE_EDGES);
    const instScene = buildInstancedScene(buf);

    const meshOriginByDef = new Map<unknown, readonly number[]>();
    for (const r of instScene.meshResources) meshOriginByDef.set(r.definitionId, r.origin);
    for (const c of instScene.curveResources) {
      if (meshOriginByDef.has(c.definitionId)) {
        expect(c.origin).toEqual(meshOriginByDef.get(c.definitionId));
      }
    }

    const glbDefault = toInstancedGLB(instScene);
    const glbInclude = toInstancedGLB(instScene, { includeHidden: true });
    const glbFlat = toGLB(buildScene(buf));
    expect(Buffer.from(glbDefault).equals(Buffer.from(glbInclude))).toBe(true);
    expect(extractWorldTriangles(glbDefault)).toEqual(extractWorldTriangles(glbFlat));

    const fragDefault = toFragments(instScene, { raw: true });
    const fragInclude = toFragments(instScene, { raw: true, includeHidden: true });
    expect(Buffer.from(fragDefault).equals(Buffer.from(fragInclude))).toBe(true);
  });

  it('CLI --instanced matches flat GLB on instanced_hidden_vff.skp', () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-ts-hidden-'));
    try {
      const src = path.join(FIXTURES_DIR, 'instanced_hidden_vff.skp');
      const flatOut = path.join(tmpDir, 'flat.glb');
      const instOut = path.join(tmpDir, 'inst.glb');
      expect(cliMain(['convert', src, flatOut])).toBe(0);
      expect(cliMain(['convert', src, instOut, '--instanced'])).toBe(0);
      expect(extractWorldTriangles(fs.readFileSync(instOut))).toEqual(
        extractWorldTriangles(fs.readFileSync(flatOut))
      );
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });
});
