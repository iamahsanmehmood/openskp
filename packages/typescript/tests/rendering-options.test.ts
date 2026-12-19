import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { create, createVff, parseSkp } from '../src/index';
import { buildBlankV17 } from '../src/blank-document';
import { classicRenderingOptions, vffRenderingOptions } from '../src/rendering-options';

describe('current model rendering options', () => {
  it.each(['v4', 'v5', 'v6', '2016', '2017', '2018', '2019', '2020', '2021'])(
    'reads the same custom face colour across record layouts (%s)', version => {
      const bytes = readFileSync(join(__dirname, 'fixtures', `face_colors_${version}.skp`));
      const model = parseSkp(bytes);
      expect(model.renderingOptions?.FaceFrontColor).toEqual([11, 122, 233, 255]);
      expect(model.renderingOptions?.RenderMode).toBe(2);
    },
  );

  it('reads the classic working settings, including colours, edge width and X-ray', () => {
    const b = create();
    b.setDocumentOptions({ styleItems: {
      2001: 1, 2004: 1, 1007: 5, 4000: 0xff332211, 7011: 1, 4004: 1, 4005: 54,
    } });
    b.addFace([[0, 0, 0], [1, 0, 0], [0, 1, 0]]);
    const model = parseSkp(b.toBytes());
    expect(model.renderingOptions).toMatchObject({
      RenderMode: 1, ModelTransparency: true, SilhouetteWidth: 5,
      BackgroundColor: [17, 34, 51, 255], DisplayColorByLayer: true,
      DrawGround: true, GroundTransparency: 54, SectionCutFilled: false,
    });
    expect(model.colorByTag).toBe(true);
    expect(model.sectionDisplay).toEqual({ planes: true, cuts: true });
  });

  it('distinguishes section planes from cuts in a classic record', () => {
    const doc = buildBlankV17();
    // SectionDisplay follows 156 bytes of settings after the entity preamble.
    doc.data[doc.renderingOptionsOffset + 156] = 2;
    expect(parseSkp(doc.data).sectionDisplay).toEqual({ planes: false, cuts: true });
  });

  it('reads the model rendering wrapper in a VFF file', () => {
    const b = createVff();
    b.addFace([[0, 0, 0], [1, 0, 0], [0, 1, 0]]);
    const model = parseSkp(b.toBytes());
    expect(model.renderingOptions).toMatchObject({
      RenderMode: 2, InactiveFade: 0.7, FaceFrontColor: [242, 242, 242, 255],
      DisplaySectionPlanes: true, DisplaySectionCuts: true,
    });
    expect(model.sectionDisplay).toEqual({ planes: true, cuts: true });
  });

  it('uses style colours only for unset VFF values', () => {
    const record = Uint8Array.of(
      0x57, 0x73, 4, 0, 0, 0, 0, 0, 0, 0,
      0x58, 0x73, 4, 0, 0, 0, 10, 20, 30, 255,
      0x75, 0x73, 4, 0, 0, 0, 1, 0, 0, 0,
    );
    const items = { 4000: { type: 4, value: '-16776961' }, 1014: { type: 4, value: '-1' } };
    expect(vffRenderingOptions(record, { items })).toEqual({
      BackgroundColor: [255, 0, 0, 255], ForegroundColor: [10, 20, 30, 255],
      DisplaySectionPlanes: true, DisplaySectionCuts: false,
    });
  });

  it('leaves missing or truncated settings unspecified', () => {
    expect(classicRenderingOptions(new Uint8Array(100), 0, 17)).toBeNull();
    expect(classicRenderingOptions(new Uint8Array(200), null, 17)).toBeNull();
    expect(vffRenderingOptions(Uint8Array.of(0x75, 0x73, 4, 0, 0, 0, 1))).toBeNull();
    expect(vffRenderingOptions(Uint8Array.of(
      0x3d, 0x73, 4, 0, 0, 0, 0, 0, 0, 0,
      0x75, 0x73, 4, 0, 0, 0, 2,
    ))).toEqual({ RenderMode: 0 });
  });
});
