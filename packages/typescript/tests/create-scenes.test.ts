import { describe, it, expect } from 'vitest';
import { create, createVff, parseSkp, SkpWriteError, type Point3 } from '../src/index';
import { buildBlankV17 } from '../src/blank-document';

const SQUARE: Point3[] = [
  [0, 0, 0],
  [100, 0, 0],
  [100, 100, 0],
  [0, 100, 0],
];

function twoLayerModel() {
  const b = create();
  const wood = b.addMaterial('Wood', [200, 160, 120]);
  const roof = b.addLayer('Roof');
  const plan = b.addLayer('Plan', { hidden: true });
  b.addGroup((g) => g.addFace(SQUARE, { material: wood }), { name: 'Roof', layer: roof });
  b.addGroup(
    (g) => g.addFace(SQUARE.map(([x, y, z]) => [x + 300, y, z] as Point3), { material: wood }),
    { name: 'Plan', layer: plan }
  );
  return { b, roof, plan };
}

describe('classic writer addScene', () => {
  it('round-trips perspective, parallel, custom up, hidden layers, and selection', () => {
    const { b, roof, plan } = twoLayerModel();
    b.addScene('Roof', [-200, -400, 150], [50, 50, 0], { hiddenLayers: [plan] });
    b.addScene('Plan', [350, 50, 1000], [350, 50, 0], {
      perspective: false,
      orthoHeight: 150,
      hiddenLayers: [roof, plan, roof],
    });
    b.addScene('Both', [0, -500, 300], [150, 50, 0], [0, 0, 1], { fov: 50 });

    const model = parseSkp(b.toBytes());
    expect(model.pages.map((p) => p.name)).toEqual(['Roof', 'Plan', 'Both']);
    expect(model.pages.map((p) => p.selected)).toEqual([true, false, false]);

    const [roofScene, planScene, bothScene] = model.pages;
    expect(roofScene.eye).toEqual([-200, -400, 150]);
    expect(roofScene.target).toEqual([50, 50, 0]);
    expect(roofScene.parallel).toBe(false);
    expect(roofScene.fov).toBeCloseTo(35.0, 9);
    expect(roofScene.hiddenLayers).toEqual(['Plan']);
    expect(roofScene.up).not.toBeNull();
    const d = [50 - -200, 50 - -400, 0 - 150];
    const dot = d[0] * roofScene.up![0] + d[1] * roofScene.up![1] + d[2] * roofScene.up![2];
    expect(Math.abs(dot)).toBeLessThan(1e-9);
    expect(roofScene.up![2]).toBeGreaterThan(0);

    expect(planScene.parallel).toBe(true);
    expect(planScene.orthoHeight).toBeCloseTo(150.0, 9);
    expect(planScene.up).toEqual([0, 1, 0]);
    expect(planScene.hiddenLayers).toEqual(['Roof', 'Plan']);

    expect(bothScene.parallel).toBe(false);
    expect(bothScene.fov).toBeCloseTo(50.0, 9);
    expect(bothScene.up).toEqual([0, 0, 1]);
    expect(bothScene.hiddenLayers).toEqual([]);
  });

  it('carries setDocumentOptions style items into scene rendering options', () => {
    const buildWith = (styleItems: Record<number, number>) => {
      const b = create();
      b.addFace(SQUARE);
      b.setDocumentOptions({ styleItems });
      b.addScene('One', [0, -50, 20], [5, 5, 0]);
      return b.toBytes();
    };
    const plain = buildWith({});
    const changed = buildWith({ 1006: 0, 1007: 5 });
    expect(Buffer.compare(Buffer.from(plain), Buffer.from(changed))).not.toBe(0);
    const m = parseSkp(changed);
    expect(m.pages.map((p) => p.name)).toEqual(['One']);
  });

  it('handles scene slots past the 0x7FFF 15-bit short reference boundary', () => {
    const { b, roof, plan } = twoLayerModel();
    for (let k = 0; k < 2400; k++) {
      const ox = 150 * (k % 60);
      const oy = 150 * Math.floor(k / 60);
      b.addFace(SQUARE.map(([x, y, z]) => [x + ox, y + oy, z - 50] as Point3));
    }
    b.addScene('A', [-200, -400, 150], [50, 50, 0], { hiddenLayers: [plan] });
    b.addScene('B', [0, -500, 300], [150, 50, 0], { hiddenLayers: [roof] });
    const model = parseSkp(b.toBytes());
    expect(model.pages.map((p) => [p.name, p.hiddenLayers])).toEqual([
      ['A', ['Plan']],
      ['B', ['Roof']],
    ]);
  });

  it('rejects bad scene names, duplicates, unknown layers, and invalid cameras', () => {
    const { b } = twoLayerModel();
    const red = create();
    const redMat = red.addMaterial('Red', [255, 0, 0]);
    red.addFace(SQUARE);

    expect(() => b.addScene('', [0, -100, 50], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('x'.repeat(255), [0, -100, 50], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('\u{1F3E0}'.repeat(128), [0, -100, 50], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('\ud800', [0, -100, 50], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [1, 2, 3], [1, 2, 3])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [1, 2, 3], [1, 2, 3], [0, 0, 1])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [Number.NaN, 0, 0], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], [0, 100, -50])).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], { fov: 0 })).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], { fov: 180 })).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], { orthoHeight: 0 })).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], { hiddenLayers: [9999] })).toThrow(SkpWriteError);
    expect(() => b.addScene('S', [0, -100, 50], [0, 0, 0], { hiddenLayers: [0] })).toThrow(SkpWriteError);
    expect(() => red.addScene('BadMat', [0, -100, 50], [0, 0, 0], { hiddenLayers: [redMat] })).toThrow(
      SkpWriteError
    );

    b.addScene('Dup', [0, -100, 50], [0, 0, 0]);
    expect(() => b.addScene('Dup', [0, -200, 50], [0, 0, 0])).toThrow(SkpWriteError);
  });
});

describe('classic writer setCamera', () => {
  it('round-trips a perspective and a parallel start view', () => {
    const b = create();
    b.addFace(SQUARE);
    b.setCamera([120, -80, 60], [10, 20, 5], { fov: 45 });
    const perspective = parseSkp(b.toBytes()).camera!;
    expect(perspective.eye).toEqual([120, -80, 60]);
    expect(perspective.target).toEqual([10, 20, 5]);
    expect(perspective.parallel).toBe(false);
    expect(perspective.fov).toBeCloseTo(45, 9);

    b.setCamera([50, 50, 500], [50, 50, 0], [0, 1, 0], { perspective: false, orthoHeight: 240 });
    const parallel = parseSkp(b.toBytes()).camera!;
    expect(parallel.eye).toEqual([50, 50, 500]);
    expect(parallel.target).toEqual([50, 50, 0]);
    expect(parallel.up).toEqual([0, 1, 0]);
    expect(parallel.parallel).toBe(true);
    expect(parallel.orthoHeight).toBeCloseTo(240, 9);
  });

  it('has the same defaults as setCamera of createVff()', () => {
    const cameras = [create(), createVff()].map((b) => {
      b.addFace(SQUARE);
      b.setCamera([90, -120, 80], [10, 10, 0]);
      return parseSkp(b.toBytes()).camera!;
    });
    const [classic, vff] = cameras;
    expect(classic.eye).toEqual(vff.eye);
    expect(classic.target).toEqual(vff.target);
    for (let i = 0; i < 3; i++) expect(classic.up![i]).toBeCloseTo(vff.up![i], 9);
    expect(classic.parallel).toBe(vff.parallel);
    expect(classic.fov).toBeCloseTo(vff.fov!, 9);
  });

  it('leaves the scenes of the model as they are', () => {
    const build = (withCamera: boolean) => {
      const { b, roof, plan } = twoLayerModel();
      b.addScene('Roof', [-200, -400, 150], [50, 50, 0], { hiddenLayers: [plan] });
      b.addScene('Plan', [350, 50, 1000], [350, 50, 0], {
        perspective: false,
        orthoHeight: 150,
        hiddenLayers: [roof],
      });
      if (withCamera) b.setCamera([900, -900, 700], [150, 50, 0], { fov: 20 });
      return parseSkp(b.toBytes());
    };
    const model = build(true);
    expect(model.pages).toEqual(build(false).pages);
    expect(model.camera!.eye).toEqual([900, -900, 700]);
    expect(model.camera!.fov).toBeCloseTo(20, 9);
  });

  it('changes only the bytes of the camera record, and none without the call', () => {
    const doc = buildBlankV17();
    const build = (withCamera: boolean) => {
      const b = create();
      b.setGuid('00112233445566778899aabbccddeeff');
      b.addFace(SQUARE);
      if (withCamera) b.setCamera([120, -80, 60], [10, 20, 5]);
      return Buffer.from(b.toBytes());
    };
    const start = doc.cameraBodyOffset;
    const end = start + doc.cameraBodyLen;
    const plain = build(false);
    const changed = build(true);
    expect(plain.subarray(start, end).equals(Buffer.from(doc.data.subarray(start, end)))).toBe(true);
    expect(changed.length).toBe(plain.length);
    expect(changed.subarray(start, end).equals(plain.subarray(start, end))).toBe(false);
    expect(changed.subarray(0, start).equals(plain.subarray(0, start))).toBe(true);
    expect(changed.subarray(end).equals(plain.subarray(end))).toBe(true);
  });

  it('rejects invalid cameras and keeps the last valid one', () => {
    const b = create();
    b.addFace(SQUARE);
    b.setCamera([0, -100, 50], [0, 0, 0]);
    expect(() => b.setCamera([1, 2, 3], [1, 2, 3])).toThrow(SkpWriteError);
    expect(() => b.setCamera([Number.NaN, 0, 0], [0, 0, 0])).toThrow(SkpWriteError);
    expect(() => b.setCamera([0, 0, 100], [0, 0, 0], [0, 0, 1])).toThrow(SkpWriteError);
    expect(() => b.setCamera([0, -100, 50], [0, 0, 0], { fov: 180 })).toThrow(SkpWriteError);
    expect(() => b.setCamera([0, -100, 50], [0, 0, 0], { orthoHeight: 0 })).toThrow(SkpWriteError);
    expect(parseSkp(b.toBytes()).camera!.eye).toEqual([0, -100, 50]);
  });
});
