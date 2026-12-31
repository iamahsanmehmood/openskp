import { describe, it, expect } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import {
  SkpBuilder,
  SkpWriteError,
  VffBuilder,
  create,
  createVff,
  parseSkp,
  type Point3,
  type SkpModel,
  type UvPair,
} from '../src/index';

const WRITER_FIXTURES = path.resolve(
  __dirname,
  '..',
  '..',
  'python',
  'tests',
  'fixtures',
  'vff_writer'
);

const BOX_POINTS: Point3[] = [
  [0.0, 0.0, 0.0],
  [10.0, 0.0, 0.0],
  [10.0, 10.0, 0.0],
  [0.0, 10.0, 0.0],
  [0.0, 0.0, 10.0],
  [10.0, 0.0, 10.0],
  [10.0, 10.0, 10.0],
  [0.0, 10.0, 10.0],
];

const BOX_FACES: Array<[number, number, number, number]> = [
  [0, 3, 2, 1],
  [4, 5, 6, 7],
  [0, 1, 5, 4],
  [1, 2, 6, 5],
  [2, 3, 7, 6],
  [3, 0, 4, 7],
];

describe('VFF and classic writer API parity', () => {
  it('exposes every shared method name on VffBuilder and VffComponentDefinitionBuilder', () => {
    const classic = create();
    const vff = createVff();
    for (const name of [
      'toBytes',
      'save',
      'addMaterial',
      'addTextureMaterial',
      'addTextureMaterialBytes',
      'addLayer',
      'addFace',
      'addComponentDefinition',
      'addGroup',
      'addInstance',
      'addGroupInstance',
      'addCircle',
      'addArc',
      'addPolyline',
      'addText',
      'addDimension',
      'addConstructionLine',
      'addConstructionPoint',
      'addSectionPlane',
      'setGuid',
      'setDocumentOptions',
    ] as const) {
      expect(typeof (classic as unknown as Record<string, unknown>)[name]).toBe('function');
      expect(typeof (vff as unknown as Record<string, unknown>)[name]).toBe('function');
    }

    const classicDef = classic.addComponentDefinition('D', (d) =>
      d.addFace([
        [0, 0, 0],
        [1, 0, 0],
        [0, 1, 0],
      ])
    );
    const vffDef = vff.addComponentDefinition('D', (d) =>
      d.addFace([
        [0, 0, 0],
        [1, 0, 0],
        [0, 1, 0],
      ])
    );
    for (const name of [
      'addFace',
      'addInstance',
      'addGroupInstance',
      'addCircle',
      'addArc',
      'addPolyline',
      'addText',
      'addDimension',
      'addConstructionLine',
      'addConstructionPoint',
      'addSectionPlane',
    ] as const) {
      expect(typeof (classicDef as unknown as Record<string, unknown>)[name]).toBe('function');
      expect(typeof (vffDef as unknown as Record<string, unknown>)[name]).toBe('function');
    }
  });

  it('builds the exact same model summary through both create() and createVff()', () => {
    const pngBytes = new Uint8Array(fs.readFileSync(path.join(WRITER_FIXTURES, 'tex.png')));

    function buildCommon(builder: SkpBuilder | VffBuilder): Uint8Array {
      const red = builder.addMaterial('Red', [220, 30, 40]);
      const texture = builder.addTextureMaterial('Texture', pngBytes, 'tex.png', 5.0, 10.0);
      const tag = builder.addLayer('Tag', { color: [0, 153, 135] });

      const definition = builder.addComponentDefinition(
        'Box',
        (def) => {
          for (const quad of BOX_FACES) {
            def.addFace(
              quad.map((i) => BOX_POINTS[i]),
              { layer: tag }
            );
          }
          def.addCircle([5, 5, 20], [0, 0, 1], 2, { numSegments: 8 });
          def.addArc([5, 5, 30], [0, 0, 1], 2, 0.0, 1.0, { numSegments: 6 });
          def.addPolyline([
            [0, 0, 40],
            [5, 0, 40],
            [5, 5, 40],
          ]);
        },
        { attributes: { kind: 'component', n: 3 } }
      );

      builder.addGroup(
        (group) => {
          group.addFace(BOX_FACES[0].map((i) => BOX_POINTS[i]));
        },
        {
          name: 'Group',
          translation: [0.0, 20.0, 0.0],
          layer: tag,
          attributes: { kind: 'group' },
        }
      );

      const pins: UvPair[] = [
        [[0, 0, 0], [0.0, 0.0]],
        [[10, 0, 0], [1.0, 0.0]],
        [[0, 10, 0], [0.0, 1.0]],
      ];
      BOX_FACES.forEach((quad, index) => {
        builder.addFace(
          quad.map((i) => BOX_POINTS[i]),
          {
            material: index === 0 ? texture : index < 4 ? red : undefined,
            layer: tag,
            frontUv: index === 0 ? pins : undefined,
            attributes: { face: index },
          }
        );
      });

      builder.addCircle([40, 0, 0], [0, 0, 1], 5, { numSegments: 12 });
      builder.addArc([60, 0, 0], [0, 0, 1], 5, 0.0, Math.PI / 2, { numSegments: 8 });
      builder.addPolyline([
        [70, 0, 0],
        [75, 0, 0],
        [75, 5, 0],
      ]);
      builder.addInstance(definition as never, {
        translation: [20.0, 0.0, 0.0],
        layer: tag,
        attributes: { kind: 'instance' },
      });
      return builder.toBytes();
    }

    const classicModel = parseSkp(buildCommon(create()));
    const vffModel = parseSkp(buildCommon(createVff()));

    const summarize = (model: SkpModel) => ({
      rootFaces: model.root.faces.length,
      rootEdges: model.root.edges.length,
      materials: model.materials
        .filter((m) => m.texture === null)
        .map((m) => [m.name, m.color.r, m.color.g, m.color.b])
        .sort(),
      layers: model.layers
        .filter((l) => l.name !== 'Layer0')
        .map((l) => [l.name, l.color.r, l.color.g, l.color.b])
        .sort(),
      definitions: Array.from(model.definitions.values())
        .map((d) => [d.name, d.isGroup, d.faces.length, d.instances.length])
        .sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
      rootInstances: model.root.instances
        .map((i) => [i.name, model.definitions.get(i.refIdx)!.name, i.layer])
        .sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
      faceVertexCounts: model.root.faces.map((f) => f.loops[0].length).sort((a, b) => a - b),
      arcs: Array.from(model.root.arcs.values())
        .map((a) => [
          Number(a.center[0].toFixed(6)),
          Number(a.center[1].toFixed(6)),
          Number(a.startAngle.toFixed(6)),
          Number(a.endAngle.toFixed(6)),
        ])
        .sort((a, b) => a[0] - b[0]),
      textures: model.materials
        .filter((m) => m.texture !== null)
        .map((m) => [
          m.name,
          m.texture!.filename,
          Number(m.texture!.width.toFixed(6)),
          Number(m.texture!.height.toFixed(6)),
        ]),
      definitionAttributes: Array.from(model.definitions.values())
        .filter((d) => Object.keys(d.attributeDictionaries).length > 0)
        .map((d) => [d.name, d.attributeDictionaries]),
      instanceAttributes: model.root.instances
        .filter((i) => Object.keys(i.attributeDictionaries).length > 0)
        .map((i) => [i.name, i.attributeDictionaries])
        .sort((a, b) => String(a[0]).localeCompare(String(b[0]))),
    });

    expect(summarize(vffModel)).toEqual(summarize(classicModel));
  });

  it('produces identical annotations in both create() and createVff()', () => {
    function buildAnnotations(builder: SkpBuilder | VffBuilder): SkpModel {
      const tag = builder.addLayer('Tag');
      builder.addFace([
        [0, 0, -10],
        [10, 0, -10],
        [0, 10, -10],
      ]);
      builder.addText('label', [0, 0, 0], [1, 2, 3], { layer: tag, hidden: true });
      builder.addDimension([0, 0, 0], [10, 0, 0], [0, 5, 0], { layer: tag, text: 'Span' });
      builder.addConstructionLine([0, 0, 0], { point2: [4, 0, 0], layer: tag });
      builder.addConstructionLine([0, 0, 0], { direction: [0, 0, 1] });
      builder.addConstructionPoint([1, 2, 3], { layer: tag });
      builder.addSectionPlane([0, 0, 5], [0, 0, 1], { layer: tag, hidden: true });
      return parseSkp(builder.toBytes());
    }

    const classic = buildAnnotations(create());
    const vff = buildAnnotations(createVff());

    const extractAnnotations = (model: SkpModel) => ({
      texts: model.root.texts.map((t) => [t.text, t.layer, t.hidden, t.point, t.labelPoint, t.leader]),
      dimensions: model.root.dimensions.map((d) => [
        d.text,
        d.a,
        d.b,
        Number(d.offset.toFixed(6)),
        d.layer,
      ]),
      lines: model.root.constructionLines.map((l) => [
        l.start,
        l.end,
        l.direction,
        l.layer,
        l.hidden,
      ]),
      points: model.root.constructionPoints.map((p) => [p.position, p.layer, p.hidden]),
      sections: model.root.sectionPlanes.map((s) => [s.plane, s.name, s.label, s.hidden, s.layer]),
    });

    expect(extractAnnotations(vff)).toEqual(extractAnnotations(classic));
  });

  it('does not constrain a dimension with a scalar offset to an axis', () => {
    // Constrained to its frame's X axis, the second one would measure 0.
    const spans: [Point3, Point3][] = [
      [[0, 0, 0], [10, 0, 0]],
      [[0, 0, 0], [0, 10, 0]],
      [[0, 0, 0], [3, 4, 0]],
    ];
    for (const builder of [create(), createVff()]) {
      const unit = builder.addComponentDefinition('Unit', (def) => {
        for (const [a, b] of spans) def.addDimension(a, b, 5);
      });
      builder.addInstance(unit);
      for (const [a, b] of spans) builder.addDimension(a, b, -2);
      builder.addDimension([0, 0, 0], [10, 0, 0], [0, 5, 0]);

      // The reader gives an offset vector only for a dimension constrained to an axis.
      const model = parseSkp(builder.toBytes());
      const [def] = [...model.definitions.values()];
      expect(def.dimensions.map((d) => d.offsetVector)).toEqual([null, null, null]);
      expect(model.root.dimensions.map((d) => d.offsetVector)).toEqual([null, null, null, [0, 5, 0]]);
      expect(model.root.dimensions.map((d) => d.offset)).toEqual([-2, -2, -2, 5]);
    }
  });

  it('validates setGuid, setDocumentOptions, annotations, and scenes with SkpWriteError', () => {
    const builder = createVff();
    builder.setGuid('0123456789ABCDEF0123456789ABCDEF');
    builder.setDocumentOptions();
    builder.setDocumentOptions({ lengthUnit: 0, lengthPrecision: 3 });
    expect(() => builder.setGuid('not-a-guid')).toThrow(SkpWriteError);
    expect(() => builder.setDocumentOptions({ lengthUnit: 1 })).toThrow(SkpWriteError);

    const sharedBadCalls: Array<(b: SkpBuilder | VffBuilder) => void> = [
      (b) => b.addText(42 as unknown as string, [0, 0, 0]),
      (b) => b.addText('x', [0, 0, 0], [15, 15, 15], { leaderType: 9 }),
      (b) => b.addText('x', [0, 0, 0], [15, 15, 15], { screenPosition: [2, 0] }),
      (b) => b.addDimension([0, 0, 0], [0, 0, 0]),
      (b) => b.addConstructionLine([0, 0, 0], { point2: [1, 0, 0], direction: [0, 0, 1] }),
      (b) => b.addConstructionLine([0, 0, 0]),
      (b) => b.addConstructionLine([0, 0, 0], { direction: [0, 0, 0] }),
      (b) => b.addConstructionPoint([Number.NaN, 0, 0]),
      (b) => b.addSectionPlane([0, 0, 0], [0, 0, 0]),
    ];
    for (const bad of sharedBadCalls) {
      expect(() => bad(create())).toThrow(SkpWriteError);
      expect(() => bad(createVff())).toThrow(SkpWriteError);
    }

    const vffOnlyBadCalls: Array<(b: VffBuilder) => void> = [
      (b) => b.addDimension([0, 0, 0], [1, 0, 0], 1.0, { offsetVector: [0, 1, 0] }),
      (b) => b.addScene('', [1, 0, 0], [0, 0, 0]),
      (b) => {
        b.addScene('S', [1, 0, 0], [0, 0, 0]);
        b.addScene('S', [1, 0, 0], [0, 0, 0]);
      },
      (b) => b.addScene('S', [1, 0, 0], [1, 0, 0]),
      (b) => b.addScene('S', [1, 0, 0], [0, 0, 0], [1, 0, 0]),
      (b) => b.addScene('S', [1, 0, 0], [0, 0, 0], { fov: 0 }),
      (b) => b.addScene('S', [1, 0, 0], [0, 0, 0], { perspective: false, orthoHeight: 0 }),
      (b) => b.addScene('S', [1, 0, 0], [0, 0, 0], { hiddenLayers: [999] }),
    ];
    for (const bad of vffOnlyBadCalls) {
      expect(() => bad(createVff())).toThrow(SkpWriteError);
    }
  });

  it('writes RGBA alpha below 255 as opacity in both create() and createVff() (#841)', () => {
    for (const factory of [create, createVff]) {
      const builder = factory();
      const glass = builder.addMaterial('Glass', [170, 205, 225, 90]);
      const explicit = builder.addMaterial('Explicit', [170, 205, 225, 90], 0.5);
      const solid = builder.addMaterial('Solid', [10, 20, 30]);
      const mats = [glass, explicit, solid];
      for (let i = 0; i < mats.length; i++) {
        const x = i * 20;
        builder.addFace(
          [[x, 0, 0], [x + 10, 0, 0], [x + 10, 10, 0], [x, 10, 0]],
          { material: mats[i] }
        );
      }
      const model = parseSkp(builder.toBytes());
      const byName = new Map(model.materials.map((m) => [m.name, m]));
      expect(byName.get('Glass')!.color).toEqual({ r: 170, g: 205, b: 225, a: 255 });
      expect(byName.get('Glass')!.transparency).toBeCloseTo(90 / 255, 5);
      expect(byName.get('Explicit')!.color).toEqual({ r: 170, g: 205, b: 225, a: 255 });
      expect(byName.get('Explicit')!.transparency).toBeCloseTo(0.5, 5);
      expect(byName.get('Solid')!.color).toEqual({ r: 10, g: 20, b: 30, a: 255 });
      expect(byName.get('Solid')!.transparency).toBe(1.0);
    }
  });

  it('rejects a non-positive radius in addCircle, addArc, and addCircleCurve (#856)', () => {
    for (const factory of [create, createVff]) {
      for (const radius of [-5, -0.001, 0, -0.0]) {
        const builder = factory();
        builder.addComponentDefinition('Wheel', (def) => {
          expect(() => def.addCircle([0, 0, 0], [0, 0, 1], radius)).toThrow(/a curve radius must be positive/);
          expect(() => def.addArc([0, 0, 0], [0, 0, 1], radius, 0.0, 1.0)).toThrow(/a curve radius must be positive/);
          def.addFace([[0, 0, 0], [1, 0, 0], [1, 1, 0]]);
        });
        expect(() => builder.addCircle([0, 0, 0], [0, 0, 1], radius)).toThrow(/a curve radius must be positive/);
        expect(() => builder.addArc([0, 0, 0], [0, 0, 1], radius, 0.0, 1.0)).toThrow(/a curve radius must be positive/);
      }

      // Rejected calls leave the builder usable.
      const usable = factory();
      expect(() => usable.addCircle([0, 0, 0], [0, 0, 1], -5)).toThrow(SkpWriteError);
      expect(() => usable.addArc([0, 0, 0], [0, 0, 1], -5, 0.0, 1.0)).toThrow(SkpWriteError);
      usable.addCircle([0, 0, 0], [0, 0, 1], 5);
      const model = parseSkp(usable.toBytes());
      expect(model.root.faces.length).toBe(1);
    }

    for (const radius of [-5, -0.001, 0, -0.0]) {
      const vff = createVff();
      expect(() => vff.addCircleCurve([0, 0, 0], [0, 0, 1], radius)).toThrow(/a curve radius must be positive/);
    }
  });
});
