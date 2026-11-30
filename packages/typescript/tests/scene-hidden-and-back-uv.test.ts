import * as fs from 'fs';
import * as path from 'path';
import { describe, expect, it } from 'vitest';
import { create, SkpFile, SkpScene, InstancedScene } from '../src';

const FIXTURES = path.join(__dirname, 'fixtures');
const SDK_FIXTURES = [
  'sdk_scene_hidden_back_uv_2017.skp',
  'sdk_scene_hidden_back_uv_2020.skp',
  'sdk_scene_hidden_back_uv_2021.skp',
] as const;
const INCH = 0.0254;

const PNG_1X1 = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48,
  0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
  0x00, 0x90, 0x77, 0x53, 0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78,
  0x9c, 0x63, 0x38, 0x91, 0x62, 0x04, 0x00, 0x03, 0x56, 0x01, 0x5f, 0xe8, 0x17, 0x84,
  0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
]);

const r4 = (v: number) => Math.round(v * 10000) / 10000;

function quad(x0: number, y0: number, z0: number): [number, number, number][] {
  return [
    [x0, y0, z0],
    [x0 + 10, y0, z0],
    [x0 + 10, y0 + 10, z0],
    [x0, y0 + 10, z0],
  ];
}

function bakedTrisByZ(scene: SkpScene): Record<number, number> {
  const out: Record<number, number> = {};
  for (const prim of scene.glbPrimitives) {
    for (let t = 0; t < prim.indices.length / 3; t++) {
      const vi = prim.indices[3 * t];
      const z = Math.round(prim.positions[3 * vi + 1] / INCH);
      out[z] = (out[z] ?? 0) + 1;
    }
  }
  return out;
}

function bakedTexturedAtZ(scene: SkpScene, zTarget: number) {
  const frontUvs: Record<string, [number, number]> = {};
  const backUvs: Record<string, [number, number]> = {};
  let frontTris = 0, backTris = 0, dsTris = 0;
  for (const prim of scene.glbPrimitives) {
    const mat = scene.gltfMaterials[prim.materialIndex];
    if (mat.name !== 'SignTex') continue;
    const ds = Boolean(mat.doubleSided);
    const backSet = new Set(prim.backTriangles);
    for (let t = 0; t < prim.indices.length / 3; t++) {
      const vi0 = prim.indices[3 * t];
      if (Math.round(prim.positions[3 * vi0 + 1] / INCH) !== zTarget) continue;
      const isBack = backSet.has(t);
      if (ds) dsTris++;
      if (isBack) backTris++; else frontTris++;
      const target = isBack ? backUvs : frontUvs;
      for (let k = 0; k < 3; k++) {
        const vi = prim.indices[3 * t + k];
        const x = Math.round(prim.positions[3 * vi] / INCH);
        const y = Math.round(-prim.positions[3 * vi + 2] / INCH);
        target[`${x},${y}`] = [r4(prim.uvs[2 * vi]), r4(prim.uvs[2 * vi + 1])];
      }
    }
  }
  return { frontTris, backTris, dsTris, frontUvs, backUvs };
}

function instancedResourceUvs(instanced: InstancedScene, resId: string) {
  const res = instanced.meshResources.find((r) => r.id === resId)!;
  const frontUvs: Record<string, [number, number]> = {};
  const backUvs: Record<string, [number, number]> = {};
  let frontTris = 0, backTris = 0, dsTris = 0;
  for (const prim of res.primitives) {
    const mat = instanced.gltfMaterials[prim.materialIndex];
    const ds = Boolean(mat.doubleSided);
    const backSet = new Set(prim.backTriangles);
    for (let t = 0; t < prim.indices.length / 3; t++) {
      const isBack = backSet.has(t);
      if (ds) dsTris++;
      if (isBack) backTris++; else frontTris++;
      const target = isBack ? backUvs : frontUvs;
      for (let k = 0; k < 3; k++) {
        const vi = prim.indices[3 * t + k];
        const x = Math.round(prim.positions[3 * vi] / INCH);
        const y = Math.round(-prim.positions[3 * vi + 2] / INCH);
        target[`${x},${y}`] = [r4(prim.uvs[2 * vi]), r4(prim.uvs[2 * vi + 1])];
      }
    }
  }
  return { frontTris, backTris, dsTris, frontUvs, backUvs };
}

function buildWriterModel(): SkpFile {
  const b = create();
  const signTex = b.addTextureMaterial('SignTex', PNG_1X1, 'tex.png', 20, 10);

  const hiddenCompDef = b.addComponentDefinition('HiddenCompDef', (d) => {
    d.addFace(quad(0, 0, 1));
  });
  b.addGroup((g) => {
    g.addFace(quad(0, 0, 1));
  }, { name: 'HiddenGroup', translation: [60, 0, 39], hidden: true });
  const leafDef = b.addComponentDefinition('NestedLeafDef', (d) => {
    d.addFace(quad(0, 0, 1));
  });
  const outerVisDef = b.addComponentDefinition('OuterWithHiddenChildDef', (d) => {
    d.addInstance(leafDef, { name: 'InnerHiddenInst', hidden: true });
  });
  const outerHidDef = b.addComponentDefinition('OuterWithVisibleChildDef', (d) => {
    d.addInstance(leafDef, { name: 'InnerVisibleInst', hidden: false });
  });
  const mixedDef = b.addComponentDefinition('MixedFacesDef', (d) => {
    d.addFace(quad(0, 0, 1));
    d.addFace(quad(0, 0, 6), { hidden: true });
  });
  const inhDef = b.addComponentDefinition('InheritedBackDef', (d) => {
    d.addFace(quad(0, 0, 1), {
      material: signTex,
      frontUv: [
        [[0, 0, 1], [0.3, 0.4]],
        [[10, 0, 1], [2.3, 0.4]],
        [[0, 10, 1], [0.3, 1.9]],
      ],
    });
  });

  b.addFace(quad(0, 0, 10));
  b.addFace(quad(20, 0, 20), { hidden: true });
  b.addInstance(hiddenCompDef, { name: 'HiddenCompInst', translation: [40, 0, 29], hidden: true });
  b.addInstance(outerVisDef, { name: 'VisibleOuterInst', translation: [80, 0, 49], hidden: false });
  b.addInstance(outerHidDef, { name: 'HiddenOuterInst', translation: [100, 0, 59], hidden: true });
  b.addInstance(mixedDef, { name: 'MixedCopyA', translation: [120, 0, 69] });
  b.addInstance(mixedDef, { name: 'MixedCopyB', translation: [140, 0, 79] });
  b.addFace(quad(160, 0, 90), {
    material: signTex,
    backMaterial: signTex,
    frontUv: [
      [[160, 0, 90], [0, 0]],
      [[170, 0, 90], [1, 0]],
      [[160, 10, 90], [0, 0.5]],
    ],
    backUv: [
      [[160, 0, 90], [0.25, 0.15]],
      [[170, 0, 90], [2.25, 0.15]],
      [[160, 10, 90], [0.25, 1.65]],
    ],
  });
  const samePins: [[number, number, number], [number, number]][] = [
    [[180, 0, 100], [0.1, 0.2]],
    [[190, 0, 100], [1.1, 0.2]],
    [[180, 10, 100], [0.1, 1.2]],
  ];
  b.addFace(quad(180, 0, 100), {
    material: signTex,
    backMaterial: signTex,
    frontUv: samePins,
    backUv: samePins,
  });
  b.addInstance(inhDef, { name: 'PaintedParentInst', translation: [200, 0, 109], material: signTex });

  return SkpFile.fromBuffer(b.toBytes());
}

function assertGroundTruth(skp: SkpFile) {
  const baked = skp.buildScene();
  expect(bakedTrisByZ(baked)).toEqual({ 10: 4, 70: 4, 80: 4, 90: 4, 100: 2, 110: 4 });
  const topBaked = Object.fromEntries(baked.sceneHierarchy.children.map((n) => [n.name, n]));
  expect(Object.keys(topBaked).sort()).toEqual([
    'MixedCopyA',
    'MixedCopyB',
    'PaintedParentInst',
    'VisibleOuterInst',
  ]);
  expect(topBaked.VisibleOuterInst.children).toEqual([]);

  const c6 = bakedTexturedAtZ(baked, 90);
  expect([c6.frontTris, c6.backTris, c6.dsTris]).toEqual([2, 2, 0]);
  expect(c6.frontUvs).toEqual({ '160,0': [0, 0], '170,0': [1, 0], '170,10': [1, 0.5], '160,10': [0, 0.5] });
  expect(c6.backUvs).toEqual({ '160,0': [0.25, 0.15], '170,0': [2.25, 0.15], '170,10': [2.25, 1.65], '160,10': [0.25, 1.65] });

  const c7 = bakedTexturedAtZ(baked, 100);
  expect([c7.frontTris, c7.backTris, c7.dsTris]).toEqual([2, 0, 2]);
  expect(c7.frontUvs).toEqual({ '180,0': [0.1, 0.2], '190,0': [1.1, 0.2], '190,10': [1.1, 1.2], '180,10': [0.1, 1.2] });
  expect(c7.backUvs).toEqual({});

  const c8 = bakedTexturedAtZ(baked, 110);
  expect([c8.frontTris, c8.backTris, c8.dsTris]).toEqual([2, 2, 0]);
  expect(c8.frontUvs).toEqual({ '200,0': [0.3, 0.4], '210,0': [2.3, 0.4], '210,10': [2.3, 1.9], '200,10': [0.3, 1.9] });
  expect(c8.backUvs).toEqual({ '200,0': [0, 0], '210,0': [1, 0], '210,10': [1, 0.5], '200,10': [0, 0.5] });

  const bakedAll = skp.buildScene({ includeHidden: true });
  expect(bakedTrisByZ(bakedAll)).toEqual({
    10: 4, 20: 4, 30: 4, 40: 4, 50: 4, 60: 4,
    70: 4, 75: 4, 80: 4, 85: 4, 90: 4, 100: 2, 110: 4,
  });
  const topAll = Object.fromEntries(bakedAll.sceneHierarchy.children.map((n) => [n.name, n]));
  expect(topAll.HiddenCompInst).toBeDefined();
  expect(topAll.HiddenGroup).toBeDefined();
  expect(topAll.VisibleOuterInst.children.map((c) => c.name)).toEqual(['InnerHiddenInst']);
  expect(topAll.HiddenOuterInst.children.map((c) => c.name)).toEqual(['InnerVisibleInst']);

  const inst = skp.buildInstancedScene();
  const topInst = Object.fromEntries(inst.sceneHierarchy.children.map((n) => [n.name, n]));
  expect(topInst.HiddenCompInst.hidden).toBe(true);
  expect(topInst.HiddenGroup.hidden).toBe(true);
  expect(topInst.VisibleOuterInst.hidden).toBe(false);
  expect(topInst.VisibleOuterInst.children[0].name).toBe('InnerHiddenInst');
  expect(topInst.VisibleOuterInst.children[0].hidden).toBe(true);
  expect(topInst.HiddenOuterInst.hidden).toBe(true);
  expect(topInst.HiddenOuterInst.children[0].name).toBe('InnerVisibleInst');
  expect(topInst.HiddenOuterInst.children[0].hidden).toBe(false);

  expect(topInst.MixedCopyA.meshResourceId).toBe(topInst.MixedCopyB.meshResourceId);
  const mixedRes = inst.meshResources.find((r) => r.id === topInst.MixedCopyA.meshResourceId)!;
  expect(mixedRes.primitives.reduce((s, p) => s + p.indices.length / 3, 0)).toBe(4);
  const rootRes = inst.meshResources.find((r) => r.id === inst.sceneHierarchy.meshResourceId)!;
  expect(rootRes.primitives.reduce((s, p) => s + p.indices.length / 3, 0)).toBe(10);

  const ic8 = instancedResourceUvs(inst, topInst.PaintedParentInst.meshResourceId!);
  expect([ic8.frontTris, ic8.backTris, ic8.dsTris]).toEqual([2, 2, 0]);
  expect(ic8.frontUvs).toEqual({ '0,0': [0.3, 0.4], '10,0': [2.3, 0.4], '10,10': [2.3, 1.9], '0,10': [0.3, 1.9] });
  expect(ic8.backUvs).toEqual({ '0,0': [0, 0], '10,0': [1, 0], '10,10': [1, 0.5], '0,10': [0, 0.5] });

  const instAll = skp.buildInstancedScene({ includeHidden: true });
  const topInstAll = Object.fromEntries(instAll.sceneHierarchy.children.map((n) => [n.name, n]));
  const mixedResAll = instAll.meshResources.find((r) => r.id === topInstAll.MixedCopyA.meshResourceId)!;
  expect(mixedResAll.primitives.reduce((s, p) => s + p.indices.length / 3, 0)).toBe(8);
  const rootResAll = instAll.meshResources.find((r) => r.id === instAll.sceneHierarchy.meshResourceId)!;
  expect(rootResAll.primitives.reduce((s, p) => s + p.indices.length / 3, 0)).toBe(14);
}

describe('scene hidden entities and back-side texture placement (#754)', () => {
  for (const fname of SDK_FIXTURES) {
    it(`matches SketchUp ground truth on ${fname}`, () => {
      assertGroundTruth(SkpFile.fromBuffer(fs.readFileSync(path.join(FIXTURES, fname))));
    });
  }

  it('matches SketchUp ground truth on classic writer output', () => {
    assertGroundTruth(buildWriterModel());
  });
});
