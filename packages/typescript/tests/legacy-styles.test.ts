import * as fs from 'fs';
import * as path from 'path';
import { describe, expect, it } from 'vitest';
import { parseSkp, SkpFile, SkpModel, Style } from '../src';

const FIXTURES = path.join(__dirname, 'fixtures');

function fixture(name: string): string {
  return path.join(FIXTURES, name);
}

function displayed(model: SkpModel): Style | undefined {
  return model.styles.find((s) => s.workingCopy);
}

describe('LegacyStyles', () => {
  it('reads Material Transparency of a classic file', () => {
    for (const year of ['2017', '2020']) {
      for (const on of [false, true]) {
        const name = `style_transparency_${on ? 'on' : 'off'}_${year}.skp`;
        const model = SkpFile.open(fixture(name)).parse();

        expect(model.styles.length, name).toBe(2);
        expect(model.styles[0].name, name).toBe('[Simple Style]');
        expect(model.styles[0].active, name).toBe(true);
        expect(model.styles[0].workingCopy, name).toBe(false);
        expect(model.styles[0].modified, name).toBe(false);
        expect(model.styles[1].active, name).toBe(false);
        expect(model.styles[1].workingCopy, name).toBe(true);

        const style = displayed(model);
        expect(style, name).toBeDefined();
        expect(style!.items[2005], name).toEqual({
          type: 1,
          value: on ? '1' : '0',
        });
      }
    }
  });

  it('spells option values like a style.xml', () => {
    const model = SkpFile.open(fixture('style_transparency_on_2020.skp')).parse();
    expect(model.styles.length).toBeGreaterThan(0);
    const style = model.styles[0];
    expect(style.description).toBe('[Default face colors. Blue sky and gray background color.]');
    expect(style.frontColor).toEqual([255, 255, 255]);
    expect(style.backColor).toEqual([162, 183, 198]);
    expect(style.items[1007]).toEqual({ type: 4, value: '2' });
    expect(style.items[2003].value).toBe('-3754078');
    expect(style.items[2008]).toEqual({ type: 7, value: '0.65' });
    expect(style.items[5001]).toBeUndefined();
  });

  it('agrees with the current format', () => {
    for (const on of [false, true]) {
      const name = on ? 'style_transparency_on_2021.skp' : 'style_transparency_off_2021.skp';
      const model = SkpFile.open(fixture(name)).parse();
      const style = displayed(model);
      expect(style).toBeDefined();
      expect(style!.items[2005]).toEqual({
        type: 1,
        value: on ? '1' : '0',
      });
    }
  });

  it('finds a style stored in a scene', () => {
    const model = SkpFile.open(fixture('gondola_v20.skp')).parse();
    expect(model.styles.length).toBe(2);
    expect(model.styles[0].name).toBe('[Architectural Design Style]');
    expect(model.styles[0].active).toBe(true);
    expect(model.styles[1].workingCopy).toBe(true);
    expect(model.styles[1].items[2005].value).toBe('1');
  });

  it('reads styles of older versions', () => {
    for (const name of [
      'nesting_v6.skp',
      'nesting_2013.skp',
      'capilla_quiroz_v17.skp',
      'zero_material_custom_layer_v18.skp',
      'legacy_v2019_synthetic.skp',
    ]) {
      const model = SkpFile.open(fixture(name)).parse();
      expect(model.styles.length, name).toBe(2);
      expect(model.styles[0].active, name).toBe(true);
      expect(model.styles[1].workingCopy, name).toBe(true);
      expect(model.styles[1].items[2005], name).toBeDefined();
    }
  });

  it('ignores style-like bytes outside a style object', () => {
    const orig = fs.readFileSync(fixture('style_transparency_off_2017.skp'));
    const emptyString = [0xff, 0xfe, 0xff, 0x00];
    const fake: number[] = new Array(16).fill(0x41);
    for (let i = 0; i < 3; i++) {
      fake.push(...emptyString);
      if (i === 0) fake.push(3, 0, 0, 0);
    }
    fake.push(8, 0, 0, 0);
    for (let id = 0; id < 8; id++) {
      fake.push(id, 0x10, 0, 0, 0, 0, 0, 0);
    }
    const combined = new Uint8Array(orig.length + fake.length);
    combined.set(orig, 0);
    combined.set(fake, orig.length);

    const model = parseSkp(combined.buffer);
    expect(model.styles.length).toBe(2);
    expect(model.styles[1].workingCopy).toBe(true);
    expect(model.styles[1].items[2005].value).toBe('0');
  });

  it('scans a tail of oversized string headers quickly', () => {
    const orig = fs.readFileSync(fixture('style_transparency_off_2017.skp'));
    const header = new Uint8Array([
      0x80, 0x00, 0x00, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41,
      0x41, 0x41, 0x41, 0x41, 0xff, 0xfe, 0xff, 0xff, 0xff, 0xff, 0x00, 0x00, 0x10, 0x00,
    ]);
    const combined = new Uint8Array(orig.length + header.length * 40000);
    combined.set(orig, 0);
    for (let i = 0; i < 40000; i++) {
      combined.set(header, orig.length + i * header.length);
    }

    const model = parseSkp(combined.buffer);
    expect(model.styles.length).toBe(2);
  });

  it('leaves styles empty without any', () => {
    const model = SkpFile.open(fixture('legacy_v5_synthetic.skp')).parse();
    expect(model.styles).toEqual([]);
  });
});
