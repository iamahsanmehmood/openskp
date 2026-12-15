import { describe, it, expect } from 'vitest';
import { create, buildScene } from '../src/index';

describe('mirrored component winding and normals in buildScene()', () => {
  it('keeps single-sided front paint wound outward on a mirrored component', () => {
    const M = 1 / 0.0254;
    const b = create();
    const red = b.addMaterial('Red', [220, 45, 45]);
    const box = b.addComponentDefinition('RedBox', (d) => {
      const s = 2 * M;
      // Top face (+Z in SketchUp -> +Y in glTF), front-painted Red, back unpainted.
      d.addFace(
        [
          [0, 0, s],
          [s, 0, s],
          [s, s, s],
          [0, s, s],
        ],
        { material: red }
      );
      // Right face (+X in SketchUp -> +X in glTF).
      d.addFace(
        [
          [s, 0, 0],
          [s, s, 0],
          [s, s, s],
          [s, 0, s],
        ],
        { material: red }
      );
    });
    b.addInstance(box, { name: 'Plain', translation: [0, 0, 0] });
    b.addInstance(box, {
      name: 'Mirrored',
      translation: [10 * M, 0, 0],
      matrix3x3: [-1, 0, 0, 0, 1, 0, 0, 0, 1],
    });

    const scene = buildScene(b.toBytes());
    const redPrims = scene.glbPrimitives.filter((p) => {
      const c = scene.gltfMaterials[p.materialIndex].pbrMetallicRoughness.baseColorFactor;
      return c[0] > 0.8 && c[1] < 0.3 && c[2] < 0.3;
    });
    expect(redPrims).toHaveLength(2);

    for (const prim of redPrims) {
      expect(scene.gltfMaterials[prim.materialIndex].doubleSided).toBeUndefined();
      const isMirrored = prim.geomName.includes('Mirrored');
      // Check every triangle's geometric winding agrees with its vertex normal
      // and points outward (+Y for top face, +X for plain right / -X for mirrored right).
      for (let t = 0; t < prim.indices.length; t += 3) {
        const i0 = prim.indices[t];
        const i1 = prim.indices[t + 1];
        const i2 = prim.indices[t + 2];
        const p0 = [prim.positions[i0 * 3], prim.positions[i0 * 3 + 1], prim.positions[i0 * 3 + 2]];
        const p1 = [prim.positions[i1 * 3], prim.positions[i1 * 3 + 1], prim.positions[i1 * 3 + 2]];
        const p2 = [prim.positions[i2 * 3], prim.positions[i2 * 3 + 1], prim.positions[i2 * 3 + 2]];
        const e1 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]];
        const e2 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]];
        const cr = [
          e1[1] * e2[2] - e1[2] * e2[1],
          e1[2] * e2[0] - e1[0] * e2[2],
          e1[0] * e2[1] - e1[1] * e2[0],
        ];
        const n = [prim.normals[i0 * 3], prim.normals[i0 * 3 + 1], prim.normals[i0 * 3 + 2]];
        const dot = cr[0] * n[0] + cr[1] * n[1] + cr[2] * n[2];
        expect(dot).toBeGreaterThan(0);

        if (Math.abs(n[1]) > 0.5) {
          // Top face must point +Y for both plain and mirrored.
          expect(n[1]).toBeGreaterThan(0.99);
          expect(cr[1]).toBeGreaterThan(0);
        } else {
          // Right face points +X when plain and -X when mirrored along X.
          const expectedX = isMirrored ? -1 : 1;
          expect(n[0] * expectedX).toBeGreaterThan(0.99);
          expect(cr[0] * expectedX).toBeGreaterThan(0);
        }
      }
    }
  });
});
