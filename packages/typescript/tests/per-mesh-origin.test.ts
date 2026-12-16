import { describe, it, expect } from 'vitest';
import * as fs from 'node:fs';
import * as path from 'node:path';
import {
  create,
  buildScene,
  buildInstancedScene,
  toGLB,
  toInstancedGLB,
  toFragments,
  fromFragments,
  toOBJ,
  toSTLAscii,
  toPLYAscii,
  toDAE,
  toDXF,
  toIFC,
  MESH_ORIGIN_THRESHOLD_M,
  worldPositions,
  InstancedNode,
  InstancedScene,
} from '../src/index';

const BOX_MM: [number, number, number] = [254.0, 508.0, 254.0];
const FAR_MM = 3_000_000_000.0; // 3,000 km, the distance from openskp#834
const MM = 1 / 25.4;
const IDENTITY_GLTF = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];

function buildBoxSkp(farMm = 0.0, drawFar = false): Uint8Array {
  const b = create();
  const [x, y, z] = BOX_MM.map((v) => v * MM);
  const ox = drawFar ? farMm * MM : 0.0;
  const box = b.addComponentDefinition('Box', (def) => {
    def.addFace([
      [ox, 0, 0],
      [ox + x, 0, 0],
      [ox + x, y, 0],
      [ox, y, 0],
    ]);
    def.addFace([
      [ox, 0, z],
      [ox + x, 0, z],
      [ox + x, y, z],
      [ox, y, z],
    ]);
  });
  b.addInstance(box, { translation: [drawFar ? 0.0 : farMm * MM, 0.0, 0.0] });
  return b.toBytes();
}

function mul4(a: readonly number[], b: readonly number[]): number[] {
  const out = new Array<number>(16).fill(0);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      let acc = 0;
      for (let k = 0; k < 4; k++) acc += a[k * 4 + row] * b[col * 4 + k];
      out[col * 4 + row] = acc;
    }
  }
  return out;
}

function transformPointColMajor(
  m: readonly number[],
  x: number,
  y: number,
  z: number,
): [number, number, number] {
  return [
    m[0] * x + m[4] * y + m[8] * z + m[12],
    m[1] * x + m[5] * y + m[9] * z + m[13],
    m[2] * x + m[6] * y + m[10] * z + m[14],
  ];
}

function instancedWorldPointsByName(scene: InstancedScene): Map<string, [number, number, number][]> {
  const resMap = new Map(scene.meshResources.map((r) => [r.id, r]));
  const out = new Map<string, [number, number, number][]>();
  const walk = (node: InstancedNode, parentM: readonly number[]) => {
    const world = mul4(parentM, node.matrix);
    if (node.meshResourceId !== undefined) {
      let pts = out.get(node.name);
      if (!pts) {
        pts = [];
        out.set(node.name, pts);
      }
      const res = resMap.get(node.meshResourceId)!;
      for (const prim of res.primitives) {
        for (let i = 0; i < prim.positions.length; i += 3) {
          pts.push(
            transformPointColMajor(
              world,
              prim.positions[i],
              prim.positions[i + 1],
              prim.positions[i + 2],
            ),
          );
        }
      }
    }
    for (const child of node.children) walk(child, world);
  };
  walk(scene.sceneHierarchy, IDENTITY_GLTF);
  return out;
}

function readGlbWorldPointsPerMesh(glbBytes: Uint8Array): Array<[string, [number, number, number][]]> {
  const view = new DataView(glbBytes.buffer, glbBytes.byteOffset, glbBytes.byteLength);
  expect(view.getUint32(0, true)).toBe(0x46546c67); // "glTF"
  expect(view.getUint32(4, true)).toBe(2);
  let offset = 12;
  let gltf: any = null;
  let bin = new Uint8Array(0);
  while (offset < glbBytes.length) {
    const chunkLen = view.getUint32(offset, true);
    const chunkType = view.getUint32(offset + 4, true);
    const payload = glbBytes.subarray(offset + 8, offset + 8 + chunkLen);
    if (chunkType === 0x4e4f534a) {
      gltf = JSON.parse(new TextDecoder('utf-8').decode(payload));
    } else if (chunkType === 0x004e4942) {
      bin = payload;
    }
    offset += 8 + chunkLen;
  }
  expect(gltf).not.toBeNull();
  const binView = new DataView(bin.buffer, bin.byteOffset, bin.byteLength);

  const nodeLocalMatrix = (nd: any): number[] => {
    if (Array.isArray(nd.matrix)) return nd.matrix.map(Number);
    const [tx, ty, tz] = nd.translation ?? [0, 0, 0];
    const [qx, qy, qz, qw] = nd.rotation ?? [0, 0, 0, 1];
    const [sx, sy, sz] = nd.scale ?? [1, 1, 1];
    const r00 = 1 - 2 * (qy * qy + qz * qz);
    const r01 = 2 * (qx * qy - qz * qw);
    const r02 = 2 * (qx * qz + qy * qw);
    const r10 = 2 * (qx * qy + qz * qw);
    const r11 = 1 - 2 * (qx * qx + qz * qz);
    const r12 = 2 * (qy * qz - qx * qw);
    const r20 = 2 * (qx * qz - qy * qw);
    const r21 = 2 * (qy * qz + qx * qw);
    const r22 = 1 - 2 * (qx * qx + qy * qy);
    return [
      r00 * sx, r10 * sx, r20 * sx, 0,
      r01 * sy, r11 * sy, r21 * sy, 0,
      r02 * sz, r12 * sz, r22 * sz, 0,
      tx, ty, tz, 1,
    ];
  };

  const readPositions = (accIdx: number): [number, number, number][] => {
    const acc = gltf.accessors[accIdx];
    const bv = gltf.bufferViews[acc.bufferView];
    const base = (bv.byteOffset ?? 0) + (acc.byteOffset ?? 0);
    const stride = bv.byteStride ?? 12;
    const pts: [number, number, number][] = [];
    for (let i = 0; i < acc.count; i++) {
      const p = base + i * stride;
      pts.push([
        binView.getFloat32(p, true),
        binView.getFloat32(p + 4, true),
        binView.getFloat32(p + 8, true),
      ]);
    }
    return pts;
  };

  const result: Array<[string, [number, number, number][]]> = [];
  const walkNode = (idx: number, parentM: readonly number[]) => {
    const nd = gltf.nodes[idx];
    const world = mul4(parentM, nodeLocalMatrix(nd));
    if (nd.mesh !== undefined) {
      const mesh = gltf.meshes[nd.mesh];
      const pts: [number, number, number][] = [];
      for (const prim of mesh.primitives) {
        for (const [x, y, z] of readPositions(prim.attributes.POSITION)) {
          pts.push(transformPointColMajor(world, x, y, z));
        }
      }
      result.push([mesh.name || nd.name || `mesh_${nd.mesh}`, pts]);
    }
    for (const c of nd.children ?? []) walkNode(c, world);
  };
  for (const rootIdx of gltf.scenes[gltf.scene ?? 0].nodes ?? []) {
    walkNode(rootIdx, IDENTITY_GLTF);
  }
  return result;
}

function buildNested903Repro(): Uint8Array {
  const b = create();
  const inner = b.addComponentDefinition('Inner', (def) => {
    def.addFace([
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ]);
  });
  const ox = 1_000_000 * MM; // 1 km
  const outer = b.addComponentDefinition('Outer', (def) => {
    def.addFace([
      [ox, 0, 0],
      [ox + 10, 0, 0],
      [ox + 10, 10, 0],
      [ox, 10, 0],
    ]);
    def.addInstance(inner, { translation: [0, 0, 0] });
  });
  b.addInstance(outer, { translation: [0, 0, 0] });
  return b.toBytes();
}

describe('Per-mesh origin for far-from-origin meshes (#834 / #897 / #903)', () => {
  for (const farMm of [0.0, FAR_MM]) {
    it(`baked scene keeps exact 254x508x254 mm box size at farMm=${farMm}`, () => {
      const scene = buildScene(buildBoxSkp(farMm));
      const xs: number[] = [];
      const ys: number[] = [];
      const zs: number[] = [];
      for (const prim of scene.glbPrimitives) {
        const pos = worldPositions(prim);
        for (let i = 0; i < pos.length; i += 3) {
          xs.push(pos[i]);
          ys.push(pos[i + 1]);
          zs.push(pos[i + 2]);
        }
      }
      const dx = Math.round((Math.max(...xs) - Math.min(...xs)) * 1000 * 1000) / 1000;
      const dy = Math.round((Math.max(...ys) - Math.min(...ys)) * 1000 * 1000) / 1000;
      const dz = Math.round((Math.max(...zs) - Math.min(...zs)) * 1000 * 1000) / 1000;
      expect([dx, dy, dz]).toEqual([254.0, 254.0, 508.0]);
      expect(Math.abs(Math.min(...xs) - farMm / 1000.0)).toBeLessThan(1e-3);
    });
  }

  it('near-origin meshes keep zero origin on primitives and metadata', () => {
    const scene = buildScene(buildBoxSkp(0.0));
    for (const prim of scene.glbPrimitives) {
      expect(prim.origin).toEqual([0, 0, 0]);
    }
    for (const meta of Object.values(scene.meshIndex)) {
      expect(meta.origin).toEqual([0, 0, 0]);
    }
  });

  it('far mesh reports rounded float64 origin on primitives and metadata and GLB opens at exact place/size', () => {
    const scene = buildScene(buildBoxSkp(FAR_MM));
    const origin = scene.glbPrimitives[0].origin!;
    expect(Math.abs(origin[0] - FAR_MM / 1000.0)).toBeLessThanOrEqual(1.0);
    expect(origin[1]).toBe(0);
    expect(origin[2]).toBe(0);
    expect(Math.abs(origin[0])).toBeGreaterThan(MESH_ORIGIN_THRESHOLD_M);
    for (const meta of Object.values(scene.meshIndex)) {
      expect(meta.origin).toEqual(origin);
    }

    const glbBytes = toGLB(scene);
    const meshesPts = readGlbWorldPointsPerMesh(glbBytes);
    const pts = meshesPts.flatMap(([, p]) => p);
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const zs = pts.map((p) => p[2]);
    expect((Math.max(...xs) - Math.min(...xs)) * 1000).toBeCloseTo(254.0, 2);
    expect((Math.max(...ys) - Math.min(...ys)) * 1000).toBeCloseTo(254.0, 2);
    expect((Math.max(...zs) - Math.min(...zs)) * 1000).toBeCloseTo(508.0, 2);
    expect(Math.abs(Math.min(...xs) - FAR_MM / 1000.0)).toBeLessThan(0.01);
  });

  it('other exporters (OBJ, STL, PLY, DAE, DXF, IFC) add back per-mesh origin', () => {
    const scene = buildScene(buildBoxSkp(FAR_MM));
    const obj = toOBJ(scene);
    const vXs = obj
      .split('\n')
      .filter((l) => l.startsWith('v '))
      .map((l) => Number(l.split(' ')[1]));
    expect(Math.max(...vXs) - Math.min(...vXs)).toBeCloseTo(0.254, 4);
    expect(Math.min(...vXs)).toBeCloseTo(3_000_000.0, 2);

    expect(toSTLAscii(scene)).toContain('3000000.');
    expect(toPLYAscii(scene)).toContain('3000000.');
    expect(toDAE(scene).xml).toContain('3000000');
    expect(toDXF(scene, 1.0)).toContain('3000000.');
    expect(toIFC(scene)).toContain('3000000');
  });

  it('instanced scene keeps box size and node matrix carries per-mesh origin', () => {
    const scene = buildInstancedScene(buildBoxSkp(FAR_MM, true));
    expect(scene.meshResources.length).toBeGreaterThan(0);
    for (const res of scene.meshResources) {
      const xs: number[] = [];
      for (const prim of res.primitives) {
        for (let i = 0; i < prim.positions.length; i += 3) xs.push(prim.positions[i]);
      }
      expect((Math.max(...xs) - Math.min(...xs)) * 1000).toBeCloseTo(254.0, 3);
      expect(Math.abs(res.origin![0] - FAR_MM / 1000.0)).toBeLessThanOrEqual(1.0);
    }
    expect(scene.bounds).not.toBeNull();
    expect(scene.bounds!.size[0] * 1000).toBeCloseTo(254.0, 3);
    expect(scene.bounds!.size[1] * 1000).toBeCloseTo(254.0, 3);
    expect(scene.bounds!.size[2] * 1000).toBeCloseTo(508.0, 3);
    const node = scene.sceneHierarchy.children[0];
    expect(Math.abs(node.meshOrigin![0] - FAR_MM / 1000.0)).toBeLessThanOrEqual(1.0);
    expect(Math.abs(node.matrix[12] - node.meshOrigin![0])).toBeLessThanOrEqual(1.0);
  });

  it('openskp#903 repro: nested component under far definition stays in place in instanced scene, GLB, and Fragments', () => {
    const skpBytes = buildNested903Repro();
    const scene = buildInstancedScene(skpBytes);
    const pts = instancedWorldPointsByName(scene);
    const innerXs = pts.get('Inner')!.map((p) => p[0]);
    const outerXs = pts.get('Outer')!.map((p) => p[0]);
    expect(Math.min(...innerXs)).toBeCloseTo(0.0, 6);
    expect(Math.max(...innerXs)).toBeCloseTo(10 * 0.0254, 6);
    expect(Math.min(...outerXs)).toBeCloseTo(1000.0, 6);
    expect(Math.max(...outerXs)).toBeCloseTo(1000.0 + 10 * 0.0254, 6);
    expect(scene.bounds!.min[0]).toBeCloseTo(0.0, 6);
    expect(scene.bounds!.max[0]).toBeCloseTo(1000.0 + 10 * 0.0254, 4);

    // Instanced GLB round-trip
    const glbBytes = toInstancedGLB(scene);
    const meshesPts = readGlbWorldPointsPerMesh(glbBytes);
    const minXs = meshesPts.map(([, p]) => Math.min(...p.map((v) => v[0]))).sort((a, b) => a - b);
    expect(minXs.length).toBeGreaterThanOrEqual(2);
    expect(minXs[0]).toBeCloseTo(0.0, 6);
    expect(minXs[minXs.length - 1]).toBeCloseTo(1000.0, 3);

    // Fragments round-trip
    const fragBytes = toFragments(scene);
    const roundtripped = fromFragments(fragBytes);
    const rtRes = new Map(roundtripped.meshResources.map((r) => [r.id, r]));
    const rtMinX = new Map<string, number>();
    const walkRt = (n: InstancedNode) => {
      if (n.meshResourceId !== undefined) {
        const res = rtRes.get(n.meshResourceId)!;
        const xs: number[] = [];
        for (const p of res.primitives) {
          for (let i = 0; i < p.positions.length; i += 3) {
            xs.push(transformPointColMajor(n.matrix, p.positions[i], p.positions[i + 1], p.positions[i + 2])[0]);
          }
        }
        rtMinX.set(n.name, Math.min(...xs));
      }
      for (const c of n.children) walkRt(c);
    };
    walkRt(roundtripped.sceneHierarchy);
    expect(rtMinX.get('Inner')).toBeCloseTo(0.0, 6);
    expect(rtMinX.get('Outer')).toBeCloseTo(1000.0, 3);
  });

  it('root far loose geometry keeps top-level children in place', () => {
    const b = create();
    const inner = b.addComponentDefinition('Inner', (def) => {
      def.addFace([
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 0],
        [0, 10, 0],
      ]);
    });
    const ox = 1_000_000 * MM;
    b.addFace([
      [ox, 0, 0],
      [ox + 10, 0, 0],
      [ox + 10, 10, 0],
      [ox, 10, 0],
    ]);
    b.addInstance(inner, { translation: [0, 0, 0] });
    const scene = buildInstancedScene(b.toBytes());
    const pts = instancedWorldPointsByName(scene);
    expect(Math.min(...pts.get('Inner')!.map((p) => p[0]))).toBeCloseTo(0.0, 6);
    expect(Math.min(...pts.get('ROOT')!.map((p) => p[0]))).toBeCloseTo(1000.0, 6);
    expect(scene.bounds!.min[0]).toBeCloseTo(0.0, 6);
    expect(scene.bounds!.max[0]).toBeCloseTo(1000.0 + 10 * 0.0254, 4);
  });

  it('two nested far definitions keep leaf in place and match baked scene', () => {
    const b = create();
    const leaf = b.addComponentDefinition('Leaf', (def) => {
      def.addFace([
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 0],
        [0, 10, 0],
      ]);
    });
    const mx = 2_000_000 * MM;
    const mid = b.addComponentDefinition('Mid', (def) => {
      def.addFace([
        [mx, 0, 0],
        [mx + 10, 0, 0],
        [mx + 10, 10, 0],
        [mx, 10, 0],
      ]);
      def.addInstance(leaf, { translation: [0, 0, 0] });
    });
    const ox = 1_000_000 * MM;
    const outer = b.addComponentDefinition('Outer', (def) => {
      def.addFace([
        [ox, 0, 0],
        [ox + 10, 0, 0],
        [ox + 10, 10, 0],
        [ox, 10, 0],
      ]);
      def.addInstance(mid, { translation: [0, 0, 0] });
    });
    b.addInstance(outer, { translation: [0, 0, 0] });
    const bytes = b.toBytes();
    const instPts = instancedWorldPointsByName(buildInstancedScene(bytes));
    expect(Math.min(...instPts.get('Leaf')!.map((p) => p[0]))).toBeCloseTo(0.0, 6);
    expect(Math.min(...instPts.get('Mid')!.map((p) => p[0]))).toBeCloseTo(2000.0, 6);
    expect(Math.min(...instPts.get('Outer')!.map((p) => p[0]))).toBeCloseTo(1000.0, 6);
  });

  it('rotated and non-uniformly scaled far definition keeps child matching baked scene', () => {
    const b = create();
    const inner = b.addComponentDefinition('Inner', (def) => {
      def.addFace([
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 0],
        [0, 10, 0],
      ]);
    });
    const ox = 1_000_000 * MM;
    const outer = b.addComponentDefinition('Outer', (def) => {
      def.addFace([
        [ox, 0, 0],
        [ox + 10, 0, 0],
        [ox + 10, 10, 0],
        [ox, 10, 0],
      ]);
      def.addInstance(inner, { translation: [5.0, 2.0, 0.0] });
    });
    const angle = Math.PI / 2;
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    const sx = 2.0, sy = 3.0, sz = 1.0;
    b.addInstance(outer, {
      translation: [10.0, -4.0, 3.0],
      matrix3x3: [c * sx, -s * sy, 0, s * sx, c * sy, 0, 0, 0, sz],
    });
    const bytes = b.toBytes();
    const instPts = instancedWorldPointsByName(buildInstancedScene(bytes));
    const baked = buildScene(bytes);
    const bakedByDef = new Map<string, [number, number, number][]>();
    for (const prim of baked.glbPrimitives) {
      if (prim.unpaintedBack) continue;
      const meta = baked.meshIndex[prim.geomName];
      const key = meta.definitionName || meta.name;
      let pts = bakedByDef.get(key);
      if (!pts) {
        pts = [];
        bakedByDef.set(key, pts);
      }
      const pos = worldPositions(prim);
      for (let i = 0; i < pos.length; i += 3) pts.push([pos[i], pos[i + 1], pos[i + 2]]);
    }
    for (const name of ['Inner', 'Outer']) {
      for (let axis = 0; axis < 3; axis++) {
        const iv = instPts.get(name)!.map((p) => p[axis]);
        const bv = bakedByDef.get(name)!.map((p) => p[axis]);
        expect(Math.min(...iv)).toBeCloseTo(Math.min(...bv), 4);
        expect(Math.max(...iv)).toBeCloseTo(Math.max(...bv), 4);
      }
    }
    const expectedX = (10.0 - 2.0 * 3.0) * 0.0254;
    const expectedY = 3.0 * 0.0254;
    const expectedZ = -(5.0 * 2.0 - 4.0) * 0.0254;
    expect(
      instPts.get('Inner')!.some(
        (p) =>
          Math.abs(p[0] - expectedX) < 1e-6 &&
          Math.abs(p[1] - expectedY) < 1e-6 &&
          Math.abs(p[2] - expectedZ) < 1e-6,
      ),
    ).toBe(true);
  });

  it('loose edges of far definitions are where the baked scene puts them', () => {
    // The same face, polyline and arc 1 km from the origin of a turned component
    // and 2 km out in the model itself, plus a component with loose edges only.
    const bytes = new Uint8Array(
      fs.readFileSync(path.join(__dirname, 'fixtures', 'far_loose_edges_2017.skp'))
    );
    const baked = buildScene(bytes);
    const scene = buildInstancedScene(bytes);
    const resources = new Map(scene.curveResources!.map((r) => [r.id, r]));

    const runs: number[][][] = [];
    const arcs: number[][][] = [];
    const walk = (node: InstancedNode, parent: readonly number[]): void => {
      const world = mul4(parent, node.matrix);
      const place = (points: readonly (readonly number[])[]): number[][] =>
        points.map((p) =>
          [0, 1, 2].map(
            (i) => world[i] * p[0] + world[4 + i] * p[1] + world[8 + i] * p[2] + world[12 + i]
          )
        );
      if (node.curveResourceId !== undefined) {
        const resource = resources.get(node.curveResourceId)!;
        expect(resource.origin).toEqual(node.meshOrigin);
        for (const curve of resource.curves) {
          runs.push(place(curve.pointsM));
          if (curve.arc) arcs.push(place(curve.arc.points));
        }
      }
      for (const child of node.children) walk(child, world);
    };
    walk(scene.sceneHierarchy, IDENTITY_GLTF);

    const bySize = (a: number[][], b: number[][]): number => a[0][0] - b[0][0] || a[0][1] - b[0][1];
    const expectedRuns = baked.curveSets.map((c) => c.pointsM.map((p) => [...p])).sort(bySize);
    const expectedArcs = baked.curveSets
      .filter((c) => c.arc)
      .map((c) => c.arc!.points.map((p) => [...p]))
      .sort(bySize);
    expect([runs.length, arcs.length]).toEqual([5, 2]);
    for (const [got, want] of [
      [runs.sort(bySize), expectedRuns],
      [arcs.sort(bySize), expectedArcs],
    ]) {
      expect(got.map((points) => points.length)).toEqual(want.map((points) => points.length));
      got.forEach((points, i) =>
        points.forEach((p, j) =>
          p.forEach((v, k) => expect(Math.abs(v - want[i][j][k])).toBeLessThan(2e-6))
        )
      );
    }
    const originX = (name: string): number =>
      scene.curveResources!.find((r) => r.definitionName === name)!.origin![0];
    expect(originX('Lines only')).toBe(0);
    expect(Math.abs(originX('Far part') - 1000)).toBeLessThanOrEqual(1);
    expect(Math.abs(originX('ROOT_MODEL') - 2000)).toBeLessThanOrEqual(1);
  });
});
