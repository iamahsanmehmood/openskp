import { describe, it, expect } from 'vitest';
import { create, Point3 } from '../src/create';
import { buildScene } from '../src/index';

const SQ_IN_PER_SQ_M = 1.0 / (0.0254 * 0.0254);

function toBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

function tiltedPt(x: number, y: number): Point3 {
  const s2 = 1.0 / Math.sqrt(2.0);
  const s6 = 1.0 / Math.sqrt(6.0);
  return [150.0 + x * s2 + y * s6, 150.0 - x * s2 + y * s6, 30.0 - 2.0 * y * s6];
}

interface CaseDef {
  name: string;
  outer: Point3[];
  holes: Point3[][];
  expectedTris: number;
  expectedArea: number;
}

const CASES: CaseDef[] = [
  {
    name: 'L_shape',
    outer: [
      [0, 0, 0],
      [20, 0, 0],
      [20, 10, 0],
      [10, 10, 0],
      [10, 20, 0],
      [0, 20, 0],
    ],
    holes: [],
    expectedTris: 4,
    expectedArea: 300.0,
  },
  {
    name: 'U_shape',
    outer: [
      [0, 0, 0],
      [30, 0, 0],
      [30, 20, 0],
      [23, 20, 0],
      [23, 5, 0],
      [7, 5, 0],
      [7, 20, 0],
      [0, 20, 0],
    ],
    holes: [],
    expectedTris: 6,
    expectedArea: 360.0,
  },
  {
    name: 'Comb_5tooth',
    outer: [
      [0, 0, 0],
      [54, 0, 0],
      [54, 20, 0],
      [48, 20, 0],
      [48, 6, 0],
      [42, 6, 0],
      [42, 20, 0],
      [36, 20, 0],
      [36, 6, 0],
      [30, 6, 0],
      [30, 20, 0],
      [24, 20, 0],
      [24, 6, 0],
      [18, 6, 0],
      [18, 20, 0],
      [12, 20, 0],
      [12, 6, 0],
      [6, 6, 0],
      [6, 20, 0],
      [0, 20, 0],
    ],
    holes: [],
    expectedTris: 18,
    expectedArea: 744.0,
  },
  {
    name: 'Rect_3holes',
    outer: [
      [0, 0, 0],
      [100, 0, 0],
      [100, 60, 0],
      [0, 60, 0],
    ],
    holes: [
      [
        [8, 8, 0],
        [28, 8, 0],
        [28, 23, 0],
        [8, 23, 0],
      ],
      [
        [40, 12, 0],
        [58, 12, 0],
        [58, 32, 0],
        [40, 32, 0],
      ],
      [
        [72, 38, 0],
        [87, 38, 0],
        [87, 50, 0],
        [72, 50, 0],
      ],
    ],
    expectedTris: 20,
    expectedArea: 5160.0,
  },
  {
    name: 'L_3holes',
    outer: [
      [0, 0, 0],
      [100, 0, 0],
      [100, 50, 0],
      [50, 50, 0],
      [50, 100, 0],
      [0, 100, 0],
    ],
    holes: [
      [
        [10, 10, 0],
        [20, 10, 0],
        [20, 20, 0],
        [10, 20, 0],
      ],
      [
        [65, 15, 0],
        [77, 15, 0],
        [77, 23, 0],
        [65, 23, 0],
      ],
      [
        [15, 65, 0],
        [25, 65, 0],
        [25, 77, 0],
        [15, 77, 0],
      ],
    ],
    expectedTris: 22,
    expectedArea: 7184.0,
  },
  {
    name: 'U_3holes',
    outer: [
      [0, 0, 0],
      [100, 0, 0],
      [100, 80, 0],
      [70, 80, 0],
      [70, 30, 0],
      [30, 30, 0],
      [30, 80, 0],
      [0, 80, 0],
    ],
    holes: [
      [
        [10, 45, 0],
        [20, 45, 0],
        [20, 65, 0],
        [10, 65, 0],
      ],
      [
        [40, 10, 0],
        [60, 10, 0],
        [60, 20, 0],
        [40, 20, 0],
      ],
      [
        [80, 45, 0],
        [90, 45, 0],
        [90, 65, 0],
        [80, 65, 0],
      ],
    ],
    expectedTris: 24,
    expectedArea: 5400.0,
  },
  {
    name: 'Tilted_U_hole',
    outer: [
      [0, 0],
      [40, 0],
      [40, 30],
      [28, 30],
      [28, 12],
      [12, 12],
      [12, 30],
      [0, 30],
    ].map(([x, y]) => tiltedPt(x, y)),
    holes: [
      [
        [4, 3],
        [10, 3],
        [10, 9],
        [4, 9],
      ].map(([x, y]) => tiltedPt(x, y)),
    ],
    expectedTris: 12,
    expectedArea: 876.0,
  },
];

describe('concave and multi-hole face triangulation (openskp#285)', () => {
  for (const c of CASES) {
    it(`${c.name} covers exact area without under-coverage`, () => {
      const builder = create();
      builder.addFace(c.outer, c.holes.length > 0 ? { holes: c.holes } : undefined);
      const scene = buildScene(toBuffer(builder.toBytes()));

      let tris = 0;
      let areaM2 = 0.0;
      for (const prim of scene.surfacePrimitives!) {
        const a = prim.positions;
        tris += prim.indices.length / 3;
        for (let t = 0; t < prim.indices.length; t += 3) {
          const ia = prim.indices[t] * 3;
          const ib = prim.indices[t + 1] * 3;
          const ic = prim.indices[t + 2] * 3;
          const ux = a[ib] - a[ia];
          const uy = a[ib + 1] - a[ia + 1];
          const uz = a[ib + 2] - a[ia + 2];
          const vx = a[ic] - a[ia];
          const vy = a[ic + 1] - a[ia + 1];
          const vz = a[ic + 2] - a[ia + 2];
          const cx = uy * vz - uz * vy;
          const cy = uz * vx - ux * vz;
          const cz = ux * vy - uy * vx;
          areaM2 += 0.5 * Math.sqrt(cx * cx + cy * cy + cz * cz);
        }
      }

      expect(tris).toBe(c.expectedTris);
      const areaIn2 = areaM2 * SQ_IN_PER_SQ_M;
      expect(Math.abs(areaIn2 - c.expectedArea)).toBeLessThan(1e-2);
    });
  }
});
