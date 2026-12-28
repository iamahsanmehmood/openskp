import { describe, it, expect } from 'vitest';
import { parseSkp, create } from '../src/index';

// Regression test for #1006: the classic writer stored (0, radius, 0) as the
// arc's y axis for every arc, which is wrong unless the normal is +Z.
describe('classic writer arc y axis (#1006)', () => {
  it('stores normal x xAxis as the y axis for an arc outside the XY plane', () => {
    const w = create();
    w.addArc([0, 0, 0], [0, -1, 0], 10, 0, 1);
    const bytes = w.toBytes();
    const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;

    const model = parseSkp(buf);
    const arcs = [...model.root.arcs.values()];
    expect(arcs).toHaveLength(1);
    const arc = arcs[0];
    const n = arc.normal;
    const x = arc.xAxis;
    const y = arc.yAxis;

    const cross = [
      n[1] * x[2] - n[2] * x[1],
      n[2] * x[0] - n[0] * x[2],
      n[0] * x[1] - n[1] * x[0],
    ];
    for (let i = 0; i < 3; i++) expect(y[i]).toBeCloseTo(cross[i], 6);
    expect(Math.hypot(y[0], y[1], y[2])).toBeCloseTo(10, 6);
    expect(y[0] * n[0] + y[1] * n[1] + y[2] * n[2]).toBeCloseTo(0, 6);
  });
});
