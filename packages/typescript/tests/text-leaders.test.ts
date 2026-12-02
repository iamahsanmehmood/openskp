import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { describe, expect, it } from 'vitest';
import { create, openExisting, parseSkp, toTypeScriptCode } from '../src/index';

const FIXTURES = path.join(__dirname, 'fixtures');

function readFixture(name: string): ArrayBuffer {
  const buf = fs.readFileSync(path.join(FIXTURES, name));
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

describe('TextEntity.leader and writer leader storage', () => {
  for (const [fixtureName, isVff] of [
    ['sdk_text_leaders_2017.skp', false],
    ['sdk_text_leaders_2021.skp', true],
  ] as const) {
    it(`matches SketchUpAPI on ${fixtureName}`, () => {
      const model = parseSkp(readFixture(fixtureName));
      const byText = new Map(model.root.texts.map((t) => [t.text, t]));
      expect([...byText.keys()]).toEqual([
        'Free pushpin',
        'Free view',
        'Vertex pushpin',
        'Vertex view',
        'Hidden leader',
        'Screen note',
      ]);

      const fp = byText.get('Free pushpin')!;
      expect(fp.point).toEqual([100, 50, 20]);
      expect(fp.leader).toEqual([130, 60, 45]);
      expect(fp.labelPoint).toEqual([130, 60, 45]);
      expect(fp.leaderType).toBe(2);
      expect(fp.arrowType).toBe(3);

      const fv = byText.get('Free view')!;
      expect(fv.point).toEqual([30, -10, 5]);
      expect(fv.leader).toEqual([25, 18, 0]);
      expect(fv.labelPoint).toEqual([25, 18, 0]);
      expect(fv.leaderType).toBe(1);
      expect(fv.arrowType).toBe(1);

      const vp = byText.get('Vertex pushpin')!;
      expect(vp.point).toEqual([20, 30, 0]);
      expect(vp.leader).toEqual([-12, 15, 22]);
      expect(vp.labelPoint).toEqual([-12, 15, 22]);
      expect(vp.leaderType).toBe(2);
      expect(vp.arrowType).toBe(4);

      const vv = byText.get('Vertex view')!;
      expect(vv.point).toEqual([20, 0, 0]);
      expect(vv.leader).toEqual([16, -9, 0]);
      expect(vv.labelPoint).toEqual([16, -9, 0]);
      expect(vv.leaderType).toBe(1);
      expect(vv.arrowType).toBe(2);

      const hid = byText.get('Hidden leader')!;
      expect(hid.point).toEqual([40, 15, 8]);
      expect(hid.leader).toEqual([10, 20, 30]);
      expect(hid.labelPoint).toEqual([10, 20, 30]);
      expect(hid.leaderType).toBe(0);
      expect(hid.arrowType).toBe(3);

      const scr = byText.get('Screen note')!;
      expect(scr.point).toEqual(isVff ? null : [0, 0, 0]);
      expect(scr.leader).toEqual([0, 0, 0]);
      expect(scr.labelPoint).toEqual([0, 0, 0]);
      expect(scr.screenPosition).toEqual([0.25, 0.75]);
      expect(scr.leaderType).toBe(0);
      expect(scr.arrowType).toBe(0);
    });
  }

  it('stores leader directly in create() and openExisting()', () => {
    const builder = create();
    const sub = builder.addComponentDefinition('Sub', (def) => {
      def.addFace([
        [0, 0, 0],
        [10, 0, 0],
        [10, 10, 0],
        [0, 10, 0],
      ]);
      def.addText('comp_pin', [5, 6, 7], [-3, 4, 9]);
    });
    builder.addInstance(sub, { translation: [50, 0, 0] });
    builder.addFace([
      [0, 0, 0],
      [20, 0, 0],
      [20, 20, 0],
      [0, 20, 0],
    ]);
    builder.addText('pin', [100, 50, 20], [130, 60, 45]);
    builder.addText('view', [30, -10, 5], [25, 18, 0], { leaderType: 1, arrowType: 1 });
    builder.addText('hidden_disp', [40, 15, 8], [10, 20, 30], { displayLeader: false });
    builder.addText('screen', [0, 0, 0], [0, 0, 0], { screenPosition: [0.25, 0.75] });

    const bytes = builder.toBytes();
    const model = parseSkp(toArrayBuffer(bytes));
    const byText = new Map(model.root.texts.map((t) => [t.text, t]));

    expect(byText.get('pin')!.point).toEqual([100, 50, 20]);
    expect(byText.get('pin')!.leader).toEqual([130, 60, 45]);
    expect(byText.get('pin')!.labelPoint).toEqual([130, 60, 45]);
    expect(byText.get('view')!.leader).toEqual([25, 18, 0]);
    expect(byText.get('view')!.leaderType).toBe(1);
    expect(byText.get('hidden_disp')!.leader).toEqual([10, 20, 30]);
    expect(byText.get('hidden_disp')!.displayLeader).toBe(false);
    expect(byText.get('screen')!.screenPosition).toEqual([0.25, 0.75]);

    const subDef = [...model.definitions.values()].find((d) => d.name === 'Sub')!;
    expect(subDef.texts).toHaveLength(1);
    expect(subDef.texts[0].point).toEqual([5, 6, 7]);
    expect(subDef.texts[0].leader).toEqual([-3, 4, 9]);

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openskp-leader-'));
    try {
      const srcPath = path.join(tmpDir, 'src.skp');
      fs.writeFileSync(srcPath, bytes);
      const edited = openExisting(fs.readFileSync(srcPath));
      edited.builder.addText('after_edit', [100, 50, 20], [130, 60, 45]);
      const editedModel = parseSkp(toArrayBuffer(edited.builder.toBytes()));
      expect(editedModel.root.texts.map((t) => t.text)).toEqual(['after_edit']);
      expect(editedModel.root.texts[0].point).toEqual([100, 50, 20]);
      expect(editedModel.root.texts[0].leader).toEqual([130, 60, 45]);
      expect(toTypeScriptCode(editedModel)).not.toContain('addText');
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  function onSavedView(
    model: ReturnType<typeof parseSkp>,
    leader: [number, number, number],
  ): [number, number, number] {
    const cam = model.camera!;
    const unit = (v: [number, number, number]): [number, number, number] => {
      const len = Math.hypot(v[0], v[1], v[2]);
      return [v[0] / len, v[1] / len, v[2] / len];
    };
    const cross = (
      a: [number, number, number],
      b: [number, number, number],
    ): [number, number, number] => [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
    ];
    const sight = unit([
      cam.target[0] - cam.eye[0],
      cam.target[1] - cam.eye[1],
      cam.target[2] - cam.eye[2],
    ]);
    const right = unit(cross(sight, cam.up));
    const up = cross(right, sight);
    return [
      leader[0] * right[0] + leader[1] * up[0],
      leader[0] * right[1] + leader[1] * up[1],
      leader[0] * right[2] + leader[1] * up[2],
    ];
  }

  function expectNear3(
    actual: [number, number, number] | null | undefined,
    expected: [number, number, number],
    tol = 1e-3,
  ): void {
    expect(actual).not.toBeNull();
    expect(actual).toBeDefined();
    for (let i = 0; i < 3; i++) {
      expect(Math.abs(actual![i] - expected[i])).toBeLessThanOrEqual(tol);
    }
  }

  for (const name of ['text_labels_2018.skp', 'text_labels_2027.skp'] as const) {
    it(`resolves nested component vertex labels and leaders on ${name}`, () => {
      const model = parseSkp(readFixture(name));
      expect(model.root.texts).toHaveLength(4);
      expect(model.camera).not.toBeNull();
      expectNear3(model.camera!.eye, [189.1816, -240.1043, 74.0176]);
      expect(model.camera!.parallel).toBe(false);
      expect(model.camera!.fov).toBeCloseTo(35, 6);

      const byText = new Map(model.root.texts.map((t) => [t.text, t]));
      expectNear3(byText.get('Free view')!.point, [30, 0, 0]);
      expectNear3(byText.get('Free pin')!.point, [40, -20, 5]);
      expectNear3(byText.get('Attached view')!.point, [110, 66.3205, 21.7321]);
      expectNear3(byText.get('Attached pin')!.point, [110, 66.3205, 21.7321]);

      expect(byText.get('Free pin')!.leaderType).toBe(2);
      expectNear3(byText.get('Free pin')!.leader, [-10, -5, 30]);
      expectNear3(byText.get('Attached pin')!.leader, [12, -8, 18]);

      expect(byText.get('Free view')!.leaderType).toBe(1);
      expectNear3(
        onSavedView(model, byText.get('Free view')!.leader!),
        [5.4023, 5.5902, 14.9105],
      );
      expectNear3(
        onSavedView(model, byText.get('Attached view')!.leader!),
        [6.476, 8.0151, 27.257],
      );
    });
  }

  it('reads classic parallel and VFF saved views', () => {
    const classic = parseSkp(readFixture('classic_scenes_2018.skp'));
    expect(classic.camera).not.toBeNull();
    expect(classic.camera!.eye).toEqual([50, 30, 400]);
    expect(classic.camera!.target).toEqual([50, 30, 0]);
    expect(classic.camera!.parallel).toBe(true);
    expect(classic.camera!.orthoHeight).toBeCloseTo(150, 6);

    const vff = parseSkp(readFixture('Untitled.skp'));
    expect(vff.camera).not.toBeNull();
    expectNear3(vff.camera!.eye, [452.09, -974.12, 367.93], 0.01);
    expect(Math.abs(vff.camera!.target[0] - 226.24)).toBeLessThanOrEqual(0.01);
    expect(vff.camera!.parallel).toBe(false);
    expect(vff.camera!.fov).toBeCloseTo(35, 6);
  });
});
