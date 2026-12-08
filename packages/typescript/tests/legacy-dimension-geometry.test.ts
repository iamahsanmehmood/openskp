import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import { create, SkpWriteError, Point3 } from '../src/create';
import { parseSkp } from '../src/index';

const KA: Point3 = [1, 2, 3];
const KB: Point3 = [4, 6, 3];
const KC: Point3 = [11, 12, 13];
const KD: Point3 = [14, 16, 13];

const VERTEX_CLASS = new Uint8Array([0xff, 0xff, 0, 0, 7, 0, 0x43, 0x56, 0x65, 0x72, 0x74, 0x65, 0x78]);

function toBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

function u32(n: number): Uint8Array {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setUint32(0, n >>> 0, true);
  return b;
}

function f64s(vals: number[]): Uint8Array {
  const b = new Uint8Array(vals.length * 8);
  const dv = new DataView(b.buffer);
  vals.forEach((v, i) => dv.setFloat64(i * 8, v, true));
  return b;
}

function concat(...arrays: Uint8Array[]): Uint8Array {
  const total = arrays.reduce((acc, a) => acc + a.length, 0);
  const out = new Uint8Array(total);
  let pos = 0;
  for (const a of arrays) {
    out.set(a, pos);
    pos += a.length;
  }
  return out;
}

function ref(slot: number, large = false): Uint8Array {
  if (large) return concat(new Uint8Array([0xff, 0x7f]), u32(slot));
  return new Uint8Array([slot & 0xff, (slot >> 8) & 0xff]);
}

function pointBytes(p: Point3): Uint8Array {
  return f64s([p[0], p[1], p[2]]);
}

function connection(p: Point3): Uint8Array {
  return concat(u32(1), u32(4), pointBytes(p));
}

function locate(bytes: Uint8Array, needle: Uint8Array): number {
  outer: for (let i = 0; i + needle.length <= bytes.length; i++) {
    for (let j = 0; j < needle.length; j++) {
      if (bytes[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  throw new Error('dimension test record not found');
}

function fixture(): Uint8Array {
  const builder = create();
  builder.addDimension(KA, KB, -2);
  builder.addDimension(KC, KD, 3);
  builder.addConstructionPoint([101, 102, 103]);
  return builder.toBytes();
}

function fontSlot(bytes: Uint8Array): number {
  const at = locate(bytes, connection(KC)) - 7;
  return bytes[at] | (bytes[at + 1] << 8);
}

function vertex(p: Point3, tag: Uint8Array): Uint8Array {
  return concat(tag, new Uint8Array([0, 0, 0]), pointBytes(p));
}

function attach(bytes: Uint8Array, original: Point3, objectBytes: Uint8Array): Uint8Array {
  const at = locate(bytes, connection(original));
  const patched = new Uint8Array(bytes);
  patched[at] = 2;
  patched.fill(0, at + 8, at + 32);
  return concat(patched.subarray(0, at + 32), objectBytes, patched.subarray(at + 34));
}

function expectPoint(actual: [number, number, number] | null | undefined, expected: Point3): void {
  expect(actual).toBeDefined();
  expect(actual).not.toBeNull();
  for (let i = 0; i < 3; i++) {
    expect(actual![i]).toBeCloseTo(expected[i], 9);
  }
}

function expectTail(model: ReturnType<typeof parseSkp>): void {
  expect(model.root.constructionPoints).toHaveLength(1);
  expect(model.root.constructionPoints[0].position).toEqual([101, 102, 103]);
}

describe('legacy dimension geometry and vector offsets (#481)', () => {
  it('free endpoints and frame survive parsing', () => {
    const model = parseSkp(toBuffer(fixture()));
    expect(model.root.dimensions).toHaveLength(2);
    const first = model.root.dimensions[0];
    expectPoint(first.a, KA);
    expectPoint(first.b, KB);
    expect(first.offset).toBe(-2);
    expectPoint(first.planeX, [1, 0, 0]);
    expectPoint(first.normal, [0, 0, 1]);
    expect(first.offsetVector).toBeNull();
    expectPoint(model.root.dimensions[1].a, KC);
    expectPoint(model.root.dimensions[1].b, KD);
    expectTail(model);
  });

  it('inline vertices and later backrefs keep archive aligned', () => {
    for (const large of [false, true]) {
      let bytes = fixture();
      const font = fontSlot(bytes);
      bytes = attach(bytes, KD, ref(font + 3, large));
      bytes = attach(bytes, KC, ref(font + 2, large));
      bytes = attach(bytes, KB, vertex(KB, ref(((large ? 0x80000000 : 0x8000) | (font + 1)) >>> 0, large)));
      bytes = attach(bytes, KA, vertex(KA, VERTEX_CLASS));
      const model = parseSkp(toBuffer(bytes));
      expect(model.root.dimensions).toHaveLength(2);
      for (const dim of model.root.dimensions) {
        expectPoint(dim.a, KA);
        expectPoint(dim.b, KB);
      }
      expectTail(model);
    }
  });

  it('forward vertex references resolve after archive walk', () => {
    let bytes = fixture();
    const font = fontSlot(bytes);
    bytes = attach(bytes, KC, vertex(KC, ref(0x8000 | (font + 1))));
    bytes = attach(bytes, KB, vertex(KB, VERTEX_CLASS));
    bytes = attach(bytes, KA, ref(font + 4, true));
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.dimensions).toHaveLength(2);
    expectPoint(model.root.dimensions[0].a, KC);
    expectPoint(model.root.dimensions[0].b, KB);
    expectPoint(model.root.dimensions[1].a, KC);
    expectTail(model);
  });

  it('plane axes preserve signed offset with reversed endpoints', () => {
    for (const axis of [1, 2, 3]) {
      for (const reversed of [false, true]) {
        const builder = create();
        const p1 = reversed ? KB : KA;
        const p2 = reversed ? KA : KB;
        builder.addDimension(p1, p2, -2);
        const bytes = new Uint8Array(builder.toBytes());
        const at = locate(bytes, connection(p2)) + 32 + 2 + 10;
        const frame = concat(f64s([0, -1, 0, 1, 0, 0]), u32(axis));
        bytes.set(frame, at);
        const model = parseSkp(toBuffer(bytes));
        expect(model.root.dimensions).toHaveLength(1);
        const dim = model.root.dimensions[0];
        expectPoint(dim.normal, [0, -1, 0]);
        expectPoint(dim.planeX, [1, 0, 0]);
        if (axis === 1) expectPoint(dim.offsetVector, [0, 0, -2]);
        else if (axis === 2) expectPoint(dim.offsetVector, [2, 0, 0]);
        else expect(dim.offsetVector).toBeNull();
      }
    }
  });

  it('nested paths are consumed without publishing local coordinates', () => {
    const raw = fixture();
    const at = locate(raw, connection(KA)) + 32 + 2 + 2;
    const patched = new Uint8Array(raw);
    patched[at] = 1;
    const path = ref(1234, true);
    const bytes = concat(patched.subarray(0, at + 4), path, patched.subarray(at + 4));
    const model = parseSkp(toBuffer(bytes));
    expect(model.root.dimensions).toHaveLength(2);
    expect(model.root.dimensions[0].a).toBeNull();
    expectPoint(model.root.dimensions[0].b, KB);
    expectPoint(model.root.dimensions[1].a, KC);
    expectTail(model);
  });

  it('vector offsets survive root and nested round trips', () => {
    const samples: Array<{ a: Point3; b: Point3; offset: Point3; expected: Point3 }> = [
      { a: [1, 2, 3], b: [11, 2, 3], offset: [0, 0, 4], expected: [0, 0, 4] },
      { a: [11, 2, 3], b: [1, 2, 3], offset: [0, 0, -4], expected: [0, 0, -4] },
      { a: [1, 2, 3], b: [1, 2, 13], offset: [-4, 0, 0], expected: [-4, 0, 0] },
      { a: [1, 2, 3], b: [4, 6, 8], offset: [-4, 3, 0], expected: [-4, 3, 0] },
      { a: [1, 2, 3], b: [11, 2, 3], offset: [7, -4, 0], expected: [0, -4, 0] },
      { a: [1, 2, 3], b: [1, 2, 13], offset: [0, 0, 0], expected: [0, 0, 0] },
      { a: [1, 2, 3], b: [11, 2, 3], offset: [7, 0, 0], expected: [0, 0, 0] },
      { a: [1, 2, 3], b: [4, 6, 8], offset: [3, 4, 5], expected: [0, 0, 0] },
      { a: [1, 2, 3], b: [11, 2, 3], offset: [0, 0, 1e-12], expected: [0, 0, 1e-12] },
    ];
    const builder = create();
    const defn = builder.addComponentDefinition('Dimensions', (def) => {
      for (const sample of samples) def.addDimension(sample.a, sample.b, sample.offset);
    });
    builder.addInstance(defn);
    for (const sample of samples) builder.addDimension(sample.a, sample.b, sample.offset);

    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.dimensions).toHaveLength(samples.length);
    expect(model.definitions.size).toBe(1);
    const defDims = Array.from(model.definitions.values())[0].dimensions;
    expect(defDims).toHaveLength(samples.length);
    for (const dimensions of [model.root.dimensions, defDims]) {
      for (let i = 0; i < samples.length; i++) {
        expectPoint(dimensions[i].a, samples[i].a);
        expectPoint(dimensions[i].b, samples[i].b);
        expectPoint(dimensions[i].offsetVector, samples[i].expected);
      }
    }
  });

  it('invalid vector dimension does not corrupt following records', () => {
    const builder = create();
    for (const badVec of [[1, 2], [1, 2, 3, 4], []] as any[]) {
      expect(() => builder.addDimension(KA, KB, badVec)).toThrow(SkpWriteError);
      expect(() => builder.addDimension(badVec, KB, 5)).toThrow(SkpWriteError);
    }
    const tag = builder.addLayer('AfterRejected');
    const defn = builder.addComponentDefinition('Dimensions', (def) => {
      for (const bad of [Infinity, NaN]) {
        expect(() => def.addDimension(KA, KB, [bad, 0, 0])).toThrow(SkpWriteError);
        expect(() => builder.addDimension([bad, 0, 0], KB, [0, 0, 1])).toThrow(SkpWriteError);
      }
      expect(() => def.addDimension(KA, KB, [1, 2] as any)).toThrow(SkpWriteError);
      expect(() => def.addDimension(KA, KA, [0, 0, 1])).toThrow(SkpWriteError);
      def.addDimension(KA, KB, [0, 0, 2]);
    });
    builder.addInstance(defn, { layer: tag });
    for (const bad of [Infinity, NaN]) {
      expect(() => builder.addDimension([bad, 0, 0], KB, [0, 0, 1])).toThrow(SkpWriteError);
    }
    builder.addDimension(KA, KB, [0, 0, 3]);

    const model = parseSkp(toBuffer(builder.toBytes()));
    expect(model.root.dimensions).toHaveLength(1);
    expect(model.definitions.size).toBe(1);
    const defDims = Array.from(model.definitions.values())[0].dimensions;
    expect(defDims).toHaveLength(1);
    expectPoint(model.root.dimensions[0].offsetVector, [0, 0, 3]);
    expectPoint(defDims[0].offsetVector, [0, 0, 2]);
  });

  it('resolves component-attached dimension paths in owner coordinates (#840)', () => {
    const patchAttached = (
      bytes: Uint8Array,
      markerX: number,
      connKind: number,
      params: Point3,
      targetRef: Uint8Array,
      pathRefs: Uint8Array[]
    ): Uint8Array => {
      const needle = concat(connection([markerX, 0, 0]), new Uint8Array([0, 0, 0, 0]), u32(0), u32(0));
      const at = locate(bytes, needle);
      const repl = concat(
        u32(connKind),
        u32(4),
        pointBytes(params),
        targetRef,
        new Uint8Array([0, 0]),
        u32(pathRefs.length),
        ...pathRefs,
        u32(0)
      );
      return concat(bytes.subarray(0, at), repl, bytes.subarray(at + needle.length));
    };

    const builder = create();
    const dLeft = builder.addComponentDefinition('LeftPost', (d) => {
      d.addPolyline([
        [1, 2, 3],
        [11, 22, 33],
      ]);
    });
    const dRight = builder.addComponentDefinition('RightPost', (d) => {
      d.addPolyline([
        [2, 4, 6],
        [7, 9, 11],
      ]);
    });
    const dInner = builder.addComponentDefinition('InnerBlock', (d) => {
      d.addPolyline([
        [1, 1, 1],
        [5, 7, 9],
      ]);
    });
    const dOuter = builder.addComponentDefinition('OuterFrame', (d) => {
      d.addPolyline([
        [0, 0, 0],
        [20, 0, 0],
      ]);
      d.addInstance(dInner, {
        name: 'inner_inst',
        translation: [10, 20, 5],
        matrix3x3: [2, 0, 0, 0, 0, -1, 0, 1, 0],
      });
      d.addDimension([1001, 0, 0], [1002, 0, 0], 5, { text: 'outer_to_inner' });
      d.addDimension([1003, 0, 0], [1004, 0, 0], 5, { text: 'outer_own_to_inner' });
    });
    const dMir = builder.addComponentDefinition('MirrorPlate', (d) => {
      d.addFace([
        [1, 2, 3],
        [11, 2, 3],
        [11, 12, 3],
        [1, 12, 3],
      ]);
      d.addConstructionPoint([4, 5, 6]);
      d.addConstructionLine([1, 2, 3], { point2: [11, 2, 3] });
    });
    const c30 = Math.cos(Math.PI / 6);
    const s30 = Math.sin(Math.PI / 6);
    builder.addGroup(
      (g) => {
        g.addPolyline([
          [3, 4, 5],
          [13, 14, 15],
        ]);
      },
      {
        name: 'PanelGroup',
        translation: [20, -30, 10],
        matrix3x3: [c30, 0, s30, 0, 1, 0, -s30, 0, c30],
      }
    );

    builder.addInstance(dLeft, {
      name: 'left_inst',
      translation: [100, 200, 30],
      matrix3x3: [0, -1, 0, 1, 0, 0, 0, 0, 1],
    });
    builder.addInstance(dRight, {
      name: 'right_inst',
      translation: [300, -100, 40],
      matrix3x3: [-1, 0, 0, 0, -1, 0, 0, 0, 1],
    });
    const c45 = Math.cos(Math.PI / 4);
    const s45 = Math.sin(Math.PI / 4);
    builder.addInstance(dOuter, {
      name: 'outer_inst',
      translation: [-50, 40, 15],
      matrix3x3: [c45, -s45, 0, s45, c45, 0, 0, 0, 1],
    });
    builder.addInstance(dMir, {
      name: 'mirror_inst',
      translation: [50, -20, 5],
      matrix3x3: [-2, 0, 0, 0, 3, 0, 0, 0, 0.5],
    });
    builder.addInstance(dMir, {
      name: 'uscale_inst',
      translation: [10, 20, 30],
    });

    const specs: Array<[string, number, number]> = [
      ['root_component', 2001, 2002],
      ['root_nested_2lvl', 2003, 2004],
      ['root_group', 2005, 2006],
      ['root_mirrored_scaled', 2007, 2008],
      ['root_uniform_scale', 2009, 2010],
      ['root_two_components', 2011, 2012],
      ['root_mixed_free_comp', 2013, 2014],
      ['root_edge_mid_and_param', 2015, 2016],
      ['root_guide_and_face', 2017, 2018],
      ['root_bad_path', 2019, 2020],
    ];
    for (const [label, x1, x2] of specs) {
      builder.addDimension([x1, 0, 0], [x2, 0, 0], 5, { text: label });
    }
    builder.addConstructionPoint([101, 102, 103]);

    let bytes: Uint8Array = new Uint8Array(builder.toBytes());
    // Patch uscale_inst homogeneous uniform scale xf[12] = 2.5
    const xfAt = locate(bytes, f64s([10, 20, 30, 1]));
    bytes.set(f64s([2.5]), xfAt + 24);

    // Deterministic store-map slots from OpenSKP's classic writer
    const eLeft = 16;
    const vLeft1 = 18;
    const vLeft2 = 19;
    const vRight2 = 28;
    const vIn1 = 35;
    const vIn2 = 36;
    const vOut2 = 44;
    const instInner = 46;
    const vMir1 = 59;
    const vMir2 = 60;
    const vMir3 = 62;
    const faceMir = 67;
    const cpointMir = 76;
    const clineMir = 78;
    const vGrp1 = 85;
    const vGrp2 = 86;
    const instGrp = 90;
    const instLeft = 91;
    const instRight = 93;
    const instOuter = 95;
    const instMirror = 97;
    const instUscale = 99;

    bytes = patchAttached(bytes, 1001, 2, [0, 0, 0], ref(vIn1), [ref(instInner)]);
    bytes = patchAttached(bytes, 1002, 2, [0, 0, 0], ref(vIn2), [ref(instInner)]);
    bytes = patchAttached(bytes, 1003, 2, [0, 0, 0], ref(vOut2), []);
    bytes = patchAttached(bytes, 1004, 2, [0, 0, 0], ref(vIn2), [ref(instInner)]);

    bytes = patchAttached(bytes, 2001, 2, [0, 0, 0], ref(vLeft1), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2002, 2, [0, 0, 0], ref(vLeft2), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2003, 2, [0, 0, 0], ref(vIn1), [ref(instOuter), ref(instInner)]);
    bytes = patchAttached(bytes, 2004, 2, [0, 0, 0], ref(vIn2), [ref(instOuter), ref(instInner)]);
    bytes = patchAttached(bytes, 2005, 2, [0, 0, 0], ref(vGrp1), [ref(instGrp)]);
    bytes = patchAttached(bytes, 2006, 2, [0, 0, 0], ref(vGrp2), [ref(instGrp)]);
    bytes = patchAttached(bytes, 2007, 2, [0, 0, 0], ref(vMir1), [ref(instMirror)]);
    bytes = patchAttached(bytes, 2008, 2, [0, 0, 0], ref(vMir3), [ref(instMirror)]);
    bytes = patchAttached(bytes, 2009, 2, [0, 0, 0], ref(vMir1), [ref(instUscale)]);
    bytes = patchAttached(bytes, 2010, 2, [0, 0, 0], ref(vMir3), [ref(instUscale)]);
    bytes = patchAttached(bytes, 2011, 2, [0, 0, 0], ref(vLeft1), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2012, 2, [0, 0, 0], ref(vRight2), [ref(instRight)]);
    bytes = patchAttached(bytes, 2013, 1, [7, 8, 9], new Uint8Array([0, 0]), []);
    bytes = patchAttached(bytes, 2014, 2, [0, 0, 0], ref(vLeft2), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2015, 4, [0, 0, 0], ref(eLeft), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2016, 5, [0.25, 0, 0], ref(eLeft), [ref(instLeft)]);
    bytes = patchAttached(bytes, 2017, 3, [0, 0, 0], ref(cpointMir), [ref(instUscale)]);
    bytes = patchAttached(bytes, 2018, 7, [0.2, 0.7, 0], ref(faceMir), [ref(instUscale)]);
    bytes = patchAttached(bytes, 2019, 2, [0, 0, 0], ref(vMir2), [ref(9999, true)]);
    bytes = patchAttached(bytes, 2020, 6, [3, 0, 0], ref(clineMir), [ref(instUscale)]);

    const model = parseSkp(toBuffer(bytes));
    expectTail(model);
    const byText = new Map(model.root.dimensions.map((d) => [d.text, d]));

    expectPoint(byText.get('root_component')!.a, [98, 201, 33]);
    expectPoint(byText.get('root_component')!.b, [78, 211, 63]);

    const s2 = Math.SQRT2 / 2;
    expectPoint(byText.get('root_nested_2lvl')!.a, [-50 - 7 * s2, 40 + 31 * s2, 21]);
    expectPoint(byText.get('root_nested_2lvl')!.b, [-50 + 9 * s2, 40 + 31 * s2, 27]);

    expectPoint(byText.get('root_group')!.a, [20 + 3 * c30 + 5 * s30, -26, 10 - 3 * s30 + 5 * c30]);
    expectPoint(byText.get('root_group')!.b, [20 + 13 * c30 + 15 * s30, -16, 10 - 13 * s30 + 15 * c30]);

    expectPoint(byText.get('root_mirrored_scaled')!.a, [48, -14, 6.5]);
    expectPoint(byText.get('root_mirrored_scaled')!.b, [28, 16, 6.5]);

    expectPoint(byText.get('root_uniform_scale')!.a, [27.5, 55, 82.5]);
    expectPoint(byText.get('root_uniform_scale')!.b, [52.5, 80, 82.5]);

    expectPoint(byText.get('root_two_components')!.a, [98, 201, 33]);
    expectPoint(byText.get('root_two_components')!.b, [293, -109, 51]);

    expectPoint(byText.get('root_mixed_free_comp')!.a, [7, 8, 9]);
    expectPoint(byText.get('root_mixed_free_comp')!.b, [78, 211, 63]);

    expectPoint(byText.get('root_edge_mid_and_param')!.a, [88, 206, 48]);
    expectPoint(byText.get('root_edge_mid_and_param')!.b, [93, 203.5, 40.5]);

    expectPoint(byText.get('root_guide_and_face')!.a, [35, 62.5, 90]);
    expectPoint(byText.get('root_guide_and_face')!.b, [32.5, 72.5, 82.5]);

    expect(byText.get('root_bad_path')!.a).toBeNull();
    expectPoint(byText.get('root_bad_path')!.b, [35, 55, 82.5]);

    const outerDef = Array.from(model.definitions.values()).find((d) => d.name === 'OuterFrame');
    expect(outerDef).toBeDefined();
    const outerByText = new Map(outerDef!.dimensions.map((d) => [d.text, d]));
    expectPoint(outerByText.get('outer_to_inner')!.a, [12, 19, 6]);
    expectPoint(outerByText.get('outer_to_inner')!.b, [20, 11, 12]);
    expectPoint(outerByText.get('outer_own_to_inner')!.a, [20, 0, 0]);
    expectPoint(outerByText.get('outer_own_to_inner')!.b, [20, 11, 12]);
  });

  it('resolves all 28 classic dimensions in capilla_quiroz_v17.skp (#840)', () => {
    const buf = fs.readFileSync(path.join(__dirname, 'fixtures', 'capilla_quiroz_v17.skp'));
    const model = parseSkp(toBuffer(new Uint8Array(buf)));
    expect(model.root.dimensions).toHaveLength(28);
    expect(model.root.dimensions.filter((d) => d.a == null || d.b == null)).toHaveLength(0);
    const expectedMid: Point3 = [-312.4080734876256, 19.749055477327147, 39.179562728371565];
    expectPoint(model.root.dimensions[12].b, expectedMid);
    expectPoint(model.root.dimensions[13].a, expectedMid);
  });
});
