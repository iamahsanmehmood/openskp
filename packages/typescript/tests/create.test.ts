import { describe, it, expect } from 'vitest';
import { create, SkpWriteError, _internal, Point3 } from '../src/create';
import { parseSkp, buildScene, openExisting, toTypeScriptCode, computeFaceUv, faceUvBasis } from '../src/index';
import { walk } from '../src/legacy';

/**
 * Tests for create.ts - the from-scratch legacy (v17) .skp writer, ported
 * from Python's openskp.create test suite (packages/python/tests/test_create.py).
 *
 * Round-tripping a written file through this package's own trusted reader
 * (parseSkp) proves internal consistency and, for the byte-size and slot-
 * boundary assertions below, cross-checks directly against numbers Python's
 * suite already validated against real SketchUp-SDK-authored ground truth
 * (see each test's own comment for the specific Python assertion it mirrors).
 */

const SQUARE: Point3[] = [
  [0.0, 0.0, 0.0],
  [100.0, 0.0, 0.0],
  [100.0, 100.0, 0.0],
  [0.0, 100.0, 0.0],
];

function toBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

describe('Builder errors', () => {
  it('saving with no geometry throws', () => {
    expect(() => create().toBytes()).toThrow(/no geometry/);
  });

  it('a face with fewer than 3 points throws', () => {
    const builder = create();
    expect(() => builder.addFace([[0, 0, 0], [1, 0, 0]])).toThrow(/at least 3 points/);
  });

  it('collinear points throw', () => {
    const builder = create();
    expect(() => builder.addFace([[0, 0, 0], [1, 0, 0], [2, 0, 0]])).toThrow(/collinear/);
  });

  it('non-planar points throw', () => {
    const builder = create();
    expect(() =>
      builder.addFace([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 50]])
    ).toThrow(/not coplanar/);
  });

  it('addFace rejects a layer handle passed as material', () => {
    // The exact real-world mistake this guards against: a caller
    // accidentally passes a layer handle into the `material` option (e.g.
    // via an argument-order slip in a wrapper function around addFace).
    // Before this check, the layer's slot silently became a dangling
    // material reference - openskp's own reader tolerated it, but real
    // SketchUp rejected the resulting file outright.
    const builder = create();
    const layer = builder.addLayer('Layer0');
    expect(() => builder.addFace(SQUARE, { material: layer })).toThrow(/material/);
  });

  it('addFace rejects a material handle passed as layer', () => {
    const builder = create();
    const mat = builder.addMaterial('Red', [255, 0, 0]);
    expect(() => builder.addFace(SQUARE, { layer: mat })).toThrow(/layer/);
  });

  it('addFace rejects an unrelated backMaterial handle', () => {
    const builder = create();
    const layer = builder.addLayer('Layer0');
    expect(() => builder.addFace(SQUARE, { backMaterial: layer })).toThrow(/backMaterial/);
  });

  it('addFace rejects a handle from a different builder', () => {
    const otherBuilder = create();
    const strayMaterial = otherBuilder.addMaterial('Blue', [0, 0, 255]);
    const builder = create();
    expect(() => builder.addFace(SQUARE, { material: strayMaterial })).toThrow(/material/);
  });

  it('addInstance rejects a layer handle passed as material', () => {
    const builder = create();
    const layer = builder.addLayer('Layer0');
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    expect(() => builder.addInstance(chair, { material: layer })).toThrow(/material/);
  });

  it('addGroup rejects an unrelated layer handle', () => {
    const builder = create();
    const mat = builder.addMaterial('Red', [255, 0, 0]);
    expect(() =>
      builder.addGroup((def) => def.addFace(SQUARE), { name: 'Table', layer: mat })
    ).toThrow(/layer/);
  });

  it('a component-scope addFace rejects an unrelated handle', () => {
    const builder = create();
    const layer = builder.addLayer('Layer0');
    expect(() =>
      builder.addComponentDefinition('Chair', (def) => {
        def.addFace(SQUARE, { material: layer });
      })
    ).toThrow(/material/);
  });

  it('addFace accepts a real material and layer', () => {
    const builder = create();
    const mat = builder.addMaterial('Red', [255, 0, 0]);
    const layer = builder.addLayer('MyLayer');
    builder.addFace(SQUARE, { material: mat, layer });
    expect(builder.toBytes().length).toBeGreaterThan(0);
  });
});

describe('Single face', () => {
  it('matches the ground-truth byte size Python confirmed against a real SDK-authored file', () => {
    // Mirrors Python's test_create.py TestSingleFace.test_matches_ground_truth_byte_size:
    // a single SQUARE face against the (byte-identical) blank document produces
    // 6421 bytes (6068-byte blank document + 353 bytes of face geometry).
    const builder = create();
    builder.addFace(SQUARE);
    expect(builder.toBytes().length).toBe(6421);
  });

  it('self-parses to the expected structure', () => {
    const builder = create();
    builder.addFace(SQUARE);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
    const face = model.root.faces[0];
    expect(face.normal[0]).toBeCloseTo(0, 9);
    expect(face.normal[1]).toBeCloseTo(0, 9);
    expect(face.normal[2]).toBeCloseTo(1, 9);
  });

  it('hidden/soft/smooth flags round-trip', () => {
    const builder = create();
    builder.addFace(SQUARE, { hidden: true, softEdges: true, smoothEdges: true, hiddenEdges: true });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces[0].hidden).toBe(true);
    expect(model.root.edges.every((e) => e.hidden && e.soft && e.smooth)).toBe(true);
  });

  it('default flags are off', () => {
    const builder = create();
    builder.addFace(SQUARE);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces[0].hidden).toBe(false);
    expect(model.root.edges.every((e) => !e.hidden && !e.soft && !e.smooth)).toBe(true);
  });
});

describe('Multi-face', () => {
  const face1: Point3[] = [[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]];
  const face2: Point3[] = [[100, 0, 0], [200, 0, 0], [200, 100, 0], [100, 100, 0]];

  it('shares vertices and edges across faces (7 unique edges, 2 faces)', () => {
    const builder = create();
    builder.addFace(face1);
    builder.addFace(face2);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.edges.length).toBe(7);
    expect(model.root.faces.length).toBe(2);
    expect(model.root.vertices.length).toBe(6); // 4 + 4 - 2 shared
  });

  it('a large disjoint mesh shifts tail references without byte overflow (30 quads)', () => {
    // Mirrors TestMultiFace.test_large_mesh_shifts_tail_references_without_byte_overflow.
    const builder = create();
    for (let i = 0; i < 30; i++) {
      const x0 = i * 200.0;
      builder.addFace([
        [x0, 0, 0], [x0 + 100, 0, 0], [x0 + 100, 100, 0], [x0, 100, 0],
      ]);
    }
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(30);
    expect(model.root.edges.length).toBe(120);
  });
});

describe('Concave polygons', () => {
  // L-shape starting at its reflex (concave) vertex - the worst case for a
  // plane-normal computation that only looks at the first 3 points.
  const L_SHAPE: Point3[] = [
    [50, 50, 0], [100, 50, 0], [100, 100, 0], [0, 100, 0], [0, 0, 0], [50, 0, 0],
  ];

  it('a reflex first vertex still gets the correct normal (Newell, not first-3-points)', () => {
    const builder = create();
    builder.addFace(L_SHAPE);
    const model = parseSkp(toBuffer(builder.toBytes()));
    const n = model.root.faces[0].normal;
    expect(n[0]).toBeCloseTo(0, 9);
    expect(n[1]).toBeCloseTo(0, 9);
    expect(n[2]).toBeCloseTo(1, 9);
  });
});

describe('Auto-triangulate', () => {
  const NEAR_QUAD: Point3[] = [[0, 0, 0], [100, 0, 0], [100, 100, 5], [0, 100, 0]];

  it('a non-planar quad is rejected without autoTriangulate', () => {
    const builder = create();
    expect(() => builder.addFace(NEAR_QUAD)).toThrow(/not coplanar/);
  });

  it('a non-planar quad is fan-triangulated into 2 real planar triangles with autoTriangulate', () => {
    const builder = create();
    builder.addFace(NEAR_QUAD, { autoTriangulate: true });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(2);
  });

  it('already-planar input is written as a single face either way', () => {
    const builder = create();
    builder.addFace(SQUARE, { autoTriangulate: true });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(1);
  });

  it('autoTriangulate cannot be combined with frontUv/backUv', () => {
    const builder = create();
    expect(() =>
      builder.addFace(NEAR_QUAD, {
        autoTriangulate: true,
        frontUv: [[[0, 0, 0], [0, 0]], [[50, 0, 0], [1, 0]], [[0, 50, 0], [0, 1]]],
      })
    ).toThrow(/autoTriangulate/);
  });
});

describe('Face holes', () => {
  const WALL: Point3[] = [[0, 0, 0], [200, 0, 0], [200, 100, 0], [0, 100, 0]];
  const WINDOW: Point3[] = [[80, 30, 0], [120, 30, 0], [120, 70, 0], [80, 70, 0]];

  it('a face with one hole self-parses with 2 loops', () => {
    const builder = create();
    builder.addFace(WALL, { holes: [WINDOW] });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces[0].loops.length).toBe(2);
    // outer boundary (4) + hole (4) = 8 unique edges, since they share no vertices
    expect(model.root.edges.length).toBe(8);
  });

  it('a hole off the face plane throws', () => {
    const builder = create();
    const badWindow: Point3[] = [[80, 30, 5], [120, 30, 5], [120, 70, 5], [80, 70, 5]];
    expect(() => builder.addFace(WALL, { holes: [badWindow] })).toThrow(/plane/);
  });

  it('multiple holes in one face all self-parse', () => {
    const builder = create();
    const window2: Point3[] = [[20, 20, 0], [40, 20, 0], [40, 40, 0], [20, 40, 0]];
    builder.addFace(WALL, { holes: [WINDOW, window2] });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces[0].loops.length).toBe(3);
  });

  const readBackLoops = (wall: Point3[], holes: Point3[][]): Point3[][] => {
    const builder = create();
    builder.addFace(wall, { holes });
    const root = parseSkp(toBuffer(builder.toBytes())).root;
    const edges = new Map(root.edges.map((e) => [e.id, e]));
    const vertices = new Map(root.vertices.map((v) => [v.id, v]));
    return root.faces[0].loops.map((loop) =>
      loop.map(({ edgeId, orientation }) => {
        const edge = edges.get(edgeId)!;
        const v = vertices.get(orientation === 1 ? edge.v1Id : edge.v2Id)!;
        return [v.x, v.y, v.z] as Point3;
      })
    );
  };
  const newellZ = (ring: Point3[]): number =>
    ring.reduce((sum, p, i) => {
      const q = ring[(i + 1) % ring.length];
      return sum + (p[0] - q[0]) * (p[1] + q[1]);
    }, 0);

  // SketchUp always saves a hole wound opposite to its face's outer
  // boundary and readers can depend on it (#815), so the writer reverses
  // a hole passed wound the same way as the boundary.
  it.each([
    [false, false], [false, true], [true, false], [true, true],
  ])('a hole is saved wound opposite to the outer boundary (wall reversed: %s, hole reversed: %s)', (flipWall, flipHole) => {
    const wall = flipWall ? [...WALL].reverse() : WALL;
    const window = flipHole ? [...WINDOW].reverse() : WINDOW;
    const [outer, hole] = readBackLoops(wall, [window]);
    expect(outer).toEqual(wall);
    expect(hole).toHaveLength(4);
    expect(newellZ(outer) * newellZ(hole)).toBeLessThan(0);
  });

  it('a hole already wound opposite is written unchanged', () => {
    const opposite = [...WINDOW].reverse();
    expect(readBackLoops(WALL, [opposite])[1]).toEqual(opposite);
  });
});

describe('Materials', () => {
  it('registers a solid material and applies it to a face', () => {
    const builder = create();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    builder.addFace(SQUARE, { material: red });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.materials.length).toBe(1);
    expect(model.materials[0].name).toBe('Red');
    expect(model.materials[0].color).toEqual({ r: 255, g: 0, b: 0, a: 255 });
  });

  it('re-registering the same name returns the same handle, not a duplicate', () => {
    const builder = create();
    const a = builder.addMaterial('Red', [255, 0, 0]);
    const b = builder.addMaterial('Red', [0, 0, 0]); // ignored - already registered
    expect(a).toBe(b);
    builder.addFace(SQUARE, { material: a });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.materials.length).toBe(1);
  });

  it('front and back materials are independently applied', () => {
    const builder = create();
    const front = builder.addMaterial('Front', [255, 0, 0]);
    const back = builder.addMaterial('Back', [0, 255, 0]);
    builder.addFace(SQUARE, { material: front, backMaterial: back });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const face = model.root.faces[0];
    expect(model.materialsById.get(face.materialId as number)?.name).toBe('Front');
    expect(model.materialsById.get(face.backMaterialId as number)?.name).toBe('Back');
  });

  it('addMaterial after addFace throws', () => {
    const builder = create();
    builder.addFace(SQUARE);
    expect(() => builder.addMaterial('TooLate', [0, 0, 0])).toThrow(/before any addFace/);
  });

  it('rgba alpha below 255 becomes opacity and stores colour alpha 255; explicit opacity wins (#841)', () => {
    const builder = create();
    const glass = builder.addMaterial('Glass', [170, 205, 225, 90]);
    const explicit = builder.addMaterial('Explicit', [170, 205, 225, 90], 0.5);
    const opaque = builder.addMaterial('Solid', [10, 20, 30]);
    builder.addFace(SQUARE, { material: glass });
    builder.addFace(
      [[0, 0, 10], [100, 0, 10], [100, 100, 10], [0, 100, 10]],
      { material: explicit }
    );
    builder.addFace(
      [[0, 0, 20], [100, 0, 20], [100, 100, 20], [0, 100, 20]],
      { material: opaque }
    );
    const model = parseSkp(toBuffer(builder.toBytes()));
    const matGlass = model.materials.find((m) => m.name === 'Glass')!;
    const matExplicit = model.materials.find((m) => m.name === 'Explicit')!;
    const matSolid = model.materials.find((m) => m.name === 'Solid')!;
    expect(matGlass.color).toEqual({ r: 170, g: 205, b: 225, a: 255 });
    expect(matGlass.transparency).toBeCloseTo(90 / 255, 9);
    expect(matExplicit.color).toEqual({ r: 170, g: 205, b: 225, a: 255 });
    expect(matExplicit.transparency).toBeCloseTo(0.5, 9);
    expect(matSolid.color).toEqual({ r: 10, g: 20, b: 30, a: 255 });
    expect(matSolid.transparency).toBe(1.0);
  });

  it('carries opacity on a solid material (openskp#252)', () => {
    const builder = create();
    const glass = builder.addMaterial('Glass', [200, 220, 255], 0.35);
    builder.addFace(SQUARE, { material: glass });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Glass')!;
    expect(mat.transparency).toBeCloseTo(0.35);
  });

  it('omitted opacity stays fully opaque', () => {
    const builder = create();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    builder.addFace(SQUARE, { material: red });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Red')!;
    expect(mat.transparency).toBe(1.0);
  });
});

describe('Textures', () => {
  // A minimal, dependency-free 4x4 solid-color PNG (raw deflate stored
  // blocks, no compression library needed) - mirrors Python's
  // _make_test_png fixture generator, avoiding an image-library dependency
  // just for a test fixture.
  function makeTestPng(size = 4, rgb: [number, number, number] = [200, 50, 50]): Uint8Array {
    function crc32(buf: number[]): number {
      let c: number;
      const table: number[] = [];
      for (let n = 0; n < 256; n++) {
        c = n;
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
    // Raw, uncompressed zlib stream: zlib header (0x78 0x01) + one stored
    // (uncompressed) deflate block per scanline.
    const rawRows: number[][] = [];
    for (let y = 0; y < size; y++) {
      const row = [0]; // filter type 0 (none)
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
    const CHUNK = 65535;
    for (let i = 0; i < rawData.length; i += CHUNK) {
      const slice = rawData.slice(i, i + CHUNK);
      const isFinal = i + CHUNK >= rawData.length;
      deflate.push(isFinal ? 1 : 0);
      const len = slice.length;
      deflate.push(len & 0xff, (len >> 8) & 0xff, ~len & 0xff, (~len >> 8) & 0xff);
      deflate.push(...slice);
    }
    const zlibStream = [0x78, 0x01, ...deflate, (adler2 >> 8) & 0xff, adler2 & 0xff, (adler1 >> 8) & 0xff, adler1 & 0xff];
    const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    const ihdr = chunk([0x49, 0x48, 0x44, 0x52], [...u32be(size), ...u32be(size), 8, 2, 0, 0, 0]);
    const idat = chunk([0x49, 0x44, 0x41, 0x54], zlibStream);
    const iend = chunk([0x49, 0x45, 0x4e, 0x44], []);
    return Uint8Array.from([...sig, ...ihdr, ...idat, ...iend]);
  }

  it('registers a PNG-textured material and applies it to a face', () => {
    const builder = create();
    const png = makeTestPng();
    const brick = builder.addTextureMaterial('Brick', png, 'brick.png');
    builder.addFace(SQUARE, { material: brick });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Brick')!;
    expect(mat.texture).not.toBeNull();
    expect(mat.texture!.data).not.toBeNull();
    expect(Array.from(mat.texture!.data as Uint8Array)).toEqual(Array.from(png));
  });

  it('an unrecognized image format throws', () => {
    const builder = create();
    expect(() => builder.addTextureMaterial('Bogus', Uint8Array.from([1, 2, 3, 4]))).toThrow(/unrecognized image format/);
  });

  it('carries the applied width and height on a textured material (openskp#252)', () => {
    // Real SketchUp writes the material's own tile size in BOTH axes (a
    // file authored in SketchUp Web carries 8.0 x 16.0 for a brick); a
    // texture applied without positioning carries no per-face UV record,
    // so this pair IS its mapping.
    const builder = create();
    const png = makeTestPng();
    const brick = builder.addTextureMaterial('Brick', png, 'brick.png', 16.0, 8.0);
    builder.addFace(SQUARE, { material: brick });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Brick')!;
    expect(mat.texture!.width).toBe(8.0);
    expect(mat.texture!.height).toBe(16.0);
  });

  it('applied width and height both default to 1.0', () => {
    const builder = create();
    const png = makeTestPng();
    const brick = builder.addTextureMaterial('Brick', png, 'brick.png');
    builder.addFace(SQUARE, { material: brick });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Brick')!;
    expect(mat.texture!.width).toBe(1.0);
    expect(mat.texture!.height).toBe(1.0);
  });

  it('carries opacity on a textured material (openskp#252)', () => {
    const builder = create();
    const png = makeTestPng();
    const voile = builder.addTextureMaterial('Voile', png, 'voile.png', undefined, undefined, 0.5);
    builder.addFace(SQUARE, { material: voile });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const mat = model.materials.find((m) => m.name === 'Voile')!;
    expect(mat.transparency).toBeCloseTo(0.5);
  });

  it('addImage places a real Image entity, not a plain textured face', () => {
    const builder = create();
    const png = makeTestPng();
    builder.addImage(png, 48, 36, {
      translation: [0, 0, 40],
      rotation: { axis: [1, 0, 0], angleRadians: Math.PI / 2 },
    });
    const model = parseSkp(toBuffer(builder.toBytes()));

    const imageDefs = [...model.definitions.values()].filter((d) => d.isImage);
    expect(imageDefs.length).toBe(1);
    expect(imageDefs[0].faces.length).toBe(1);
    expect(model.root.instances.length).toBe(1);
    expect(model.root.instances[0].refIdx).toBe(imageDefs[0].id);
  });
});

describe('UV positioning', () => {
  it('front-only positioning leaves the back side as identity', () => {
    const builder = create();
    const brick = builder.addMaterial('Brick', [180, 90, 60]);
    builder.addFace(SQUARE, {
      material: brick,
      frontUv: [
        [[0, 0, 0], [0.0, 0.0]],
        [[50, 0, 0], [1.0, 0.0]],
        [[0, 50, 0], [0.0, 1.0]],
      ],
    });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const face = model.root.faces[0];
    expect(face.uvTransform).not.toBeNull();
    expect(face.uvTransformBack).toEqual([1, 0, 0, 0, 1, 0, 0, 0, 1]);
  });

  it('a degenerate (collinear-uv) correspondence throws', () => {
    const builder = create();
    expect(() =>
      builder.addFace(SQUARE, {
        frontUv: [
          [[0, 0, 0], [0.0, 0.0]],
          [[50, 0, 0], [1.0, 0.0]],
          [[0, 50, 0], [2.0, 0.0]], // collinear in uv-space
        ],
      })
    ).toThrow(/collinear/);
  });
});

describe('Attribute dicts', () => {
  it('face attributes round-trip through the dynamic_attributes-style dictionary', () => {
    const builder = create();
    builder.addFace(SQUARE, {
      attributes: { part_number: 'A-100', qty: 4, weight: 2.5 },
      attributeDictName: 'attributes',
    });
    // No public reader surface exposes face-level attributes yet (matching
    // Python's own reader gap - edit.py's docstring notes this explicitly),
    // so this test only confirms the write path doesn't corrupt the file:
    // it must still self-parse with the expected face/edge shape.
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
  });

  it('an out-of-range int widens to float64 rather than throwing (documented TS judgment call)', () => {
    const builder = create();
    // 2**31 is out of signed-32-bit range - Python's writer raises for an
    // explicit `int` here; TypeScript has no int/float type distinction,
    // so this writer widens to float64 instead (see AttributeValue's docs).
    expect(() => builder.addFace(SQUARE, { attributes: { big: 2 ** 31 } })).not.toThrow();
  });

  it('a boolean attribute value throws', () => {
    const builder = create();
    expect(() => builder.addFace(SQUARE, { attributes: { flag: true as unknown as number } })).toThrow(/bool/);
  });

  it('multiple attributeDicts on an instance preserve order and round-trip dynamic_attributes (openskp#285)', () => {
    const builder = create();
    const stud = builder.addComponentDefinition('Stud', (def) => def.addFace(SQUARE));
    builder.addInstance(stud, {
      attributeDicts: [
        ['z_first', { part: 'Stud', depth: 94.92 }],
        ['dynamic_attributes', { count: 4 }],
        ['a_third', { guide: 1 }],
      ],
    });
    const bytes = builder.toBytes();
    const walked = walk(bytes);
    const children = walked.root[0][2].attrs.children as [string, { name: string; entries: Record<string, unknown> }][];
    expect(children.map(([, v]) => v.name)).toEqual(['z_first', 'dynamic_attributes', 'a_third']);
    expect(children[0][1].entries).toEqual({ part: 'Stud', depth: 94.92 });
    expect(children[2][1].entries).toEqual({ guide: 1 });
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.instances[0].properties).toEqual({ count: '4' });
  });

  it('multiple attributeDicts on a group preserve order and create a real container', () => {
    const builder = create();
    builder.addGroup((grp) => grp.addFace(SQUARE), {
      name: 'W-1',
      attributeDicts: [
        ['fbd-einfo', { depth: 15.5 }],
        ['dynamic_attributes', { sku: 'GRP-1' }],
        ['fbd-profile', { guide: 1 }],
      ],
    });
    const bytes = builder.toBytes();
    const walked = walk(bytes);
    const children = walked.root[0][2].attrs.children as [string, { name: string; entries: Record<string, unknown> }][];
    expect(children.map(([, v]) => v.name)).toEqual(['fbd-einfo', 'dynamic_attributes', 'fbd-profile']);
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.instances[0].properties).toEqual({ sku: 'GRP-1' });
  });

  it('multiple attributeDicts work on faces, circles, definitions, and nested placements', () => {
    const utf16Ascii = (s: string): Uint8Array => {
      const out = new Uint8Array(s.length * 2);
      for (let i = 0; i < s.length; i++) out[i * 2] = s.charCodeAt(i);
      return out;
    };
    const containsSubarray = (haystack: Uint8Array, needle: Uint8Array): boolean => {
      for (let i = 0; i + needle.length <= haystack.length; i++) {
        let match = true;
        for (let j = 0; j < needle.length; j++) {
          if (haystack[i + j] !== needle[j]) {
            match = false;
            break;
          }
        }
        if (match) return true;
      }
      return false;
    };

    const builder = create();
    const part = builder.addComponentDefinition(
      'Part',
      (def) => {
        def.addFace(SQUARE, { attributeDicts: [['def_face_a', { x: 1 }], ['def_face_b', { y: 2 }]] });
        def.addCircle([0, 0, 10], [0, 0, 1], 5, {
          attributeDicts: [['def_circ_a', { r: 5 }], ['def_circ_b', { seg: 24 }]],
        });
      },
      { attributeDicts: [['def_meta_a', { k: 'v1' }], ['def_meta_b', { k: 'v2' }]] }
    );
    const assembly = builder.addComponentDefinition('Assembly', (def) => {
      def.addInstance(part, { attributeDicts: [['nest_inst_a', { a: 1 }], ['nest_inst_b', { b: 2 }]] });
      def.addGroupInstance(part, {
        name: 'NestedGroup',
        attributeDicts: [['nest_grp_a', { g: 1 }], ['nest_grp_b', { h: 2 }]],
      });
    });
    builder.addInstance(assembly);
    builder.addFace(SQUARE, { attributeDicts: [['root_face_a', { x: 1 }], ['root_face_b', { y: 2 }]] });
    builder.addCircle([50, 50, 0], [0, 0, 1], 10, {
      attributeDicts: [['root_circ_a', { c: 1 }], ['root_circ_b', { d: 2 }]],
    });

    const bytes = builder.toBytes();
    for (const marker of [
      'def_face_a', 'def_face_b', 'def_circ_a', 'def_circ_b',
      'def_meta_a', 'def_meta_b', 'nest_inst_a', 'nest_inst_b',
      'nest_grp_a', 'nest_grp_b', 'root_face_a', 'root_face_b',
      'root_circ_a', 'root_circ_b',
    ]) {
      expect(containsSubarray(bytes, utf16Ascii(marker))).toBe(true);
    }
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.faces.length).toBe(2);
    expect(model.root.instances.length).toBe(1);
  });

  it('passing both attributes and attributeDicts throws SkpWriteError', () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    const both = { attributes: { a: 1 }, attributeDicts: [['b', { c: 2 }]] as const };
    expect(() => builder.addInstance(chair, both)).toThrow(/not both/);
    expect(() => builder.addGroup((g) => g.addFace(SQUARE), both)).toThrow(/not both/);
    expect(() => builder.addFace(SQUARE, both)).toThrow(/not both/);
    expect(() => builder.addCircle([0, 0, 0], [0, 0, 1], 10, both)).toThrow(/not both/);
    expect(() => builder.addComponentDefinition('Bad', (d) => d.addFace(SQUARE), both)).toThrow(/not both/);
    expect(() =>
      builder.addComponentDefinition('NestBad', (d) => {
        d.addInstance(chair, both);
      })
    ).toThrow(/not both/);
    const builder2 = create();
    const part2 = builder2.addComponentDefinition('Part2', (def) => def.addFace(SQUARE));
    expect(() =>
      builder2.addComponentDefinition('NestGroupBad', (d) => {
        d.addGroupInstance(part2, both);
      })
    ).toThrow(/not both/);
  });

  it('empty attributeDicts behaves like no attributes', () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    builder.addGroup((g) => g.addFace(SQUARE), { name: 'PlainGroup', attributeDicts: [] });
    builder.addInstance(chair, { attributeDicts: [] });
    const walked = walk(builder.toBytes());
    expect(walked.root[0][2].attrs).toBeNull();
    expect(walked.root[1][2].attrs).toEqual({ k: 'attrs', children: [] });
  });
});

describe('Curved edges', () => {
  it('addCircle self-parses as a closed loop of numSegments edges', () => {
    const builder = create();
    builder.addCircle([50, 50, 0], [0, 0, 1], 40, { numSegments: 16 });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(16);
    const n = model.root.faces[0].normal;
    expect(n[2]).toBeCloseTo(1, 6);
  });

  it('addCircle rejects an out-of-range segment count', () => {
    const builder = create();
    expect(() => builder.addCircle([0, 0, 0], [0, 0, 1], 10, { numSegments: 2 })).toThrow(/num_segments/);
  });

  it('addArc self-parses as an open chain of numSegments edges (no face)', () => {
    const builder = create();
    builder.addArc([50, 50, 0], [0, 0, 1], 40, 0, Math.PI / 2, { numSegments: 8 });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(0);
    expect(model.root.edges.length).toBe(8);
  });

  it('addArc with equal start/end angle throws', () => {
    const builder = create();
    expect(() => builder.addArc([0, 0, 0], [0, 0, 1], 10, 0, 0)).toThrow(/must differ/);
  });

  it('addEdges writes separate straight edges without a curve or face', () => {
    const b = create();
    const layer = b.addLayer('Outline');
    b.addEdges(SQUARE, { layer, hiddenEdges: true });
    const bytes = b.toBytes();
    const edges = walk(bytes).root.filter(([, name]) => name === 'CEdge');
    expect(edges).toHaveLength(3);
    expect(edges.every(([, , e]) => e.curve === null)).toBe(true);
    const { root } = parseSkp(toBuffer(bytes));
    expect(root.faces).toHaveLength(0);
    expect(root.edges.every(e => e.layer === 'Outline' && e.hidden)).toBe(true);
  });

  it('reuses closed definition edges and preserves their flags when adding a face', () => {
    const b = create();
    const panel = b.addComponentDefinition('Panel', def => {
      def.addEdges(SQUARE, { closed: true, softEdges: true, smoothEdges: true });
      def.addEdges([SQUARE[1], SQUARE[0]], { hiddenEdges: true });
      def.addFace(SQUARE);
    });
    b.addInstance(panel);
    const model = parseSkp(toBuffer(b.toBytes()));
    const def = [...model.definitions.values()].find(d => d.name === 'Panel')!;
    expect(def.faces).toHaveLength(1);
    expect(def.edges).toHaveLength(4);
    expect(def.edges.every(e => e.soft && e.smooth && !e.hidden)).toBe(true);
  });

  it('rejects invalid edge input before starting root geometry', () => {
    const b = create();
    expect(() => b.addEdges([[0, 0, 0]])).toThrow(/at least 2 points/);
    expect(() => b.addEdges([[0, 0, 0], [0, NaN, 0]])).toThrow(/finite/);
    expect(() => b.addEdges(SQUARE, { layer: 42 })).toThrow(SkpWriteError);
    const def = b.addComponentDefinition('Outline', d => d.addEdges(SQUARE));
    expect(() => def.addEdges(SQUARE)).toThrow(SkpWriteError);
    b.addInstance(def);
    expect(parseSkp(toBuffer(b.toBytes())).root.instances).toHaveLength(1);
  });

  it('addPolyline self-parses as an open chain, closed=true connects the loop', () => {
    const open = create();
    open.addPolyline([[0, 0, 0], [10, 10, 0], [20, 0, 0], [30, 10, 0]]);
    const openModel = parseSkp(toBuffer(open.toBytes()));
    expect(openModel.root.edges.length).toBe(3);

    const closed = create();
    closed.addPolyline([[0, 0, 0], [10, 10, 0], [20, 0, 0], [30, 10, 0]], { closed: true });
    const closedModel = parseSkp(toBuffer(closed.toBytes()));
    expect(closedModel.root.edges.length).toBe(4);
  });

  it('a polyline needs at least 2 points', () => {
    const builder = create();
    expect(() => builder.addPolyline([[0, 0, 0]])).toThrow(/at least 2 points/);
  });
});

describe('Component definitions', () => {
  it('a basic definition and instance self-parse with the right transform', () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => {
      def.addFace(SQUARE);
    });
    builder.addInstance(chair);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(1);
    const inst = model.root.instances[0];
    expect(inst.name).toBe('Chair');
    // identity 3x3 + zero translation + trailing 1.0
    expect(inst.matrix.slice(0, 13)).toEqual([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1]);
  });

  it('multiple instances share one definition', () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => {
      def.addFace(SQUARE);
    });
    for (let i = 0; i < 5; i++) {
      builder.addInstance(chair, { name: `Chair${i}`, translation: [i * 40, 0, 0] });
    }
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(5);
    expect(model.definitions.size).toBe(1);
    const translations = model.root.instances.map((i) => i.matrix[9]).sort((a, b) => a - b);
    expect(translations).toEqual([0, 40, 80, 120, 160]);
  });

  it('a transform matrix is applied', () => {
    const builder = create();
    const post = builder.addComponentDefinition('Post', (def) => {
      def.addFace(SQUARE);
    });
    builder.addInstance(post, { matrix3x3: [2, 0, 0, 0, 1, 0, 0, 0, 1] });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances[0].matrix[0]).toBe(2);
  });

  it('a rotation option produces the same result as a hand-derived matrix', () => {
    const builder = create();
    const post = builder.addComponentDefinition('Post', (def) => {
      def.addFace(SQUARE);
    });
    builder.addInstance(post, { rotation: { axis: [0, 0, 1], angleRadians: Math.PI / 2 } });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const m = model.root.instances[0].matrix;
    // Rotating +X by 90 degrees around +Z gives +Y: row-major m maps
    // (1,0,0) -> (m[0], m[3], m[6]).
    expect(m[0]).toBeCloseTo(0, 9);
    expect(m[3]).toBeCloseTo(1, 9);
  });

  it('an empty definition throws', () => {
    const builder = create();
    expect(() => builder.addComponentDefinition('Empty', () => {})).toThrow(/no geometry/);
  });

  it('adding a face to an already-closed definition throws', () => {
    const builder = create();
    let captured: any;
    const chair = builder.addComponentDefinition('Chair', (def) => {
      def.addFace(SQUARE);
      captured = def;
    });
    expect(chair).toBe(captured);
    expect(() => chair.addFace(SQUARE)).toThrow(/already closed/);
  });

  it('addMaterial after a definition has started throws', () => {
    const builder = create();
    builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    expect(() => builder.addMaterial('TooLate', [0, 0, 0])).toThrow(/before any addComponentDefinition/);
  });

  it('addComponentDefinition after addFace throws', () => {
    const builder = create();
    builder.addFace(SQUARE);
    expect(() => builder.addComponentDefinition('TooLate', () => {})).toThrow(/before any addFace\/addInstance/);
  });

  it("a definition's own vertex/edge sharing never leaks to the root model", () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    builder.addFace(SQUARE); // same coordinates, root level
    builder.addInstance(chair);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(1);
    expect(model.root.edges.length).toBe(4);
  });

  it('instance dynamic attributes round-trip through Instance.properties', () => {
    // Was reader-side broken (extractLegacyDynamicProperties compared the
    // *class* name ar.readObject returns for each CAttributeContainer
    // child - always 'CAttributeNamed' - against the dictionary's own
    // name instead of comparing value.name, so 'dynamic_attributes' was
    // never recognized) - fixed 2026-08-26, ported from the same fix in
    // Python's legacy.py. Now genuinely round-trips.
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    builder.addInstance(chair, { attributes: { sku: 'CH-1', count: 3 }, attributeDictName: 'dynamic_attributes' });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(1);
    expect(model.root.instances[0].properties).toEqual({ sku: 'CH-1', count: '3' });
  });
});

describe('Groups', () => {
  it('a basic group places itself on close', () => {
    const builder = create();
    builder.addGroup(
      (table) => {
        table.addFace(SQUARE);
      },
      { name: 'Table', translation: [50, 0, 0] }
    );
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(1);
    const inst = model.root.instances[0];
    expect(inst.name).toBe('Table');
    expect(inst.matrix.slice(9, 12)).toEqual([50, 0, 0]);
  });

  it('a group is written as a group and a component as a component (openskp#446)', () => {
    // SketchUp 2025's own library reports one group definition and one component definition for a
    // file like this; the group flag is the definition's own, not inferred from how it is placed
    const builder = create();
    builder.addGroup((table) => table.addFace(SQUARE), { name: 'Table' });
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    builder.addInstance(chair);
    const model = parseSkp(toBuffer(builder.toBytes()));
    const byName = (n: string) => [...model.definitions.values()].find((d) => d.name === n)!;
    expect(byName('Chair').isGroup).toBe(false);
    expect([...model.definitions.values()].filter((d) => d.isGroup).length).toBe(1);
  });

  it('a group placed inside a component is a group (openskp#467)', () => {
    // SketchUp 2025's own library reports the placed definition as a group definition and the
    // enclosing one as a component
    const builder = create();
    const engine = builder.addComponentDefinition('Engine', (def) => def.addFace(SQUARE));
    const car = builder.addComponentDefinition('Car', (def) => {
      def.addFace(SQUARE);
      def.addGroupInstance(engine, { translation: [50, 0, 10] });
    });
    builder.addInstance(car);
    const model = parseSkp(toBuffer(builder.toBytes()));
    const byName = (n: string) => [...model.definitions.values()].find((d) => d.name === n)!;
    expect(byName('Engine').isGroup).toBe(true);
    expect(byName('Car').isGroup).toBe(false);
  });

  it('a hidden group round-trips its hidden flag', () => {
    const builder = create();
    builder.addGroup((table) => table.addFace(SQUARE), { name: 'Table', hidden: true });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances[0].hidden).toBe(true);
  });

  it('a group without geometry throws', () => {
    const builder = create();
    expect(() => builder.addGroup(() => {}, { name: 'Empty' })).toThrow(/no geometry/);
  });

  it('the default group name is "Group"', () => {
    const builder = create();
    builder.addGroup((g) => g.addFace(SQUARE));
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances[0].name).toBe('Group');
  });

  it('groups and component-definition instances coexist at the root', () => {
    const builder = create();
    const chair = builder.addComponentDefinition('Chair', (def) => def.addFace(SQUARE));
    builder.addGroup((table) => table.addFace(SQUARE), { name: 'Table', translation: [100, 0, 0] });
    builder.addInstance(chair, { translation: [0, 100, 0] });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(2);
  });

  it('many definitions, instances, and groups together self-parse at scale', () => {
    const builder = create();
    const defs = [];
    for (let d = 0; d < 20; d++) {
      defs.push(builder.addComponentDefinition(`Def${d}`, (comp) => comp.addFace(SQUARE)));
    }
    for (let g = 0; g < 10; g++) {
      builder.addGroup((grp) => grp.addFace(SQUARE), { name: `Grp${g}`, translation: [g * 30, 500, 0] });
    }
    for (let i = 0; i < 40; i++) {
      builder.addInstance(defs[i % 20], { name: `Inst${i}`, translation: [i * 25, 1000, 0] });
    }
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(50); // 10 groups + 40 instances
    // 20 explicit definitions + 10 group definitions (a group is backed by
    // its own definition too, just self-placing - see addGroup's docs).
    expect(model.definitions.size).toBe(30);
    const defRefs = new Set(
      model.root.instances.filter((i) => i.name.startsWith('Inst')).map((i) => i.refIdx)
    );
    expect(defRefs.size).toBe(20);
  });

  it('group attribute dicts round-trip through Instance.properties (openskp#261)', () => {
    // Groups used to hardcode a null attribute pointer on the belief that
    // a CGroup never carries a CAttributeContainer - real production files
    // (SketchUp 2020-legacy export, ground truth) contradicted this.
    const builder = create();
    builder.addGroup((table) => table.addFace(SQUARE), {
      name: 'Table', attributes: { sku: 'TBL-1', qty: 2 }, attributeDictName: 'dynamic_attributes',
    });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances[0].properties).toEqual({ sku: 'TBL-1', qty: '2' });
  });

  it('a group with no attributes still gets a null attribute pointer', () => {
    const builder = create();
    builder.addGroup((table) => table.addFace(SQUARE), { name: 'Table' });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances[0].properties).toEqual({});
  });
});

describe('Nested definitions and groups', () => {
  it('a definition nests instances of another definition; root sees only the outer one', () => {
    const builder = create();
    const wheel = builder.addComponentDefinition('Wheel', (def) => def.addFace(SQUARE));
    const car = builder.addComponentDefinition('Car', (def) => {
      def.addInstance(wheel, { translation: [0, 0, 0] });
      def.addInstance(wheel, { translation: [200, 0, 0] });
    });
    builder.addInstance(car);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.instances.length).toBe(1);
    expect(model.root.instances[0].name).toBe('Car');
    // Look up "Car" by name instead of assuming a specific numeric id.
    const carDefinition = [...model.definitions.values()].find((d) => d.name === 'Car')!;
    expect(carDefinition.instances.length).toBe(2);
  });

  it('a definition cannot nest an instance of itself', () => {
    const builder = create();
    expect(() => {
      builder.addComponentDefinition('Self', (def) => {
        expect(() => def.addInstance(def)).toThrow(/cannot nest an instance of itself/);
        def.addFace(SQUARE);
      });
    }).not.toThrow();
  });

  it('a group can be nested as a group-instance inside a definition', () => {
    const builder = create();
    const engine = builder.addComponentDefinition('Engine', (def) => def.addFace(SQUARE));
    const car = builder.addComponentDefinition('Car', (def) => {
      def.addFace([[0, 0, 0], [150, 0, 0], [150, 60, 0], [0, 60, 0]]);
      def.addGroupInstance(engine, { translation: [50, 0, 10] });
    });
    builder.addInstance(car);
    const model = parseSkp(toBuffer(builder.toBytes()));
    const carDefinition = [...model.definitions.values()].find((d) => d.name === 'Car')!;
    expect(carDefinition.instances.length).toBe(1);
    expect(carDefinition.faces.length).toBe(1);
  });

  it('a nested group-instance carries its own attribute dicts too (openskp#261)', () => {
    const builder = create();
    const engine = builder.addComponentDefinition('Engine', (def) => def.addFace(SQUARE));
    const car = builder.addComponentDefinition('Car', (def) => {
      def.addFace([[0, 0, 0], [150, 0, 0], [150, 60, 0], [0, 60, 0]]);
      def.addGroupInstance(engine, {
        translation: [50, 0, 10], attributes: { part: 'V6' }, attributeDictName: 'dynamic_attributes',
      });
    });
    builder.addInstance(car);
    const model = parseSkp(toBuffer(builder.toBytes()));
    const carDefinition = [...model.definitions.values()].find((d) => d.name === 'Car')!;
    expect(carDefinition.instances[0].properties).toEqual({ part: 'V6' });
  });

  it('buildScene keeps each nested level\'s own instance name in meshIndex (openskp#240)', () => {
    // Regression: each mesh's own name must reflect the specific instance
    // that placed its OWN definition, not an ancestor's - matching how
    // sceneHierarchy already builds each InstanceNode from that same
    // instance directly. A prior bug backfilled meshIndex by a substring
    // match on the sanitized path string; since a shallow instance's path
    // is always a string prefix of every deeper descendant's path too,
    // the shallowest instance's own name silently overwrote every mesh
    // beneath it as recursion unwound.
    const builder = create();
    const leaf = builder.addComponentDefinition('Leaf', (def) =>
      def.addFace([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
    );
    const middle = builder.addComponentDefinition('Middle', (def) => {
      def.addFace([[0, 0, 10], [1, 0, 10], [1, 1, 10], [0, 1, 10]]);
      def.addInstance(leaf, { name: 'LeafInstance' });
    });
    const outer = builder.addComponentDefinition('Outer', (def) => {
      def.addFace([[0, 0, 20], [1, 0, 20], [1, 1, 20], [0, 1, 20]]);
      def.addInstance(middle, { name: 'MiddleInstance' });
    });
    builder.addInstance(outer, { name: 'OuterInstance' });

    const scene = buildScene(toBuffer(builder.toBytes()));
    const names = scene.surfacePrimitives!.map((p) => scene.meshIndex[p.geomName].name).sort();
    expect(names).toEqual(['LeafInstance', 'MiddleInstance', 'OuterInstance']);
    // the back copies of the unpainted faces carry the same name
    expect(new Set(Object.values(scene.meshIndex).map((m) => m.name))).toEqual(new Set(names));
  });
});

describe('Instance rotation', () => {
  it('rejects passing both matrix3x3 and rotation', () => {
    const builder = create();
    const post = builder.addComponentDefinition('Post', (def) => def.addFace(SQUARE));
    expect(() =>
      builder.addInstance(post, {
        matrix3x3: [1, 0, 0, 0, 1, 0, 0, 0, 1],
        rotation: { axis: [0, 0, 1], angleRadians: 1 },
      })
    ).toThrow(/at most one/);
  });

  it('a zero-vector rotation axis throws', () => {
    const builder = create();
    const post = builder.addComponentDefinition('Post', (def) => def.addFace(SQUARE));
    expect(() => builder.addInstance(post, { rotation: { axis: [0, 0, 0], angleRadians: 1 } })).toThrow(/zero vector/);
  });
});

describe('Layers', () => {
  it('registers a layer and applies it to a face', () => {
    const builder = create();
    const roof = builder.addLayer('Roof', { color: [10, 20, 30], hidden: true });
    builder.addFace(SQUARE, { layer: roof });
    const model = parseSkp(toBuffer(builder.toBytes()));
    const layer = model.layers.find((l) => l.name === 'Roof')!;
    expect(layer.color).toEqual({ r: 10, g: 20, b: 30 });
    expect(layer.hidden).toBe(true);
  });

  it('re-registering the same layer name returns the same handle', () => {
    const builder = create();
    const a = builder.addLayer('Roof');
    const b = builder.addLayer('Roof', { hidden: true }); // ignored - already registered
    expect(a).toBe(b);
  });

  it('addLayer after addFace throws', () => {
    const builder = create();
    builder.addFace(SQUARE);
    expect(() => builder.addLayer('TooLate')).toThrow(/before any addFace/);
  });

  it('many layers self-parse with distinct names', () => {
    const builder = create();
    const layers = [];
    // Start at 1, not 0 - "Layer0" would collide with the scaffold's own
    // pre-existing default layer name; the reader's public model keys
    // layers by name, so two same-named layers would collapse into one
    // entry there even though the writer legitimately produced two
    // distinct records (real SketchUp allows duplicate layer names too).
    for (let i = 1; i <= 25; i++) layers.push(builder.addLayer(`Layer${i}`));
    builder.addFace(SQUARE, { layer: layers[10] });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.layers.length).toBe(25 + 1); // + the scaffold's own Layer0
  });
});

describe('Kitchen sink', () => {
  it('materials + layers + definitions + groups + curves + attributes all together', () => {
    const builder = create();
    const red = builder.addMaterial('Red', [255, 0, 0]);
    const roof = builder.addLayer('Roof');
    const chair = builder.addComponentDefinition('Chair', (def) => {
      def.addFace(SQUARE, { material: red });
      def.addCircle([50, 50, 0], [0, 0, 1], 10, { numSegments: 12 });
    });
    // Groups/definitions must all be declared before any root-level
    // addFace/addInstance call - they splice into the file earlier, so
    // their own slot numbering depends on nothing after them having
    // started yet (see SkpBuilder.addGroup's docs). addGroup here, then
    // addInstance/addFace after both are done.
    builder.addGroup((g) => g.addFace(SQUARE), { translation: [300, 0, 0] });
    builder.addInstance(chair, { translation: [0, 0, 0], layer: roof });
    builder.addFace(SQUARE, { material: red, layer: roof, attributes: { note: 'root face' } });
    builder.addArc([500, 0, 0], [0, 0, 1], 30, 0, Math.PI);
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.materials.length).toBe(1);
    expect(model.layers.length).toBe(1 + 1); // Roof + scaffold Layer0
    expect(model.definitions.size).toBe(2); // Chair + the group's own backing definition
    expect(model.root.instances.length).toBe(2); // the group + the chair instance
    expect(model.root.faces.length).toBe(1); // the root-level face
    expect(model.root.edges.length).toBeGreaterThan(0);
  });
});

describe('Slot-boundary encoding (0x7FFF)', () => {
  // Direct unit tests mirroring Python's TestSlotBoundaryEncoding - a slot
  // of exactly 0x7FFF is unrepresentable in the short 2-byte form no
  // matter which of the two short encodings would otherwise apply, since
  // it collides with a reserved marker value either way.
  const { ArchiveWriter, shiftRef } = _internal;
  // ArchiveWriter.bytes is a GrowableBytes (typed array); compare its contents.
  const bytesOf = (w: InstanceType<typeof ArchiveWriter>) => Array.from(w.bytes.view());

  it('a backref below the boundary uses the short form', () => {
    const w = new ArchiveWriter(1, {});
    w.writeBackref(0x7ffe);
    expect(bytesOf(w)).toEqual([0xfe, 0x7f]);
  });

  it('a backref at the boundary uses the escape form, not the collision bytes', () => {
    const w = new ArchiveWriter(1, {});
    w.writeBackref(0x7fff);
    expect(bytesOf(w)).toEqual([0xff, 0x7f, 0xff, 0x7f, 0x00, 0x00]);
    expect(bytesOf(w)).not.toEqual([0xff, 0x7f]);
  });

  it('newOfKnownClass below the boundary uses the short class-ref form', () => {
    const w = new ArchiveWriter(1, { Foo: 0x7ffe });
    w.newOfKnownClass('Foo');
    expect(bytesOf(w)).toEqual([0xfe, 0xff]); // 0x8000 | 0x7FFE = 0xFFFE
  });

  it('newOfKnownClass at the boundary uses the escape form, never 0xFFFF', () => {
    const w = new ArchiveWriter(1, { Foo: 0x7fff });
    w.newOfKnownClass('Foo');
    const b = bytesOf(w);
    expect(b.slice(0, 2)).toEqual([0xff, 0x7f]);
    const tag = b[0] | (b[1] << 8);
    expect(tag).not.toBe(0xffff);
    const val = b[2] | (b[3] << 8) | (b[4] << 16) | (b[5] << 24);
    expect(val >>> 0).toBe((0x80000000 | 0x7fff) >>> 0);
  });

  it('shiftRef below the boundary stays short and reports no growth', () => {
    const buf = [100, 0];
    const grown = shiftRef(buf, 0, 0x7ffe - 100);
    expect(grown).toBe(0);
    expect(buf).toEqual([0xfe, 0x7f]);
  });

  it('shiftRef crossing the boundary widens and reports growth, preserving trailing bytes', () => {
    const buf = [100, 0, 0xaa, 0xbb];
    const grown = shiftRef(buf, 0, 0x7fff);
    expect(grown).toBe(4);
    expect(buf.length).toBe(8);
    const tag = buf[0] | (buf[1] << 8);
    const val = (buf[2] | (buf[3] << 8) | (buf[4] << 16) | (buf[5] << 24)) >>> 0;
    expect(tag).toBe(0x7fff);
    expect(val).toBe(100 + 0x7fff);
    expect(buf.slice(6, 8)).toEqual([0xaa, 0xbb]);
  });

  it('shiftRef preserves the class-ref tag bit when widening', () => {
    const tagged = 0x8000 | 50;
    const buf = [tagged & 0xff, (tagged >> 8) & 0xff];
    shiftRef(buf, 0, 0x7fff);
    const val = (buf[2] | (buf[3] << 8) | (buf[4] << 16) | (buf[5] << 24)) >>> 0;
    expect(val).toBe((0x80000000 | (50 + 0x7fff)) >>> 0);
  });
});

describe('Large model slot boundary (real-scale)', () => {
  // Mirrors Python's TestLargeModelSlotBoundary: enough unique
  // (non-shared-vertex) triangles to push the file's total archive-slot
  // count past 32,767 - the exact condition that corrupted large
  // flattened-geometry exports before the 0x7FFF fix. This is the
  // realistic end-to-end regression test; the unit tests above pin down
  // the exact byte-level mechanism.
  it('round-trips through the reader with the exact face count after crossing 0x7FFF slots', () => {
    const n = 5000;
    const builder = create();
    for (let i = 0; i < n; i++) {
      const x = i * 10.0;
      builder.addFace([[x, 0, 0], [x + 1, 0, 0], [x, 1, 0]]);
    }
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.faces.length).toBe(n);
  }, 30000);
});

describe('Scaffold integrity', () => {
  it('the built blank document has the expected length and SHA-256', async () => {
    const { buildBlankV17, SCAFFOLD_SHA256 } = await import('../src/blank-document');
    const doc = buildBlankV17();
    expect(doc.data.length).toBe(6068);
    const crypto = await import('crypto');
    const hash = crypto.createHash('sha256').update(Buffer.from(doc.data)).digest('hex');
    expect(hash).toBe(SCAFFOLD_SHA256);
  });
});

describe('Persistent ids', () => {
  const COUNTER_POS = 1987;
  const readCounter = (data: Uint8Array): number =>
    (data[COUNTER_POS] | (data[COUNTER_POS + 1] << 8) | (data[COUNTER_POS + 2] << 16) | (data[COUNTER_POS + 3] << 24)) >>> 0;
  type Sections = {
    pidStart: number;
    materialWriter: { nextPid: number };
    layerWriter: { nextPid: number } | null;
    definitionWriterInstance: { nextPid: number } | null;
    geometryWriter: { nextPid: number } | null;
  };

  it('run in one sequence across materials, layers, definitions and root geometry', () => {
    const builder = create();
    const red = builder.addMaterial('Rojo', [255, 0, 0, 255]);
    const layer = builder.addLayer('Estructura');
    const a = builder.addComponentDefinition('A', (d) => {
      d.addFace(SQUARE, { material: red, layer });
      d.addFace(SQUARE.map(([x, y, z]): Point3 => [x + 300, y, z]));
    });
    const b = builder.addComponentDefinition('B', (d) => {
      d.addFace(SQUARE.map(([x, y, z]): Point3 => [x, y, z + 50]));
    });
    builder.addInstance(a);
    builder.addInstance(b, { translation: [0, 0, 100] });
    const data = builder.toBytes();

    const s = builder as unknown as Sections;
    const starts = [
      s.pidStart,
      s.materialWriter.nextPid,
      s.layerWriter!.nextPid,
      s.definitionWriterInstance!.nextPid,
      s.geometryWriter!.nextPid,
    ];
    expect(s.pidStart).toBe(6);
    expect(starts).toEqual([...starts].sort((x, y) => x - y));
    expect(starts[0]).toBeLessThan(starts[starts.length - 1]);
    // the counter is the next free pid after all sections, and far more than materials + layers
    expect(readCounter(data)).toBe(s.geometryWriter!.nextPid);
    expect(readCounter(data)).toBeGreaterThan(s.pidStart + 2);
    // All six writers pin the same number for this model.
    expect(readCounter(data)).toBe(40);
  });

  it('a file with groups but no materials or layers still raises the header counter', () => {
    // The blank document's counter starts at 6; a file of two groups allocates ids 6..27
    // (nextPid === 28).
    const builder = create();
    builder.addGroup((d) => d.addFace(SQUARE), { name: 'one' });
    builder.addGroup((d) => d.addFace(SQUARE.map(([x, y, z]): Point3 => [x + 60, y, z])), { name: 'two' });
    const data = builder.toBytes();
    const s = builder as unknown as Sections;
    expect(readCounter(data)).toBeGreaterThan(6);
    expect(readCounter(data)).toBe(28);
    expect(readCounter(data)).toBe(s.geometryWriter!.nextPid);
    expect(s.definitionWriterInstance!.nextPid).toBeGreaterThan(s.pidStart);
    expect(s.geometryWriter!.nextPid).toBeGreaterThan(s.definitionWriterInstance!.nextPid);
  });

  it('opaque textured material writes alpha 255 and stays non-colorized', () => {
    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2, 3]);
    const builder = create();
    const tex = builder.addTextureMaterial('Brick', png, 'tex.png');
    builder.addFace(SQUARE, { material: tex });
    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.materials.length).toBe(1);
    expect(model.materials[0].color).toEqual({ r: 255, g: 255, b: 255, a: 255 });
    expect(model.materials[0].colorized).toBe(false);
  });
});

describe('Long and malformed UTF-16 attribute strings', () => {
  it('attribute strings cross MFC length boundaries', () => {
    for (const length of [254, 255, 256, 65533, 65534, 65535, 65536]) {
      const builder = create();
      const def = builder.addComponentDefinition('TextCarrier', (d) => {
        d.addFace([
          [0, 0, 0],
          [1, 0, 0],
          [0, 1, 0],
        ]);
      });
      const ascii = 'x'.repeat(length);
      const unicode = 'x'.repeat(length - 2) + '\u{1F600}';
      builder.addInstance(def, {
        attributes: { ascii, unicode },
        attributeDictName: 'dynamic_attributes',
      });
      const model = parseSkp(toBuffer(builder.toBytes()));
      expect(model.root.instances.length).toBe(1);
      expect(model.root.instances[0].properties.ascii).toBe(ascii);
      expect(model.root.instances[0].properties.unicode).toBe(unicode);
    }
  });

  it('malformed UTF-16 attribute strings use replacement characters', () => {
    const builder = create();
    const def = builder.addComponentDefinition('TextCarrier', (d) => {
      d.addFace([
        [0, 0, 0],
        [1, 0, 0],
        [0, 1, 0],
      ]);
    });
    builder.addInstance(def, {
      attributes: { damaged: 'WXYZQ', intact: 'still readable' },
      attributeDictName: 'dynamic_attributes',
    });

    const bytes = new Uint8Array(builder.toBytes());
    const original = [0x57, 0, 0x58, 0, 0x59, 0, 0x5a, 0, 0x51, 0];
    const malformed = [0x00, 0xdc, 0x00, 0xd8, 0x59, 0, 0x3d, 0xd8, 0x00, 0xde];
    let start = -1;
    for (let i = 0; i + original.length <= bytes.length; i++) {
      if (original.every((b, j) => bytes[i + j] === b)) {
        start = i;
        break;
      }
    }
    expect(start).toBeGreaterThanOrEqual(0);
    bytes.set(malformed, start);

    const parsed = parseSkp(toBuffer(bytes));
    expect(parsed.root.instances.length).toBe(1);
    expect(parsed.root.instances[0].properties.damaged).toBe('\uFFFD\uFFFDY\u{1F600}');
    expect(parsed.root.instances[0].properties.intact).toBe('still readable');

    // A trailing high surrogate cannot read into the next archive field.
    bytes[start + 9] = 0xd8;
    const trailing = parseSkp(toBuffer(bytes));
    expect(trailing.root.instances.length).toBe(1);
    expect(trailing.root.instances[0].properties.damaged).toBe('\uFFFD\uFFFDY\uFFFD\uFFFD');
  });
});

describe('DocumentOptions, 64-bit pid counter & degenerate fan handling (#477)', () => {
  function nativeOption(raw: Uint8Array, name: string): number {
    const key: number[] = [0xff, 0xfe, 0xff, name.length];
    for (let i = 0; i < name.length; i++) key.push(name.charCodeAt(i), 0);
    let found = -1;
    for (let i = 0; i <= raw.length - key.length; i++) {
      let ok = true;
      for (let j = 0; j < key.length; j++) {
        if (raw[i + j] !== key[j]) {
          ok = false;
          break;
        }
      }
      if (ok) {
        found = i;
        break;
      }
    }
    expect(found).toBeGreaterThanOrEqual(0);
    const pos = found + key.length;
    expect(raw[pos]).toBe(4);
    return new DataView(raw.buffer, raw.byteOffset, raw.byteLength).getUint32(pos + 1, true);
  }

  it('patches units, rendering options, and style tables without scaling geometry', () => {
    const styleSig = [0xa0, 0x0f, 0, 0, 1, 0, 0, 0, 4, 0, 0, 0, 0x12, 0x34, 0x56, 0xff];
    for (let unit = 0; unit <= 5; unit++) {
      const builder = create();
      builder.setDocumentOptions({
        lengthUnit: unit,
        lengthPrecision: 2,
        styleItems: { 4000: 0xff563412, 1006: 0, 1007: 5 },
      });
      builder.addFace([[0, 0, 0], [2, 0, 0], [0, 3, 0]]);
      const raw = builder.toBytes();
      expect(nativeOption(raw, 'LengthUnit')).toBe(unit);
      expect(nativeOption(raw, 'LengthFormat')).toBe(0);
      expect(nativeOption(raw, 'LengthPrecision')).toBe(2);
      expect(nativeOption(raw, 'AreaUnit')).toBe(unit);
      expect(nativeOption(raw, 'VolumeUnit')).toBe(unit);
      const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
      expect(dv.getUint32(3177, true)).toBe(0xff563412);
      expect(raw[3206]).toBe(0);
      expect(dv.getUint32(3207, true)).toBe(5);

      let matches = 0;
      for (let i = 0; i <= raw.length - styleSig.length; i++) {
        let ok = true;
        for (let j = 0; j < styleSig.length; j++) {
          if (raw[i + j] !== styleSig[j]) {
            ok = false;
            break;
          }
        }
        if (ok) matches++;
      }
      expect(matches).toBe(2);

      const model = parseSkp(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength) as ArrayBuffer);
      expect(model.root.vertices.some((v) => v.x === 2 && v.y === 0 && v.z === 0)).toBe(true);
    }
  });

  it('rejects invalid document options, skips collinear fan wedges, and writes 64-bit pids', () => {
    const invalid = create();
    expect(() => invalid.setDocumentOptions({ lengthUnit: 6 })).toThrow(SkpWriteError);
    expect(() => invalid.setDocumentOptions({ lengthPrecision: 7 })).toThrow(SkpWriteError);
    expect(() => invalid.setDocumentOptions({ styleItems: { 1000: Number.NaN } })).toThrow(SkpWriteError);

    const polygon: Point3[] = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [2, 2, 0], [0, 1, 1]];
    for (const nested of [false, true]) {
      const builder = create();
      if (nested) {
        const def = builder.addComponentDefinition('fan', (d) => {
          d.addFace(polygon, { autoTriangulate: true });
        });
        builder.addInstance(def);
      } else {
        builder.addFace(polygon, { autoTriangulate: true });
      }
      builder.addFace([[10, 0, 0], [11, 0, 0], [10, 1, 0]]);
      const raw = builder.toBytes();
      const model = parseSkp(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength) as ArrayBuffer);
      let totalFaces = model.root.faces.length;
      for (const d of model.definitions.values()) totalFaces += d.faces.length;
      expect(totalFaces).toBe(3);
    }

    const b64 = create();
    (b64 as any).materialWriter.nextPid = 0x200000007;
    b64.addFace([[0, 0, 0], [1, 0, 0], [0, 1, 0]]);
    const raw64 = b64.toBytes();
    const dv64 = new DataView(raw64.buffer, raw64.byteOffset, raw64.byteLength);
    expect(dv64.getBigUint64(1987, true)).toBe(BigInt((b64 as any).geometryWriter.nextPid));
    expect(dv64.getBigUint64(1987, true)).toBeGreaterThan(0x200000000n);
  });
});

describe('Face UV + attributes and curves over existing edges', () => {
  it('writes CAttributeNamed dictionaries before CFaceTextureCoords on faces with both', () => {
    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2, 3]);
    const builder = create();
    const tex = builder.addTextureMaterial('Brick', png, 'tex.png');
    builder.addFace(SQUARE, {
      material: tex,
      frontUv: [
        [[0, 0, 0], [0, 0]],
        [[50, 0, 0], [1, 0]],
        [[0, 50, 0], [0, 1]],
      ],
      attributeDicts: [
        ['attributes', { d: 1 }],
        ['second', { k: 'v' }],
      ],
    });
    const bytes = builder.toBytes();
    const walked = walk(bytes);
    const faceRec = walked.root.find(([, name]) => name === 'CFace')![2];
    const children = faceRec.attrs.children as [string, { name?: string }][];
    expect(children.map(([cls]) => cls)).toEqual(['CAttributeNamed', 'CAttributeNamed', 'CFaceTextureCoords']);
    expect(children.slice(0, 2).map(([, v]) => v.name)).toEqual(['attributes', 'second']);
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.faces[0].uvTransform).not.toBeNull();
  });

  it('leaves existing and self-retracing edges out of new polyline, arc, and circle curves', () => {
    const sq: Point3[] = [[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]];

    const b1 = create();
    b1.addFace(sq);
    b1.addPolyline(sq, { closed: true });
    const w1 = walk(b1.toBytes());
    const edges1 = w1.root.filter(([, n]) => n === 'CEdge').map(([, , v]) => v);
    expect(edges1).toHaveLength(4);
    expect(edges1.every((e) => e.curve === null)).toBe(true);

    const b2 = create();
    b2.addFace(sq);
    b2.addPolyline([[20, -10, 0], [20, 0, 0], [10, 0, 0], [10, 10, 0], [20, 10, 0], [20, 20, 0]]);
    b2.addPolyline([[0, 30, 0], [10, 30, 0], [0, 30, 0], [10, 30, 0]]);
    const w2 = walk(b2.toBytes());
    const edges2 = w2.root.filter(([, n]) => n === 'CEdge').map(([, , v]) => v);
    expect(edges2).toHaveLength(9);
    const curveIds = edges2.map((e) => e.curve).filter((c): c is number => c !== null);
    expect(curveIds).toHaveLength(4);
    expect(new Set(curveIds).size).toBe(2);

    const b3 = create();
    b3.addCircle([0, 0, 0], [0, 0, 1], 10, { numSegments: 8 });
    b3.addCircle([0, 0, 0], [0, 0, 1], 10, { numSegments: 8 });
    const w3 = walk(b3.toBytes());
    const edges3 = w3.root.filter(([, n]) => n === 'CEdge').map(([, , v]) => v);
    expect(edges3).toHaveLength(8);
    expect(new Set(edges3.map((e) => e.curve)).size).toBe(1);
  });

  it('scales frontUv/backUv pins by applied texture size across faces, circles, edit, and codegen', () => {
    expect(faceUvBasis([9.9e-4, 0, 1])).toEqual({ xr: [1, 0, 0], yr: [0, 1, 0] });
    expect(faceUvBasis([0, 0, -1])).toEqual({ xr: [-1, 0, 0], yr: [0, 1, 0] });
    expect(faceUvBasis([3e-4, 0, -1])).toEqual({ xr: [-1, 0, 0], yr: [0, 1, 0] });
    expect(faceUvBasis([2e-3, 0, 0.999998]).xr[1]).toBeCloseTo(1, 5);

    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 1, 2, 3]);
    const quad: Point3[] = [[50, 0, 0], [50, 40, 0], [0, 40, 0], [0, 0, 0]];
    const fPins: [Point3, [number, number]][] = [
      [[0, 0, 0], [0.0, 0.0]],
      [[50, 0, 0], [2.5, 0.0]],
      [[0, 40, 0], [0.0, 1.0]],
    ];
    const bPins: [Point3, [number, number]][] = [
      [[0, 0, 0], [0.25, 0.5]],
      [[50, 0, 0], [2.75, 0.5]],
      [[0, 40, 0], [0.25, 2.5]],
    ];
    const cfPins: [Point3, [number, number]][] = [
      [[100, 20, 0], [0.0, 0.0]],
      [[140, 20, 0], [2.0, 0.0]],
      [[120, 40, 0], [0.0, 1.0]],
    ];
    const cbPins: [Point3, [number, number]][] = [
      [[100, 20, 0], [0.5, 0.25]],
      [[140, 20, 0], [2.5, 0.25]],
      [[120, 40, 0], [0.5, 1.25]],
    ];

    const b = create();
    const frontTex = b.addTextureMaterial('FrontTex', png, 'tex.png', 20, 10);
    const backTex = b.addTextureMaterial('BackTex', png, 'tex.png', 8, 4);
    const panel = b.addComponentDefinition('Panel', (def) => {
      def.addFace(quad, { material: frontTex, backMaterial: backTex, frontUv: fPins, backUv: bPins });
      def.addCircle([120, 20, 0], [0, 0, 1], 20, {
        numSegments: 8, material: frontTex, backMaterial: backTex, frontUv: cfPins, backUv: cbPins,
      });
    });
    b.addInstance(panel, { translation: [0, 100, 0] });
    b.addFace(quad, { material: frontTex, backMaterial: backTex, frontUv: fPins, backUv: bPins });
    b.addCircle([120, 20, 0], [0, 0, 1], 20, {
      numSegments: 8, material: frontTex, backMaterial: backTex, frontUv: cfPins, backUv: cbPins,
    });

    const checkModel = (bytes: Uint8Array) => {
      const m = parseSkp(toBuffer(bytes));
      const fm = m.materials.find((x) => x.name === 'FrontTex')!;
      const bm = m.materials.find((x) => x.name === 'BackTex')!;
      expect([fm.texture!.width, fm.texture!.height]).toEqual([10, 20]);
      expect([bm.texture!.width, bm.texture!.height]).toEqual([4, 8]);

      const defFaces = [...m.definitions.values()][0].faces;
      for (const faces of [defFaces, m.root.faces]) {
        expect(faces).toHaveLength(2);
        const { xr, yr } = faceUvBasis([0, 0, 1]);
        for (const [pt, [eu, ev]] of fPins) {
          const [u, v] = computeFaceUv(pt, xr, yr, faces[0].uvTransform, 10, 20);
          expect(u).toBeCloseTo(eu, 4);
          expect(v).toBeCloseTo(ev, 4);
        }
        for (const [pt, [eu, ev]] of bPins) {
          const [u, v] = computeFaceUv(pt, xr, yr, faces[0].uvTransformBack, 4, 8);
          expect(u).toBeCloseTo(eu, 4);
          expect(v).toBeCloseTo(ev, 4);
        }
        for (const [pt, [eu, ev]] of cfPins) {
          const [u, v] = computeFaceUv(pt, xr, yr, faces[1].uvTransform, 10, 20);
          expect(u).toBeCloseTo(eu, 4);
          expect(v).toBeCloseTo(ev, 4);
        }
        for (const [pt, [eu, ev]] of cbPins) {
          const [u, v] = computeFaceUv(pt, xr, yr, faces[1].uvTransformBack, 4, 8);
          expect(u).toBeCloseTo(eu, 4);
          expect(v).toBeCloseTo(ev, 4);
        }
      }
    };

    const origBytes = b.toBytes();
    checkModel(origBytes);

    const { builder: edited } = openExisting(origBytes);
    checkModel(edited.toBytes());

    const code = toTypeScriptCode(parseSkp(toBuffer(origBytes)));
    const body = code.replace(/^import .*;\n/m, '').replace(/export function build/, 'function build');
    const regenBytes: Uint8Array = new Function('create', 'atob', `${body}\nreturn build();`)(create, atob);
    checkModel(regenBytes);
  });

  it('stores SketchUp floor average colour for PNG textures and leaves JPEG/TIFF white', () => {
    const fromHex = (hex: string) => Uint8Array.from(Buffer.from(hex, 'hex'));
    const pngFrac = fromHex(
      '89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73' +
        '0000001649444154789c63b863a3a1517187c1664bf0e7531a00273705e5b95b39c2' +
        '0000000049454e44ae426082'
    );
    const pngRgba = fromHex(
      '89504e470d0a1a0a0000000d494844520000000200000002080600000072b60d24' +
        '0000001849444154789c633c91a2f19f8181818191e1d70910cd00002f850418ec31f950' +
        '0000000049454e44ae426082'
    );
    const jpgTile = fromHex(
      'ffd8ffe000104a46494600010100000100010000ffdb004300020101010101020101010202020202040302020202' +
        '0504040304060506060605060606070908060709070606080b08090a0a0a0a0a06080b0c0b0a0c090a0a0affdb00' +
        '4301020202020202050303050a0706070a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a' +
        '0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0affc00011080008001003011100021101031101ffc4001f00000105' +
        '01010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d' +
        '01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a2526' +
        '2728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485' +
        '868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6' +
        'd7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f010003010101010101010101000000000000' +
        '0102030405060708090a0bffc400b511000201020404030407050404000102770001020311040521310612415107' +
        '61711322328108144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a4344' +
        '45464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798' +
        '999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9' +
        'eaf2f3f4f5f6f7f8f9faffda000c03010002110311003f00f27afe6b3fd483b0aff590ff009d73ffd9'
    );
    const tifSolid = fromHex(
      '49492a00080000000a00000104000100000002000000010104000100000002000000020103000300000086000000' +
        '03010300010000000100000006010300010000000200000011010400010000008c00000015010300010000000300' +
        '000016010400010000000200000017010400010000000c0000001c01030001000000010000000000000008000800' +
        '08003c8cd23c8cd23c8cd23c8cd2'
    );

    const b = create();
    const mFrac = b.addTextureMaterial('PngFrac', pngFrac, 'frac.png');
    const mRgba = b.addTextureMaterial('PngRgba', pngRgba, 'rgba.png');
    const mJpg = b.addTextureMaterial('JpgTile', jpgTile, 'tile.jpg');
    const mTif = b.addTextureMaterial('TifSolid', tifSolid, 'solid.tif');
    [mFrac, mRgba, mJpg, mTif].forEach((m, idx) => {
      const x0 = idx * 20;
      b.addFace([[x0, 0, 0], [x0 + 10, 0, 0], [x0 + 10, 10, 0]], { material: m });
    });

    const raw = b.toBytes();
    const parsed = parseSkp(toBuffer(raw));
    const byName = Object.fromEntries(parsed.materials.map((m) => [m.name, m.color]));
    expect(byName).toEqual({
      PngFrac: { r: 140, g: 140, b: 95, a: 255 },
      PngRgba: { r: 100, g: 175, b: 120, a: 255 },
      JpgTile: { r: 255, g: 255, b: 255, a: 255 },
      TifSolid: { r: 255, g: 255, b: 255, a: 255 },
    });
    expect(Buffer.from(raw).includes(Buffer.from([100, 175, 120, 127, 0, 100, 175, 120, 255]))).toBe(true);
  });

  it('round-trips textured materials from in-memory bytes and rejects empty or unknown bytes', () => {
    const fromHex = (hex: string) => Uint8Array.from(Buffer.from(hex, 'hex'));
    const pngBytes = fromHex(
      '89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73' +
        '0000001649444154789c63b863a3a1517187c1664bf0e7531a00273705e5b95b39c2' +
        '0000000049454e44ae426082'
    );
    const jpgBytes = fromHex(
      'ffd8ffe000104a46494600010100000100010000ffdb004300020101010101020101010202020202040302020202' +
        '0504040304060506060605060606070908060709070606080b08090a0a0a0a0a06080b0c0b0a0c090a0a0affdb00' +
        '4301020202020202050303050a0706070a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a' +
        '0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0affc00011080008001003011100021101031101ffc4001f00000105' +
        '01010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d' +
        '01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a2526' +
        '2728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485' +
        '868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6' +
        'd7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f010003010101010101010101000000000000' +
        '0102030405060708090a0bffc400b511000201020404030407050404000102770001020311040521310612415107' +
        '61711322328108144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a4344' +
        '45464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798' +
        '999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9' +
        'eaf2f3f4f5f6f7f8f9faffda000c03010002110311003f00f27afe6b3fd483b0aff590ff009d73ffd9'
    );
    const tifBytes = fromHex(
      '49492a00080000000a00000104000100000002000000010104000100000002000000020103000300000086000000' +
        '03010300010000000100000006010300010000000200000011010400010000008c00000015010300010000000300' +
        '000016010400010000000200000017010400010000000c0000001c01030001000000010000000000000008000800' +
        '08003c8cd23c8cd23c8cd23c8cd2'
    );

    const b = create();
    expect(() => b.addTextureMaterialBytes('Empty', new Uint8Array(0))).toThrow(SkpWriteError);
    expect(() => b.addTextureMaterialBytes('Gif', Uint8Array.from([71, 73, 70, 56, 57, 97]))).toThrow(SkpWriteError);

    const brick = b.addTextureMaterialBytes('Brick', pngBytes, { appliedWidth: 24, appliedHeight: 12 });
    const tile = b.addTextureMaterialBytes('Tile', jpgBytes);
    const scan = b.addTextureMaterialBytes('Scan', tifBytes);
    expect(b.addTextureMaterialBytes('Brick', pngBytes)).toBe(brick);
    [brick, tile, scan].forEach((m, idx) => {
      const x0 = idx * 20;
      b.addFace([[x0, 0, 0], [x0 + 10, 0, 0], [x0 + 10, 10, 0]], { material: m });
    });

    const model = parseSkp(toBuffer(b.toBytes()));
    const byName = Object.fromEntries(model.materials.map((m) => [m.name, m]));
    expect(byName.Brick.texture?.filename).toBe('Brick.png');
    expect(byName.Brick.texture?.width).toBe(24);
    expect(byName.Brick.texture?.height).toBe(12);
    expect(Array.from(byName.Brick.texture?.data ?? [])).toEqual(Array.from(pngBytes));
    expect(byName.Tile.texture?.filename).toBe('Tile.jpg');
    expect(Array.from(byName.Tile.texture?.data ?? [])).toEqual(Array.from(jpgBytes));
    expect(byName.Scan.texture?.filename).toBe('Scan.tif');
    expect(Array.from(byName.Scan.texture?.data ?? [])).toEqual(Array.from(tifBytes));
  });

  it('round-trips dimension text overrides, polyline tags, and section plane options', () => {
    const b = create();
    const walls = b.addLayer('Walls');
    const cuts = b.addLayer('Cuts');
    const room = b.addComponentDefinition('Room', (def) => {
      def.addFace(SQUARE);
      def.addDimension([0, 0, 0], [10, 0, 0], [0, -5, 0], { text: 'Stud A' });
      def.addPolyline([[0, 0, 0], [5, 0, 0], [5, 5, 0]], { layer: walls });
      def.addSectionPlane([0, 0, 3], [0, 0, -1], { layer: cuts, hidden: true, locked: true });
    });
    b.addInstance(room);
    b.addFace([[0, 40, 0], [10, 40, 0], [10, 50, 0], [0, 50, 0]]);
    b.addDimension([0, 0, 0], [10, 0, 0], [0, -5, 0], { text: 'Wall A' });
    b.addDimension([0, 0, 0], [0, 10, 0], [-5, 0, 0], {});
    b.addPolyline([[0, 0, 0], [10, 0, 0], [10, 10, 0]], { layer: walls });
    b.addPolyline([[0, 20, 0], [10, 20, 0]]);
    b.addSectionPlane([0, 0, 5], [0, 0, 1], { layer: cuts, hidden: true, locked: true });
    b.addSectionPlane([0, 5, 0], [0, 1, 0]);

    expect(() => b.addPolyline([[0, 0, 0], [10, 0, 0]], { layer: 42 })).toThrow(SkpWriteError);
    expect(() => b.addSectionPlane([0, 0, 0], [0, 0, 1], { layer: 42 })).toThrow(SkpWriteError);

    const model = parseSkp(toBuffer(b.toBytes()));
    expect(model.root.dimensions.map((d) => d.text)).toEqual(['Wall A', '']);
    const onWalls = model.root.edges.filter((e) => e.layer === 'Walls').length;
    expect(onWalls).toBe(2);
    expect(model.root.sectionPlanes).toHaveLength(2);
    expect(model.root.sectionPlanes[0].layer).toBe('Cuts');
    expect(model.root.sectionPlanes[0].hidden).toBe(true);
    expect(model.root.sectionPlanes[1].hidden).toBe(false);
    expect(model.root.sectionPlanes[1].layer).toBe('');

    const roomDef = [...model.definitions.values()].find((d) => d.name === 'Room');
    expect(roomDef).toBeDefined();
    expect(roomDef!.dimensions.map((d) => d.text)).toEqual(['Stud A']);
    expect(roomDef!.edges.filter((e) => e.layer === 'Walls')).toHaveLength(2);
    expect(roomDef!.sectionPlanes).toHaveLength(1);
    expect(roomDef!.sectionPlanes[0].layer).toBe('Cuts');
    expect(roomDef!.sectionPlanes[0].hidden).toBe(true);
  });

  it('shares a single CSkFont record across component and root annotations', () => {
    const b = create();
    const room = b.addComponentDefinition('Room', (def) => {
      def.addFace(SQUARE);
      def.addDimension([0, 0, 0], [100, 0, 0], [0, -8, 0], { text: 'Stud A' });
      def.addText('In definition', [0, 0, 0]);
    });
    b.addInstance(room);
    b.addFace(SQUARE);
    b.addDimension([0, 0, 0], [100, 0, 0], [0, -12, 0], { text: 'Wall A' });
    b.addText('At root', [50, 50, 0]);

    const raw = b.toBytes();
    const verdanaUtf16 = Buffer.from('Verdana', 'utf16le');
    let verdanaCount = 0;
    for (let pos = 0; ; ) {
      const idx = Buffer.from(raw).indexOf(verdanaUtf16, pos);
      if (idx === -1) break;
      verdanaCount += 1;
      pos = idx + verdanaUtf16.length;
    }
    expect(verdanaCount).toBe(3);

    const model = parseSkp(toBuffer(raw));
    const roomDef = [...model.definitions.values()].find((d) => d.name === 'Room')!;
    expect(roomDef.dimensions.map((d) => d.text)).toEqual(['Stud A']);
    expect(roomDef.texts.map((t) => t.text)).toEqual(['In definition']);
    expect(model.root.dimensions.map((d) => d.text)).toEqual(['Wall A']);
    expect(model.root.texts.map((t) => t.text)).toEqual(['At root']);
  });
});
