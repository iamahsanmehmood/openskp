/**
 * The material painted on a text label or a dimension, which gives it its color in SketchUp.
 *
 * Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
 * 2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
 * the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
 * label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
 * SketchUp gives the label and the dimension that were not painted a material of their own,
 * named "*", with its default annotation color (63, 63, 63). No private content.
 */
import * as path from 'path';
import { describe, expect, it } from 'vitest';
import { create, parseSkp, SkpFile } from '../src';
import type { Material, SkpModel } from '../src';

const FIXTURES = path.join(__dirname, 'fixtures');

function fixture(name: string): string {
  return path.join(FIXTURES, name);
}

function material(model: SkpModel, id: number | null | undefined): Material | undefined {
  if (id === null || id === undefined) return undefined;
  return model.materials.find((candidate) => candidate.id === id);
}

describe('AnnotationMaterials', () => {
  it('reads the material of labels and dimensions in both formats', () => {
    for (const name of ['annotation_colors_2018.skp', 'annotation_colors_2027.skp']) {
      const model = SkpFile.open(fixture(name)).parse();
      const root = model.root;

      expect(root.texts.length, name).toBe(2);
      expect(root.texts[0].text, name).toBe('red label');
      const red = material(model, root.texts[0].materialId);
      expect(red, name).toBeDefined();
      expect(model.materialsById.get(root.texts[0].materialId!), name).toBe(red);
      expect(red!.name, name).toBe('Label Red');
      expect(red!.color, name).toEqual({ r: 218, g: 0, b: 0, a: 255 });
      expect(root.texts[1].text, name).toBe('plain label');
      const plain = material(model, root.texts[1].materialId);
      expect(plain, name).toBeDefined();
      expect(model.materialsById.get(root.texts[1].materialId!), name).toBe(plain);
      expect(plain!.name, name).toBe('*');
      expect(plain!.color, name).toEqual({ r: 63, g: 63, b: 63, a: 255 });

      expect(root.dimensions.length, name).toBe(2);
      const green = material(model, root.dimensions[0].materialId);
      expect(green, name).toBeDefined();
      expect(model.materialsById.get(root.dimensions[0].materialId!), name).toBe(green);
      expect(green!.name, name).toBe('Dimension Green');
      expect(green!.color, name).toEqual({ r: 14, g: 137, b: 30, a: 255 });
      const unpainted = material(model, root.dimensions[1].materialId);
      expect(unpainted, name).toBeDefined();
      expect(model.materialsById.get(root.dimensions[1].materialId!), name).toBe(unpainted);
      expect(unpainted!.name, name).toBe('*');
      expect(unpainted!.color, name).toEqual({ r: 63, g: 63, b: 63, a: 255 });

      if (model.dimensions.length > 0) {
        expect(model.dimensions.length, name).toBe(2);
        expect(model.dimensions[0].materialId, name).toBe(root.dimensions[0].materialId);
        expect(model.dimensions[1].materialId, name).toBe(root.dimensions[1].materialId);
      }
    }
  });

  it('leaves materialId unset when unpainted', () => {
    const builder = create();
    builder.addText('Note', [0, 0, 0], [5, 5, 0]);
    builder.addDimension([0, 0, 0], [10, 0, 0], [0, 3, 0]);
    const model = parseSkp(builder.toBytes());
    expect(model.root.texts.length).toBe(1);
    expect(model.root.texts[0].materialId).toBeNull();
    expect(model.root.dimensions.length).toBe(1);
    expect(model.root.dimensions[0].materialId).toBeNull();
  });
});
