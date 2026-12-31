/**
 * Create native VFF (SketchUp 2021+) `.skp` files from scratch or an existing VFF template.
 *
 * Ported from Python's `openskp.create_vff` (`packages/python/src/openskp/create_vff.py`).
 * By default, the empty VFF document (69-byte file header, `meta/meta.dat`,
 * `material.xml`, `style.xml`, OpenSKP's own minimal placeholder PNG, `model.dat`'s
 * 27 top-level TLV sections, and the deterministic ZIP archive) is constructed in code
 * field by field by {@link buildBlankVff} - no bundled `.skp` file, rendered SketchUp
 * thumbnail, or byte blob is shipped or read at runtime.
 */
import { type BinaryInput, toUint8ArrayView } from './binary-input';
import { type BlankDocumentVff, buildBlankVff } from './blank-document-vff';
import {
  type AddArcOptions,
  type AddConstructionLineOptions,
  type AddPolylineOptions,
  type AddSceneOptions,
  type DimensionOptions,
  type DocumentOptions,
  type GuideOptions,
  type Matrix3x3,
  type Point3,
  type Rotation,
  type SectionPlaneOptions,
  type SetCameraOptions,
  SkpWriteError,
  type TextOptions,
  type UvPair,
} from './create';
import { nodeFs, nodePath } from './node-builtins';
import {
  ZIP_LOCAL,
  findSubarray,
  integrityWord,
  readZip,
  storedIntegrityWord,
  verifyIntegrity,
} from './vff-writer/archive';
import { averageTextureRgb } from './vff-writer/jpeg-average';
import {
  EntityEditor,
  Template,
  type VffAttributeDict,
  type VffAttributeEntryList,
  type VffAttributeInput,
  type VffTemplateInternalOptions,
} from './vff-writer/template';
import { hypot3, sum3 } from './vff-writer/tlv';

declare const process: any;
declare const Buffer: any;
declare const crypto: any;

export type { VffAttributeDict, VffAttributeEntryList };
export type VffAttributeValue = VffAttributeInput;

/** Default code-built VFF blank document source (no file on disk). */
export const DEFAULT_VFF_TEMPLATE = {
  readBytes(): Uint8Array {
    return buildBlankVff().data;
  },
} as const;

/** Acceptable template inputs for {@link createVff} and {@link VffBuilder}. */
export type VffTemplateSource =
  | string
  | BinaryInput
  | BlankDocumentVff
  | { readBytes(): Uint8Array };

/** Options for {@link createVff}. */
export interface CreateVffOptions {
  /** Existing VFF `.skp` path, byte buffer, or {@link BlankDocumentVff} to extend. */
  template?: VffTemplateSource;
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
  /** Deterministic PRNG seed for generated definition/instance/model GUIDs. */
  guidSeed?: number;
  /** Deterministic `u32` Unix timestamp for `meta/meta.dat` save history. */
  saveTime?: number;
  /** Deterministic `u32` Unix timestamp for new component/group definitions. */
  definitionTime?: number;
  /** Explicit 16-byte Windows-order GUID or hex UUID string for `meta/meta.dat`. */
  modelGuid?: string | Uint8Array;
}

export interface VffAddMaterialOptions {
  opacity?: number;
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
}

export interface VffAddTextureMaterialOptions {
  appliedWidth?: number;
  appliedHeight?: number;
  width?: number;
  height?: number;
  opacity?: number;
  /** Path string stored in `material.xml`'s `textureFilename` attribute. Omitted: the image's file name without its folder. */
  filename?: string;
  /** Archive entry basename inside `materials/<folder>/` (overrides derived basename). */
  imageName?: string;
  /** Explicit `[r, g, b]` or `[r, g, b, a]` average colour override in `0..255`. */
  averageColor?: readonly number[];
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
}

export interface VffAddLayerOptions {
  color?: readonly number[];
  hidden?: boolean;
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
}

/** A curve handle returned by {@link VffBuilder.addCircleCurve}. */
export class VffCurveHandle {
  readonly points: Point3[];
  readonly curveId: number;
  readonly edgeIds: number[];

  constructor(points: Point3[], curveId: number, edgeIds: number[] = []) {
    this.points = points;
    this.curveId = curveId;
    this.edgeIds = edgeIds;
  }
}

export type VffHoleInput = readonly Point3[] | VffCurveHandle;

export interface VffAddFaceOptions {
  material?: number;
  layer?: number;
  backMaterial?: number;
  hidden?: boolean;
  softEdges?: boolean;
  smoothEdges?: boolean;
  hiddenEdges?: boolean;
  frontUv?: readonly UvPair[];
  backUv?: readonly UvPair[];
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
  autoTriangulate?: boolean;
  holes?: readonly VffHoleInput[];
}

export interface VffAddCircleOptions {
  numSegments?: number;
  material?: number;
  layer?: number;
  backMaterial?: number;
  hidden?: boolean;
  frontUv?: readonly UvPair[];
  backUv?: readonly UvPair[];
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
  holes?: readonly VffHoleInput[];
}

export interface VffAddCircleCurveOptions {
  numSegments?: number;
  hiddenEdges?: boolean;
  softEdges?: boolean;
  smoothEdges?: boolean;
}

export interface VffAddComponentDefinitionOptions {
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
  /** Canonical UUID: 32 hex digits or 8-4-4-4-12, case-insensitive. */
  guid?: string;
  isGroup?: boolean;
  alwaysFacesCamera?: boolean;
  shadowsFaceSun?: boolean;
}

export interface VffAddInstanceOptions {
  name?: string;
  translation?: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation | readonly [Point3, number];
  material?: number;
  layer?: number;
  attributes?: VffAttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>;
  hidden?: boolean;
}

export type VffAddGroupInstanceOptions = VffAddInstanceOptions;
export type VffAddGroupOptions = VffAddInstanceOptions;

export interface VffDimensionOptions extends DimensionOptions {
  offsetVector?: Point3;
}

export interface VffSectionPlaneOptions extends SectionPlaneOptions {
  name?: string;
  symbol?: string;
  /** Mark this section plane active in its owning entity container (root-level extra). */
  active?: boolean;
}

export type { SetCameraOptions, AddSceneOptions };

// -- Public integrity helpers --

/** Compute the 32-bit integrity word implied by the embedded ZIP archive in `data`. */
export function computeIntegrityWord(data: BinaryInput): number {
  try {
    const view = toUint8ArrayView(data);
    const offset = findSubarray(view, ZIP_LOCAL);
    if (offset < 0) {
      throw new Error('not a VFF file: no embedded ZIP archive');
    }
    return integrityWord(readZip(view, offset));
  } catch (err) {
    throw new SkpWriteError(err instanceof Error ? err.message : String(err));
  }
}

/** Read the 32-bit integrity word stored in `data`'s 13-byte VFF header block. */
export function readStoredIntegrityWord(data: BinaryInput): number {
  try {
    return storedIntegrityWord(toUint8ArrayView(data));
  } catch (err) {
    throw new SkpWriteError(err instanceof Error ? err.message : String(err));
  }
}

/** Return `true` when `data`'s stored VFF header integrity word matches its ZIP archive. */
export function checkIntegrity(data: BinaryInput): boolean {
  try {
    return verifyIntegrity(toUint8ArrayView(data));
  } catch (err) {
    throw new SkpWriteError(err instanceof Error ? err.message : String(err));
  }
}

// -- Internal validation & geometry helpers --

const CLINE_INFINITE = 1e30;
const DEFAULT_DIMENSION_OFFSET = 10.0;

function validatedRgba(
  rgba: readonly number[],
  fieldLabel = 'rgba'
): [number, number, number, number] {
  if (!Array.isArray(rgba) && !ArrayBuffer.isView(rgba)) {
    throw new SkpWriteError(`${fieldLabel} must be 3 or 4 integers in 0-255`);
  }
  const full = rgba.length === 3 ? [rgba[0], rgba[1], rgba[2], 255] : Array.from(rgba);
  if (
    full.length !== 4 ||
    !full.every((ch) => typeof ch === 'number' && Number.isInteger(ch) && ch >= 0 && ch <= 255)
  ) {
    throw new SkpWriteError(`${fieldLabel} must be 3 or 4 integers in 0-255`);
  }
  return [full[0], full[1], full[2], full[3]];
}

function imageExtension(image: Uint8Array): 'png' | 'jpg' {
  if (
    image.length >= 8 &&
    image[0] === 0x89 &&
    image[1] === 0x50 &&
    image[2] === 0x4e &&
    image[3] === 0x47 &&
    image[4] === 0x0d &&
    image[5] === 0x0a &&
    image[6] === 0x1a &&
    image[7] === 0x0a
  ) {
    return 'png';
  }
  if (image.length >= 3 && image[0] === 0xff && image[1] === 0xd8 && image[2] === 0xff) {
    return 'jpg';
  }
  throw new SkpWriteError(
    'unrecognized image format - only PNG and JPEG textures are supported ' +
      "(detected from the file's own magic bytes, not any extension)"
  );
}

function textureEntryName(rawName: string): string {
  const name = rawName.replace(/\//g, '_').replace(/\\/g, '_').replace(/"/g, '_');
  if (name === '.' || name === '..') {
    throw new SkpWriteError("a texture image name cannot be '.' or '..'");
  }
  for (let i = 0; i < name.length; i++) {
    const code = name.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= name.length || name.charCodeAt(i + 1) < 0xdc00 || name.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError(
          `texture file name contains a character a ZIP entry cannot hold: ${JSON.stringify(name[i])}`
        );
      }
      i++;
      continue;
    }
    if (code < 0x20 || (code >= 0xdc00 && code <= 0xdfff)) {
      throw new SkpWriteError(
        `texture file name contains a character a ZIP entry cannot hold: ${JSON.stringify(name[i])}`
      );
    }
  }
  return name || 'texture';
}

function pathBasename(filePath: string): string {
  const slash = Math.max(filePath.lastIndexOf('/'), filePath.lastIndexOf('\\'));
  return slash >= 0 ? filePath.slice(slash + 1) : filePath;
}

function randomUuidLeBytes(): Uint8Array {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = bytes[order[i]];
  return out;
}

function archiveUuidBytes(value?: string): Uint8Array {
  if (!value) {
    return randomUuidLeBytes();
  }
  let hex: string;
  if (value.length === 32) {
    hex = value;
  } else if (
    value.length === 36 &&
    value[8] === '-' &&
    value[13] === '-' &&
    value[18] === '-' &&
    value[23] === '-'
  ) {
    hex =
      value.slice(0, 8) +
      value.slice(9, 13) +
      value.slice(14, 18) +
      value.slice(19, 23) +
      value.slice(24);
  } else {
    throw new SkpWriteError('GUID must contain 32 hex digits or use 8-4-4-4-12 notation');
  }
  if (!/^[0-9a-fA-F]{32}$/.test(hex)) {
    throw new SkpWriteError('GUID contains a non-hex digit');
  }
  const raw = new Uint8Array(16);
  for (let i = 0; i < 16; i++) {
    raw[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  const out = new Uint8Array(16);
  for (let i = 0; i < 16; i++) out[i] = raw[order[i]];
  return out;
}

function resolveVffAttributeDicts(
  attributes: VffAttributeDict | undefined,
  attributeDictName = 'attributes',
  attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>
): Array<[string, VffAttributeDict]> {
  const hasAttributes = attributes !== undefined && Object.keys(attributes).length > 0;
  const hasAttributeDicts = attributeDicts !== undefined && attributeDicts.length > 0;
  if (hasAttributes && hasAttributeDicts) {
    throw new SkpWriteError('pass either attributes/attributeDictName or attributeDicts, not both');
  }
  if (hasAttributes) {
    return [[attributeDictName, attributes]];
  }
  if (attributeDicts !== undefined && attributeDicts.length > 0) {
    return attributeDicts.map(([name, entries]) => [name, entries]);
  }
  return [];
}

function toPoint3(p: unknown, label = 'point'): Point3 {
  if (
    p == null ||
    typeof p !== 'object' ||
    typeof (p as ArrayLike<number>).length !== 'number' ||
    (p as ArrayLike<number>).length !== 3
  ) {
    throw new SkpWriteError(`${label} points must be (x, y, z) triples`);
  }
  const arr = p as ArrayLike<number>;
  return [Number(arr[0]), Number(arr[1]), Number(arr[2])];
}

function finitePoint3(p: unknown, caller: string): Point3 {
  if (
    p == null ||
    typeof p !== 'object' ||
    typeof (p as ArrayLike<number>).length !== 'number' ||
    (p as ArrayLike<number>).length !== 3
  ) {
    throw new SkpWriteError(`${caller}: expected a 3-element point or vector`);
  }
  const arr = p as ArrayLike<number>;
  const pt: Point3 = [Number(arr[0]), Number(arr[1]), Number(arr[2])];
  if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) {
    throw new SkpWriteError(`${caller}: coordinates must be finite`);
  }
  return pt;
}

function pointsList(points: readonly unknown[], label: string): Point3[] {
  const out: Point3[] = [];
  for (const point of points) {
    const coords = toPoint3(point, label);
    if (!Number.isFinite(coords[0]) || !Number.isFinite(coords[1]) || !Number.isFinite(coords[2])) {
      throw new SkpWriteError(`${label} point coordinate must be finite, got ${JSON.stringify(coords)}`);
    }
    out.push(coords);
  }
  return out;
}

function normalizedCurveVector(vector: readonly number[]): Point3 {
  const pt = toPoint3(vector, 'curve normal');
  const length = Math.sqrt(sum3(pt[0] * pt[0], pt[1] * pt[1], pt[2] * pt[2]));
  if (!Number.isFinite(length) || length < 1e-12) {
    throw new SkpWriteError('a curve normal must not be the zero vector');
  }
  return [pt[0] / length, pt[1] / length, pt[2] / length];
}

function cross3(a: Point3, b: Point3): Point3 {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
}

function circleBasis(normal: Point3): [Point3, Point3] {
  const seed: Point3 = Math.abs(normal[2]) < 0.9 ? [0.0, 0.0, 1.0] : [1.0, 0.0, 0.0];
  const dot = sum3(seed[0] * normal[0], seed[1] * normal[1], seed[2] * normal[2]);
  const uRaw: Point3 = [
    seed[0] - dot * normal[0],
    seed[1] - dot * normal[1],
    seed[2] - dot * normal[2],
  ];
  const uLen = Math.sqrt(sum3(uRaw[0] * uRaw[0], uRaw[1] * uRaw[1], uRaw[2] * uRaw[2]));
  const u: Point3 = [uRaw[0] / uLen, uRaw[1] / uLen, uRaw[2] / uLen];
  const wRaw = cross3(normal, u);
  const wLen = Math.sqrt(sum3(wRaw[0] * wRaw[0], wRaw[1] * wRaw[1], wRaw[2] * wRaw[2]));
  const w: Point3 = [wRaw[0] / wLen, wRaw[1] / wLen, wRaw[2] / wLen];
  return [u, w];
}

function buildCirclePoints(
  centre: Point3,
  numSegments: number,
  radius: number,
  u: Point3,
  w: Point3
): Point3[] {
  const pts: Point3[] = [];
  for (let i = 0; i < numSegments; i++) {
    const angle = (2.0 * Math.PI * i) / numSegments;
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    pts.push([
      centre[0] + radius * (c * u[0] + s * w[0]),
      centre[1] + radius * (c * u[1] + s * w[1]),
      centre[2] + radius * (c * u[2] + s * w[2]),
    ]);
  }
  return pts;
}

function buildArcPoints(
  centre: Point3,
  numSegments: number,
  radius: number,
  u: Point3,
  w: Point3,
  startAngle: number,
  endAngle: number
): Point3[] {
  const pts: Point3[] = [];
  for (let i = 0; i <= numSegments; i++) {
    const angle = startAngle + ((endAngle - startAngle) * i) / numSegments;
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    pts.push([
      centre[0] + radius * (c * u[0] + s * w[0]),
      centre[1] + radius * (c * u[1] + s * w[1]),
      centre[2] + radius * (c * u[2] + s * w[2]),
    ]);
  }
  return pts;
}

function computeCurvePoints(
  center: readonly number[],
  normal: readonly number[],
  radius: number,
  numSegments: number,
  startAngle?: number,
  endAngle?: number
): { centre: Point3; unitNormal: Point3; u: Point3; w: Point3; points: Point3[] } {
  if (!Number.isInteger(numSegments) || numSegments < 3 || numSegments > 255) {
    throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
  }
  const centre = toPoint3(center, 'curve centre');
  if (!centre.every(Number.isFinite)) {
    throw new SkpWriteError('a curve centre must contain only finite numbers');
  }
  const r = Number(radius);
  if (!Number.isFinite(r)) {
    throw new SkpWriteError('a curve radius must be finite');
  }
  if (r <= 0) {
    throw new SkpWriteError(`a curve radius must be positive, got ${r}`);
  }
  const unitNormal = normalizedCurveVector(normal);
  const [u, w] = circleBasis(unitNormal);
  let points: Point3[];
  if (startAngle === undefined || endAngle === undefined) {
    points = buildCirclePoints(centre, numSegments, r, u, w);
  } else {
    const sa = Number(startAngle);
    const ea = Number(endAngle);
    if (!Number.isFinite(sa) || !Number.isFinite(ea)) {
      throw new SkpWriteError('arc angles must contain only finite numbers');
    }
    points = buildArcPoints(centre, numSegments, r, u, w, sa, ea);
  }
  for (const pt of points) {
    if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) {
      throw new SkpWriteError(
        'curve points overflowed to a non-finite coordinate; use a smaller centre, radius or angle'
      );
    }
  }
  return { centre, unitNormal, u, w, points };
}

function buildArcFrame(
  center: Point3,
  normal: Point3,
  radius: number,
  u: Point3,
  w: Point3,
  startAngle: number,
  endAngle: number
): number[] {
  const offset = -(normal[0] * center[0] + normal[1] * center[1] + normal[2] * center[2]);
  return [
    center[0],
    center[1],
    center[2],
    normal[0],
    normal[1],
    normal[2],
    offset,
    radius * u[0],
    radius * u[1],
    radius * u[2],
    radius * w[0],
    radius * w[1],
    radius * w[2],
    radius,
    startAngle,
    endAngle,
  ];
}

function planeFromPolygon(points: readonly Point3[]): [number, number, number, number] {
  const n = points.length;
  let nx = 0;
  let ny = 0;
  let nz = 0;
  for (let i = 0; i < n; i++) {
    const [x0, y0, z0] = points[i];
    const [x1, y1, z1] = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  const length = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (length < 1e-9) {
    throw new SkpWriteError('face points are collinear or degenerate; cannot compute a plane');
  }
  nx /= length;
  ny /= length;
  nz /= length;
  let cx = 0;
  let cy = 0;
  let cz = 0;
  for (const p of points) {
    cx += p[0];
    cy += p[1];
    cz += p[2];
  }
  cx /= n;
  cy /= n;
  cz /= n;
  const d = nx * cx + ny * cy + nz * cz;
  let span = 0;
  for (let axis = 0; axis < 3; axis++) {
    let minV = Infinity;
    let maxV = -Infinity;
    for (const p of points) {
      if (p[axis] < minV) minV = p[axis];
      if (p[axis] > maxV) maxV = p[axis];
    }
    if (maxV - minV > span) span = maxV - minV;
  }
  const tol = Math.max(span, 1.0) * 1e-6;
  for (const p of points) {
    const dist = nx * p[0] + ny * p[1] + nz * p[2] - d;
    if (Math.abs(dist) > tol) {
      throw new SkpWriteError(
        `face points are not coplanar (point ${JSON.stringify(p)} is ${Math.abs(dist)} units ` +
          'off the fitted plane) - openskp only supports planar faces'
      );
    }
  }
  return [nx, ny, nz, d];
}

function isCoplanar(points: readonly Point3[]): boolean {
  const n = points.length;
  let nx = 0;
  let ny = 0;
  let nz = 0;
  for (let i = 0; i < n; i++) {
    const [x0, y0, z0] = points[i];
    const [x1, y1, z1] = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  const length = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (length < 1e-9) {
    throw new SkpWriteError('face points are collinear or degenerate; cannot compute a plane');
  }
  nx /= length;
  ny /= length;
  nz /= length;
  let cx = 0;
  let cy = 0;
  let cz = 0;
  for (const p of points) {
    cx += p[0];
    cy += p[1];
    cz += p[2];
  }
  cx /= n;
  cy /= n;
  cz /= n;
  const d = nx * cx + ny * cy + nz * cz;
  let span = 0;
  for (let axis = 0; axis < 3; axis++) {
    let minV = Infinity;
    let maxV = -Infinity;
    for (const p of points) {
      if (p[axis] < minV) minV = p[axis];
      if (p[axis] > maxV) maxV = p[axis];
    }
    if (maxV - minV > span) span = maxV - minV;
  }
  const tol = Math.max(span, 1.0) * 1e-6;
  return points.every((p) => Math.abs(nx * p[0] + ny * p[1] + nz * p[2] - d) <= tol);
}

function edgeFlags(hidden: boolean, soft: boolean, smooth: boolean): number {
  return 0x06 | (hidden ? 0x01 : 0) | (soft ? 0x08 : 0) | (smooth ? 0x10 : 0);
}

function rotationMatrix3x3(axis: Point3, angleRadians: number): Matrix3x3 {
  const length = Math.sqrt(axis[0] ** 2 + axis[1] ** 2 + axis[2] ** 2);
  if (length < 1e-9) {
    throw new SkpWriteError('rotation axis must not be the zero vector');
  }
  const x = axis[0] / length;
  const y = axis[1] / length;
  const z = axis[2] / length;
  const c = Math.cos(angleRadians);
  const s = Math.sin(angleRadians);
  const t = 1.0 - c;
  return [
    t * x * x + c,
    t * x * y - s * z,
    t * x * z + s * y,
    t * x * y + s * z,
    t * y * y + c,
    t * y * z - s * x,
    t * x * z - s * y,
    t * y * z + s * x,
    t * z * z + c,
  ];
}

function unpackRotation(
  rotation?: Rotation | readonly [Point3, number]
): { axis: Point3; angleRadians: number } | undefined {
  if (rotation === undefined) return undefined;
  if (Array.isArray(rotation)) {
    const [rawAxis, rawAngle] = rotation as readonly [Point3, number];
    const axis = toPoint3(rawAxis, 'rotation axis');
    const angleRadians = Number(rawAngle);
    return { axis, angleRadians };
  }
  const rot = rotation as Rotation;
  return { axis: toPoint3(rot.axis, 'rotation axis'), angleRadians: Number(rot.angleRadians) };
}

function matrix13(
  translation: readonly number[] = [0.0, 0.0, 0.0],
  matrix3x3?: readonly number[],
  rotation?: Rotation | readonly [Point3, number]
): number[] {
  if (matrix3x3 !== undefined && rotation !== undefined) {
    throw new SkpWriteError(
      'pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3'
    );
  }
  let resolved: readonly number[] | undefined = matrix3x3;
  if (rotation !== undefined) {
    const { axis, angleRadians } = unpackRotation(rotation)!;
    if (!axis.every(Number.isFinite) || !Number.isFinite(angleRadians)) {
      throw new SkpWriteError('rotation axis and angle must contain only finite numbers');
    }
    resolved = rotationMatrix3x3(axis, angleRadians);
  }
  if (resolved === undefined) {
    resolved = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
  } else {
    if (!Array.isArray(resolved) && !ArrayBuffer.isView(resolved)) {
      throw new SkpWriteError('matrix3x3 must be nine finite numbers');
    }
    const flat: number[] = [];
    for (const item of resolved as readonly unknown[]) {
      if (Array.isArray(item)) {
        for (const sub of item) flat.push(Number(sub));
      } else {
        flat.push(Number(item));
      }
    }
    if (flat.length !== 9) {
      throw new SkpWriteError('matrix3x3 must be nine finite numbers');
    }
    if (!flat.every(Number.isFinite)) {
      throw new SkpWriteError('matrix3x3 must contain only finite numbers');
    }
    resolved = flat;
  }
  const tx = toPoint3(translation, 'translation');
  if (!tx.every(Number.isFinite)) {
    throw new SkpWriteError('translation must contain only finite numbers');
  }
  return [...resolved, tx[0], tx[1], tx[2], 1.0];
}

function checkNoUnpairedSurrogate(text: string, label: string): void {
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= text.length || text.charCodeAt(i + 1) < 0xdc00 || text.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError(`${label} contains an unpaired UTF-16 surrogate`);
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new SkpWriteError(`${label} contains an unpaired UTF-16 surrogate`);
    }
  }
}

function validateSectionNames(name: string, symbol: string): void {
  if (typeof name !== 'string') {
    throw new SkpWriteError('addSectionPlane: name must be a string');
  }
  if (typeof symbol !== 'string') {
    throw new SkpWriteError('addSectionPlane: symbol must be a string');
  }
  checkNoUnpairedSurrogate(name, 'addSectionPlane: name');
  checkNoUnpairedSurrogate(symbol, 'addSectionPlane: symbol');
}

function validateDimensionText(text: string): string {
  if (typeof text !== 'string') {
    throw new SkpWriteError('addDimension: text must be a string');
  }
  checkNoUnpairedSurrogate(text, 'addDimension: text');
  if (text.length >= 0xffffffff) {
    throw new SkpWriteError('string too long to encode');
  }
  return text;
}

function prepareTextParams(
  text: string,
  point: Point3,
  leader: Point3,
  options: TextOptions
): {
  point: Point3;
  labelPoint: Point3;
  screen: [number, number] | null;
  leaderType: number;
  arrowType: number;
  displayLeader: boolean;
} {
  if (typeof text !== 'string') {
    throw new SkpWriteError('addText: text must be a string');
  }
  checkNoUnpairedSurrogate(text, 'addText: text');
  if (text.length >= 0xffffffff) {
    throw new SkpWriteError('string too long to encode');
  }
  const p = finitePoint3(point, 'addText');
  const lb = finitePoint3(leader, 'addText');
  const rawLeaderType = options.leaderType ?? 2;
  const arrowType = options.arrowType ?? 3;
  if (
    typeof rawLeaderType !== 'number' ||
    !Number.isInteger(rawLeaderType) ||
    rawLeaderType < 0 ||
    rawLeaderType > 2 ||
    typeof arrowType !== 'number' ||
    !Number.isInteger(arrowType) ||
    arrowType < 0 ||
    arrowType > 4
  ) {
    throw new SkpWriteError('addText invalid leader or arrow type');
  }
  let screen: [number, number] | null = null;
  if (options.screenPosition !== undefined) {
    const sp = options.screenPosition as unknown;
    if (
      sp == null ||
      typeof sp !== 'object' ||
      typeof (sp as ArrayLike<number>).length !== 'number' ||
      (sp as ArrayLike<number>).length !== 2
    ) {
      throw new SkpWriteError('addText screenPosition must have 2 elements');
    }
    const sx = Number((sp as ArrayLike<number>)[0]);
    const sy = Number((sp as ArrayLike<number>)[1]);
    if (!Number.isFinite(sx) || !Number.isFinite(sy) || sx < 0 || sx > 1 || sy < 0 || sy > 1) {
      throw new SkpWriteError('addText screen position must be between zero and one');
    }
    screen = [sx, sy];
  }
  const effLeaderType =
    options.screenPosition !== undefined ? 0 : rawLeaderType === 0 ? 2 : rawLeaderType;
  const effDisplayLeader =
    Boolean(options.displayLeader ?? true) &&
    (options.screenPosition !== undefined || rawLeaderType !== 0);
  return {
    point: p,
    labelPoint: lb,
    screen,
    leaderType: effLeaderType,
    arrowType,
    displayLeader: effDisplayLeader,
  };
}

function prepareDimensionParams(
  p1: Point3,
  p2: Point3,
  offsetOrVector: number | Point3 | undefined,
  offsetVectorOption: Point3 | undefined
): {
  a: Point3;
  b: Point3;
  normal: Point3;
  xaxis: Point3;
  scalar: number;
  axis: number;
} {
  if (offsetVectorOption !== undefined && offsetOrVector !== undefined) {
    throw new SkpWriteError('pass either offset or offsetVector, not both');
  }
  let vec: Point3 | undefined = offsetVectorOption;
  let scalar = DEFAULT_DIMENSION_OFFSET;
  if (offsetOrVector !== undefined) {
    if (Array.isArray(offsetOrVector)) {
      vec = offsetOrVector;
      scalar = 0.0;
    } else if (typeof offsetOrVector === 'number') {
      scalar = offsetOrVector;
    } else {
      throw new SkpWriteError(`invalid dimension offset: ${JSON.stringify(offsetOrVector)}`);
    }
  }
  const k1 = finitePoint3(p1, 'addDimension');
  const k2 = finitePoint3(p2, 'addDimension');
  if (vec !== undefined) {
    const ov = finitePoint3(vec, 'addDimension');
    if (k1[0] === k2[0] && k1[1] === k2[1] && k1[2] === k2[2]) {
      throw new SkpWriteError('addDimension endpoints coincide');
    }
    const dx = k2[0] - k1[0];
    const dy = k2[1] - k1[1];
    const dz = k2[2] - k1[2];
    const length = hypot3(dx, dy, dz);
    if (!Number.isFinite(length) || length === 0.0) {
      throw new SkpWriteError('addDimension segment length must be finite and nonzero');
    }
    const xaxis: Point3 = [dx / length, dy / length, dz / length];
    const nx = xaxis[1] * ov[2] - xaxis[2] * ov[1];
    const ny = xaxis[2] * ov[0] - xaxis[0] * ov[2];
    const nz = xaxis[0] * ov[1] - xaxis[1] * ov[0];
    scalar = hypot3(nx, ny, nz);
    if (!Number.isFinite(scalar)) {
      throw new SkpWriteError('addDimension offset must be finite');
    }
    let normal: Point3;
    if (scalar > 0.0) {
      normal = [nx / scalar, ny / scalar, nz / scalar];
    } else {
      const seed: Point3 = Math.abs(xaxis[2]) < 0.9 ? [0.0, 0.0, 1.0] : [0.0, 1.0, 0.0];
      const cx = xaxis[1] * seed[2] - xaxis[2] * seed[1];
      const cy = xaxis[2] * seed[0] - xaxis[0] * seed[2];
      const cz = xaxis[0] * seed[1] - xaxis[1] * seed[0];
      const clen = hypot3(cx, cy, cz);
      normal = [cx / clen, cy / clen, cz / clen];
    }
    return { a: k1, b: k2, normal, xaxis, scalar, axis: 1 };
  }
  if (!Number.isFinite(scalar)) {
    throw new SkpWriteError('addDimension coordinates must be finite');
  }
  if (k1[0] === k2[0] && k1[1] === k2[1] && k1[2] === k2[2]) {
    throw new SkpWriteError('addDimension endpoints coincide');
  }
  return {
    a: k1,
    b: k2,
    normal: [0.0, 0.0, 1.0],
    xaxis: [1.0, 0.0, 0.0],
    scalar,
    axis: 0,
  };
}

function resolveConstructionLineParams(
  point: Point3,
  point2?: Point3,
  direction?: Point3
): [Point3, Point3, number, number] {
  const p = finitePoint3(point, 'addConstructionLine');
  if ((point2 === undefined) === (direction === undefined)) {
    throw new SkpWriteError('addConstructionLine: pass exactly one of point2 or direction');
  }
  if (point2 !== undefined) {
    const p2 = finitePoint3(point2, 'addConstructionLine');
    const dx = p2[0] - p[0];
    const dy = p2[1] - p[1];
    const dz = p2[2] - p[2];
    const length = hypot3(dx, dy, dz);
    if (!Number.isFinite(length) || length === 0.0) {
      throw new SkpWriteError('addConstructionLine: point and point2 coincide');
    }
    return [p, [dx / length, dy / length, dz / length], 0.0, length];
  }
  const d = finitePoint3(direction as Point3, 'addConstructionLine');
  const dlen = hypot3(d[0], d[1], d[2]);
  if (!Number.isFinite(dlen) || dlen === 0.0) {
    throw new SkpWriteError('addConstructionLine: direction must be finite and nonzero');
  }
  return [p, [d[0] / dlen, d[1] / dlen, d[2] / dlen], -CLINE_INFINITE, CLINE_INFINITE];
}

function defaultUpClassic(eye: Point3, target: Point3): Point3 {
  const dx = target[0] - eye[0];
  const dy = target[1] - eye[1];
  const dz = target[2] - eye[2];
  const n = Math.sqrt(sum3(dx * dx, dy * dy, dz * dz));
  if (n === 0) {
    throw new SkpWriteError('scene camera eye and target coincide');
  }
  const d0 = dx / n;
  const d1 = dy / n;
  const d2 = dz / n;
  const ux = -d2 * d0;
  const uy = -d2 * d1;
  const uz = 1.0 - d2 * d2;
  const un = Math.sqrt(sum3(ux * ux, uy * uy, uz * uz));
  if (un < 1e-9) {
    return [0.0, 1.0, 0.0];
  }
  return [ux / un, uy / un, uz / un];
}

interface GroupPlacementSpec {
  name: string;
  translation: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation | readonly [Point3, number];
  material?: number;
  layer?: number;
  hidden: boolean;
  attributes: Array<[string, VffAttributeDict]>;
}

// -- Component definitions & groups --

/**
 * A VFF component or group definition under construction.
 *
 * Supports both TypeScript's synchronous callback style
 * (`builder.addComponentDefinition('Chair', (def) => { ... })`) and explicit
 * lifecycle management (`const def = builder.addComponentDefinition('Chair'); ...; def.close();`).
 */
export class VffComponentDefinitionBuilder {
  readonly name: string;
  readonly kind: number;
  /** @internal */
  readonly _builder: VffBuilder;
  /** @internal */
  readonly _editor: EntityEditor;
  private readonly owner: EntityEditor | null;
  private readonly parent: VffComponentDefinitionBuilder | null;
  /** @internal */
  readonly _children = new Set<VffComponentDefinitionBuilder>();
  private readonly placement: GroupPlacementSpec | null;
  private readonly containerId: number;
  private closed = false;
  private placedInstanceId: number | null = null;
  private readonly alwaysFacesCamera: boolean;
  private readonly shadowsFaceSun: boolean;
  private readonly guid: Uint8Array | null;

  /** @internal */
  constructor(
    builder: VffBuilder,
    name: string,
    init: {
      kind?: number;
      owner?: EntityEditor | null;
      placement?: GroupPlacementSpec | null;
      alwaysFacesCamera?: boolean;
      shadowsFaceSun?: boolean;
      guid?: Uint8Array | null;
      parent?: VffComponentDefinitionBuilder | null;
      attributeDicts?: VffAttributeEntryList;
    } = {}
  ) {
    this._builder = builder;
    this.name = name;
    this.kind = init.kind ?? 0;
    this.owner = init.owner ?? null;
    this.parent = init.parent ?? null;
    this.placement = init.placement ?? null;
    this.alwaysFacesCamera = init.alwaysFacesCamera ?? false;
    this.shadowsFaceSun = init.shadowsFaceSun ?? false;
    this.guid = init.guid ?? null;

    builder._openDefinitions.add(this);
    if (this.parent !== null) {
      this.parent._children.add(this);
    }
    this.containerId = builder._template.allocId();
    this._editor = new EntityEditor(builder._template, {
      containerId: this.containerId,
      attributes: init.attributeDicts,
    });
  }

  private ensureOpen(): void {
    if (this.closed) {
      throw new SkpWriteError('this definition is already closed');
    }
  }

  /** @internal */
  get _isClosed(): boolean {
    return this.closed;
  }

  /** Persistent entity ID of the closed definition's container (`0x1388`). */
  get id(): number {
    if (!this.closed) {
      throw new SkpWriteError('definition is still open');
    }
    return this.containerId;
  }

  /** Compatibility alias matching classic `ComponentDefinitionBuilder.slot`. */
  get slot(): number {
    return this.id;
  }

  /** Entity ID of the group placement created when a {@link VffGroupBuilder} closes, or `null`. */
  get instanceId(): number | null {
    return this.placedInstanceId;
  }

  /** Whether this definition is flagged as a group (`kind === 1`). */
  get isGroup(): boolean {
    return this.kind === 1;
  }

  /** Definition-local `[minX, minY, minZ, maxX, maxY, maxZ]` bounds accumulated so far, or `null`. */
  get bounds(): readonly number[] | null {
    return this._editor.bounds;
  }

  addFace(points: readonly Point3[], options: VffAddFaceOptions = {}): void {
    this.ensureOpen();
    this._builder._addFaceTo(this._editor, points, options);
  }

  addCircle(
    center: Point3,
    normal: Point3,
    radius: number,
    optionsOrSegments: VffAddCircleOptions | number = {}
  ): void {
    this.ensureOpen();
    const opts: VffAddCircleOptions =
      typeof optionsOrSegments === 'number'
        ? { numSegments: optionsOrSegments }
        : optionsOrSegments;
    this._builder._addCircleTo(this._editor, center, normal, radius, opts);
  }

  addArc(
    center: Point3,
    normal: Point3,
    radius: number,
    startAngle: number,
    endAngle: number,
    optionsOrSegments: AddArcOptions | number = {}
  ): void {
    this.ensureOpen();
    const opts: AddArcOptions =
      typeof optionsOrSegments === 'number'
        ? { numSegments: optionsOrSegments }
        : optionsOrSegments;
    this._builder._addArcTo(this._editor, center, normal, radius, startAngle, endAngle, opts);
  }

  addPolyline(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this.ensureOpen();
    this._builder._addPolylineTo(this._editor, points, options);
  }

  addText(
    text: string,
    point: Point3,
    leaderOrOptions?: Point3 | TextOptions,
    maybeOptions?: TextOptions
  ): void {
    this.ensureOpen();
    let leader: Point3 = [15.0, 15.0, 15.0];
    let options: TextOptions = {};
    if (Array.isArray(leaderOrOptions)) {
      leader = leaderOrOptions as Point3;
      options = maybeOptions ?? {};
    } else if (leaderOrOptions !== undefined) {
      options = leaderOrOptions as TextOptions;
    }
    this._builder._addTextTo(this._editor, text, point, leader, options);
  }

  addDimension(p1: Point3, p2: Point3, offset?: number, options?: VffDimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, offsetVector: Point3, options?: VffDimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, options: VffDimensionOptions): void;
  addDimension(
    p1: Point3,
    p2: Point3,
    offsetOrOptions?: number | Point3 | VffDimensionOptions,
    maybeOptions?: VffDimensionOptions
  ): void {
    this.ensureOpen();
    this._builder._addDimensionTo(this._editor, p1, p2, offsetOrOptions, maybeOptions);
  }

  addConstructionLine(point: Point3, options: AddConstructionLineOptions = {}): void {
    this.ensureOpen();
    this._builder._addConstructionLineTo(this._editor, point, options);
  }

  addConstructionPoint(position: Point3, options: GuideOptions = {}): void {
    this.ensureOpen();
    this._builder._addConstructionPointTo(this._editor, position, options);
  }

  addSectionPlane(
    point: Point3,
    normal: Point3,
    options: Omit<VffSectionPlaneOptions, 'active'> = {}
  ): void {
    this.ensureOpen();
    this._builder._addSectionPlaneTo(this._editor, point, normal, options, false);
  }

  addInstance(
    definition: VffComponentDefinitionBuilder,
    options: VffAddInstanceOptions = {}
  ): void {
    this.ensureOpen();
    if (definition === this) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(this.name)} cannot nest an instance of itself`
      );
    }
    this._builder._checkPlacement(
      definition,
      options.translation ?? [0.0, 0.0, 0.0],
      options.matrix3x3,
      options.rotation,
      options.material,
      options.layer
    );
    const resolvedAttrs = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this._editor.addInstance(
      definition.id,
      matrix13(options.translation ?? [0.0, 0.0, 0.0], options.matrix3x3, options.rotation),
      {
        definitionBounds: definition.bounds,
        name: options.name ?? definition.name,
        material: options.material ?? null,
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
        attributes: resolvedAttrs,
      }
    );
  }

  addGroupInstance(
    definition: VffComponentDefinitionBuilder,
    options: VffAddGroupInstanceOptions = {}
  ): void {
    this.ensureOpen();
    if (definition === this) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(this.name)} cannot nest a group instance of itself`
      );
    }
    this._builder._checkPlacement(
      definition,
      options.translation ?? [0.0, 0.0, 0.0],
      options.matrix3x3,
      options.rotation,
      options.material,
      options.layer
    );
    const resolvedAttrs = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this._editor.addGroup(
      definition.id,
      matrix13(options.translation ?? [0.0, 0.0, 0.0], options.matrix3x3, options.rotation),
      {
        definitionBounds: definition.bounds,
        name: options.name ?? definition.name,
        material: options.material ?? null,
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
        attributes: resolvedAttrs,
      }
    );
  }

  addGroup(
    build: (grp: VffGroupBuilder) => void,
    options?: VffAddGroupOptions
  ): VffGroupBuilder;
  addGroup(
    name: string,
    build: (grp: VffGroupBuilder) => void,
    options?: Omit<VffAddGroupOptions, 'name'>
  ): VffGroupBuilder;
  addGroup(name?: string, options?: Omit<VffAddGroupOptions, 'name'>): VffGroupBuilder;
  addGroup(options: VffAddGroupOptions): VffGroupBuilder;
  addGroup(
    arg1?: string | ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg2?: ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg3?: Omit<VffAddGroupOptions, 'name'>
  ): VffGroupBuilder {
    this.ensureOpen();
    return this._builder._startGroupIn(this._editor, this, arg1, arg2, arg3);
  }

  /** Finalize this definition (and place its group instance if it is a {@link VffGroupBuilder}). */
  close(): this {
    if (!this.closed) {
      if (this._children.size > 0) {
        const child = this._children.values().next().value as VffComponentDefinitionBuilder;
        throw new SkpWriteError(
          `component definition ${JSON.stringify(this.name)} has an open group or definition ` +
            `${JSON.stringify(child.name)} - close it before closing ${JSON.stringify(this.name)}`
        );
      }
      if (this.parent !== null && this.parent.closed) {
        throw new SkpWriteError(
          `component definition ${JSON.stringify(this.parent.name)} is already closed - ` +
            `cannot close ${JSON.stringify(this.name)} after it`
        );
      }
      this._editor.finalize();
      this._builder._template.addDefinition(
        this._editor.container,
        this.name,
        this.containerId,
        this.kind,
        {
          guid: this.guid,
          alwaysFacesCamera: this.alwaysFacesCamera,
          shadowsFaceSun: this.shadowsFaceSun,
        }
      );
      this.closed = true;
      this._builder._openDefinitions.delete(this);
      if (this.parent !== null) {
        this.parent._children.delete(this);
      }
      if (this.placement !== null && this.owner !== null) {
        const p = this.placement;
        this.placedInstanceId = this.owner.addGroup(
          this.containerId,
          matrix13(p.translation, p.matrix3x3, p.rotation),
          {
            definitionBounds: this.bounds,
            name: p.name,
            material: p.material ?? null,
            layer: p.layer ?? null,
            hidden: p.hidden,
            attributes: p.attributes,
          }
        );
      }
    }
    return this;
  }
}

/** A group definition (`kind === 1`) whose placement is emitted automatically when closed. */
export class VffGroupBuilder extends VffComponentDefinitionBuilder {
  /** @internal */
  constructor(
    builder: VffBuilder,
    name: string | undefined,
    owner: EntityEditor,
    placement: Omit<GroupPlacementSpec, 'name'>,
    parent: VffComponentDefinitionBuilder | null = null
  ) {
    const definitionName = builder._uniqueDefinitionName(name || 'Group');
    super(builder, definitionName, {
      kind: 1,
      owner,
      placement: { ...placement, name: definitionName },
      parent,
    });
  }
}

// -- The VFF model builder --

function isBlankDocumentVff(value: unknown): value is BlankDocumentVff {
  return (
    value !== null &&
    typeof value === 'object' &&
    'modelDat' in value &&
    'metaDat' in value &&
    'entries' in value &&
    (value as BlankDocumentVff).modelDat instanceof Uint8Array
  );
}

function isReadableTemplate(value: unknown): value is { readBytes(): Uint8Array } {
  return (
    value !== null &&
    typeof value === 'object' &&
    typeof (value as { readBytes?: unknown }).readBytes === 'function'
  );
}

function isBinaryInput(value: unknown): value is BinaryInput {
  return value instanceof ArrayBuffer || ArrayBuffer.isView(value);
}

export function isVffTemplateSource(value: unknown): value is VffTemplateSource {
  return (
    typeof value === 'string' ||
    isBinaryInput(value) ||
    isBlankDocumentVff(value) ||
    isReadableTemplate(value)
  );
}

/**
 * Native SketchUp 2021+ VFF `.skp` writer.
 *
 * Construct via {@link createVff} or `new VffBuilder(...)`.
 */
export class VffBuilder {
  /** @internal */
  readonly _template: Template;
  /** @internal */
  readonly _root: EntityEditor;
  /** Every material registered so far (plus any materials in `template`), keyed by material name. */
  readonly materialsByName: Map<string, number>;
  /** Every tag/layer registered so far (plus `Layer0` and any tags in `template`), keyed by tag name. */
  readonly layersByName: Map<string, number>;
  /** @internal */
  readonly _openDefinitions = new Set<VffComponentDefinitionBuilder>();
  private readonly definitionNames: Set<string>;

  constructor(template?: VffTemplateSource | null, options: VffTemplateInternalOptions = {}) {
    let source: Uint8Array | BlankDocumentVff;
    if (template == null) {
      source = buildBlankVff();
    } else if (isBlankDocumentVff(template)) {
      source = template;
    } else if (isReadableTemplate(template)) {
      source = template.readBytes();
    } else if (isBinaryInput(template)) {
      source = toUint8ArrayView(template);
    } else if (typeof template === 'string') {
      if (typeof process === 'undefined' || !process.versions || !process.versions.node) {
        throw new SkpWriteError(
          'reading a VFF template from a file path is only supported in Node.js - pass bytes instead'
        );
      }
      try {
        const fs = nodeFs();
        const buf = fs.readFileSync(template);
        source = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
      } catch (err) {
        throw new SkpWriteError(
          `cannot read VFF template ${JSON.stringify(template)}: ${err instanceof Error ? err.message : String(err)}`
        );
      }
    } else {
      throw new SkpWriteError('invalid VFF template source');
    }

    try {
      this._template = new Template(source, options);
      this._root = new EntityEditor(this._template, {
        container: this._template.rootContainer,
      });
    } catch (err) {
      if (err instanceof SkpWriteError) {
        throw new SkpWriteError(`cannot use VFF template: ${err.message}`);
      }
      throw new SkpWriteError(
        `cannot use VFF template: ${err instanceof Error ? err.message : String(err)}`
      );
    }

    this.materialsByName = new Map<string, number>(this._template.materials);
    this.layersByName = new Map<string, number>(this._template.layers);
    this.definitionNames = new Set<string>();
    for (const def of this._template.definitions) {
      if (def.name) {
        this.definitionNames.add(def.name.toLowerCase());
      }
    }
  }

  /** @internal */
  _uniqueDefinitionName(name: string): string {
    const lower = name.toLowerCase();
    if (!this.definitionNames.has(lower)) {
      this.definitionNames.add(lower);
      return name;
    }
    let counter = 1;
    while (this.definitionNames.has(`${name}#${counter}`.toLowerCase())) {
      counter += 1;
    }
    const unique = `${name}#${counter}`;
    this.definitionNames.add(unique.toLowerCase());
    return unique;
  }

  // -- Appearance (materials & tags) --

  addMaterial(
    name: string,
    rgba: readonly number[],
    opacityOrOptions?: number | VffAddMaterialOptions
  ): number {
    const existing = this.materialsByName.get(name);
    if (existing !== undefined) return existing;
    const [red, green, blue, rgbaAlpha] = validatedRgba(rgba, 'rgba');
    const opts: VffAddMaterialOptions =
      typeof opacityOrOptions === 'number'
        ? { opacity: opacityOrOptions }
        : (opacityOrOptions ?? {});
    const resolved = resolveVffAttributeDicts(
      opts.attributes,
      opts.attributeDictName ?? 'attributes',
      opts.attributeDicts
    );
    const alpha =
      opts.opacity !== undefined
        ? Number(opts.opacity)
        : rgbaAlpha < 255
          ? rgbaAlpha / 255.0
          : 1.0;
    if (!Number.isFinite(alpha)) {
      throw new SkpWriteError('material opacity must be finite');
    }
    let id: number;
    try {
      id = this._template.addMaterial(name, [red, green, blue], alpha, resolved);
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
    this.materialsByName.set(name, id);
    return id;
  }

  /**
   * Register a PNG/JPEG-textured material and return its handle.
   *
   * Supports:
   * - Classic TS positional form: `(name, imageBytes, texturePath?, appliedHeight?, appliedWidth?, opacity?, options?)`
   * - Options-object form: `(name, imageBytesOrPath, options)`
   * - Node file-path form: `(name, imagePath, appliedWidth?, appliedHeight?, opacity?, options?)`
   */
  addTextureMaterial(
    name: string,
    imageBytes: BinaryInput,
    texturePath?: string,
    appliedHeight?: number,
    appliedWidth?: number,
    opacity?: number,
    options?: VffAddTextureMaterialOptions
  ): number;
  addTextureMaterial(
    name: string,
    imageSource: BinaryInput | string,
    options?: VffAddTextureMaterialOptions
  ): number;
  addTextureMaterial(
    name: string,
    imagePath: string,
    appliedWidth?: number,
    appliedHeight?: number,
    opacity?: number,
    options?: VffAddTextureMaterialOptions
  ): number;
  addTextureMaterial(
    name: string,
    imageSource: BinaryInput | string,
    arg3?: string | number | VffAddTextureMaterialOptions,
    arg4?: number,
    arg5?: number,
    arg6?: number | VffAddTextureMaterialOptions,
    arg7?: VffAddTextureMaterialOptions
  ): number {
    const existing = this.materialsByName.get(name);
    if (existing !== undefined) return existing;

    let opts: VffAddTextureMaterialOptions = {};
    let appliedWidth: number | undefined;
    let appliedHeight: number | undefined;
    let opacity: number | undefined;
    let texturePathArg: string | undefined;

    if (typeof arg3 === 'object' && arg3 !== null) {
      opts = arg3;
      appliedWidth =
        opts.appliedWidth !== undefined
          ? opts.appliedWidth
          : opts.width !== undefined && opts.width > 0
            ? opts.width
            : undefined;
      appliedHeight = opts.appliedHeight ?? opts.height;
      opacity = opts.opacity;
    } else if (typeof imageSource === 'string') {
      // Python / Node file-path positional order: (name, path, appliedWidth?, appliedHeight?, opacity?, options?)
      appliedWidth = typeof arg3 === 'number' ? arg3 : undefined;
      appliedHeight = arg4;
      opacity = typeof arg5 === 'number' ? arg5 : undefined;
      if (typeof arg6 === 'object' && arg6 !== null) {
        opts = arg6;
      } else if (arg7 !== undefined) {
        opts = arg7;
      }
      if (appliedWidth === undefined) appliedWidth = opts.appliedWidth;
      if (appliedHeight === undefined) appliedHeight = opts.appliedHeight;
      if (opacity === undefined) opacity = opts.opacity;
    } else if (typeof arg3 === 'string' || arg3 === undefined) {
      // Classic TS create.ts positional order:
      // (name, imageBytes, texturePath = '', appliedHeight?, appliedWidth?, opacity?, options?)
      texturePathArg = arg3;
      appliedHeight = arg4;
      appliedWidth = arg5;
      if (typeof arg6 === 'number') {
        opacity = arg6;
        opts = arg7 ?? {};
      } else if (typeof arg6 === 'object' && arg6 !== null) {
        opts = arg6;
      } else {
        opts = arg7 ?? {};
      }
      if (appliedWidth === undefined) appliedWidth = opts.appliedWidth;
      if (appliedHeight === undefined) appliedHeight = opts.appliedHeight;
      if (opacity === undefined) opacity = opts.opacity;
    } else if (typeof arg3 === 'number') {
      // Bytes with Python positional order: (name, bytes, appliedWidth, appliedHeight?, opacity?, options?)
      appliedWidth = arg3;
      appliedHeight = arg4;
      opacity = arg5;
      if (typeof arg6 === 'object' && arg6 !== null) {
        opts = arg6;
      }
    }

    const resolved = resolveVffAttributeDicts(
      opts.attributes,
      opts.attributeDictName ?? 'attributes',
      opts.attributeDicts
    );

    let imageBytes: Uint8Array;
    let sourceName: string;
    let storedFilename: string;

    if (typeof imageSource === 'string') {
      // Let raw filesystem errors (ENOENT, EISDIR, EPERM) propagate unwrapped, matching create.py / create_vff.py.
      const fs = nodeFs();
      const p = nodePath();
      const buf = fs.readFileSync(imageSource);
      imageBytes = new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
      const ext = imageExtension(imageBytes);
      const base = p ? p.basename(imageSource) : pathBasename(imageSource);
      sourceName = opts.imageName || base || `texture.${ext}`;
      // Never the folder: it would put the author's own folders into every shared file.
      storedFilename = opts.filename !== undefined ? opts.filename : base;
    } else {
      imageBytes = toUint8ArrayView(imageSource);
      const ext = imageExtension(imageBytes);
      if (texturePathArg !== undefined && texturePathArg.length > 0) {
        sourceName = opts.imageName || pathBasename(texturePathArg) || `texture.${ext}`;
        storedFilename = opts.filename !== undefined ? opts.filename : texturePathArg;
      } else {
        sourceName = opts.imageName || `texture.${ext}`;
        storedFilename = opts.filename !== undefined ? opts.filename : sourceName;
      }
    }

    return this._registerTextureMaterial(
      name,
      imageBytes,
      sourceName,
      storedFilename,
      appliedWidth,
      appliedHeight,
      opacity,
      opts.averageColor,
      resolved
    );
  }

  /** Register a PNG/JPEG-textured material from bytes in memory using an options object. */
  addTextureMaterialBytes(
    name: string,
    imageBytes: BinaryInput,
    options: VffAddTextureMaterialOptions = {}
  ): number {
    const existing = this.materialsByName.get(name);
    if (existing !== undefined) return existing;
    if (!isBinaryInput(imageBytes)) {
      throw new SkpWriteError('imageBytes must be bytes-like');
    }
    const raw = toUint8ArrayView(imageBytes);
    if (raw.length === 0) {
      throw new SkpWriteError(`empty texture image bytes for material: ${name}`);
    }
    const resolved = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    const ext = imageExtension(raw);
    const defaultName = `${name}.${ext}`;
    const sourceName = options.imageName || defaultName;
    const storedFilename = options.filename !== undefined ? options.filename : defaultName;
    const appliedWidth =
      options.appliedWidth !== undefined
        ? options.appliedWidth
        : options.width !== undefined && options.width > 0
          ? options.width
          : undefined;
    const appliedHeight = options.appliedHeight ?? options.height;

    return this._registerTextureMaterial(
      name,
      raw,
      sourceName,
      storedFilename,
      appliedWidth,
      appliedHeight,
      options.opacity,
      options.averageColor,
      resolved
    );
  }

  private _registerTextureMaterial(
    name: string,
    imageBytes: Uint8Array,
    sourceName: string,
    storedFilename: string,
    appliedWidth: number | undefined,
    appliedHeight: number | undefined,
    opacity: number | undefined,
    averageColor: readonly number[] | undefined,
    attributeDicts: VffAttributeEntryList
  ): number {
    const entryName = textureEntryName(sourceName);
    const width = appliedWidth === undefined ? 1.0 : Number(appliedWidth);
    const height = appliedHeight === undefined ? 1.0 : Number(appliedHeight);
    if (!Number.isFinite(width) || !Number.isFinite(height)) {
      throw new SkpWriteError("a texture's applied size must be finite");
    }
    if (width <= 0 || height <= 0) {
      throw new SkpWriteError("a texture's applied size must be positive");
    }
    const alpha = opacity === undefined ? 1.0 : Number(opacity);
    if (!Number.isFinite(alpha)) {
      throw new SkpWriteError('texture opacity must be finite');
    }
    let average: [number, number, number];
    if (averageColor !== undefined) {
      const [r, g, b] = validatedRgba(averageColor, 'averageColor');
      average = [r, g, b];
    } else {
      average = averageTextureRgb(imageBytes);
    }
    let id: number;
    try {
      id = this._template.addTextureMaterial(
        name,
        imageBytes,
        entryName,
        width,
        height,
        alpha,
        average,
        storedFilename,
        attributeDicts
      );
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
    this.materialsByName.set(name, id);
    return id;
  }

  /** Register a tag (layer) and return its handle. */
  addLayer(name: string, optionsOrColor?: VffAddLayerOptions | readonly number[]): number {
    const existing = this.layersByName.get(name);
    if (existing !== undefined) return existing;
    const opts: VffAddLayerOptions =
      Array.isArray(optionsOrColor) || ArrayBuffer.isView(optionsOrColor)
        ? { color: optionsOrColor as readonly number[] }
        : ((optionsOrColor as VffAddLayerOptions | undefined) ?? {});
    let rgb: [number, number, number] | null = null;
    if (opts.color !== undefined) {
      const [r, g, b] = validatedRgba(opts.color, 'color');
      rgb = [r, g, b];
    }
    const resolved = resolveVffAttributeDicts(
      opts.attributes,
      opts.attributeDictName ?? 'attributes',
      opts.attributeDicts
    );
    let id: number;
    try {
      id = this._template.addLayer(name, rgb, Boolean(opts.hidden ?? false), resolved);
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
    this.layersByName.set(name, id);
    return id;
  }

  // -- Handle & placement validation --

  /** @internal */
  _validateMaterial(material: number | undefined | null): void {
    if (material && !this._template.materialIds.has(material)) {
      throw new SkpWriteError(`unknown material handle: ${material}`);
    }
  }

  /** @internal */
  _validateLayer(layer: number | undefined | null): void {
    if (layer && !this._template.layerIds.has(layer)) {
      throw new SkpWriteError(`unknown layer handle: ${layer}`);
    }
  }

  /** @internal */
  _checkPlacement(
    definition: VffComponentDefinitionBuilder,
    translation: readonly number[],
    matrix3x3: Matrix3x3 | undefined,
    rotation: Rotation | readonly [Point3, number] | undefined,
    material: number | undefined,
    layer: number | undefined
  ): void {
    if (!(definition instanceof VffComponentDefinitionBuilder)) {
      throw new SkpWriteError('this needs a component definition builder');
    }
    if (definition._builder !== this) {
      throw new SkpWriteError('the definition belongs to a different builder');
    }
    if (!definition._isClosed) {
      throw new SkpWriteError('close the definition before placing instances');
    }
    this._validateMaterial(material);
    this._validateLayer(layer);
    matrix13(translation, matrix3x3, rotation);
  }

  // -- Geometry --

  /** @internal */
  _writeCircleCurve(
    editor: EntityEditor,
    center: Point3,
    normal: Point3,
    radius: number,
    numSegments: number,
    flags = 0x06
  ): VffCurveHandle {
    const { centre, unitNormal, u, w, points } = computeCurvePoints(
      center,
      normal,
      radius,
      numSegments
    );
    const frame = buildArcFrame(centre, unitNormal, Number(radius), u, w, 0.0, 2.0 * Math.PI);
    try {
      const [curveId, edges] = editor.addCurveEdges(points, {
        closed: true,
        arcFrame: frame,
        flags,
      });
      return new VffCurveHandle(points, curveId, edges);
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
  }

  /** @internal */
  _addCircleTo(
    editor: EntityEditor,
    center: Point3,
    normal: Point3,
    radius: number,
    options: VffAddCircleOptions
  ): void {
    this._validateMaterial(options.material);
    this._validateMaterial(options.backMaterial);
    this._validateLayer(options.layer);
    const resolvedAttributes = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    const numSegments = options.numSegments ?? 24;
    const { unitNormal, points } = computeCurvePoints(center, normal, radius, numSegments);
    const rawHoles = options.holes ?? [];
    const rings = rawHoles.map((hole) =>
      pointsList(hole instanceof VffCurveHandle ? hole.points : hole, 'hole')
    );
    for (const ring of rings) {
      if (ring.length < 3) {
        throw new SkpWriteError('a hole needs at least 3 points');
      }
    }
    const [nx, ny, nz, planeD] = planeFromPolygon(points);
    let span = 0;
    for (let axis = 0; axis < 3; axis++) {
      let minV = Infinity;
      let maxV = -Infinity;
      for (const p of points) {
        if (p[axis] < minV) minV = p[axis];
        if (p[axis] > maxV) maxV = p[axis];
      }
      if (maxV - minV > span) span = maxV - minV;
    }
    const tolerance = Math.max(span, 1.0) * 1e-6;
    for (const ring of rings) {
      for (const pt of ring) {
        const distance = nx * pt[0] + ny * pt[1] + nz * pt[2] - planeD;
        if (Math.abs(distance) > tolerance) {
          throw new SkpWriteError(
            `hole point ${JSON.stringify(pt)} is ${Math.abs(distance)} units off the face's own plane - ` +
              'a hole must lie on the same plane as the outer boundary'
          );
        }
      }
    }
    editor.validateFaceAttributes(
      resolvedAttributes,
      options.frontUv ?? null,
      options.backUv ?? null,
      options.material ?? null,
      options.backMaterial ?? null,
      unitNormal
    );
    const curve = this._writeCircleCurve(editor, center, normal, radius, numSegments);
    this._addFaceToWithResolvedAttrs(
      editor,
      curve.points,
      {
        material: options.material,
        layer: options.layer,
        backMaterial: options.backMaterial,
        hidden: options.hidden ?? false,
        softEdges: false,
        smoothEdges: false,
        hiddenEdges: false,
        frontUv: options.frontUv,
        backUv: options.backUv,
        autoTriangulate: false,
        holes: rawHoles,
      },
      resolvedAttributes
    );
  }

  /** @internal */
  _addArcTo(
    editor: EntityEditor,
    center: Point3,
    normal: Point3,
    radius: number,
    startAngle: number,
    endAngle: number,
    options: AddArcOptions
  ): void {
    const numSegments = options.numSegments ?? 24;
    if (!Number.isInteger(numSegments) || numSegments < 3 || numSegments > 255) {
      throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
    }
    if (Number(startAngle) === Number(endAngle)) {
      throw new SkpWriteError(
        'start_angle and end_angle must differ - use addCircle for a full circle'
      );
    }
    const { centre, unitNormal, u, w, points } = computeCurvePoints(
      center,
      normal,
      radius,
      numSegments,
      Number(startAngle),
      Number(endAngle)
    );
    const frame = buildArcFrame(
      centre,
      unitNormal,
      Number(radius),
      u,
      w,
      Number(startAngle),
      Number(endAngle)
    );
    try {
      editor.addCurveEdges(points, {
        arcFrame: frame,
        flags: edgeFlags(
          options.hiddenEdges ?? false,
          options.softEdges ?? false,
          options.smoothEdges ?? false
        ),
      });
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
  }

  /** @internal */
  _addPolylineTo(
    editor: EntityEditor,
    points: readonly Point3[],
    options: AddPolylineOptions
  ): void {
    this._validateLayer(options.layer);
    const vertices = pointsList(points, 'polyline');
    if (vertices.length < 2) {
      throw new SkpWriteError('a polyline needs at least 2 points');
    }
    try {
      editor.addCurveEdges(vertices, {
        closed: options.closed ?? false,
        layer: options.layer ?? null,
        flags: edgeFlags(
          options.hiddenEdges ?? false,
          options.softEdges ?? false,
          options.smoothEdges ?? false
        ),
      });
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
  }

  /** @internal */
  _addFaceTo(
    editor: EntityEditor,
    points: readonly Point3[],
    options: VffAddFaceOptions
  ): void {
    const resolved = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this._addFaceToWithResolvedAttrs(editor, points, options, resolved);
  }

  private _addFaceToWithResolvedAttrs(
    editor: EntityEditor,
    points: readonly Point3[],
    options: Omit<VffAddFaceOptions, 'attributes' | 'attributeDictName' | 'attributeDicts'>,
    attributes: VffAttributeEntryList
  ): void {
    this._validateMaterial(options.material);
    this._validateMaterial(options.backMaterial);
    this._validateLayer(options.layer);
    const outer = pointsList(points, 'face');
    if (outer.length < 3) {
      throw new SkpWriteError('a face needs at least 3 points');
    }
    const rawHoles = options.holes ?? [];
    const rings = rawHoles.map((hole) =>
      pointsList(hole instanceof VffCurveHandle ? hole.points : hole, 'hole')
    );
    for (const ring of rings) {
      if (ring.length < 3) {
        throw new SkpWriteError('a hole needs at least 3 points');
      }
    }
    const flags = edgeFlags(
      options.hiddenEdges ?? false,
      options.softEdges ?? false,
      options.smoothEdges ?? false
    );
    const autoTriangulate = options.autoTriangulate ?? false;
    if (autoTriangulate && (options.frontUv !== undefined || options.backUv !== undefined)) {
      throw new SkpWriteError(
        'autoTriangulate cannot be combined with frontUv/backUv positioning'
      );
    }
    if (rings.length > 0 || !autoTriangulate) {
      const [nx, ny, nz, planeD] = planeFromPolygon(outer);
      let span = 0;
      for (let axis = 0; axis < 3; axis++) {
        let minV = Infinity;
        let maxV = -Infinity;
        for (const p of outer) {
          if (p[axis] < minV) minV = p[axis];
          if (p[axis] > maxV) maxV = p[axis];
        }
        if (maxV - minV > span) span = maxV - minV;
      }
      const tolerance = Math.max(span, 1.0) * 1e-6;
      for (const ring of rings) {
        for (const pt of ring) {
          const distance = nx * pt[0] + ny * pt[1] + nz * pt[2] - planeD;
          if (Math.abs(distance) > tolerance) {
            throw new SkpWriteError(
              `hole point ${JSON.stringify(pt)} is ${Math.abs(distance)} units off the face's own plane - ` +
                'a hole must lie on the same plane as the outer boundary'
            );
          }
        }
      }
    }
    const coplanar = isCoplanar(outer);
    if (rings.length > 0 || !autoTriangulate || outer.length === 3 || coplanar) {
      try {
        editor.addFace(outer, {
          material: options.material ?? null,
          layer: options.layer ?? null,
          backMaterial: options.backMaterial ?? null,
          hidden: options.hidden ?? false,
          holes: rings,
          edgeFlags: flags,
          frontUv: options.frontUv ?? null,
          backUv: options.backUv ?? null,
          attributes,
        });
      } catch (err) {
        if (err instanceof SkpWriteError) throw err;
        throw new SkpWriteError(err instanceof Error ? err.message : String(err));
      }
      return;
    }
    for (let i = 1; i < outer.length - 1; i++) {
      const triangle: Point3[] = [outer[0], outer[i], outer[i + 1]];
      try {
        editor.addFace(triangle, {
          material: options.material ?? null,
          layer: options.layer ?? null,
          backMaterial: options.backMaterial ?? null,
          hidden: options.hidden ?? false,
          edgeFlags: flags,
          frontUv: options.frontUv ?? null,
          backUv: options.backUv ?? null,
          attributes,
        });
      } catch (err) {
        if (err instanceof SkpWriteError) throw err;
        throw new SkpWriteError(err instanceof Error ? err.message : String(err));
      }
    }
  }

  addFace(points: readonly Point3[], options: VffAddFaceOptions = {}): void {
    this._addFaceTo(this._root, points, options);
  }

  addCircleCurve(
    center: Point3,
    normal: Point3,
    radius: number,
    optionsOrSegments: VffAddCircleCurveOptions | number = {}
  ): VffCurveHandle {
    const opts: VffAddCircleCurveOptions =
      typeof optionsOrSegments === 'number'
        ? { numSegments: optionsOrSegments }
        : optionsOrSegments;
    return this._writeCircleCurve(
      this._root,
      center,
      normal,
      radius,
      opts.numSegments ?? 24,
      edgeFlags(
        opts.hiddenEdges ?? false,
        opts.softEdges ?? false,
        opts.smoothEdges ?? false
      )
    );
  }

  addCircle(
    center: Point3,
    normal: Point3,
    radius: number,
    optionsOrSegments: VffAddCircleOptions | number = {}
  ): void {
    const opts: VffAddCircleOptions =
      typeof optionsOrSegments === 'number'
        ? { numSegments: optionsOrSegments }
        : optionsOrSegments;
    this._addCircleTo(this._root, center, normal, radius, opts);
  }

  addArc(
    center: Point3,
    normal: Point3,
    radius: number,
    startAngle: number,
    endAngle: number,
    optionsOrSegments: AddArcOptions | number = {}
  ): void {
    const opts: AddArcOptions =
      typeof optionsOrSegments === 'number'
        ? { numSegments: optionsOrSegments }
        : optionsOrSegments;
    this._addArcTo(this._root, center, normal, radius, startAngle, endAngle, opts);
  }

  addPolyline(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this._addPolylineTo(this._root, points, options);
  }

  // -- Component definitions, groups, & instances --

  addComponentDefinition(
    name: string,
    build: (def: VffComponentDefinitionBuilder) => void,
    options?: VffAddComponentDefinitionOptions
  ): VffComponentDefinitionBuilder;
  addComponentDefinition(
    name: string,
    options?: VffAddComponentDefinitionOptions
  ): VffComponentDefinitionBuilder;
  addComponentDefinition(
    name: string,
    buildOrOptions?: ((def: VffComponentDefinitionBuilder) => void) | VffAddComponentDefinitionOptions,
    maybeOptions?: VffAddComponentDefinitionOptions
  ): VffComponentDefinitionBuilder {
    const buildFn = typeof buildOrOptions === 'function' ? buildOrOptions : undefined;
    const opts = (typeof buildOrOptions === 'function' ? maybeOptions : buildOrOptions) ?? {};
    const guidBytes = opts.guid ? archiveUuidBytes(opts.guid) : null;
    const resolved = resolveVffAttributeDicts(
      opts.attributes,
      opts.attributeDictName ?? 'attributes',
      opts.attributeDicts
    );
    const def = new VffComponentDefinitionBuilder(this, this._uniqueDefinitionName(name), {
      kind: opts.isGroup ? 1 : 0,
      alwaysFacesCamera: opts.alwaysFacesCamera ?? false,
      shadowsFaceSun: opts.shadowsFaceSun ?? false,
      guid: guidBytes,
      attributeDicts: resolved,
    });
    if (buildFn !== undefined) {
      buildFn(def);
      def.close();
    }
    return def;
  }

  /** @internal */
  _startGroupIn(
    owner: EntityEditor,
    parent: VffComponentDefinitionBuilder | null,
    arg1?: string | ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg2?: ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg3?: Omit<VffAddGroupOptions, 'name'>
  ): VffGroupBuilder {
    let name: string | undefined;
    let buildFn: ((grp: VffGroupBuilder) => void) | undefined;
    let opts: VffAddGroupOptions = {};

    if (typeof arg1 === 'function') {
      buildFn = arg1;
      opts = (arg2 as VffAddGroupOptions | undefined) ?? {};
      name = opts.name;
    } else if (typeof arg1 === 'string') {
      name = arg1;
      if (typeof arg2 === 'function') {
        buildFn = arg2;
        opts = arg3 ?? {};
      } else {
        opts = (arg2 as VffAddGroupOptions | undefined) ?? {};
      }
    } else if (arg1 !== undefined) {
      opts = arg1;
      name = opts.name;
    }

    this._validateMaterial(opts.material);
    this._validateLayer(opts.layer);
    const translation = opts.translation ?? [0.0, 0.0, 0.0];
    if (parent === null) {
      matrix13(translation, opts.matrix3x3, opts.rotation);
    }
    const resolved = resolveVffAttributeDicts(
      opts.attributes,
      opts.attributeDictName ?? 'attributes',
      opts.attributeDicts
    );
    const grp = new VffGroupBuilder(
      this,
      name,
      owner,
      {
        translation,
        matrix3x3: opts.matrix3x3,
        rotation: opts.rotation,
        material: opts.material,
        layer: opts.layer,
        hidden: opts.hidden ?? false,
        attributes: resolved,
      },
      parent
    );
    if (buildFn !== undefined) {
      buildFn(grp);
      grp.close();
    }
    return grp;
  }

  addGroup(
    build: (grp: VffGroupBuilder) => void,
    options?: VffAddGroupOptions
  ): VffGroupBuilder;
  addGroup(
    name: string,
    build: (grp: VffGroupBuilder) => void,
    options?: Omit<VffAddGroupOptions, 'name'>
  ): VffGroupBuilder;
  addGroup(name?: string, options?: Omit<VffAddGroupOptions, 'name'>): VffGroupBuilder;
  addGroup(options: VffAddGroupOptions): VffGroupBuilder;
  addGroup(
    arg1?: string | ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg2?: ((grp: VffGroupBuilder) => void) | VffAddGroupOptions,
    arg3?: Omit<VffAddGroupOptions, 'name'>
  ): VffGroupBuilder {
    return this._startGroupIn(this._root, null, arg1, arg2, arg3);
  }

  addInstance(
    definition: VffComponentDefinitionBuilder,
    options: VffAddInstanceOptions = {}
  ): void {
    this._checkPlacement(
      definition,
      options.translation ?? [0.0, 0.0, 0.0],
      options.matrix3x3,
      options.rotation,
      options.material,
      options.layer
    );
    const resolved = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this._root.addInstance(
      definition.id,
      matrix13(options.translation ?? [0.0, 0.0, 0.0], options.matrix3x3, options.rotation),
      {
        definitionBounds: definition.bounds,
        name: options.name ?? definition.name,
        material: options.material ?? null,
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
        attributes: resolved,
      }
    );
  }

  addGroupInstance(
    definition: VffComponentDefinitionBuilder,
    options: VffAddGroupInstanceOptions = {}
  ): void {
    this._checkPlacement(
      definition,
      options.translation ?? [0.0, 0.0, 0.0],
      options.matrix3x3,
      options.rotation,
      options.material,
      options.layer
    );
    const resolved = resolveVffAttributeDicts(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this._root.addGroup(
      definition.id,
      matrix13(options.translation ?? [0.0, 0.0, 0.0], options.matrix3x3, options.rotation),
      {
        definitionBounds: definition.bounds,
        name: options.name ?? definition.name,
        material: options.material ?? null,
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
        attributes: resolved,
      }
    );
  }

  // -- Annotations --

  /** @internal */
  _addTextTo(
    editor: EntityEditor,
    text: string,
    point: Point3,
    leader: Point3,
    options: TextOptions
  ): void {
    this._validateLayer(options.layer);
    const prepared = prepareTextParams(text, point, leader, options);
    editor.addText(text, prepared.point, prepared.labelPoint, {
      leaderType: prepared.leaderType,
      arrowType: prepared.arrowType,
      screenPosition: prepared.screen,
      displayLeader: prepared.displayLeader,
      layer: options.layer ?? null,
      hidden: options.hidden ?? false,
    });
  }

  addText(
    text: string,
    point: Point3,
    leaderOrOptions?: Point3 | TextOptions,
    maybeOptions?: TextOptions
  ): void {
    let leader: Point3 = [15.0, 15.0, 15.0];
    let options: TextOptions = {};
    if (Array.isArray(leaderOrOptions)) {
      leader = leaderOrOptions as Point3;
      options = maybeOptions ?? {};
    } else if (leaderOrOptions !== undefined) {
      options = leaderOrOptions as TextOptions;
    }
    this._addTextTo(this._root, text, point, leader, options);
  }

  /** @internal */
  _addDimensionTo(
    editor: EntityEditor,
    p1: Point3,
    p2: Point3,
    offsetOrOptions?: number | Point3 | VffDimensionOptions,
    maybeOptions?: VffDimensionOptions
  ): void {
    let offsetOrVector: number | Point3 | undefined;
    let options: VffDimensionOptions = {};
    if (typeof offsetOrOptions === 'number' || Array.isArray(offsetOrOptions)) {
      offsetOrVector = offsetOrOptions as number | Point3;
      options = maybeOptions ?? {};
    } else if (offsetOrOptions !== undefined) {
      options = offsetOrOptions as VffDimensionOptions;
    }
    this._validateLayer(options.layer);
    const text = validateDimensionText(options.text ?? '');
    const prepared = prepareDimensionParams(p1, p2, offsetOrVector, options.offsetVector);
    editor.addDimension(
      prepared.a,
      prepared.b,
      prepared.normal,
      prepared.xaxis,
      prepared.scalar,
      prepared.axis,
      {
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
        text,
      }
    );
  }

  addDimension(p1: Point3, p2: Point3, offset?: number, options?: VffDimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, offsetVector: Point3, options?: VffDimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, options: VffDimensionOptions): void;
  addDimension(
    p1: Point3,
    p2: Point3,
    offsetOrOptions?: number | Point3 | VffDimensionOptions,
    maybeOptions?: VffDimensionOptions
  ): void {
    this._addDimensionTo(this._root, p1, p2, offsetOrOptions, maybeOptions);
  }

  /** @internal */
  _addConstructionLineTo(
    editor: EntityEditor,
    point: Point3,
    options: AddConstructionLineOptions
  ): void {
    this._validateLayer(options.layer);
    const [p, dir, startParam, endParam] = resolveConstructionLineParams(
      point,
      options.point2,
      options.direction
    );
    editor.addGuideLine(p, dir, startParam, endParam, {
      layer: options.layer ?? null,
      hidden: options.hidden ?? false,
    });
  }

  addConstructionLine(point: Point3, options: AddConstructionLineOptions = {}): void {
    this._addConstructionLineTo(this._root, point, options);
  }

  /** @internal */
  _addConstructionPointTo(
    editor: EntityEditor,
    position: Point3,
    options: GuideOptions
  ): void {
    this._validateLayer(options.layer);
    const p = finitePoint3(position, 'addConstructionPoint');
    try {
      editor.addGuidePoint(p, {
        layer: options.layer ?? null,
        hidden: options.hidden ?? false,
      });
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
  }

  addConstructionPoint(position: Point3, options: GuideOptions = {}): void {
    this._addConstructionPointTo(this._root, position, options);
  }

  /** @internal */
  _addSectionPlaneTo(
    editor: EntityEditor,
    point: Point3,
    normal: Point3,
    options: VffSectionPlaneOptions,
    allowActive: boolean
  ): void {
    this._validateLayer(options.layer);
    const p = finitePoint3(point, 'addSectionPlane');
    const n = finitePoint3(normal, 'addSectionPlane');
    if (n[0] === 0.0 && n[1] === 0.0 && n[2] === 0.0) {
      throw new SkpWriteError('addSectionPlane: normal must be nonzero');
    }
    const name = options.name !== undefined ? options.name : '';
    const symbol = options.symbol !== undefined ? options.symbol : '';
    validateSectionNames(name, symbol);
    editor.addSectionPlane(p, n, {
      name,
      symbol,
      layer: options.layer ?? null,
      hidden: options.hidden ?? false,
      locked: options.locked ?? false,
      active: allowActive ? (options.active ?? false) : false,
    });
  }

  addSectionPlane(
    point: Point3,
    normal: Point3,
    options: VffSectionPlaneOptions = {}
  ): void {
    this._addSectionPlaneTo(this._root, point, normal, options, true);
  }

  // -- Scenes, camera, & document settings --

  private validateCamera(
    eye: Point3,
    target: Point3,
    up: Point3 | undefined,
    perspective: boolean,
    fov: number,
    orthoHeight: number
  ): {
    eye: Point3;
    target: Point3;
    up: Point3;
    perspective: boolean;
    fov: number;
    orthoHeight: number;
  } {
    const e = toPoint3(eye, 'camera eye');
    const t = toPoint3(target, 'camera target');
    const uInput = up !== undefined ? toPoint3(up, 'camera up') : undefined;
    const nums = [
      ...e,
      ...t,
      Number(fov),
      Number(orthoHeight),
      ...(uInput ?? []),
    ];
    if (!nums.every(Number.isFinite)) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    const d: Point3 = [t[0] - e[0], t[1] - e[1], t[2] - e[2]];
    if (!d.every(Number.isFinite)) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    if (d[0] === 0.0 && d[1] === 0.0 && d[2] === 0.0) {
      throw new SkpWriteError('scene camera eye and target coincide');
    }
    const corrected: Point3 = uInput === undefined ? defaultUpClassic(e, t) : uInput;
    const cx = d[1] * corrected[2] - d[2] * corrected[1];
    const cy = d[2] * corrected[0] - d[0] * corrected[2];
    const cz = d[0] * corrected[1] - d[1] * corrected[0];
    if (
      hypot3(cx, cy, cz) <=
      1e-9 *
        hypot3(d[0], d[1], d[2]) *
        Math.max(hypot3(corrected[0], corrected[1], corrected[2]), 1e-300)
    ) {
      throw new SkpWriteError('scene up vector is zero or parallel to the view direction');
    }
    const f = Number(fov);
    if (!(f > 0.0 && f < 180.0)) {
      throw new SkpWriteError('scene field of view must be between 0 and 180 degrees');
    }
    const oh = Number(orthoHeight);
    if (oh <= 0.0) {
      throw new SkpWriteError('scene ortho_height must be positive');
    }
    return {
      eye: e,
      target: t,
      up: corrected,
      perspective: Boolean(perspective),
      fov: f,
      orthoHeight: oh,
    };
  }

  /** Add a scene (saved page with camera and hidden tags) without altering the model start camera. */
  addScene(
    name: string,
    eye: Point3,
    target: Point3,
    upOrOptions?: Point3 | AddSceneOptions,
    maybeOptions?: AddSceneOptions
  ): void {
    let up: Point3 | undefined;
    let opts: AddSceneOptions = {};
    if (Array.isArray(upOrOptions)) {
      up = upOrOptions as Point3;
      opts = maybeOptions ?? {};
    } else if (upOrOptions !== undefined) {
      opts = upOrOptions as AddSceneOptions;
      up = opts.up;
    }
    if (typeof name !== 'string' || name.length === 0) {
      throw new SkpWriteError('a scene needs a name');
    }
    checkNoUnpairedSurrogate(name, 'scene name');
    if (name.length >= 0xff) {
      throw new SkpWriteError('scene name too long to encode (255 char limit)');
    }
    if (this._template.scenes.some((s) => s.name === name)) {
      throw new SkpWriteError(`a scene named ${JSON.stringify(name)} already exists`);
    }
    const hidden = Array.from(new Set(opts.hiddenLayers ?? []));
    const known = new Set(this.layersByName.values());
    const unknown = hidden.filter((h) => !known.has(h));
    if (unknown.length > 0) {
      throw new SkpWriteError(
        `hidden_layers has handles addLayer never returned: ${JSON.stringify(unknown)}`
      );
    }
    const cam = this.validateCamera(
      eye,
      target,
      up,
      opts.perspective ?? true,
      opts.fov ?? 35.0,
      opts.orthoHeight ?? 200.0
    );
    this._template.addScene(name, cam.eye, cam.target, cam.up, {
      perspective: cam.perspective,
      fov: cam.fov,
      orthoHeight: cam.orthoHeight,
      hiddenLayers: hidden,
    });
  }

  /** Set the model's start view camera (`0x01FA > 0x34BC`). */
  setCamera(
    eye: Point3,
    target: Point3,
    upOrOptions?: Point3 | SetCameraOptions,
    maybeOptions?: SetCameraOptions
  ): void {
    let up: Point3 | undefined;
    let opts: SetCameraOptions = {};
    if (Array.isArray(upOrOptions)) {
      up = upOrOptions as Point3;
      opts = maybeOptions ?? {};
    } else if (upOrOptions !== undefined) {
      opts = upOrOptions as SetCameraOptions;
      up = opts.up;
    }
    const cam = this.validateCamera(
      eye,
      target,
      up,
      opts.perspective ?? true,
      opts.fov ?? 35.0,
      opts.orthoHeight ?? 200.0
    );
    this._template.setCamera(cam.eye, cam.target, cam.up, {
      perspective: cam.perspective,
      fov: cam.fov,
      orthoHeight: cam.orthoHeight,
    });
  }

  /** Set the file/model UUID (`meta/meta.dat` `0x0066`); accepts 32 hex digits or 8-4-4-4-12. */
  setGuid(guid: string): void {
    this._template.options.modelGuid = archiveUuidBytes(guid);
  }

  /** Accept default document settings (`lengthUnit = 0`, `lengthPrecision = 3`); other values throw `SkpWriteError`. */
  setDocumentOptions(options: DocumentOptions = {}): void {
    const lengthUnit = options.lengthUnit ?? 0;
    const lengthPrecision = options.lengthPrecision ?? 3;
    const hasStyleItems =
      options.styleItems instanceof Map
        ? options.styleItems.size > 0
        : options.styleItems !== undefined && Object.keys(options.styleItems).length > 0;
    if (lengthUnit !== 0 || lengthPrecision !== 3 || hasStyleItems) {
      throw new SkpWriteError('VFF document options are not supported by the VFF writer yet');
    }
  }

  /** Attach or update named attribute dictionaries on the model root entity container. */
  setModelAttributes(
    attributes?: VffAttributeDict,
    attributeDictName = 'attributes',
    attributeDicts?: ReadonlyArray<readonly [string, VffAttributeDict]>
  ): void {
    this._root.addModelAttributes(
      resolveVffAttributeDicts(attributes, attributeDictName, attributeDicts)
    );
  }

  // -- Output --

  /** Encode and return the finished VFF `.skp` bytes. */
  toBytes(): Uint8Array {
    if (this._openDefinitions.size > 0) {
      const openBuilder = this._openDefinitions.values().next().value as VffComponentDefinitionBuilder;
      throw new SkpWriteError(
        `component definition ${JSON.stringify(openBuilder.name)} is still open - ` +
          'close it before saving the file'
      );
    }
    this._root.finalize();
    try {
      return this._template.build();
    } catch (err) {
      if (err instanceof SkpWriteError) throw err;
      throw new SkpWriteError(err instanceof Error ? err.message : String(err));
    }
  }

  /** Write the finished VFF `.skp` file to `path` (Node.js only). */
  save(path: string): void {
    if (typeof process === 'undefined' || !process.versions || !process.versions.node) {
      throw new Error(
        'VffBuilder.save is only supported in Node.js environments - use toBytes() elsewhere'
      );
    }
    const fs = nodeFs();
    fs.writeFileSync(path, Buffer.from(this.toBytes()));
  }
}

/** Alias for {@link VffBuilder}. */
export const SkpVffBuilder = VffBuilder;
export type SkpVffBuilder = VffBuilder;

/**
 * Open a new SketchUp 2021+ VFF `.skp` model builder, starting from the code-built
 * blank VFF document by default or extending `template` when provided.
 */
export function createVff(options?: CreateVffOptions): VffBuilder;
export function createVff(
  template: VffTemplateSource,
  options?: Omit<CreateVffOptions, 'template'>
): VffBuilder;
export function createVff(
  templateOrOptions?: VffTemplateSource | CreateVffOptions,
  maybeOptions?: Omit<CreateVffOptions, 'template'>
): VffBuilder {
  let template: VffTemplateSource | undefined;
  let opts: CreateVffOptions = {};
  if (templateOrOptions !== undefined) {
    if (isVffTemplateSource(templateOrOptions)) {
      template = templateOrOptions;
      opts = maybeOptions ?? {};
    } else {
      opts = templateOrOptions;
      template = opts.template;
    }
  }
  const internalOpts: VffTemplateInternalOptions = {};
  if (opts.guidSeed !== undefined) internalOpts.guidSeed = opts.guidSeed;
  if (opts.saveTime !== undefined) internalOpts.saveTime = opts.saveTime;
  if (opts.definitionTime !== undefined) internalOpts.definitionTime = opts.definitionTime;
  if (opts.modelGuid !== undefined) {
    internalOpts.modelGuid =
      typeof opts.modelGuid === 'string' ? archiveUuidBytes(opts.modelGuid) : opts.modelGuid;
  }

  const builder = new VffBuilder(template, internalOpts);
  const resolvedModelAttrs = resolveVffAttributeDicts(
    opts.attributes,
    opts.attributeDictName ?? 'attributes',
    opts.attributeDicts
  );
  if (resolvedModelAttrs.length > 0) {
    builder._root.addModelAttributes(resolvedModelAttrs);
  }
  return builder;
}
