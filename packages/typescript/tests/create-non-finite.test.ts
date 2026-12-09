import { describe, it, expect } from 'vitest';
import {
  create,
  createVff,
  SkpWriteError,
  type Point3,
  type Matrix3x3,
  type Rotation,
  type SkpBuilder,
  type ComponentDefinitionBuilder,
} from '../src/index';

const SQUARE: Point3[] = [
  [0, 0, 0],
  [10, 0, 0],
  [10, 10, 0],
  [0, 10, 0],
];
const GUID = '00000000-0000-4000-8000-000000000844';
const BAD = [Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY];
// 1x1 PNG, enough for the writer's magic-byte check
const PNG = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
  0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
  0xde, 0x00, 0x00, 0x00, 0x0c, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0xf8, 0xcf, 0xc0, 0x00,
  0x00, 0x03, 0x01, 0x01, 0x00, 0xc9, 0xfe, 0x92, 0xef, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e,
  0x44, 0xae, 0x42, 0x60, 0x82,
]);

type GeomTarget = SkpBuilder | ComponentDefinitionBuilder;

function geometryCalls(bad: number): Array<[string, (t: GeomTarget) => void]> {
  return [
    ['face point', (t) => t.addFace([[0, 0, 0], [bad, 0, 0], [1, 1, 0]])],
    ['face point, 4 points', (t) => t.addFace([[0, 0, 0], [10, 0, 0], [10, bad, 0], [0, 10, 0]])],
    [
      'face point, autoTriangulate',
      (t) => t.addFace([[0, 0, 0], [bad, 0, 0], [1, 1, 0]], { autoTriangulate: true }),
    ],
    ['hole point', (t) => t.addFace(SQUARE, { holes: [[[2, 2, 0], [4, 2, bad], [4, 4, 0]]] })],
    ['polyline point', (t) => t.addPolyline([[0, 0, 0], [0, bad, 0]])],
    ['circle center', (t) => t.addCircle([bad, 0, 0], [0, 0, 1], 5)],
    ['circle normal', (t) => t.addCircle([0, 0, 0], [0, bad, 1], 5)],
    ['circle radius', (t) => t.addCircle([0, 0, 0], [0, 0, 1], bad)],
    ['arc center', (t) => t.addArc([0, 0, bad], [0, 0, 1], 5, 0, 1)],
    ['arc normal', (t) => t.addArc([0, 0, 0], [bad, 0, 1], 5, 0, 1)],
    ['arc radius', (t) => t.addArc([0, 0, 0], [0, 0, 1], bad, 0, 1)],
    ['arc startAngle', (t) => t.addArc([0, 0, 0], [0, 0, 1], 5, bad, 1)],
    ['arc endAngle', (t) => t.addArc([0, 0, 0], [0, 0, 1], 5, 0, bad)],
  ];
}

function placements(
  bad: number
): Array<[string, { translation?: Point3; matrix3x3?: Matrix3x3; rotation?: Rotation }]> {
  return [
    ['translation', { translation: [bad, 0, 0] }],
    ['matrix3x3', { matrix3x3: [1, 0, 0, 0, bad, 0, 0, 0, 1] }],
    ['rotation axis', { rotation: { axis: [0, bad, 1], angleRadians: 0.5 } }],
    ['rotation angle', { rotation: { axis: [0, 0, 1], angleRadians: bad } }],
  ];
}

describe('writer non-finite coordinate and opacity checks (#844, #857)', () => {
  for (const bad of BAD) {
    for (const [label, call] of geometryCalls(bad)) {
      it(`create() rejects non-finite ${label} (${bad})`, () => {
        const expected = label.endsWith('radius') && bad < 0 ? /positive/ : /finite/;
        expect(() => call(create())).toThrow(SkpWriteError);
        expect(() => call(create())).toThrow(expected);

        const builder = create();
        expect(() =>
          builder.addComponentDefinition('Part', (part) => {
            call(part);
          })
        ).toThrow(SkpWriteError);
        expect(() =>
          create().addComponentDefinition('Part', (part) => {
            call(part);
          })
        ).toThrow(expected);
      });
    }

    for (const [label, opts] of placements(bad)) {
      it(`create() rejects non-finite placement ${label} (${bad})`, () => {
        const makeWithPart = () => {
          const b = create();
          const part = b.addComponentDefinition('Part', (d) => d.addFace(SQUARE));
          return { b, part };
        };

        {
          const { b, part } = makeWithPart();
          expect(() => b.addInstance(part, opts)).toThrow(SkpWriteError);
          expect(() => makeWithPart().b.addInstance(part, opts)).toThrow(/finite|different builder/);
        }
        {
          const { b, part } = makeWithPart();
          expect(() => b.addInstance(part, opts)).toThrow(/finite/);
        }
        {
          const { b, part } = makeWithPart();
          expect(() => b.addGroupInstance(part, opts)).toThrow(/finite/);
        }
        {
          const { b, part } = makeWithPart();
          expect(() =>
            b.addComponentDefinition('Assembly', (a) => a.addInstance(part, opts))
          ).toThrow(/finite/);
        }
        {
          const { b, part } = makeWithPart();
          expect(() =>
            b.addComponentDefinition('Assembly', (a) => a.addGroupInstance(part, opts))
          ).toThrow(/finite/);
        }
        expect(() => create().addGroup((g) => g.addFace(SQUARE), { name: 'Table', ...opts })).toThrow(
          /finite/
        );
        expect(() => create().addImage(PNG, 10, 10, opts)).toThrow(/finite/);
      });
    }

    it(`classic and VFF writers reject non-finite material opacity (${bad})`, () => {
      expect(() => create().addMaterial('Red', [255, 0, 0], { opacity: bad })).toThrow(
        /opacity must be finite/
      );
      expect(() =>
        create().addTextureMaterialBytes('Tex', PNG, { opacity: bad })
      ).toThrow(/opacity must be finite/);
      expect(() => createVff().addMaterial('Red', [255, 0, 0], { opacity: bad })).toThrow(
        /opacity must be finite/
      );
      expect(() =>
        createVff().addTextureMaterialBytes('Tex', PNG, { opacity: bad })
      ).toThrow(/opacity must be finite/);
    });
  }

  it('rejected calls leave the classic builder usable and byte-identical to a clean reference', () => {
    const nan = Number.NaN;
    const builder = create();
    builder.setGuid(GUID);
    const red = builder.addMaterial('Red', [255, 0, 0], { opacity: 0.5 });
    expect(() => builder.addMaterial('Bad', [0, 255, 0], { opacity: nan })).toThrow(SkpWriteError);
    builder.addFace(SQUARE, { material: red });
    for (const [, call] of geometryCalls(nan)) {
      expect(() => call(builder)).toThrow(SkpWriteError);
    }

    const reference = create();
    reference.setGuid(GUID);
    const refRed = reference.addMaterial('Red', [255, 0, 0], { opacity: 0.5 });
    reference.addFace(SQUARE, { material: refRed });
    expect(builder.toBytes()).toEqual(reference.toBytes());
  });
});
