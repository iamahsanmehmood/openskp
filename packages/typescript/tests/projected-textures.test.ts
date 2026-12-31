// The UVs of a projected texture run in the plane it is projected from, not in
// the face's own plane (#954). Mirrors Python's test_projected_textures.py.
import { describe, expect, it } from 'vitest';
import { buildInstancedScene, buildScene, create, createVff, parseSkp } from '../src';
import { buildSkp, entriesOf, findSubarray, ZIP_LOCAL } from '../src/vff-writer/archive';

type P = [number, number, number];
type Pin = [P, [number, number]];

const PNG_1X1 = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48,
  0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
  0x00, 0x90, 0x77, 0x53, 0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78,
  0x9c, 0x63, 0x38, 0x91, 0x62, 0x04, 0x00, 0x03, 0x56, 0x01, 0x5f, 0xe8, 0x17, 0x84,
  0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
]);

// A roof of two slopes that share the ridge y = 5, z = 5.
const SOUTH: P[] = [[0, 0, 0], [10, 0, 0], [10, 5, 5], [0, 5, 5]];
const NORTH: P[] = [[0, 5, 5], [10, 5, 5], [10, 10, 0], [0, 10, 0]];
const pins = (q: P[]): Pin[] => [[q[0], [0, 0]], [q[1], [1, 0]], [q[3], [0, 1]]];

const f64s = (values: number[]) => new Uint8Array(new Float64Array(values).buffer);

/** Turn the front texture stored with `matrix` into one projected along
 * `direction`. The writers cannot make one, so the record is patched. */
function projectFront(data: Uint8Array, matrix: number[], direction: P): Uint8Array {
  const at = findSubarray(data, f64s(matrix));
  expect(at).toBeGreaterThan(0);
  const out = data.slice();
  out.set(f64s([1, 0, 0, 0, 1, 0, 0, 0, 1]), at);
  if (data[at - 6] === 0x15 && data[at - 5] === 0x27) {
    // 2021+: 1427 flags, 1527 matrix, 1627 vector
    expect([...data.slice(at - 16, at - 14), ...data.slice(at + 72, at + 74)]).toEqual([0x14, 0x27, 0x16, 0x27]);
    out[at - 10] |= 2;
    out.set(f64s(direction), at + 78);
  } else {
    // classic CFaceTextureCoords: 24 floats, front pins, back pins, both flags
    out.set(f64s(direction), at + 72);
    const view = new DataView(data.buffer, data.byteOffset);
    let pos = at + 192;
    for (let i = 0; i < 2; i++) pos += 4 + 32 * view.getUint32(pos, true);
    out[pos] |= 2;
  }
  return out;
}

function roof(kind: 'classic' | 'vff', direction: P, back = false): Uint8Array {
  const builder = kind === 'vff' ? createVff() : create();
  const texture = builder.addTextureMaterial('Map', PNG_1X1, 'map.png', 10, 10);
  for (const quad of [SOUTH, NORTH]) {
    builder.addFace(quad, {
      material: texture,
      frontUv: pins(quad),
      ...(back ? { backMaterial: texture, backUv: pins(quad) } : {}),
    } as never);
  }
  let data = builder.toBytes();
  for (const face of parseSkp(data).root.faces.values()) {
    if (kind === 'vff') {
      const entries = entriesOf(data);
      const model = entries[entries.length - 1];
      entries[entries.length - 1] = { ...model, data: projectFront(model.data, face.uvTransform!, direction) };
      data = buildSkp(data.slice(0, findSubarray(data, ZIP_LOCAL)), entries);
    } else {
      data = projectFront(data, face.uvTransform!, direction);
    }
  }
  return data;
}

/** "x,y" in inches -> the UVs emitted there. */
function uvs(data: Uint8Array, back = false): Record<string, string[]> {
  const out: Record<string, Set<string>> = {};
  for (const prim of buildScene(data).glbPrimitives) {
    const backSet = new Set(prim.backTriangles);
    prim.indices.forEach((i, k) => {
      if (backSet.has(Math.floor(k / 3)) !== back) return;
      const at = [prim.positions[3 * i] / 0.0254, -prim.positions[3 * i + 2] / 0.0254].map((v) => Math.round(v) + 0);
      const uv = [prim.uvs[2 * i], prim.uvs[2 * i + 1]].map((v) => Math.round(v * 1e6) / 1e6 + 0);
      (out[at.join()] ??= new Set()).add(uv.join());
    });
  }
  return Object.fromEntries(Object.entries(out).map(([k, v]) => [k, [...v].sort()]));
}

const FROM_ABOVE = Object.fromEntries(
  [0, 10].flatMap((x) => [0, 5, 10].map((y) => [`${x},${y}`, [`${x / 10},${y / 10}`]]))
);

describe.each(['classic', 'vff'] as const)('projected texture (%s)', (kind) => {
  it.each([[[0, 0, 1]], [[0, 0, 2]]] as [P][])('runs on across the ridge, direction %j', (direction) => {
    expect(uvs(roof(kind, direction))).toEqual(FROM_ABOVE);
  });

  it('has the same UVs in the instanced scene', () => {
    const scene = buildInstancedScene(roof(kind, [0, 0, 1]));
    const seen = new Set<string>();
    for (const resource of scene.meshResources) {
      for (const prim of resource.primitives) {
        if (scene.gltfMaterials[prim.materialIndex].name !== 'Map') continue;
        for (let i = 0; i < prim.uvs.length; i += 2) {
          seen.add([prim.uvs[i], prim.uvs[i + 1]].map((v) => Math.round(v * 1e6) / 1e6 + 0).join());
        }
      }
    }
    expect([...seen].sort()).toEqual(Object.values(FROM_ABOVE).flat().sort());
  });

  it('leaves a back that is not projected on the face plane', () => {
    const data = roof(kind, [0, 0, 1], true);
    expect(uvs(data)).toEqual(FROM_ABOVE);
    const back = uvs(data, true);
    // Each slope is pinned from its lower-left to its upper-right corner.
    expect(back['0,0']).toEqual(['0,0']);
    expect(back['10,5']).toEqual(['1,0', '1,1']);
  });
});
