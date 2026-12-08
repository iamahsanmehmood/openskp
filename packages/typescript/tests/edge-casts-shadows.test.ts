import * as path from 'path';
import { describe, expect, it } from 'vitest';
import { create, createVff, parseSkp, SkpFile } from '../src';

const FIXTURES = path.join(__dirname, 'fixtures');

function assertTwoCubeCastsShadows(filename: string): void {
  const model = SkpFile.open(path.join(FIXTURES, filename)).parse();
  const defs = Array.from(model.definitions.values());
  const qftDef = defs.find((d) => d.name === 'QFT_Quad_Cube');
  const softDef = defs.find((d) => d.name === 'SoftenSmooth_Cube');
  expect(qftDef, `${filename}: QFT_Quad_Cube`).toBeDefined();
  expect(softDef, `${filename}: SoftenSmooth_Cube`).toBeDefined();

  const qftEdges = qftDef!.edges;
  const softEdges = softDef!.edges;

  const qftDiags = qftEdges.filter((e) => e.soft && e.smooth && !e.castsShadows);
  const softDiags = softEdges.filter((e) => e.soft && e.smooth && e.castsShadows);

  expect(qftDiags.length).toBe(6);
  expect(softDiags.length).toBe(6);
  expect(softEdges.every((e) => e.castsShadows)).toBe(true);
}

describe('Edge.castsShadows (#835)', () => {
  it('reads castsShadows on VFF 2023 cube fixture', () => {
    assertTwoCubeCastsShadows('openskptestcube_1_2023.skp');
  });

  it('reads castsShadows on classic 2020 cube fixture', () => {
    assertTwoCubeCastsShadows('openskptestcube_1_2020.skp');
  });

  it('defaults castsShadows to true on SketchUp 3 (< V4) files', () => {
    const model = SkpFile.open(path.join(FIXTURES, 'legacy_v3_textured.skp')).parse();
    const allEdges = [
      ...model.root.edges,
      ...Array.from(model.definitions.values()).flatMap((d) => d.edges),
    ];
    expect(allEdges.length).toBeGreaterThan(0);
    expect(allEdges.every((e) => e.castsShadows)).toBe(true);
  });

  it('reads back castsShadows as true on classic and VFF writer output', () => {
    const classic = create();
    classic.addFace([
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ]);
    const classicModel = parseSkp(classic.toBytes());
    expect(classicModel.root.edges.length).toBe(4);
    expect(classicModel.root.edges.every((e) => e.castsShadows)).toBe(true);

    const vff = createVff();
    vff.addFace([
      [0, 0, 0],
      [10, 0, 0],
      [10, 10, 0],
      [0, 10, 0],
    ]);
    const vffModel = parseSkp(vff.toBytes());
    expect(vffModel.root.edges.length).toBe(4);
    expect(vffModel.root.edges.every((e) => e.castsShadows)).toBe(true);
  });
});
