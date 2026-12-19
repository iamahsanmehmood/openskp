import type { Style } from './model';

// Each row maps a model setting to its encoding, VFF tag and classic byte
// offset (SketchUp 6–2016 layout). An optional fourth entry is the first
// classic version carrying this field. Colours are stored in RGBA order.
const fields = {
  RenderMode: ['i', 29501, 2],
  ModelTransparency: ['b', 29502, 6],
  MaterialTransparency: ['b', 29503, 7],
  Texture: ['b', 29504, 32],
  EdgeDisplayMode: ['i', 29505, 9],
  EdgeType: ['i', 29506, 115],
  DisplaySketchAxes: ['b', 29507, 119],
  DisplayText: ['b', 29508, 120],
  DisplayDims: ['b', 29509, 121],
  HideConstructionGeometry: ['b', 29510, 122],
  DisplayColorByLayer: ['b', 29511, 31],
  EdgeColorMode: ['i', 29512, 33],
  DisplayInstanceAxes: ['b', 29513, 30],
  JitterEdges: ['b', 29515, 8],
  ExtendLines: ['b', 29517, 37],
  LineExtension: ['i', 29518, 38],
  DrawSilhouettes: ['b', 29519, 42],
  SilhouetteWidth: ['i', 29520, 43],
  DrawDepthQue: ['b', 29521, 47],
  DepthQueWidth: ['i', 29522, 48],
  DrawLineEnds: ['b', 29523, 52],
  LineEndWidth: ['i', 29524, 53],
  DrawProfilesOnly: ['b', 29525, 57],
  DrawBackEdges: ['b', 29526, 189, 8],
  BackgroundColor: ['c', 29527, 13],
  ForegroundColor: ['c', 29528, 17],
  HighlightColor: ['c', 29529, 21],
  LockedColor: ['c', 29530, 176, 5],
  ConstructionColor: ['c', 29531, 25],
  FaceFrontColor: ['c', 29532, 63],
  FaceBackColor: ['c', 29533, 67],
  DisplayWatermarks: ['b', 29534, 180, 6],
  DisplayFog: ['b', 29535, 89],
  FogUseBkColor: ['b', 29537, 94],
  SkyColor: ['c', 29541, 123],
  HorizonColor: ['c', 29542, 127],
  GroundColor: ['c', 29543, 131],
  DrawHorizon: ['b', 29544, 135],
  DrawGround: ['b', 29545, 136],
  DrawUnderground: ['b', 29546, 137],
  GroundTransparency: ['i', 29547, 138],
  InactiveFade: ['d', 29548, 71],
  InstanceFade: ['d', 29549, 79],
  InactiveHidden: ['b', 29550, 87],
  InstanceHidden: ['b', 29551, 88],
  SectionActiveColor: ['c', 29552, 142],
  SectionInactiveColor: ['c', 29553, 146],
  SectionDefaultCutColor: ['c', 29554, 150],
  SectionDefaultFillColor: ['c', 29555, -1],
  SectionCutWidth: ['i', 29556, 154],
  SectionCutFilled: ['b', 29558, -1],
  TransparencySort: ['i', 29559, 162],
  DrawHidden: ['b', 29568, 58],
  DrawHiddenObjects: ['b', 29569, -1],
} as const;

type Name = keyof typeof fields;
type Color = [number, number, number, number];
type Values = { b: boolean; i: number; d: number; c: Color };
type Kind = keyof Values;

/** Current model settings. Absent fields were not stored or could not be decoded. */
export type RenderingOptions = {
  [K in Name]?: Values[typeof fields[K][0]];
} & { DisplaySectionPlanes?: boolean; DisplaySectionCuts?: boolean };

const sizes = { b: 1, i: 4, d: 8, c: 4 };
const names = Object.keys(fields) as Name[];
const byTag = new Map<number, Name>(names.map(name => [fields[name][1], name]));

function read(view: DataView, at: number, kind: Kind): Values[Kind] | undefined {
  if (at < 0 || at + sizes[kind] > view.byteLength) return undefined;
  switch (kind) {
    case 'b': {
      const byte = view.getUint8(at);
      return byte <= 1 ? byte === 1 : undefined;
    }
    case 'i': return view.getInt32(at, true);
    case 'd': {
      const value = view.getFloat64(at, true);
      return Number.isFinite(value) ? value : undefined;
    }
    case 'c': return [view.getUint8(at), view.getUint8(at + 1), view.getUint8(at + 2), view.getUint8(at + 3)];
  }
}

function sections(out: RenderingOptions, bits: number): void {
  out.DisplaySectionPlanes = (bits & 1) !== 0;
  out.DisplaySectionCuts = (bits & 2) !== 0;
}

// The model record follows CCamera. cameraEndOffset counts the first two
// rendering bytes as camera padding in versions 4 and 5.
function offset(base: number, ver: number): number {
  let at = base;
  if (ver <= 5) {
    if (base >= 89 && base <= 122) return -1;
    if (base >= 123) at -= 34;
    at -= 2;
  }
  if (ver === 4) {
    if (base >= 47 && base <= 57) return -1;
    if (base >= 58) at -= 11;
  }
  if (ver >= 17) at++;
  if (ver >= 18 && base >= 162) at += 5; // section fill
  if (ver >= 19 && base >= 9) at++;
  if (ver >= 20 && base >= 59) at++; // separate hidden objects flag
  return at;
}

export function classicRenderingOptions(data: Uint8Array, start: number | null, ver: number): RenderingOptions | null {
  if (start === null || start < 0 || start >= data.length || ver < 4 || ver > 20) return null;
  const view = new DataView(data.buffer, data.byteOffset + start, data.length - start);
  const out: RenderingOptions = {};
  for (const name of names) {
    const [kind, , base, since] = fields[name];
    if (since !== undefined && ver < since) continue;
    let at = offset(base, ver);
    if (name === 'SectionDefaultFillColor') at = ver >= 18 ? offset(162, ver) - 5 : -1;
    if (name === 'SectionCutFilled') at = ver >= 18 ? offset(162, ver) - 1 : -1;
    if (name === 'DrawHiddenObjects') at = ver >= 20 ? offset(59, ver) - 1 : -1;
    if (at < 0) continue;
    const value = read(view, at, kind);
    if (value === undefined) return null;
    Object.assign(out, { [name]: value });
  }
  // A classic record has no tag or length. Reject a misaligned camera tail.
  const sectionAt = offset(158, ver);
  if (sectionAt + 4 > view.byteLength) return null;
  const bits = view.getUint32(sectionAt, true);
  if (bits > 3 || out.RenderMode! < 0 || out.RenderMode! > 6 ||
      out.EdgeDisplayMode! < 0 || out.EdgeDisplayMode! > 1 ||
      out.EdgeColorMode! < 0 || out.EdgeColorMode! > 2 ||
      out.GroundTransparency! < 0 || out.GroundTransparency! > 100) return null;
  sections(out, bits);
  if (ver < 18) out.SectionCutFilled = false;
  if (ver < 20) out.DrawHiddenObjects = out.DrawHidden;
  return out;
}

/** Decode the model's 0x733c record, independent of any scene overrides. */
export function vffRenderingOptions(body: Uint8Array, style?: Pick<Style, 'items'>): RenderingOptions | null {
  const view = new DataView(body.buffer, body.byteOffset, body.length);
  const out: RenderingOptions = {};
  for (let p = 0; p + 6 <= body.length;) {
    const tag = view.getUint16(p, true);
    const size = view.getUint32(p + 2, true);
    p += 6;
    if (size > body.length - p) break;
    const name = byTag.get(tag);
    if (tag === 29557 && size === 4) {
      const bits = view.getUint32(p, true);
      if (bits <= 3) sections(out, bits);
    } else if (name && size === sizes[fields[name][0]]) {
      const value = read(view, p, fields[name][0]);
      if (value !== undefined) Object.assign(out, { [name]: value });
    }
    p += size;
  }
  // Alpha zero delegates these colours to the current style's packed ABGR values.
  for (const [name, id] of [['BackgroundColor', 4000], ['ForegroundColor', 1014]] as const) {
    if (out[name]?.[3]) continue;
    delete out[name];
    const item = style?.items?.[id];
    if (item?.type !== 4 || !/^[+-]?\d+$/.test(item.value)) continue;
    const v = Number(item.value);
    if (Number.isSafeInteger(v)) out[name] = [v & 255, (v >>> 8) & 255, (v >>> 16) & 255, v >>> 24];
  }
  return Object.keys(out).length ? out : null;
}
