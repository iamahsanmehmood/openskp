import { describe, it, expect } from 'vitest';
import { create } from '../src/create';
import { buildScene, buildInstancedScene } from '../src/index';

const AXIS_NORMALS: [number, number, number][] = [
  [1, 0, 0],
  [-1, 0, 0],
  [0, 1, 0],
  [0, -1, 0],
  [0, 0, 1],
  [0, 0, -1],
];

function isAxisNormal(nx: number, ny: number, nz: number): boolean {
  return AXIS_NORMALS.some(
    ([ax, ay, az]) =>
      Math.abs(nx - ax) < 1e-5 && Math.abs(ny - ay) < 1e-5 && Math.abs(nz - az) < 1e-5
  );
}

function buildPlainBoxBytes(): ArrayBuffer {
  const b = create();
  const mat = b.addMaterial('Box', [200, 200, 200]);
  const opts = { material: mat, backMaterial: mat };
  b.addFace([[0, 0, 0], [0, 10, 0], [10, 10, 0], [10, 0, 0]], opts); // -Z
  b.addFace([[0, 0, 10], [10, 0, 10], [10, 10, 10], [0, 10, 10]], opts); // +Z
  b.addFace([[0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10]], opts); // -Y
  b.addFace([[0, 10, 0], [0, 10, 10], [10, 10, 10], [10, 10, 0]], opts); // +Y
  b.addFace([[0, 0, 0], [0, 0, 10], [0, 10, 10], [0, 10, 0]], opts); // -X
  b.addFace([[10, 0, 0], [10, 10, 0], [10, 10, 10], [10, 0, 10]], opts); // +X
  return b.toBytes().slice().buffer;
}

function buildRightAngleTrianglesBytes(): ArrayBuffer {
  const b = create();
  const mat = b.addMaterial('Corner', [200, 200, 200]);
  const opts = { material: mat, backMaterial: mat };
  // Face A in XY plane (+Z normal -> glTF +Y) and Face B in XZ plane (-Y normal -> glTF +Z).
  // Both project the shared edge vertices (0, 0, 0) and (10, 0, 0) to identical UVs.
  b.addFace([[0, 0, 0], [10, 0, 0], [0, 10, 0]], opts);
  b.addFace([[0, 0, 0], [10, 0, 0], [0, 0, 10]], opts);
  return b.toBytes().slice().buffer;
}

describe('hard-edge vertex normals (#850)', () => {
  it('emits 24 vertices with single-face normals for a plain box at the origin', () => {
    const bytes = buildPlainBoxBytes();

    const baked = buildScene(bytes);
    expect(baked.glbPrimitives.length).toBe(1);
    const bp = baked.glbPrimitives[0];
    expect(bp.positions.length / 3).toBe(24);
    for (let i = 0; i < bp.normals.length; i += 3) {
      expect(isAxisNormal(bp.normals[i], bp.normals[i + 1], bp.normals[i + 2])).toBe(true);
    }

    const inst = buildInstancedScene(bytes);
    expect(inst.meshResources.length).toBe(1);
    expect(inst.meshResources[0].primitives.length).toBe(1);
    const ip = inst.meshResources[0].primitives[0];
    expect(ip.positions.length / 3).toBe(24);
    for (let i = 0; i < ip.normals.length; i += 3) {
      expect(isAxisNormal(ip.normals[i], ip.normals[i + 1], ip.normals[i + 2])).toBe(true);
    }
  });

  it('splits the shared origin corner of two 90-degree triangles into 6 vertices', () => {
    const bytes = buildRightAngleTrianglesBytes();

    for (const prim of [
      buildScene(bytes).glbPrimitives[0],
      buildInstancedScene(bytes).meshResources[0].primitives[0],
    ]) {
      expect(prim.positions.length / 3).toBe(6);
      const originNormals: [number, number, number][] = [];
      for (let i = 0; i < prim.positions.length; i += 3) {
        if (
          Math.abs(prim.positions[i]) < 1e-6 &&
          Math.abs(prim.positions[i + 1]) < 1e-6 &&
          Math.abs(prim.positions[i + 2]) < 1e-6
        ) {
          originNormals.push([prim.normals[i], prim.normals[i + 1], prim.normals[i + 2]]);
        }
      }
      expect(originNormals.length).toBe(2);
      const hasUp = originNormals.some(
        ([x, y, z]) => Math.abs(x) < 1e-5 && Math.abs(y - 1) < 1e-5 && Math.abs(z) < 1e-5
      );
      const hasForward = originNormals.some(
        ([x, y, z]) => Math.abs(x) < 1e-5 && Math.abs(y) < 1e-5 && Math.abs(z - 1) < 1e-5
      );
      expect(hasUp).toBe(true);
      expect(hasForward).toBe(true);
    }
  });

  it('still shares vertices across coplanar faces with matching normals', () => {
    const b = create();
    const mat = b.addMaterial('Flat', [200, 200, 200]);
    const opts = { material: mat, backMaterial: mat };
    b.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0]], opts);
    b.addFace([[0, 0, 0], [10, 10, 0], [0, 10, 0]], opts);
    const bytes = b.toBytes().slice().buffer;
    expect(buildScene(bytes).glbPrimitives[0].positions.length / 3).toBe(4);
    expect(buildInstancedScene(bytes).meshResources[0].primitives[0].positions.length / 3).toBe(4);
  });

  it('keeps smooth surfaces shaded smoothly (#456) while splitting adjacent hard edges (#850)', () => {
    const b = create();
    const mat = b.addMaterial('Mixed', [200, 200, 200]);
    // Hard vertical wall along the Y axis through the origin (added first so the
    // shared edge (0,0,0)-(0,10,0) stays hard, normal -X -> glTF -X).
    b.addFace([[0, 0, 0], [0, 0, 10], [0, 10, 10], [0, 10, 0]], {
      material: mat,
      backMaterial: mat,
    });
    // Two quads joined by a smooth edge at x = 10 in (folded 30 deg).
    const smoothOpts = {
      material: mat,
      backMaterial: mat,
      softEdges: true,
      smoothEdges: true,
    };
    b.addFace([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], smoothOpts);
    const rise = 10 * Math.tan(Math.PI / 6);
    b.addFace([[10, 0, 0], [20, 0, rise], [20, 10, rise], [10, 10, 0]], smoothOpts);

    const bytes = b.toBytes().slice().buffer;
    const prim = buildInstancedScene(bytes).meshResources[0].primitives[0];

    // At the smooth edge x = 10 in (0.254 m), both faces share one averaged normal.
    const smoothNormals: [number, number, number][] = [];
    // At the origin (0, 0, 0), the hard edge splits into -X and +Y (glTF Y-up).
    const originNormals: [number, number, number][] = [];
    for (let i = 0; i < prim.positions.length; i += 3) {
      const px = prim.positions[i];
      const py = prim.positions[i + 1];
      const pz = prim.positions[i + 2];
      const n: [number, number, number] = [prim.normals[i], prim.normals[i + 1], prim.normals[i + 2]];
      if (Math.abs(px - 0.254) < 1e-5) smoothNormals.push(n);
      if (Math.abs(px) < 1e-6 && Math.abs(py) < 1e-6 && Math.abs(pz) < 1e-6) originNormals.push(n);
    }

    const distinctSmooth = new Set(
      smoothNormals.map((n) => n.map((c) => c.toFixed(4)).join(','))
    );
    expect(smoothNormals.length).toBeGreaterThan(0);
    expect(distinctSmooth.size).toBe(1);
    expect(Math.abs(smoothNormals[0][1])).toBeCloseTo(Math.cos(Math.PI / 12), 5);

    expect(originNormals.length).toBe(2);
    const hasNegX = originNormals.some(
      ([x, y, z]) => Math.abs(x + 1) < 1e-5 && Math.abs(y) < 1e-5 && Math.abs(z) < 1e-5
    );
    const hasPosY = originNormals.some(
      ([x, y, z]) => Math.abs(x) < 1e-5 && Math.abs(y - 1) < 1e-5 && Math.abs(z) < 1e-5
    );
    expect(hasNegX).toBe(true);
    expect(hasPosY).toBe(true);
  });
});
