import { performance } from 'perf_hooks';
import { describe, expect, it } from 'vitest';

import { create, createVff, parseSkp, SkpWriteError } from '../src/index.js';

function addOverlappingPolylines(builder: ReturnType<typeof create> | ReturnType<typeof createVff>): void {
  builder.addFace([
    [0, 0, 0],
    [10, 0, 0],
    [10, 10, 0],
    [0, 10, 0],
  ]);
  builder.addPolyline([
    [0, 0, 0],
    [10, 0, 0],
    [20, 0, 0],
    [30, 0, 0],
  ]);
  builder.addPolyline(
    [
      [0, 20, 0],
      [10, 20, 0],
      [10, 10, 0],
      [0, 10, 0],
    ],
    { closed: true }
  );
  builder.addPolyline([
    [1, 0, 0],
    [2, 0, 0],
    [3, 0, 0],
    [2, 0, 0],
    [4, 0, 0],
  ]);
}

describe('Polyline speed and edge reuse (VFF and Classic)', () => {
  it('preserves edge reuse, curve runs, and validation in VFF and Classic', () => {
    const vff = createVff({ guidSeed: 7, saveTime: 1700000000, definitionTime: 1700000000 });
    addOverlappingPolylines(vff);
    expect(() => vff.addPolyline([[5, 5, 0], [5, 5, 0]])).toThrow(SkpWriteError);
    const vffModel = parseSkp(vff.toBytes());
    expect(vffModel.root.edges.length).toBe(12);
    const vffCurves = new Set(
      vffModel.root.edges.map((e) => e.curveId).filter((id) => id !== null && id !== undefined)
    );
    expect(vffCurves.size).toBe(3);

    const classic = create();
    addOverlappingPolylines(classic);
    const classicModel = parseSkp(classic.toBytes());
    expect(classicModel.root.edges.length).toBe(12);
    const classicCurves = new Set(
      classicModel.root.edges.map((e) => e.curveId).filter((id) => id !== null && id !== undefined)
    );
    expect(classicCurves.size).toBe(3);
  });

  it('writes 6,000 polylines linearly in VFF and Classic', () => {
    const t0 = performance.now();
    const vff = createVff();
    for (let i = 0; i < 5000; i++) {
      vff.addPolyline([[i, 0, 0], [i, 1, 0]]);
    }
    for (let i = 0; i < 1000; i++) {
      vff.addPolyline([[i, 10, 0], [i, 11, 0], [i + 0.5, 11, 0]]);
    }
    const vffBytes = vff.toBytes();
    const vffSeconds = (performance.now() - t0) / 1000;
    expect(vffSeconds).toBeLessThan(10.0);
    expect(parseSkp(vffBytes).root.edges.length).toBe(7000);

    const t1 = performance.now();
    const classic = create();
    for (let i = 0; i < 5000; i++) {
      classic.addPolyline([[i, 0, 0], [i, 1, 0]]);
    }
    for (let i = 0; i < 1000; i++) {
      classic.addPolyline([[i, 10, 0], [i, 11, 0], [i + 0.5, 11, 0]]);
    }
    const classicBytes = classic.toBytes();
    const classicSeconds = (performance.now() - t1) / 1000;
    expect(classicSeconds).toBeLessThan(10.0);
    expect(parseSkp(classicBytes).root.edges.length).toBe(7000);
  });
});
