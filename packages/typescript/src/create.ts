/**
 * Create new legacy-format (v17) `.skp` files from scratch.
 *
 * Ported from Python's `openskp.create` (`packages/python/src/openskp/create.py`)
 * - a genuine, from-scratch binary writer for the same MFC `CArchive`
 * object-stream format `legacy.ts` reads, built by inverting that reader's
 * own, already-proven decoding logic (the class-ref/back-ref protocol,
 * entity preambles, drawbase records) and constructing the empty SketchUp
 * 2017 document in code via `blank-document.ts`. No SketchUp SDK is called
 * at runtime and no SDK-written file or byte blob is bundled; this module
 * never links against or shells out to any proprietary library.
 *
 * **Scope (deliberately limited for this first version, matching Python's
 * own):** faces built directly from vertex coordinates, sharing vertices
 * and edges automatically wherever coordinates coincide exactly.
 * Solid-color and PNG/JPEG/TIFF-textured materials, named layers, reusable
 * component definitions with multiple positioned instances, and groups
 * are all supported. A definition can nest instances (or group instances)
 * of another, already-closed definition inside its own body. A face's
 * texture can be explicitly positioned (scaled/rotated/sheared/offset,
 * independently per side) instead of the default planar projection, on a
 * face of any orientation. Component definitions, instances, and faces
 * can carry custom key/value metadata (the same mechanism SketchUp's own
 * "dynamic component" attributes use). Circular faces (`addCircle`) and
 * partial arcs (`addArc`) are genuine `CArcCurve` entities, and freeform
 * polylines (`addPolyline`) are genuine `CCurve` entities. Faces support
 * one or more holes. `autoTriangulate` fan-splits a non-planar polygon
 * into real, always-planar triangles instead of throwing.
 *
 * Coordinates are in **inches** - SketchUp's own native internal unit for
 * this era of the format. Every new file opens in OpenSKP's default 3D
 * perspective start view (`eye = (90, -120, 80)`, `target = (0, 0, 0)`,
 * `fov = 35°`).
 *
 * **Empty-document construction.** `buildBlankV17()` in `blank-document.ts`
 * synthesizes the entire classic v17 empty document field by field in code
 * and returns both the serialized bytes and the named offsets and MFC
 * store-map slots where this module splices new records and renumbers
 * downstream object references.
 */
import {
  ATTR_ARRAY,
  ATTR_BOOL,
  ATTR_BYTE,
  ATTR_COLOR,
  ATTR_DOUBLE,
  ATTR_FLOAT,
  ATTR_INT32,
  ATTR_LENGTH,
  ATTR_NULL,
  ATTR_POINT3D,
  ATTR_SHORT,
  ATTR_STRING,
  ATTR_TIME,
  ATTR_VECTOR3D,
  BlankDocument,
  TypedAttributeValue,
  attrArray,
  attrBool,
  attrByte,
  attrColor,
  attrDouble,
  attrFloat,
  attrInt32,
  attrLength,
  attrNull,
  attrPoint3d,
  attrShort,
  attrString,
  attrTime,
  attrVector3d,
  buildBlankV17,
  encodeClassicAttrDicts,
  isTypedAttributeValue,
  packCameraBody,
  packSkFontBody,
} from './blank-document';

export {
  attrArray,
  attrBool,
  attrByte,
  attrColor,
  attrDouble,
  attrFloat,
  attrInt32,
  attrLength,
  attrNull,
  attrPoint3d,
  attrShort,
  attrString,
  attrTime,
  attrVector3d,
  isTypedAttributeValue,
};
export type { TypedAttributeValue };
import { nodeFs } from './node-builtins';
import { decodePngRgba } from './glb-textures';
import { faceUvBasis } from './model';

// This package has no hard dependency on @types/node (it targets the
// browser too), so - like index.ts's own SkpFile.open - Node-only globals
// used only by SkpBuilder.save() are declared `any` here rather than
// pulled in via @types/node.
declare const process: any;
declare const Buffer: any;

export type Point3 = [number, number, number];
/** Row-major 3x3 matrix, 9 values: [m00,m01,m02, m10,m11,m12, m20,m21,m22]. */
export type Matrix3x3 = [number, number, number, number, number, number, number, number, number];
/** A (world point, (u, v)) correspondence for explicit texture positioning
 * - see `addFace`'s `frontUv`/`backUv` options. */
export type UvPair = [Point3, [number, number]];
/** An alternative to a hand-derived `matrix3x3` for the common case of a
 * pure rotation - see `_rotationMatrix3x3`. */
export interface Rotation {
  axis: Point3;
  angleRadians: number;
}
/** Custom key/value metadata value - the same mechanism SketchUp's own
 * "dynamic component" attributes use. A whole-number value within signed
 * 32-bit range is stored as a compact int32; any other number (including
 * a large integer, matching what Python's writer would reject as an
 * out-of-range `int`) is stored as a float64. TypeScript has no
 * runtime-visible int/float distinction the way Python does, so unlike
 * Python's writer (which raises for an out-of-range `int` rather than
 * silently widening it) this widens instead - a deliberate, documented
 * judgment call. */
export type AttributeValue = string | number | TypedAttributeValue;
export type AttributeDict = Record<string, AttributeValue>;

/** Drawing properties for linear dimensions. */
export interface DimensionOptions {
  /** Layer slot (from `addLayer`); unset = Layer0. */
  layer?: number;
  hidden?: boolean;
  /** Text shown instead of the measured length (SketchUp's Dimension#text); empty = auto-computed measurement. */
  text?: string;
}

/** Drawing properties for section planes. */
export interface SectionPlaneOptions {
  /** Layer slot (from `addLayer`); unset = Layer0. */
  layer?: number;
  hidden?: boolean;
  locked?: boolean;
}

/** Text placement and drawing properties; point/leader are in owner-local inches. */
export interface TextOptions {
  layer?: number;
  hidden?: boolean;
  /** Zero with no screenPosition writes model text with a hidden leader (native type 2). */
  leaderType?: number;
  arrowType?: number;
  /** Normalized screen fractions for screen text; overrides leaderType. */
  screenPosition?: [number, number];
  /** Hide the leader without turning owner-local text into screen text. */
  displayLeader?: boolean;
}

/** Raised when a `.skp` file cannot be constructed. */
export class SkpWriteError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'SkpWriteError';
    Object.setPrototypeOf(this, SkpWriteError.prototype);
  }
}

// ---------------------------------------------------------------------
// Ground-truth constants - see create.py for how each was derived
// (diffing real SDK-authored files). Values copied verbatim; only the
// encoding is translated.
// ---------------------------------------------------------------------

const BLANK_DOC = buildBlankV17();

const MATERIAL_SCHEMA = 12;
const DIB_SCHEMA = 3;
const DEFINITION_SCHEMA = 11;
const INSTANCE_SCHEMA = 6;
const GROUP_SCHEMA = 1;
// UNVERIFIED - unlike every other schema constant here, not calibrated
// against a real SketchUp-authored file: no sample containing a CImage
// entity (File > Import > Image) was available (ported from the Python
// writer, same caveat there - see create.py's own comment). legacy.ts's
// image reader never branches on schema the way instance/group reading
// does, so this project's own reader round-trips correctly regardless of
// the exact value - this only affects whether real SketchUp accepts the
// file. Chosen to match INSTANCE_SCHEMA for the same reason as Python's
// _IMAGE_SCHEMA: CImage's read path always expects the trailing GUID
// unconditionally, the same "always present" shape CComponentInstance has.
const IMAGE_SCHEMA = 6;
const THUMBNAIL_SCHEMA = 1;
const LAYER_SCHEMA = 3;
const FTC_SCHEMA = 4;
const ARCCURVE_SCHEMA = 3;
const CCURVE_SCHEMA = 4;

const SECTIONPLANE_SCHEMA = 3;
const DIMENSIONLINEAR_SCHEMA = 6;
const SKFONT_SCHEMA = 1;
const TEXT_SCHEMA = 9;
const CONSTRUCTIONLINE_SCHEMA = 1;
const CONSTRUCTIONPOINT_SCHEMA = 0;
const VIEW_PAGE_SCHEMA = 13;
const PAGE_CAPTURE_ALL = 0x7f;

// 64x32 plain light-grey RGB PNG matching Python's create._scene_thumbnail_png().
// SketchUp re-renders scene thumbnails itself; it only needs a valid PNG here.
const SCENE_THUMBNAIL_PNG = new Uint8Array([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
  0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x20, 0x08, 0x02, 0x00, 0x00, 0x00, 0x2d, 0xff, 0xe9,
  0xd3, 0x00, 0x00, 0x00, 0x3f, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0xed, 0xcf, 0x31, 0x0d, 0x00,
  0x30, 0x0c, 0xc0, 0xb0, 0xf2, 0x47, 0x36, 0x58, 0x05, 0xb1, 0xc3, 0xaa, 0x14, 0x23, 0x48, 0xe6,
  0x1d, 0x37, 0x3a, 0xe0, 0x57, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03,
  0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03, 0x5a, 0x03,
  0x5a, 0x03, 0xda, 0x02, 0x59, 0x77, 0xc1, 0x0f, 0xfb, 0x62, 0x1f, 0x32, 0x00, 0x00, 0x00, 0x00,
  0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
]);

const SCENE_AXES_HEADER = new Uint8Array([
  0x01, 0, 0, 0, 0, 0, 0, 0, 0x01, 0x01, 0, 0, 0, 0, 0,
]);
const SCENE_AXES_DOUBLES: readonly number[] = [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1];
const SCENE_TAIL_FLAGS = new Uint8Array([0x00, 0x00, 0x01, 0x01, 0x01]);
const STYLE_DECL_PREFIX = [0xff, 0xff, 0x02, 0x00, 0x09, 0x00, 0x43, 0x53, 0x6b, 0x70, 0x53, 0x74, 0x79, 0x6c, 0x65];

export interface SetCameraOptions {
  up?: Point3;
  perspective?: boolean;
  fov?: number;
  orthoHeight?: number;
}

export interface AddSceneOptions extends SetCameraOptions {
  hiddenLayers?: Iterable<number>;
}

interface StoredCamera {
  eye: Point3;
  target: Point3;
  up: Point3;
  perspective: boolean;
  fov: number;
  orthoHeight: number;
}

interface StoredScene extends StoredCamera {
  name: string;
  hiddenLayers: number[];
}

/** Body of the `CCamera` record of a scene or of the model's start view. */
function storedCameraBody(camera: StoredCamera): Uint8Array {
  return packCameraBody({
    eye: camera.eye,
    target: camera.target,
    up: camera.up,
    clipNear: 1.0,
    clipFar: 1000.0,
    perspective: camera.perspective,
    fov: camera.fov,
    orthoHeight: camera.orthoHeight,
  });
}

interface SceneBlock {
  data: Uint8Array;
  slotsUsed: number;
  firstSceneSlot: number;
  styleSlot: number;
  styleClassSlot: number;
  nextPid: number;
}

const DEFAULT_DIM_FONT_PAYLOAD = packSkFontBody();

// Sentinel a CConstructionLine's start/end distance-parameter carries when
// unbounded in that direction - real SketchUp's own value, ground-truth
// verified against Sketchup::ConstructionLine#start/#end returning nil for
// that side.
const CLINE_INFINITE = 1e30;

/** Pre-declared class slots recorded when building the blank document's prefix. */
const CCAMERA_SLOT = BLANK_DOC.ccameraSlot;
const ATTR_CONTAINER_SLOT = BLANK_DOC.attrContainerSlot;
const ATTRIBUTE_NAMED_SLOT = BLANK_DOC.attributeNamedSlot;

/** Unit camera body serialized inside each CComponentDefinition's CThumbnail. */
const THUMBNAIL_CAMERA_BODY = packCameraBody({
  eye: [0.0, 0.0, 1.0],
  target: [0.0, 0.0, 0.0],
  up: [0.0, 1.0, 0.0],
  clipNear: 0.0,
  clipFar: 0.0,
  perspective: true,
  fov: 35.0,
  orthoHeight: 1.0,
});

/** The definition record's 22-byte "base block" - all zero except
 * offsets 3-4, matching the same 1,1 padding convention `drawbase`
 * already requires. */
const DEFINITION_BASE_BLOCK = [0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];

/** A face with no explicit texture positioning stores no
 * CFaceTextureCoords at all; this identity fills the *other* side's slot
 * when only one of front/back is explicitly positioned. */
const IDENTITY_UV_MATRIX: readonly number[] = [1, 0, 0, 0, 1, 0, 0, 0, 1];

// ---------------------------------------------------------------------
// Small math helpers - direct ports of create.py's module-level functions.
// ---------------------------------------------------------------------

function det3(m: number[][]): number {
  return (
    m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) -
    m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) +
    m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
  );
}

function solve3x3(a: number[][], b: number[]): [number, number, number] {
  const d = det3(a);
  if (Math.abs(d) < 1e-9) {
    throw new SkpWriteError(
      'the 3 texture-positioning points map to collinear (u, v) coordinates - ' +
        'cannot determine a texture mapping from them'
    );
  }
  const cols: number[] = [];
  for (let col = 0; col < 3; col++) {
    const ai = a.map((row) => row.slice());
    for (let r = 0; r < 3; r++) ai[r][col] = b[r];
    cols.push(det3(ai) / d);
  }
  return [cols[0], cols[1], cols[2]];
}

function cross(a: Point3, b: Point3): Point3 {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

function normalize3(v: Point3): Point3 {
  const length = Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
  if (length < 1e-9) {
    throw new SkpWriteError("cannot determine a texture-positioning basis: the face's first edge is degenerate");
  }
  return [v[0] / length, v[1] / length, v[2] / length];
}

/** The row-major 3x3 rotation matrix for rotating by `angleRadians`
 * (right-hand rule) around `axis` (need not be a unit vector) -
 * Rodrigues' rotation formula. */
function rotationMatrix3x3(axis: Point3, angleRadians: number): Matrix3x3 {
  const length = Math.sqrt(axis[0] ** 2 + axis[1] ** 2 + axis[2] ** 2);
  if (length < 1e-9) throw new SkpWriteError('rotation axis must not be the zero vector');
  const x = axis[0] / length;
  const y = axis[1] / length;
  const z = axis[2] / length;
  const c = Math.cos(angleRadians);
  const s = Math.sin(angleRadians);
  const t = 1.0 - c;
  return [
    t * x * x + c, t * x * y - s * z, t * x * z + s * y,
    t * x * y + s * z, t * y * y + c, t * y * z - s * x,
    t * x * z - s * y, t * y * z + s * x, t * z * z + c,
  ];
}

/** Shared by every addInstance/addGroup/addGroupInstance call -
 * `matrix3x3` and `rotation` are alternate ways to specify the same
 * underlying transform field, not two separate ones. */
function resolveMatrix3x3(matrix3x3?: Matrix3x3, rotation?: Rotation): Matrix3x3 | undefined {
  if (matrix3x3 !== undefined && rotation !== undefined) {
    throw new SkpWriteError('pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3');
  }
  if (rotation !== undefined) return rotationMatrix3x3(rotation.axis, rotation.angleRadians);
  return matrix3x3;
}

/** `resolveMatrix3x3`, after rejecting a placement whose translation, matrix,
 * or rotation holds a NaN or an infinite number. */
function resolvePlacement(
  translation: Point3,
  matrix3x3?: Matrix3x3,
  rotation?: Rotation
): Matrix3x3 | undefined {
  if (rotation !== undefined) {
    const { axis, angleRadians } = rotation;
    if (
      !Number.isFinite(axis[0]) ||
      !Number.isFinite(axis[1]) ||
      !Number.isFinite(axis[2]) ||
      !Number.isFinite(angleRadians)
    ) {
      throw new SkpWriteError('rotation axis and angle must contain only finite numbers');
    }
  }
  const matrix = resolveMatrix3x3(matrix3x3, rotation);
  if (matrix !== undefined) {
    for (let i = 0; i < matrix.length; i++) {
      if (!Number.isFinite(matrix[i])) {
        throw new SkpWriteError('matrix3x3 must contain only finite numbers');
      }
    }
  }
  if (
    !Number.isFinite(translation[0]) ||
    !Number.isFinite(translation[1]) ||
    !Number.isFinite(translation[2])
  ) {
    throw new SkpWriteError('translation must contain only finite numbers');
  }
  return matrix;
}

/** Reject a circle or arc whose centre, normal, radius or angles hold a NaN
 * or an infinite number. `normal` is the normalized one: a non-finite input
 * normal normalizes to NaN. */
function checkFiniteCurve(
  center: Point3,
  normal: Point3,
  radius: number,
  ...angles: number[]
): void {
  if (!Number.isFinite(center[0]) || !Number.isFinite(center[1]) || !Number.isFinite(center[2])) {
    throw new SkpWriteError('a curve centre must contain only finite numbers');
  }
  if (!Number.isFinite(normal[0]) || !Number.isFinite(normal[1]) || !Number.isFinite(normal[2])) {
    throw new SkpWriteError('a curve normal must contain only finite numbers');
  }
  if (!Number.isFinite(radius)) {
    throw new SkpWriteError('a curve radius must be finite');
  }
  for (const a of angles) {
    if (!Number.isFinite(a)) {
      throw new SkpWriteError('arc angles must contain only finite numbers');
    }
  }
}

function finitePoints(points: readonly Point3[], label: string): Point3[] {
  const out: Point3[] = [];
  for (const p of points) {
    const pt = toPoint3(p);
    if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) {
      throw new SkpWriteError(`${label} point coordinate must be finite, got (${pt[0]}, ${pt[1]}, ${pt[2]})`);
    }
    out.push(pt);
  }
  return out;
}

/** Turn `(point, (u, v))` pins from tiles into texture-space inches so
 * SketchUp's read-side division by `(appliedWidth, appliedHeight)` lands
 * back on `(u, v)`. */
function scalePins(
  pins: readonly UvPair[] | undefined,
  size: readonly [number, number] | undefined
): readonly UvPair[] | undefined {
  if (pins === undefined || size === undefined) return pins;
  const [w, h] = size;
  if (w === 1.0 && h === 1.0) return pins;
  return pins.map(([pt, [u, v]]): UvPair => [pt, [u * w, v * h]]);
}

/** An arbitrary orthonormal in-plane basis (U, W) for a circle/arc's
 * plane, given only its normal. */
function circleBasis(normal: Point3): [Point3, Point3] {
  const seed: Point3 = Math.abs(normal[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
  const dot = seed[0] * normal[0] + seed[1] * normal[1] + seed[2] * normal[2];
  const uRaw: Point3 = [seed[0] - dot * normal[0], seed[1] - dot * normal[1], seed[2] - dot * normal[2]];
  const u = normalize3(uRaw);
  const w = normalize3(cross(normal, u));
  return [u, w];
}

function positiveRadius(radius: number): number {
  if (radius <= 0) {
    throw new SkpWriteError(`a curve radius must be positive, got ${radius}`);
  }
  return radius;
}

function circlePoints(center: Point3, radius: number, numSegments: number, u: Point3, w: Point3): Point3[] {
  const pts: Point3[] = [];
  for (let i = 0; i < numSegments; i++) {
    const angle = (2.0 * Math.PI * i) / numSegments;
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    pts.push([
      center[0] + radius * (c * u[0] + s * w[0]),
      center[1] + radius * (c * u[1] + s * w[1]),
      center[2] + radius * (c * u[2] + s * w[2]),
    ]);
  }
  return pts;
}

/** The `numSegments + 1` points (both endpoints included) tracing a
 * PARTIAL arc from `startAngle` to `endAngle`. */
function arcPoints(
  center: Point3, radius: number, numSegments: number, u: Point3, w: Point3,
  startAngle: number, endAngle: number
): Point3[] {
  const pts: Point3[] = [];
  for (let i = 0; i <= numSegments; i++) {
    const angle = startAngle + ((endAngle - startAngle) * i) / numSegments;
    const c = Math.cos(angle);
    const s = Math.sin(angle);
    pts.push([
      center[0] + radius * (c * u[0] + s * w[0]),
      center[1] + radius * (c * u[1] + s * w[1]),
      center[2] + radius * (c * u[2] + s * w[2]),
    ]);
  }
  return pts;
}

/** Fit the 3x3 UV-to-world affine matrix real SketchUp stores for a
 * positioned texture, from exactly 3 (world point, (u, v))
 * correspondences. */
function solveUvMatrix(pairs: readonly UvPair[], basis: [Point3, Point3]): number[] {
  if (pairs.length !== 3) throw new SkpWriteError('texture positioning needs exactly 3 (point, uv) pairs');
  const [uAxis, wAxis] = basis;
  const a = pairs.map(([, uv]) => [uv[0], uv[1], 1.0]);
  const bx = pairs.map(([pt]) => pt[0] * uAxis[0] + pt[1] * uAxis[1] + pt[2] * uAxis[2]);
  const by = pairs.map(([pt]) => pt[0] * wAxis[0] + pt[1] * wAxis[1] + pt[2] * wAxis[2]);
  const [a0, c0, e0] = solve3x3(a, bx);
  const [b0, d0, f0] = solve3x3(a, by);
  return [a0, b0, 0.0, c0, d0, 0.0, e0, f0, 1.0];
}

function uvMatrixForFace(pairs: readonly UvPair[], normal: Point3): number[] {
  const { xr, yr } = faceUvBasis(normal);
  return solveUvMatrix(pairs, [xr, yr]);
}

// ---------------------------------------------------------------------
// Byte-level helpers.
// ---------------------------------------------------------------------

/**
 * Growable byte buffer for the archive writers. A plain `number[]` costs
 * about 9 bytes of heap per file byte (one boxed element each) and
 * `toBytes()` then copied the whole archive twice more, so a 60 MB write
 * needed ~1.7 GB of transient heap. A `Uint8Array` that doubles on demand
 * keeps it at file size, with identical output.
 *
 * `push(...values)` is for the record writers' few-byte writes (a u32, an
 * f64, a string header). Whole buffers go through `append`: spreading a
 * large buffer into a call blows the engine's argument limit (~100k,
 * engine-dependent), the real bug the old `appendAll` loop existed to
 * avoid when `toBytes()` spliced multi-hundred-KB buffers together.
 */
class GrowableBytes {
  buf: Uint8Array;
  length = 0;
  constructor(capacity = 1 << 16) {
    this.buf = new Uint8Array(capacity);
  }
  private reserve(extra: number): void {
    const needed = this.length + extra;
    if (needed <= this.buf.length) return;
    let capacity = this.buf.length * 2;
    while (capacity < needed) capacity *= 2;
    const next = new Uint8Array(capacity);
    next.set(this.buf.subarray(0, this.length));
    this.buf = next;
  }
  push(...values: number[]): void {
    this.reserve(values.length);
    const buf = this.buf;
    let n = this.length;
    for (let i = 0; i < values.length; i++) buf[n++] = values[i];
    this.length = n;
  }
  append(src: ArrayLike<number>): void {
    this.reserve(src.length);
    this.buf.set(src instanceof Uint8Array ? src : Uint8Array.from(src), this.length);
    this.length += src.length;
  }
  /** The bytes written so far, without copying. */
  view(): Uint8Array {
    return this.buf.subarray(0, this.length);
  }
}

function f32Bytes(v: number): number[] {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setFloat32(0, v, true);
  return Array.from(b);
}

function f64Bytes(v: number): number[] {
  const b = new Uint8Array(8);
  new DataView(b.buffer).setFloat64(0, v, true);
  return Array.from(b);
}

function u32Bytes(v: number): number[] {
  return [v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff];
}

function readU16(buf: number[], pos: number): number {
  return (buf[pos] | (buf[pos + 1] << 8)) & 0xffff;
}

function readU32(buf: ArrayLike<number>, pos: number): number {
  return (buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16) | (buf[pos + 3] << 24)) >>> 0;
}

function readU64(buf: ArrayLike<number>, pos: number): number {
  return readU32(buf, pos) + readU32(buf, pos + 4) * 0x100000000;
}

function writeU16At(buf: number[], pos: number, v: number): void {
  buf[pos] = v & 0xff;
  buf[pos + 1] = (v >> 8) & 0xff;
}

function writeU32At(buf: number[] | Uint8Array, pos: number, v: number): void {
  const b = u32Bytes(v);
  buf[pos] = b[0];
  buf[pos + 1] = b[1];
  buf[pos + 2] = b[2];
  buf[pos + 3] = b[3];
}

function writeU64At(buf: number[] | Uint8Array, pos: number, v: number): void {
  writeU32At(buf, pos, v >>> 0);
  writeU32At(buf, pos + 4, Math.floor(v / 0x100000000) >>> 0);
}

/** Renumber the u16 archive slot-reference at `pos` by `shift`,
 * preserving the 0x8000 class-ref tag bit if the reference carries one.
 * Widens to the 6-byte escape form (same encoding
 * `newOfKnownClass`/`writeBackref` use, same `< 0x7FFF` boundary) if the
 * shifted slot would land at or past 0x7FFF - masking it back into 15
 * bits instead of widening would silently renumber it to the wrong slot,
 * corrupting whatever it points to. Returns the number of bytes the
 * field grew by (0 or 4). */
function shiftRef(buf: number[], pos: number, shift: number): number {
  const u16 = readU16(buf, pos);
  const tagBit = u16 & 0x8000;
  const slot = u16 & 0x7fff;
  const newSlot = slot + shift;
  if (newSlot < 0x7fff) {
    writeU16At(buf, pos, tagBit | newSlot);
    return 0;
  }
  const val = tagBit ? (0x80000000 | newSlot) >>> 0 : newSlot;
  buf.splice(pos, 2, 0xff, 0x7f, ...u32Bytes(val));
  return 4;
}

function backrefBytes(slot: number): Uint8Array {
  if (slot < 0x7fff) {
    return new Uint8Array([slot & 0xff, (slot >> 8) & 0xff]);
  }
  const b = u32Bytes(slot);
  return new Uint8Array([0xff, 0x7f, b[0], b[1], b[2], b[3]]);
}

function defaultSceneUp(eye: Point3, target: Point3): Point3 {
  const dx = target[0] - eye[0];
  const dy = target[1] - eye[1];
  const dz = target[2] - eye[2];
  const len = Math.hypot(dx, dy, dz);
  if (len === 0 || !Number.isFinite(len)) {
    throw new SkpWriteError('scene camera eye and target coincide');
  }
  const nx = dx / len;
  const ny = dy / len;
  const nz = dz / len;
  const ux = -nz * nx;
  const uy = -nz * ny;
  const uz = 1.0 - nz * nz;
  const ulen = Math.hypot(ux, uy, uz);
  if (ulen < 1e-9) return [0.0, 1.0, 0.0];
  return [ux / ulen, uy / ulen, uz / ulen];
}

function checkNoUnpairedSurrogateText(text: string, label: string): void {
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= text.length || text.charCodeAt(i + 1) < 0xdc00 || text.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError(`${label} is not valid text: unpaired UTF-16 surrogate`);
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new SkpWriteError(`${label} is not valid text: unpaired UTF-16 surrogate`);
    }
  }
}

function randomGuidBytes(): number[] {
  const bytes = new Uint8Array(16);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant
  return Array.from(bytes);
}

function archiveUuid(value?: string): number[] {
  let bytes: number[];
  if (!value) {
    bytes = randomGuidBytes();
  } else {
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
      hex = value.slice(0, 8) + value.slice(9, 13) + value.slice(14, 18) + value.slice(19, 23) + value.slice(24);
    } else {
      throw new SkpWriteError('GUID must contain 32 hex digits or use 8-4-4-4-12 notation');
    }
    if (!/^[0-9a-fA-F]{32}$/.test(hex)) {
      throw new SkpWriteError('GUID contains a non-hex digit');
    }
    bytes = [];
    for (let i = 0; i < 16; i++) {
      bytes.push(parseInt(hex.slice(2 * i, 2 * i + 2), 16));
    }
  }
  const order = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
  return order.map((idx) => bytes[idx]);
}

/** CDib's format tag for the image formats real SketchUp embeds as the
 * source file's bytes verbatim inside a classic `CDib` object: PNG (4),
 * JPEG (1), and little- or big-endian TIFF (3), confirmed against
 * SDK-authored classic files. */
function detectImageSubtype(imageBytes: Uint8Array): number {
  if (
    imageBytes.length >= 8 &&
    imageBytes[0] === 0x89 && imageBytes[1] === 0x50 && imageBytes[2] === 0x4e && imageBytes[3] === 0x47 &&
    imageBytes[4] === 0x0d && imageBytes[5] === 0x0a && imageBytes[6] === 0x1a && imageBytes[7] === 0x0a
  ) {
    return 4;
  }
  if (imageBytes.length >= 3 && imageBytes[0] === 0xff && imageBytes[1] === 0xd8 && imageBytes[2] === 0xff) {
    return 1;
  }
  if (
    imageBytes.length >= 4 &&
    ((imageBytes[0] === 0x49 && imageBytes[1] === 0x49 && imageBytes[2] === 0x2a && imageBytes[3] === 0x00) ||
      (imageBytes[0] === 0x4d && imageBytes[1] === 0x4d && imageBytes[2] === 0x00 && imageBytes[3] === 0x2a))
  ) {
    return 3;
  }
  throw new SkpWriteError(
    'unrecognized image format - only PNG, JPEG, and TIFF textures are supported ' +
      "(detected from the file's own magic bytes, not its extension)"
  );
}

function vertexKey(p: Point3): string {
  return `${p[0]}|${p[1]}|${p[2]}`;
}

function edgeKey(a: number, b: number): string {
  return a < b ? `${a}_${b}` : `${b}_${a}`;
}

interface CurveParams {
  center: Point3;
  normal: Point3;
  xaxis: Point3;
  startAngle: number;
  endAngle: number;
  radius: number;
  numSegments: number;
}

/** Write-side mirror of legacy.ts's archive slot/class-ref bookkeeping -
 * emits the same MFC CArchive tag protocol (0xFFFF new-class,
 * 0x8000|slot short class-ref, plain u16 back-ref) that legacy.ts
 * decodes, inverted for writing. */
class ArchiveWriter {
  nextSlot: number;
  classSlot: Record<string, number>;
  nextPid: number;
  bytes = new GrowableBytes();

  // One CSkFont per file, serialized inline at the first dimension/text's
  // font field (exactly as SketchUp writes it) and re-used by back-ref
  // afterwards - see writeDimension/writeText.
  dimFontSlot: number | null = null;
  private dimFontPayload: Uint8Array;

  constructor(
    nextSlot: number,
    classSlot: Record<string, number>,
    nextPid = 1,
    dimFontPayload: Uint8Array = DEFAULT_DIM_FONT_PAYLOAD
  ) {
    this.nextSlot = nextSlot;
    this.classSlot = { ...classSlot };
    this.nextPid = nextPid;
    this.dimFontPayload = dimFontPayload;
  }

  get length(): number {
    return this.bytes.length;
  }

  private alloc(): number {
    const s = this.nextSlot;
    this.nextSlot += 1;
    return s;
  }

  private allocPid(): number {
    const p = this.nextPid;
    this.nextPid += 1;
    return p;
  }

  private pushU8(v: number): void {
    this.bytes.push(v & 0xff);
  }

  private pushU16(v: number): void {
    this.bytes.push(v & 0xff, (v >> 8) & 0xff);
  }

  private pushU32(v: number): void {
    this.bytes.push(...u32Bytes(v));
  }

  private pushI16(v: number): void {
    this.pushU16(v & 0xffff);
  }

  private pushI32(v: number): void {
    this.pushU32(v);
  }

  private pushF32(v: number): void {
    this.bytes.push(...f32Bytes(v));
  }

  private pushF64(v: number): void {
    this.bytes.push(...f64Bytes(v));
  }

  private pushBytes(arr: ArrayLike<number>): void {
    for (let i = 0; i < arr.length; i++) this.bytes.push(arr[i]);
  }

  private pushZeros(n: number): void {
    for (let i = 0; i < n; i++) this.bytes.push(0);
  }

  private patchU32(pos: number, v: number): void {
    writeU32At(this.bytes.buf, pos, v);
  }

  newOfKnownClass(className: string, schema?: number): number {
    if (!(className in this.classSlot)) {
      if (schema === undefined) throw new SkpWriteError(`${className} not yet declared and no schema given`);
      this.pushU16(0xffff);
      this.pushU16(schema);
      this.pushU16(className.length);
      for (let i = 0; i < className.length; i++) this.bytes.push(className.charCodeAt(i) & 0xff);
      this.classSlot[className] = this.alloc();
      return this.alloc();
    }
    const slot = this.classSlot[className];
    // slot === 0x7FFF is deliberately excluded from the short form even
    // though it numerically fits in 15 bits: 0x8000 | 0x7FFF === 0xFFFF,
    // which legacy.ts's reader checks for "new class declaration" BEFORE
    // it ever checks the class-ref high bit - a class landing at exactly
    // that slot would be silently misinterpreted as the start of a bogus
    // class record, desyncing every read after it. The escape form has
    // no such collision.
    if (slot < 0x7fff) {
      this.pushU16(0x8000 | slot);
    } else {
      this.pushU16(0x7fff);
      this.pushU32(0x80000000 | slot);
    }
    return this.alloc();
  }

  private writeNull(): void {
    this.pushU16(0);
  }

  writeBackref(slot: number): void {
    // Same exclusion as newOfKnownClass, for the plain (no class-ref bit)
    // case: a bare slot value of 0x7FFF is indistinguishable from the
    // big-tag escape marker itself.
    if (slot < 0x7fff) {
      this.pushU16(slot);
    } else {
      this.pushU16(0x7fff);
      this.pushU32(slot);
    }
  }

  private encodePid(pid: number): number[] {
    let mask = 0;
    const pidBytes: number[] = [];
    let p = pid;
    for (let bit = 0; bit < 8; bit++) {
      const byteVal = p % 256;
      p = Math.floor(p / 256);
      if (byteVal) {
        mask |= 1 << bit;
        pidBytes.push(byteVal);
      }
    }
    return [mask, ...pidBytes];
  }

  preamble(pid?: number, realAttrs = false): void {
    if (realAttrs) {
      // Ground truth: CComponentDefinition and CComponentInstance both
      // reference a real (but childless) CAttributeContainer here instead
      // of the null pointer every other entity uses.
      this.pushU16(0x8000 | ATTR_CONTAINER_SLOT);
      this.alloc(); // a class-ref always allocates a new object slot, even a bookkeeping-only one
      this.pushZeros(3); // the container's own nested preamble: null attrs (2) + mask=0 (1)
      this.pushU16(0); // empty children-list terminator
    } else {
      this.writeNull(); // no CAttributeContainer
    }
    const realPid = pid === undefined ? this.allocPid() : pid;
    this.pushBytes(this.encodePid(realPid));
  }

  preambleWithRealAttrs(
    frontMatrix?: readonly number[],
    backMatrix?: readonly number[],
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [],
    pid?: number
  ): void {
    this.pushU16(0x8000 | ATTR_CONTAINER_SLOT);
    this.alloc();
    this.pushZeros(3);
    for (const [dictName, entries] of attributeDicts) {
      this.writeAttributeDict(dictName, entries);
    }
    if (frontMatrix !== undefined || backMatrix !== undefined) {
      this.writeFaceTextureCoords(frontMatrix, backMatrix);
    }
    this.writeNull(); // children-list terminator
    const realPid = pid === undefined ? this.allocPid() : pid;
    this.pushBytes(this.encodePid(realPid));
  }

  private validateSingleAttributeValue(key: string, value: AttributeValue, depth = 0): void {
    if (depth > 64) {
      throw new SkpWriteError(`attribute ${JSON.stringify(key)}: array nesting exceeds maximum depth`);
    }
    if (typeof value === 'boolean') {
      throw new SkpWriteError(
        `attribute ${JSON.stringify(key)}: bool is not a supported bare value type - use 0/1 or attrBool(...) instead`
      );
    }
    if (typeof value === 'string') return;
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) {
        throw new SkpWriteError(`attribute ${JSON.stringify(key)}: non-finite float ${value}`);
      }
      return;
    }
    if (isTypedAttributeValue(value)) {
      switch (value.kind) {
        case 'null':
        case 'bool':
        case 'string':
          return;
        case 'byte':
          if (!Number.isInteger(value.value) || value.value < 0 || value.value > 0xff) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: byte ${value.value} is out of 0..255 range`);
          }
          return;
        case 'short':
          if (!Number.isInteger(value.value) || value.value < -32768 || value.value > 32767) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: int16 ${value.value} is out of signed 16-bit range`);
          }
          return;
        case 'int32':
          if (!Number.isInteger(value.value) || value.value < -(2 ** 31) || value.value >= 2 ** 31) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: int32 ${value.value} is out of signed 32-bit range`);
          }
          return;
        case 'time':
          if (!Number.isInteger(value.value) || value.value < 0 || value.value >= 2 ** 32) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: Timestamp ${value.value} is out of unsigned 32-bit range`);
          }
          return;
        case 'float':
        case 'double':
        case 'length':
          if (!Number.isFinite(value.value)) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: non-finite float ${value.value}`);
          }
          return;
        case 'color':
          if (
            value.value.length !== 4 ||
            !value.value.every((c) => Number.isInteger(c) && c >= 0 && c <= 255)
          ) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: color channels must be 4 integers in 0..255`);
          }
          return;
        case 'point3d':
        case 'vector3d':
          if (value.value.length !== 3 || !value.value.every(Number.isFinite)) {
            throw new SkpWriteError(`attribute ${JSON.stringify(key)}: ${value.kind} must contain 3 finite numbers`);
          }
          return;
        case 'array':
          for (const item of value.items) {
            this.validateSingleAttributeValue(key, item, depth + 1);
          }
          return;
      }
    }
    throw new SkpWriteError(`attribute ${JSON.stringify(key)}: unsupported value type`);
  }

  /** Shares writeAttributeDict's own exact validation rules so a caller
   * can check every attribute dict a multi-part write will need BEFORE
   * that write starts mutating this.bytes. */
  validateAttributeEntries(entries: AttributeDict): void {
    for (const [key, value] of Object.entries(entries)) {
      this.validateSingleAttributeValue(key, value, 0);
    }
  }

  private writeSingleAttributeValue(value: AttributeValue): void {
    if (typeof value === 'string') {
      this.pushU8(ATTR_STRING);
      this.writeStr(value);
      return;
    }
    if (typeof value === 'number') {
      if (Number.isInteger(value) && value >= -(2 ** 31) && value < 2 ** 31) {
        this.pushU8(ATTR_INT32);
        this.pushI32(value);
      } else {
        this.pushU8(ATTR_DOUBLE);
        this.pushF64(value);
      }
      return;
    }
    switch (value.kind) {
      case 'null':
        this.pushU8(ATTR_NULL);
        return;
      case 'byte':
        this.pushU8(ATTR_BYTE);
        this.pushU8(value.value);
        return;
      case 'short':
        this.pushU8(ATTR_SHORT);
        this.pushI16(value.value);
        return;
      case 'int32':
        this.pushU8(ATTR_INT32);
        this.pushI32(value.value);
        return;
      case 'float':
        this.pushU8(ATTR_FLOAT);
        this.pushF32(value.value);
        return;
      case 'double':
        this.pushU8(ATTR_DOUBLE);
        this.pushF64(value.value);
        return;
      case 'bool':
        this.pushU8(ATTR_BOOL);
        this.pushU8(value.value ? 1 : 0);
        return;
      case 'color':
        this.pushU8(ATTR_COLOR);
        this.pushBytes(value.value);
        return;
      case 'time':
        this.pushU8(ATTR_TIME);
        this.pushU32(value.value >>> 0);
        return;
      case 'string':
        this.pushU8(ATTR_STRING);
        this.writeStr(value.value);
        return;
      case 'array':
        this.pushU8(ATTR_ARRAY);
        this.pushU32(value.items.length);
        for (const item of value.items) {
          this.writeSingleAttributeValue(item);
        }
        return;
      case 'length':
        this.pushU8(ATTR_LENGTH);
        this.pushF64(value.value);
        return;
      case 'point3d':
        this.pushU8(ATTR_POINT3D);
        this.pushF64(value.value[0]);
        this.pushF64(value.value[1]);
        this.pushF64(value.value[2]);
        return;
      case 'vector3d':
        this.pushU8(ATTR_VECTOR3D);
        this.pushF64(value.value[0]);
        this.pushF64(value.value[1]);
        this.pushF64(value.value[2]);
        return;
    }
  }

  writeAttributeDict(dictName: string, entries: AttributeDict): void {
    // Unlike every other class this project declares, CAttributeNamed is
    // already pre-declared in the scaffold's own prefix, so this always
    // writes a short class-ref, never a fresh 0xFFFF declaration.
    this.pushU16(0x8000 | ATTRIBUTE_NAMED_SLOT);
    this.alloc();
    this.pushZeros(3); // this dict's own preamble: null attrs (2) + mask=0 (1), pid=0
    this.pushU32(0); // ground truth: read and discarded by legacy.ts's reader too
    this.validateAttributeEntries(entries);
    this.writeStr(dictName);
    for (const [key, value] of Object.entries(entries)) {
      this.writeStr(key);
      this.writeSingleAttributeValue(value);
    }
    this.writeStr(''); // empty-key terminator
    this.pushU32(0); // ground truth: read and discarded by legacy.ts's reader too
  }

  /** Write one CFaceTextureCoords record. `frontMatrix`/`backMatrix` are
   * the 9-value row-major UV-to-world affine matrices from
   * uvMatrixForFace, or undefined for a side that isn't explicitly
   * positioned (written as identity). */
  writeFaceTextureCoords(frontMatrix?: readonly number[], backMatrix?: readonly number[]): void {
    this.newOfKnownClass('CFaceTextureCoords', FTC_SCHEMA);
    this.preamble(0);
    this.pushU32(0); // ground truth: read and discarded by legacy.ts's reader too
    const ks = new Array(24).fill(0);
    const front = frontMatrix ?? IDENTITY_UV_MATRIX;
    const back = backMatrix ?? IDENTITY_UV_MATRIX;
    for (let i = 0; i < 9; i++) ks[i] = front[i];
    for (let i = 0; i < 9; i++) ks[12 + i] = back[i];
    for (const v of ks) this.pushF64(v);
    this.pushU32(0); // front pin count - this writer always emits a solved matrix, never raw pins
    this.pushU32(0); // back pin count
    this.pushU32(frontMatrix !== undefined ? 1 : 0); // fflags bit 0: front painted/positioned
    this.pushU32(backMatrix !== undefined ? 1 : 0); // bflags bit 0: back painted/positioned
  }

  private drawbase(mat = 0, layer = 0, hidden = false, soft = false, smooth = false, locked = false): void {
    const b = new Array(10).fill(0);
    b[0] = mat & 0xff;
    b[1] = (mat >> 8) & 0xff;
    b[2] = hidden ? 1 : 0;
    // offsets 3-4: legacy.ts's reader documents these as unused padding,
    // but real SketchUp silently drops any entity whose drawbase has
    // them zeroed - ground-truth-confirmed. Must be 1, 1.
    b[3] = 1;
    b[4] = 1;
    b[5] = soft ? 1 : 0;
    b[6] = smooth ? 1 : 0;
    b[7] = locked ? 1 : 0;
    b[8] = layer & 0xff;
    b[9] = (layer >> 8) & 0xff;
    this.pushBytes(b);
  }

  private writeVertex(point: Point3): number {
    const slot = this.newOfKnownClass('CVertex', 0);
    this.preamble();
    this.pushF64(point[0]);
    this.pushF64(point[1]);
    this.pushF64(point[2]);
    return slot;
  }

  /** Write one CArcCurve record and return its slot - the shared
   * geometric-parameter object a circle/arc's straight CEdge segments
   * each carry a backref to. `xaxis` is the arc's own fixed 0-angle
   * reference direction (a unit vector times radius, in the plane
   * perpendicular to normal) - startAngle/endAngle are offsets from it. */
  writeArcCurve(p: CurveParams): number {
    if (!(p.numSegments >= 0 && p.numSegments <= 0xff)) {
      throw new SkpWriteError(`num_segments must be between 0 and 255, got ${p.numSegments}`);
    }
    const slot = this.newOfKnownClass('CArcCurve', ARCCURVE_SCHEMA);
    this.preamble();
    this.pushBytes([0, p.numSegments, 0, 0, 0]);
    // The trailing three doubles are the arc's y axis, normal x xaxis.
    const [nx, ny, nz] = p.normal;
    const [xx, xy, xz] = p.xaxis;
    const yaxis = [ny * xz - nz * xy, nz * xx - nx * xz, nx * xy - ny * xx];
    const values = [...p.center, ...p.normal, ...p.xaxis, p.startAngle, p.endAngle, ...yaxis];
    for (const v of values) this.pushF64(v);
    return slot;
  }

  /** Write one CCurve record and return its slot - a freeform polyline
   * curve grouping: a labeled set of already-straight CEdge segments,
   * with no geometric data of its own beyond how many edges share it. */
  writeCurve(numEdges: number): number {
    const slot = this.newOfKnownClass('CCurve', CCURVE_SCHEMA);
    this.preamble();
    this.pushU8(1);
    this.pushU32(numEdges);
    return slot;
  }

  private writeStr(s: string): void {
    const n = s.length;
    if (n >= 0xffffffff) throw new SkpWriteError('string too long to encode');
    this.bytes.push(0xff, 0xfe, 0xff);
    if (n < 0xff) {
      this.bytes.push(n);
    } else if (n < 0xfffe) {
      this.bytes.push(0xff);
      this.pushU16(n);
    } else {
      this.bytes.push(0xff);
      this.pushU16(0xffff);
      this.pushU32(n);
    }
    for (let i = 0; i < n; i++) {
      const c = s.charCodeAt(i);
      this.bytes.push(c & 0xff, (c >> 8) & 0xff);
    }
  }

  /** Write the first dimension/text's CSkFont record inline, or back-ref
   * the one already written earlier in this file - shared 1-per-file
   * state, same as create.py's own `_dim_font_slot`. */
  private writeDimFontRef(): void {
    if (this.dimFontSlot === null) {
      this.dimFontSlot = this.newOfKnownClass('CSkFont', SKFONT_SCHEMA);
      this.pushBytes(this.dimFontPayload);
    } else {
      this.writeBackref(this.dimFontSlot);
    }
  }

  /** Add a FREE linear dimension between two explicit points (inches,
   * world space). `offset` is the dimension line's offset from the
   * measured segment, in inches (signed).
   *
   * The record layout is the byte-exact one the real SketchUp SDK writes
   * for free dimensions (generated via SketchUpAPI and harvested - see
   * docs/dimension-record-notes.md): connection type 1 with the point
   * stored inline in each connection block and null object refs. Free
   * dimensions render in any orientation; anchored (type 2) dimensions are
   * a future refinement. */
  writeDimension(
    p1: Point3,
    p2: Point3,
    offset = 10.0,
    offsetVector?: Point3,
    options: DimensionOptions = {}
  ): void {
    let normal: Point3 = [0.0, 0.0, 1.0];
    let xaxis: Point3 = [1.0, 0.0, 0.0];
    let resolvedOffset = offset;
    if (offsetVector !== undefined) {
      for (let i = 0; i < 3; i++) {
        if (!Number.isFinite(p1[i]) || !Number.isFinite(p2[i]) || !Number.isFinite(offsetVector[i])) {
          throw new SkpWriteError('addDimension coordinates must be finite');
        }
      }
      if (p1[0] === p2[0] && p1[1] === p2[1] && p1[2] === p2[2]) {
        throw new SkpWriteError('addDimension endpoints coincide');
      }
      const dx = p2[0] - p1[0];
      const dy = p2[1] - p1[1];
      const dz = p2[2] - p1[2];
      const length = Math.hypot(dx, dy, dz);
      if (!Number.isFinite(length) || length === 0) {
        throw new SkpWriteError('addDimension segment length must be finite and nonzero');
      }
      xaxis = [dx / length, dy / length, dz / length];
      const nx = xaxis[1] * offsetVector[2] - xaxis[2] * offsetVector[1];
      const ny = xaxis[2] * offsetVector[0] - xaxis[0] * offsetVector[2];
      const nz = xaxis[0] * offsetVector[1] - xaxis[1] * offsetVector[0];
      resolvedOffset = Math.hypot(nx, ny, nz);
      if (!Number.isFinite(resolvedOffset)) {
        throw new SkpWriteError('addDimension offset must be finite');
      }
      if (resolvedOffset > 0) {
        normal = [nx / resolvedOffset, ny / resolvedOffset, nz / resolvedOffset];
      } else {
        const seed: Point3 = Math.abs(xaxis[2]) < 0.9 ? [0.0, 0.0, 1.0] : [0.0, 1.0, 0.0];
        const cx = xaxis[1] * seed[2] - xaxis[2] * seed[1];
        const cy = xaxis[2] * seed[0] - xaxis[0] * seed[2];
        const cz = xaxis[0] * seed[1] - xaxis[1] * seed[0];
        const clen = Math.hypot(cx, cy, cz);
        normal = [cx / clen, cy / clen, cz / clen];
      }
    } else {
      if (!Number.isFinite(p1[0]) || !Number.isFinite(p1[1]) || !Number.isFinite(p1[2]) ||
          !Number.isFinite(p2[0]) || !Number.isFinite(p2[1]) || !Number.isFinite(p2[2]) ||
          !Number.isFinite(resolvedOffset)) {
        throw new SkpWriteError('addDimension coordinates must be finite');
      }
      if (p1[0] === p2[0] && p1[1] === p2[1] && p1[2] === p2[2]) {
        throw new SkpWriteError('addDimension endpoints coincide');
      }
    }
    const dimText = validateDimensionText(options.text ?? '');
    this.newOfKnownClass('CDimensionLinear', DIMENSIONLINEAR_SCHEMA);
    this.preamble();
    this.drawbase(0, options.layer ?? 0, options.hidden ?? false);
    this.writeStr(dimText); // empty = auto-computed measurement text
    this.writeDimFontRef();
    // connection 1: [u8 0][u32 0][u32 type=1][u32 4][point A], null ref
    this.pushZeros(5);
    this.pushU32(1);
    this.pushU32(4);
    this.pushF64(p1[0]);
    this.pushF64(p1[1]);
    this.pushF64(p1[2]);
    this.pushU16(0);
    // connection 2: [u16 0][f64 0][u32 type=1][u32 4][point B], null ref
    this.pushZeros(10);
    this.pushU32(1);
    this.pushU32(4);
    this.pushF64(p2[0]);
    this.pushF64(p2[1]);
    this.pushF64(p2[2]);
    this.pushU16(0);
    // placement block: SDK free-dimension defaults or constrained plane + offset
    this.pushZeros(2);
    this.pushF64(0.0);
    for (const v of normal) this.pushF64(v);
    for (const v of xaxis) this.pushF64(v);
    this.pushU32(offsetVector !== undefined ? 1 : 0);
    this.pushF64(resolvedOffset);
    this.pushF64(0.0);
    this.pushU32(1);
  }

  /** Add a leader or screen text anchored at `point` (inches, owner-local),
   * with the label floating at `point + leader` and a leader line joining them. */
  writeText(
    text: string,
    point: Point3,
    leader: Point3 = [15.0, 15.0, 15.0],
    options: TextOptions = {}
  ): void {
    const [p, lb, screen, effLeaderType, arrowType, effDisplayLeader] = prepareText(
      text,
      point,
      leader,
      options
    );
    this.newOfKnownClass('CText', TEXT_SCHEMA);
    this.preamble();
    this.drawbase(0, options.layer ?? 0, options.hidden ?? false);
    this.writeDimFontRef();
    this.pushF64(screen[0]);
    this.pushF64(screen[1]);
    this.pushU32(1);
    this.pushU32(4);
    this.pushF64(p[0]);
    this.pushF64(p[1]);
    this.pushF64(p[2]);
    this.pushZeros(12);
    this.pushF64(lb[0]);
    this.pushF64(lb[1]);
    this.pushF64(lb[2]);
    this.pushZeros(16);
    this.pushF64(1.0);
    this.pushU32(effLeaderType);
    this.pushU32(1);
    this.pushU16(1);
    this.pushU32(arrowType);
    this.pushU8(effDisplayLeader ? 1 : 0);
    this.writeStr(text);
    this.pushZeros(5);
  }

  /** Add a construction/guide line (SketchUp's Construction Line tool).
   * Pass exactly one of `point2` (a bounded segment between `point` and
   * `point2`) or `direction` (an unbounded guide line through `point`).
   *
   * Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against both
   * a v2020-downgrade save and a genuinely v17-native save): the record
   * stores a point + normalized direction + two signed distance
   * parameters along that direction marking the visible segment's
   * start/end. An unbounded direction is written as the real ±1e30
   * sentinel SketchUp itself uses. */
  writeConstructionLine(
    point: Point3,
    point2?: Point3,
    direction?: Point3,
    layer = 0,
    hidden = false
  ): void {
    const [p, dir, startParam, endParam] = resolveConstructionLineParams(point, point2, direction);
    this.newOfKnownClass('CConstructionLine', CONSTRUCTIONLINE_SCHEMA);
    this.preamble();
    this.drawbase(0, layer, hidden);
    for (const v of [p[0], p[1], p[2], dir[0], dir[1], dir[2], startParam, endParam]) this.pushF64(v);
    this.pushZeros(4); // trailer
  }

  /** Add a construction/guide point (SketchUp's Construction Point tool)
   * at `position` (inches, world space).
   *
   * Ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a second,
   * always-zero 3-double block and a trailing zero byte follow the
   * position - reserved/unused, written as zero to match every real-file
   * sample seen. */
  writeConstructionPoint(position: Point3, layer = 0, hidden = false): void {
    const p = finitePoint3(position, 'addConstructionPoint');
    this.newOfKnownClass('CConstructionPoint', CONSTRUCTIONPOINT_SCHEMA);
    this.preamble();
    this.drawbase(0, layer, hidden);
    for (const v of [p[0], p[1], p[2], 0.0, 0.0, 0.0]) this.pushF64(v);
    this.pushZeros(1);
  }

  /** Add a section plane (SketchUp's Section Plane tool) through `point`
   * with the given `normal` (need not be unit length), matching
   * `Entities#add_section_plane([point, normal])`.
   *
   * Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against a
   * genuinely v17-native save): the record is preamble + drawbase + the
   * plane as 4 doubles (a, b, c, d) satisfying a*x + b*y + c*z + d = 0 for
   * every point on the plane - the same implicit form
   * `Sketchup::SectionPlane#get_plane` returns (normal normalized,
   * d = -(normal . point)). A name/short-label pair can follow on v18+
   * saves per the reader (legacy.ts's readSectionPlane) - omitted here
   * since this writer only ever produces v17-tagged files, same scope as
   * writeDimension/writeText/writeConstructionLine. */
  writeSectionPlane(point: Point3, normal: Point3, options: SectionPlaneOptions = {}): void {
    const [a, b, c, d] = prepareSectionPlane(point, normal);
    this.newOfKnownClass('CSectionPlane', SECTIONPLANE_SCHEMA);
    this.preamble();
    this.drawbase(0, options.layer ?? 0, options.hidden ?? false, false, false, options.locked ?? false);
    this.pushF64(a);
    this.pushF64(b);
    this.pushF64(c);
    this.pushF64(d);
  }

  writeScenes(
    scenes: readonly StoredScene[],
    ccameraSlot: number,
    rendering: ArrayLike<number>,
    shadow: ArrayLike<number>,
    styleObject: ArrayLike<number>
  ): { firstSceneSlot: number; styleSlot: number; styleClassSlot: number } {
    let firstSceneSlot = 0;
    let styleSlot = 0;
    let styleClassSlot = 0;
    for (let i = 0; i < scenes.length; i++) {
      const scene = scenes[i];
      const sceneSlot = this.newOfKnownClass('CViewPage', VIEW_PAGE_SCHEMA);
      if (i === 0) firstSceneSlot = sceneSlot;
      this.preamble();
      this.writeStr(scene.name);
      this.writeStr('');
      this.pushU32(PAGE_CAPTURE_ALL);
      this.pushU16(0x8000 | ccameraSlot);
      this.alloc();
      this.pushBytes(storedCameraBody(scene));
      this.writeNull(); // no thumbnail CDib
      this.pushU8(0);
      this.pushBytes(rendering);
      if (i === 0) {
        this.pushBytes(styleObject);
        styleClassSlot = this.alloc();
        styleSlot = this.alloc();
      } else {
        this.writeBackref(styleSlot);
      }
      this.pushZeros(3);
      this.pushBytes(shadow);
      this.pushBytes(SCENE_AXES_HEADER);
      for (const v of SCENE_AXES_DOUBLES) this.pushF64(v);
      this.pushU8(0);
      this.pushU32(0); // no hidden entities
      this.pushU32(scene.hiddenLayers.length);
      for (const handle of scene.hiddenLayers) this.writeBackref(handle);
      this.pushU32(0); // no section planes
      this.pushU8(0x01);
      this.pushF64(-1.0);
      this.pushF64(-1.0);
      this.pushBytes(SCENE_TAIL_FLAGS);
      this.pushU32(SCENE_THUMBNAIL_PNG.length);
      this.pushBytes(SCENE_THUMBNAIL_PNG);
    }
    return { firstSceneSlot, styleSlot, styleClassSlot };
  }

  /** Write one solid-color CMaterial record and return its slot. */
  writeMaterial(
    name: string,
    rgba: readonly [number, number, number, number],
    opacity?: number,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = []
  ): number {
    if (opacity !== undefined && !Number.isFinite(opacity)) {
      throw new SkpWriteError('material opacity must be finite');
    }
    for (const [, entries] of attributeDicts) this.validateAttributeEntries(entries);
    const slot = this.newOfKnownClass('CMaterial', MATERIAL_SCHEMA);
    if (attributeDicts.length > 0) {
      this.preambleWithRealAttrs(undefined, undefined, attributeDicts);
    } else {
      this.preamble();
    }
    this.writeStr(name);
    this.pushU16(0); // texflag: solid color, no texture
    this.pushBytes(rgba);
    this.writeStr(''); // texture path (empty - no texture)
    this.pushZeros(8); // unknown/padding - ground truth is all-zero here
    // Stored TRANSPARENCY (0 = opaque); see writeTexturedMaterial.
    this.pushF64(opacity === undefined ? 1.0 : 1.0 - opacity);
    this.pushU8(opacity === undefined ? 0 : 1); // use_opacity gates it
    return slot;
  }

  /** Write one image-textured CMaterial record (embedding `imageBytes`
   * verbatim inside a CDib sub-object) and return its slot. `subtype` is
   * CDib's image format tag (4 for PNG, 1 for JPEG).
   *
   * `appliedWidth`/`appliedHeight` both default to 1.0. Pass the
   * material's real-world tile size for a textured material used with
   * default (unpositioned) projection, to make the texture repeat at a
   * specific size instead of every 1 inch (real SketchUp writes the
   * material's own size here - a file authored in SketchUp Web carries
   * 8.0 x 16.0 for a brick) - the reader's own ground-truth-derived UV
   * formula divides a face's final UV by the material's applied
   * width/height, for a default-projected face exactly as much as a
   * positioned (`frontUv`/`backUv`) one.
   *
   * `appliedWidth` and `opacity` are appended after `appliedHeight`
   * (rather than sitting next to it, matching Python's ordering) so an
   * existing positional call passing `appliedHeight` as the 5th argument
   * keeps meaning what it always meant. */
  private static averageTextureRgba(
    imageBytes: Uint8Array,
    subtype: number
  ): [number, number, number, number] {
    if (subtype !== 4) return [255, 255, 255, 255];
    try {
      const { width, height, rgba } = decodePngRgba(imageBytes);
      const count = width * height;
      if (count <= 0 || rgba.length !== count * 4) return [255, 255, 255, 255];
      let sr = 0;
      let sg = 0;
      let sb = 0;
      let sa = 0;
      for (let i = 0; i < rgba.length; i += 4) {
        sr += rgba[i];
        sg += rgba[i + 1];
        sb += rgba[i + 2];
        sa += rgba[i + 3];
      }
      return [
        Math.floor(sr / count),
        Math.floor(sg / count),
        Math.floor(sb / count),
        Math.floor(sa / count),
      ];
    } catch {
      return [255, 255, 255, 255];
    }
  }

  writeTexturedMaterial(
    name: string,
    imageBytes: Uint8Array,
    texturePath: string,
    subtype: number,
    appliedHeight?: number,
    appliedWidth?: number,
    opacity?: number,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = []
  ): number {
    if (opacity !== undefined && !Number.isFinite(opacity)) {
      throw new SkpWriteError('texture opacity must be finite');
    }
    for (const [, entries] of attributeDicts) this.validateAttributeEntries(entries);
    const slot = this.newOfKnownClass('CMaterial', MATERIAL_SCHEMA);
    if (attributeDicts.length > 0) {
      this.preambleWithRealAttrs(undefined, undefined, attributeDicts);
    } else {
      this.preamble();
    }
    this.writeStr(name);
    this.pushU16(1); // texflag: textured
    this.pushZeros(2); // texture-flag pad (v17+)
    this.newOfKnownClass('CDib', DIB_SCHEMA);
    this.pushU32(subtype);
    this.pushU32(imageBytes.length);
    this.pushBytes(imageBytes);
    if (subtype === 1) {
      // JPEG only: one extra u32 real SketchUp always writes here -
      // ground-truth confirmed constant 90 regardless of the source
      // JPEG's own actual encoded quality.
      this.pushU32(90);
    }
    // Applied size: how much MODEL SPACE one tile of the image covers, in
    // inches - two plain f64s. For a texture applied WITHOUT positioning it
    // is the only thing that says how big the image is - such faces carry
    // no per-face UV record at all, so a wrong size here is the whole
    // mapping wrong.
    this.pushF64(appliedWidth !== undefined ? appliedWidth : 1.0);
    this.pushF64(appliedHeight !== undefined ? appliedHeight : 1.0);
    this.writeStr(texturePath);
    const [avgR, avgG, avgB, avgA] = ArchiveWriter.averageTextureRgba(imageBytes, subtype);
    // Image average RGBA, 0x00 separator, then material paint RGBA (alpha 255;
    // colorization is gated on the u32 material-type field below).
    this.pushBytes([avgR, avgG, avgB, avgA, 0, avgR, avgG, avgB, 255]);
    this.writeStr(''); // second name field - empty in ground truth
    this.pushU32(1);
    this.pushU32(0); // blob (colorize-related, ground truth: 1, 0)
    // Opacity, and the u8 that GATES it. The stored f64 is TRANSPARENCY
    // (0 = opaque) - the reader turns it into the opacity factor
    // exposed with `1.0 - stored`, and only when the flag is set - so an
    // `opacity` argument here is written inverted and round-trips as
    // itself. Hardcoding 1.0/false meant a translucent material came out
    // solid: a pool's water at 0.6 exported as an opaque slab.
    this.pushF64(opacity === undefined ? 1.0 : 1.0 - opacity);
    this.pushU8(opacity === undefined ? 0 : 1);
    return slot;
  }

  /** Write one CLayer record and return its slot. Ground truth shows
   * each top-level layer record contains a second, embedded pid - so
   * each layer consumes 2 pids, not 1. `withPids=false` (used only for
   * the layer a component definition embeds internally) omits both. */
  writeLayer(
    name: string,
    withPids = true,
    hidden = false,
    rgba?: readonly [number, number, number, number],
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = []
  ): number {
    for (const [, entries] of attributeDicts) this.validateAttributeEntries(entries);
    const slot = this.newOfKnownClass('CLayer', LAYER_SCHEMA);
    if (attributeDicts.length > 0) {
      this.preambleWithRealAttrs(undefined, undefined, attributeDicts, withPids ? undefined : 0);
    } else {
      this.preamble(withPids ? undefined : 0);
    }
    this.writeStr(name);
    const pid2 = withPids ? this.allocPid() : 0;
    // byte 0 is the hidden flag, bytes 1-2 are always zero (ground truth)
    this.pushBytes([hidden ? 1 : 0, 0, 0]);
    this.pushBytes(this.encodePid(pid2));
    this.writeStr(`Layer_${name}`);
    this.pushU16(256); // ground truth is a constant 256 here
    this.pushBytes(rgba ?? [0, 0, 0, 0]);
    this.writeStr(''); // second name field - empty in ground truth
    this.pushZeros(8);
    this.pushF64(0.5); // opacity-like f64
    this.pushZeros(5);
    return slot;
  }

  /** Write a CThumbnail with a default camera and no image - ground
   * truth shows the image itself is optional. */
  writeThumbnail(): void {
    this.newOfKnownClass('CThumbnail', THUMBNAIL_SCHEMA);
    this.preamble(0); // structural container: ground truth carries no pid
    this.pushU16(0x8000 | CCAMERA_SLOT);
    this.alloc();
    this.pushBytes(THUMBNAIL_CAMERA_BODY);
    this.writeNull(); // no thumbnail image
  }

  /** Begin a CComponentDefinition record - everything up to (not
   * including) its internal entity list. Returns [definitionSlot,
   * countPatchPos]. */
  writeDefinitionHeader(attributeDicts: ReadonlyArray<[string, AttributeDict]> = []): [number, number] {
    const slot = this.newOfKnownClass('CComponentDefinition', DEFINITION_SCHEMA);
    if (attributeDicts.length > 0) {
      this.preambleWithRealAttrs(undefined, undefined, attributeDicts);
    } else {
      this.preamble(undefined, true); // ground truth: a real pid and a real (empty) attr container
    }
    this.pushBytes(DEFINITION_BASE_BLOCK);
    this.pushU32(1); // nlayers: always 1, an embedded copy of Layer0
    const embeddedLayerSlot = this.writeLayer('Layer0', false);
    this.writeBackref(embeddedLayerSlot); // "decl": this definition's own active layer
    // A separate field from nested instances - ground truth shows this
    // counts CComponentDefinition classes declared inline within this
    // definition's own header; every definition this writer produces is
    // declared at the top level, so this stays 0.
    this.pushU32(0);
    const countPatchPos = this.length;
    this.pushU32(0); // placeholder entity count, patched by the caller
    return [slot, countPatchPos];
  }

  /** Close out a CComponentDefinition record: relationship count, GUID,
   * name, timestamp, behavior flags, and a default thumbnail. */
  writeDefinitionTail(
    name: string,
    isGroup = false,
    guid?: number[],
    alwaysFacesCamera = false,
    shadowsFaceSun = false
  ): number {
    this.pushU32(0); // nrel: CRelationship count - always 0, not supported
    this.pushU16(0);
    this.pushBytes(guid ?? archiveUuid());
    this.writeStr(name);
    this.writeStr(''); // description - empty in ground truth
    this.writeStr(''); // second name field - empty in ground truth
    this.pushU32(Math.floor(Date.now() / 1000));
    // 43-byte gap; byte -9 (offset 34 of the 39-byte prefix) carries the
    // always-faces-camera (bit 0) and shadows-face-sun (bit 1) behavior flags.
    // The last u32 is 1 for the definition of a group and 0 for a component's
    // (what SketchUp's own API reports as SUComponentType_Group).
    const behaviorByte = (alwaysFacesCamera ? 1 : 0) | (shadowsFaceSun ? 2 : 0);
    const groupFlagPos = this.bytes.length + 39;
    this.pushZeros(34);
    this.pushU8(behaviorByte);
    this.pushZeros(4);
    this.pushU32(isGroup ? 1 : 0);
    this.writeThumbnail();
    // where that u32 sits, so a definition first closed as a component can be flagged later, when
    // it is placed as a group
    return groupFlagPos;
  }

  private writeInstanceLike(
    className: string, schema: number, realAttrs: boolean,
    definitionSlot: number, name: string, translation: Point3, matrix3x3: Matrix3x3 | undefined,
    mat: number, layer: number,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [], hidden = false
  ): void {
    this.newOfKnownClass(className, schema);
    if (realAttrs && attributeDicts.length > 0) {
      this.preambleWithRealAttrs(undefined, undefined, attributeDicts);
    } else {
      this.preamble(undefined, realAttrs);
    }
    this.drawbase(mat, layer, hidden);
    this.writeBackref(definitionSlot);
    const m = matrix3x3 ?? [1, 0, 0, 0, 1, 0, 0, 0, 1];
    for (const v of [...m, ...translation, 1.0]) this.pushF64(v);
    this.writeStr(name);
    this.pushBytes(randomGuidBytes());
  }

  /** Write one CComponentInstance placing a copy of `definitionSlot` and
   * return how many new root-entity-list slots it consumed (always 1). */
  writeInstance(
    definitionSlot: number, name: string, translation: Point3 = [0, 0, 0], matrix3x3?: Matrix3x3,
    instanceMaterial = 0, instanceLayer = 0,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [], hidden = false
  ): number {
    // ground truth: instances also carry a real (empty) attr container, unlike CGroup
    this.writeInstanceLike(
      'CComponentInstance', INSTANCE_SCHEMA, true,
      definitionSlot, name, translation, matrix3x3, instanceMaterial, instanceLayer,
      attributeDicts, hidden
    );
    return 1;
  }

  /** Write one CGroup placing a copy of `definitionSlot` - structurally
   * almost identical to writeInstance; the real differences are its
   * class name/schema and its attribute pointer: unlike CComponentInstance
   * (which always carries a real, if often empty, CAttributeContainer), a
   * group only gets one when `attributeDicts` is actually given - matching
   * writeFace's conditional pattern instead. A real production Group WITH
   * attributes (SketchUp 2020 export, ground truth) carries a genuine
   * CAttributeContainer at this exact schema; a never-attributed group
   * still correctly gets a null pointer either way (openskp#261). */
  writeGroup(
    definitionSlot: number, name: string, translation: Point3 = [0, 0, 0], matrix3x3?: Matrix3x3,
    groupMaterial = 0, groupLayer = 0,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [], hidden = false
  ): number {
    this.writeInstanceLike(
      'CGroup', GROUP_SCHEMA, attributeDicts.length > 0,
      definitionSlot, name, translation, matrix3x3, groupMaterial, groupLayer, attributeDicts, hidden
    );
    return 1;
  }

  /** Write one CImage placing `definitionSlot` (the quad + texture
   * material `addImage` built for it) - return contract matches
   * writeInstance/writeGroup (always 1).
   *
   * legacy.ts's image reader treats CImage as "instance-shaped": preamble,
   * drawbase, a definition back-ref, a 3x4 placement, a constant 1.0, a
   * source-path string, and a 16-byte GUID - field-for-field identical in
   * count and order to writeInstance's own
   * matrix3x3(9)+translation(3)+1.0(1)=13 f64s, name string, GUID. The
   * source-path string is always empty - ground truth shows real SketchUp
   * writes it empty too. No material argument - an Image entity isn't
   * painted a material the way a face or instance can be; its appearance
   * comes entirely from the definition's own textured face. */
  writeImage(
    definitionSlot: number, translation: Point3 = [0, 0, 0], matrix3x3?: Matrix3x3,
    imageLayer = 0, hidden = false
  ): number {
    this.writeInstanceLike(
      'CImage', IMAGE_SCHEMA, false,
      definitionSlot, '', translation, matrix3x3, 0, imageLayer, [], hidden
    );
    return 1;
  }

  /** Write a chain of straight CEdge records connecting `points` in
   * order, sharing vertices/edges via `vertexSlots`/`edgeRegistry`.
   * `closed=true` also connects the last point back to the first.
   * Returns [edgeSlots, edgeSenses, newEntities]. At most one of
   * `curveParams`/`polylineNumEdges` should be given - ground truth
   * shows the shared curve object is declared inline as the FIRST
   * newly-declared edge's own "curve" field. */
  private writeEdgeChain(
    points: readonly Point3[],
    vertexSlots: Map<string, number>,
    edgeRegistry: Map<string, [number, number]>,
    closed: boolean,
    hiddenEdges = false, softEdges = false, smoothEdges = false,
    curveParams?: CurveParams,
    polylineNumEdges?: number,
    edgeLayer = 0
  ): [number[], number[], number] {
    const n = points.length;
    const pairCount = closed ? n : n - 1;
    type SegCurve = { kind: 'arc'; params: CurveParams; runId: number } | { kind: 'poly'; numEdges: number; runId: number };
    const curveForSeg: Array<SegCurve | undefined> = new Array(pairCount).fill(undefined);
    if ((curveParams !== undefined || polylineNumEdges !== undefined) && pairCount >= 2) {
      const tempSlots = new Map<string, number>();
      let nextTemp = -1;
      const addedEdges = new Set<string>();
      const segIsNew = new Array<boolean>(pairCount).fill(false);
      for (let i = 0; i < pairCount; i++) {
        const k1 = vertexKey(points[i]);
        const k2 = vertexKey(points[(i + 1) % n]);
        if (k1 === k2) continue;
        let s1 = vertexSlots.get(k1);
        if (s1 === undefined) {
          s1 = tempSlots.get(k1);
          if (s1 === undefined) {
            s1 = nextTemp--;
            tempSlots.set(k1, s1);
          }
        }
        let s2 = vertexSlots.get(k2);
        if (s2 === undefined) {
          s2 = tempSlots.get(k2);
          if (s2 === undefined) {
            s2 = nextTemp--;
            tempSlots.set(k2, s2);
          }
        }
        const ek = edgeKey(s1, s2);
        if (!edgeRegistry.has(ek) && !addedEdges.has(ek)) {
          segIsNew[i] = true;
          addedEdges.add(ek);
        }
      }
      let runs: number[][] = [];
      let curRun: number[] = [];
      for (let i = 0; i < pairCount; i++) {
        if (segIsNew[i]) {
          curRun.push(i);
        } else if (curRun.length > 0) {
          runs.push(curRun);
          curRun = [];
        }
      }
      if (curRun.length > 0) runs.push(curRun);
      if (closed && runs.length >= 2 && runs[0][0] === 0 && runs[runs.length - 1][runs[runs.length - 1].length - 1] === pairCount - 1) {
        runs = [[...runs[runs.length - 1], ...runs[0]], ...runs.slice(1, -1)];
      }
      for (let runId = 0; runId < runs.length; runId++) {
        const run = runs[runId];
        const runLen = run.length;
        if (runLen < 2) continue;
        if (curveParams !== undefined) {
          let subParams = curveParams;
          if (runLen !== curveParams.numSegments) {
            const s0 = run[0];
            const sweep = curveParams.endAngle - curveParams.startAngle;
            let a0 = curveParams.startAngle + sweep * (s0 / curveParams.numSegments);
            let a1 = curveParams.startAngle + sweep * ((s0 + runLen) / curveParams.numSegments);
            if (closed && s0 + runLen > curveParams.numSegments) {
              a0 -= 2 * Math.PI;
              a1 -= 2 * Math.PI;
            }
            subParams = { ...curveParams, startAngle: a0, endAngle: a1, numSegments: runLen };
          }
          for (const segIdx of run) curveForSeg[segIdx] = { kind: 'arc', params: subParams, runId };
        } else {
          for (const segIdx of run) curveForSeg[segIdx] = { kind: 'poly', numEdges: runLen, runId };
        }
      }
    }

    const edgeSlots: number[] = [];
    const edgeSenses: number[] = [];
    let newEntities = 0;
    const runCurveSlots = new Map<number, number>();

    for (let i = 0; i < pairCount; i++) {
      const p1 = points[i];
      const p2 = points[(i + 1) % n];
      const k1 = vertexKey(p1);
      const k2 = vertexKey(p2);
      if (k1 === k2) continue;
      const v1Known = vertexSlots.get(k1);
      const v2Known = vertexSlots.get(k2);
      const key = v1Known !== undefined && v2Known !== undefined ? edgeKey(v1Known, v2Known) : undefined;
      if (key !== undefined && edgeRegistry.has(key)) {
        const [edgeSlot, fwdV1] = edgeRegistry.get(key)!;
        edgeSlots.push(edgeSlot);
        edgeSenses.push(fwdV1 === v1Known ? 0 : 1);
        continue;
      }

      const edgeSlot = this.newOfKnownClass('CEdge', 2);
      this.preamble();
      this.drawbase(0, edgeLayer, hiddenEdges, softEdges, smoothEdges);
      for (const [pt, vk] of [[p1, k1], [p2, k2]] as const) {
        const known = vertexSlots.get(vk);
        if (known === undefined) {
          const s = this.writeVertex(pt);
          vertexSlots.set(vk, s);
        } else {
          this.writeBackref(known);
        }
      }
      const spec = curveForSeg[i];
      if (spec === undefined) {
        this.writeNull(); // curve = None
      } else {
        const existingCurveSlot = runCurveSlots.get(spec.runId);
        if (existingCurveSlot !== undefined) {
          this.writeBackref(existingCurveSlot);
        } else if (spec.kind === 'arc') {
          runCurveSlots.set(spec.runId, this.writeArcCurve(spec.params));
        } else {
          runCurveSlots.set(spec.runId, this.writeCurve(spec.numEdges));
        }
      }
      edgeSlots.push(edgeSlot);
      edgeSenses.push(0);
      newEntities += 1;
      const s1Final = vertexSlots.get(k1) as number;
      const s2Final = vertexSlots.get(k2) as number;
      edgeRegistry.set(edgeKey(s1Final, s2Final), [edgeSlot, s1Final]);
    }

    return [edgeSlots, edgeSenses, newEntities];
  }

  /** Write a partial (open) arc as a chain of straight CEdge records - no
   * face. Returns how many new root-entity-list slots were consumed. */
  writeArc(
    points: readonly Point3[], vertexSlots: Map<string, number>, edgeRegistry: Map<string, [number, number]>,
    curveParams: CurveParams, hiddenEdges = false, softEdges = false, smoothEdges = false
  ): number {
    const [, , newEntities] = this.writeEdgeChain(
      points, vertexSlots, edgeRegistry, false, hiddenEdges, softEdges, smoothEdges, curveParams
    );
    return newEntities;
  }

  /** Write independent edges without assigning a curve to the chain. */
  writeEdges(
    points: readonly Point3[], vertexSlots: Map<string, number>, edgeRegistry: Map<string, [number, number]>,
    options: AddPolylineOptions
  ): number {
    const [, , newEntities] = this.writeEdgeChain(
      points, vertexSlots, edgeRegistry, options.closed ?? false,
      options.hiddenEdges, options.softEdges, options.smoothEdges, undefined, undefined, options.layer
    );
    return newEntities;
  }

  /** Write a freeform polyline curve - a chain of straight CEdge records
   * connecting `points` in order, all sharing one CCurve grouping, no
   * face. Returns how many new root-entity-list slots were consumed. */
  writePolyline(
    points: readonly Point3[], vertexSlots: Map<string, number>, edgeRegistry: Map<string, [number, number]>,
    closed = false, hiddenEdges = false, softEdges = false, smoothEdges = false, layer = 0
  ): number {
    const n = points.length;
    const pairCount = closed ? n : n - 1;
    const [, , newEntities] = this.writeEdgeChain(
      points, vertexSlots, edgeRegistry, closed, hiddenEdges, softEdges, smoothEdges, undefined, pairCount, layer
    );
    return newEntities;
  }

  /** Write one planar face and return how many new root-entity-list
   * slots it consumed (edges newly declared, plus the face itself).
   * `points` form a closed polygon in order (do not repeat the first
   * point). `holes`, if given, cuts out independent closed polygons,
   * each saved wound opposite to the outer boundary as SketchUp saves
   * it, whichever way it is passed -
   * ground truth (an SDK-authored window-in-a-wall face) shows a hole is
   * just another CLoop, distinguished only by its first flag byte (0
   * instead of 1). */
  writeFace(
    points: readonly Point3[],
    vertexSlots: Map<string, number>,
    edgeRegistry: Map<string, [number, number]>,
    faceMaterial = 0, faceLayer = 0, backMaterial = 0,
    hidden = false, softEdges = false, smoothEdges = false, hiddenEdges = false,
    frontUv?: readonly UvPair[], backUv?: readonly UvPair[],
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [],
    curveParams?: CurveParams,
    holes: ReadonlyArray<readonly Point3[]> = []
  ): number {
    // Validate everything that CAN fail before writing a single byte or
    // touching vertexSlots/edgeRegistry - writeEdgeChain mutates both
    // this writer's own buffer AND those caller-owned, shared-across-calls
    // maps as it goes, with no rollback if something later here throws.
    const [nx, ny, nz, d] = planeFromPolygon(points);
    const frontMatrix = frontUv !== undefined ? uvMatrixForFace(frontUv, [nx, ny, nz]) : undefined;
    const backMatrix = backUv !== undefined ? uvMatrixForFace(backUv, [nx, ny, nz]) : undefined;
    for (const [, entries] of attributeDicts) this.validateAttributeEntries(entries);
    const span = Math.max(
      ...[0, 1, 2].map((i) => Math.max(...points.map((p) => p[i])) - Math.min(...points.map((p) => p[i])))
    );
    const tol = Math.max(span, 1.0) * 1e-6;
    for (const hole of holes) {
      if (hole.length < 3) throw new SkpWriteError('a hole needs at least 3 points');
      for (const p of hole) {
        const dist = nx * p[0] + ny * p[1] + nz * p[2] - d;
        if (Math.abs(dist) > tol) {
          throw new SkpWriteError(
            `hole point ${JSON.stringify(p)} is ${Math.abs(dist)} units off the face's own plane - ` +
              'a hole must lie on the same plane as the outer boundary'
          );
        }
      }
    }

    const [edgeSlots, edgeSenses, edgeNewEntities] = this.writeEdgeChain(
      points, vertexSlots, edgeRegistry, true, hiddenEdges, softEdges, smoothEdges, curveParams
    );
    let newEntities = edgeNewEntities;
    const holeLoops: Array<[number[], number[]]> = [];
    for (const passed of holes) {
      const hole = woundOpposite(passed, [nx, ny, nz]);
      const [hEdgeSlots, hEdgeSenses, hNew] = this.writeEdgeChain(
        hole, vertexSlots, edgeRegistry, true, hiddenEdges, softEdges, smoothEdges, undefined
      );
      holeLoops.push([hEdgeSlots, hEdgeSenses]);
      newEntities += hNew;
    }

    this.newOfKnownClass('CFace', 3);
    if (frontUv !== undefined || backUv !== undefined || attributeDicts.length > 0) {
      this.preambleWithRealAttrs(frontMatrix, backMatrix, attributeDicts);
    } else {
      this.preamble();
    }
    this.drawbase(faceMaterial, faceLayer, hidden);
    this.pushF64(nx);
    this.pushF64(ny);
    this.pushF64(nz);
    // SketchUp stores a face's plane as n.p + d = 0 (checked on real files), so d is minus the
    // fitted n.centroid; planeFromPolygon returns +n.centroid.
    this.pushF64(-d);
    this.pushU32(1 + holes.length); // nloops

    const loopSlot = this.newOfKnownClass('CLoop', 1);
    this.preamble(0); // structural object: ground truth uses pid 0
    // legacy.ts's reader treats these 2 bytes as opaque, but real
    // SketchUp requires 01 01, not 00 00 - same silent-drop failure mode
    // as the drawbase padding above.
    this.pushBytes([1, 1]);

    for (let i = 0; i < edgeSlots.length; i++) {
      this.newOfKnownClass('CEdgeUse', 1);
      this.preamble(0);
      this.writeBackref(edgeSlots[i]);
      this.pushU8(edgeSenses[i]);
      this.writeBackref(loopSlot);
    }
    this.writeNull(); // loop terminator

    for (const [hEdgeSlots, hEdgeSenses] of holeLoops) {
      const hLoopSlot = this.newOfKnownClass('CLoop', 1);
      this.preamble(0);
      this.pushBytes([0, 1]); // ground truth: 0 marks a hole loop, not the boundary
      for (let i = 0; i < hEdgeSlots.length; i++) {
        this.newOfKnownClass('CEdgeUse', 1);
        this.preamble(0);
        this.writeBackref(hEdgeSlots[i]);
        this.pushU8(hEdgeSenses[i]);
        this.writeBackref(hLoopSlot);
      }
      this.writeNull();
    }

    this.pushU16(backMaterial);
    newEntities += 1; // the face itself
    return newEntities;
  }
}

/** Newell's method: sums a cross-product-like term over every edge
 * rather than reading the normal off just the first 3 points, so it
 * works for concave polygons too. */
function planeFromPolygon(points: readonly Point3[]): [number, number, number, number] {
  const n = points.length;
  let nx = 0, ny = 0, nz = 0;
  for (let i = 0; i < n; i++) {
    const [x0, y0, z0] = points[i];
    const [x1, y1, z1] = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  const length = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (length < 1e-9) throw new SkpWriteError('face points are collinear or degenerate; cannot compute a plane');
  nx /= length;
  ny /= length;
  nz /= length;
  const cx = points.reduce((s, p) => s + p[0], 0) / n;
  const cy = points.reduce((s, p) => s + p[1], 0) / n;
  const cz = points.reduce((s, p) => s + p[2], 0) / n;
  const d = nx * cx + ny * cy + nz * cz;

  const span = Math.max(
    ...[0, 1, 2].map((i) => Math.max(...points.map((p) => p[i])) - Math.min(...points.map((p) => p[i])))
  );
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

/** `hole` in the order SketchUp saves it: reversed when its Newell
 * normal points the same way as `normal`, the outer boundary's. */
function woundOpposite(hole: readonly Point3[], normal: readonly [number, number, number]): readonly Point3[] {
  const n = hole.length;
  let hx = 0, hy = 0, hz = 0;
  for (let i = 0; i < n; i++) {
    const [x0, y0, z0] = hole[i];
    const [x1, y1, z1] = hole[(i + 1) % n];
    hx += (y0 - y1) * (z0 + z1);
    hy += (z0 - z1) * (x0 + x1);
    hz += (x0 - x1) * (y0 + y1);
  }
  return hx * normal[0] + hy * normal[1] + hz * normal[2] > 0 ? [...hole].reverse() : hole;
}

/** Same fit/tolerance planeFromPolygon uses, but returns a bool for "not
 * coplanar" instead of throwing - used by addFace's autoTriangulate to
 * decide whether a fan-triangulation fallback is even needed. */
function isCoplanar(points: readonly Point3[]): boolean {
  const n = points.length;
  let nx = 0, ny = 0, nz = 0;
  for (let i = 0; i < n; i++) {
    const [x0, y0, z0] = points[i];
    const [x1, y1, z1] = points[(i + 1) % n];
    nx += (y0 - y1) * (z0 + z1);
    ny += (z0 - z1) * (x0 + x1);
    nz += (x0 - x1) * (y0 + y1);
  }
  const length = Math.sqrt(nx * nx + ny * ny + nz * nz);
  if (length < 1e-9) throw new SkpWriteError('face points are collinear or degenerate; cannot compute a plane');
  nx /= length;
  ny /= length;
  nz /= length;
  const cx = points.reduce((s, p) => s + p[0], 0) / n;
  const cy = points.reduce((s, p) => s + p[1], 0) / n;
  const cz = points.reduce((s, p) => s + p[2], 0) / n;
  const d = nx * cx + ny * cy + nz * cz;
  const span = Math.max(
    ...[0, 1, 2].map((i) => Math.max(...points.map((p) => p[i])) - Math.min(...points.map((p) => p[i])))
  );
  const tol = Math.max(span, 1.0) * 1e-6;
  return points.every((p) => Math.abs(nx * p[0] + ny * p[1] + nz * p[2] - d) <= tol);
}

interface WriteFaceOrTriangulateArgs {
  writer: ArchiveWriter;
  points: Point3[];
  vertexSlots: Map<string, number>;
  edgeRegistry: Map<string, [number, number]>;
  material: number;
  layer: number;
  backMaterial: number;
  hidden: boolean;
  softEdges: boolean;
  smoothEdges: boolean;
  hiddenEdges: boolean;
  frontUv?: readonly UvPair[];
  backUv?: readonly UvPair[];
  attributeDicts: ReadonlyArray<[string, AttributeDict]>;
  autoTriangulate: boolean;
  holes: ReadonlyArray<readonly Point3[]>;
}

/** Shared by SkpBuilder.addFace and ComponentDefinitionBuilder.addFace -
 * writes `points` as one face normally, unless `autoTriangulate` is set
 * AND the points aren't coplanar, in which case it fan-triangulates from
 * points[0] into real, always-planar triangular faces - mirroring real
 * SketchUp's own UI behavior for a not-quite-flat quad. */
function writeFaceOrTriangulate(args: WriteFaceOrTriangulateArgs): number {
  const { writer, points, vertexSlots, edgeRegistry, material, layer, backMaterial, hidden, softEdges, smoothEdges, hiddenEdges, frontUv, backUv, attributeDicts, autoTriangulate, holes } = args;
  if (holes.length > 0 || !autoTriangulate || points.length === 3 || isCoplanar(points)) {
    return writer.writeFace(
      points, vertexSlots, edgeRegistry, material, layer, backMaterial,
      hidden, softEdges, smoothEdges, hiddenEdges, frontUv, backUv, attributeDicts, undefined, holes
    );
  }
  if (frontUv !== undefined || backUv !== undefined) {
    throw new SkpWriteError('autoTriangulate cannot be combined with frontUv/backUv positioning');
  }
  for (const p of points) {
    for (const c of p) {
      if (!Number.isFinite(c)) throw new SkpWriteError('face contains non-finite coordinates');
    }
  }
  const triangles: Point3[][] = [];
  for (let i = 1; i < points.length - 1; i++) {
    const tri: Point3[] = [points[0], points[i], points[i + 1]];
    try {
      planeFromPolygon(tri);
    } catch (e) {
      if (e instanceof SkpWriteError) continue;
      throw e;
    }
    triangles.push(tri);
  }
  if (triangles.length === 0) {
    throw new SkpWriteError('triangulation has no non-degenerate faces');
  }
  let total = 0;
  for (const tri of triangles) {
    total += writer.writeFace(
      tri, vertexSlots, edgeRegistry,
      material, layer, backMaterial, hidden, softEdges, smoothEdges, hiddenEdges,
      undefined, undefined, attributeDicts
    );
  }
  return total;
}

export interface DocumentOptions {
  /** Native UnitsOptions values: inches=0, feet=1, mm=2, cm=3, metres=4, yards=5. */
  lengthUnit?: number;
  lengthPrecision?: number;
  /** Native style item IDs and scalar values (colors are packed ABGR uint32 values). */
  styleItems?: Record<number, number> | Map<number, number>;
}

interface NormalizedDocumentOptions {
  lengthUnit: number;
  lengthPrecision: number;
  styleItems: Map<number, number>;
}

function readU32At(buf: readonly number[], pos: number): number {
  return (buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16) | (buf[pos + 3] << 24)) >>> 0;
}

function styleU32(v: number): number {
  return Math.trunc(v) >>> 0;
}

function patchDocumentPrefix(
  prefix: number[],
  options: NormalizedDocumentOptions,
  doc: BlankDocument = BLANK_DOC
): void {
  const u = doc.unitOptionOffsets;
  writeU32At(prefix, u.LengthPrecision, options.lengthPrecision);
  writeU32At(prefix, u.LengthFormat, 0); // LengthFormat: decimal
  writeU32At(prefix, u.LengthUnit, options.lengthUnit);
  writeU32At(prefix, u.AreaUnit, options.lengthUnit);
  writeU32At(prefix, u.VolumeUnit, options.lengthUnit);
  for (const [id, offset, isBool] of doc.renderingOptionFields) {
    const v = options.styleItems.get(id);
    if (v === undefined) continue;
    if (isBool) {
      prefix[offset] = v !== 0.0 ? 1 : 0;
    } else {
      writeU32At(prefix, offset, styleU32(v));
    }
  }
}

function patchStyleItems(
  tail: number[],
  startPos: number,
  options: NormalizedDocumentOptions,
  doc: BlankDocument = BLANK_DOC
): void {
  let pos = startPos;
  const dv = new DataView(new ArrayBuffer(8));
  for (let i = 0; i < doc.styleItemCount; i++) {
    const id = readU32At(tail, pos) | 0;
    const valid = readU32At(tail, pos + 4) !== 0;
    pos += 8;
    if (!valid) continue;
    const kind = readU32At(tail, pos);
    pos += 4;
    const size = kind === 1 ? 1 : kind === 7 ? 8 : 4;
    const v = options.styleItems.get(id);
    if (v !== undefined) {
      if (kind === 1) {
        tail[pos] = v !== 0.0 ? 1 : 0;
      } else if (kind === 4) {
        writeU32At(tail, pos, styleU32(v));
      } else if (kind === 6) {
        dv.setFloat32(0, v, true);
        for (let b = 0; b < 4; b++) tail[pos + b] = dv.getUint8(b);
      } else if (kind === 7) {
        dv.setFloat64(0, v, true);
        for (let b = 0; b < 8; b++) tail[pos + b] = dv.getUint8(b);
      }
    }
    pos += size;
  }
}

// ---------------------------------------------------------------------
// Public option types.
// ---------------------------------------------------------------------

export interface AddFaceOptions {
  material?: number;
  layer?: number;
  backMaterial?: number;
  hidden?: boolean;
  softEdges?: boolean;
  smoothEdges?: boolean;
  hiddenEdges?: boolean;
  /** Explicitly position the front side's texture instead of the
   * default planar projection: exactly 3 (point, (u, v)) pairs. */
  frontUv?: UvPair[];
  backUv?: UvPair[];
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
  /** Fan-triangulate a non-coplanar polygon instead of throwing. */
  autoTriangulate?: boolean;
  /** Closed polygons cut out of the face. Pass each wound either way: it
   * is saved wound opposite to the outer boundary, as SketchUp saves it. */
  holes?: Point3[][];
}

export interface AddCircleOptions {
  numSegments?: number;
  material?: number;
  layer?: number;
  backMaterial?: number;
  hidden?: boolean;
  frontUv?: UvPair[];
  backUv?: UvPair[];
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
}

export interface AddArcOptions {
  numSegments?: number;
  hiddenEdges?: boolean;
  softEdges?: boolean;
  smoothEdges?: boolean;
}

export interface AddPolylineOptions {
  closed?: boolean;
  /** Layer slot (from `addLayer`) for every edge of the polyline; unset = Layer0. */
  layer?: number;
  hiddenEdges?: boolean;
  softEdges?: boolean;
  smoothEdges?: boolean;
}

export type PolylineOptions = AddPolylineOptions;

export interface GuideOptions {
  layer?: number;
  hidden?: boolean;
}

export interface AddConstructionLineOptions extends GuideOptions {
  point2?: Point3;
  direction?: Point3;
}

export interface AddInstanceOptions {
  name?: string;
  translation?: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation;
  material?: number;
  layer?: number;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
  hidden?: boolean;
}

export interface AddImageOptions {
  translation?: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation;
  layer?: number;
  hidden?: boolean;
  /** Stored as-is in the image material's own texture-path field (SketchUp
   * shows it as the source file's original path); has no effect on the
   * embedded image bytes themselves. */
  texturePath?: string;
}

export interface AddGroupInstanceOptions {
  name?: string;
  translation?: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation;
  material?: number;
  layer?: number;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
  hidden?: boolean;
}

export interface AddMaterialOptions {
  opacity?: number;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
}

export interface AddTextureMaterialOptions {
  appliedWidth?: number;
  appliedHeight?: number;
  width?: number;
  height?: number;
  opacity?: number;
  filename?: string;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
}

export type TextureMaterialOptions = AddTextureMaterialOptions;

export interface AddLayerOptions {
  color?: readonly number[];
  hidden?: boolean;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
}

export interface CreateOptions {
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
}

export interface AddComponentDefinitionOptions {
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
  /** Canonical UUID: 32 hex digits or 8-4-4-4-12, case-insensitive. Empty/omitted creates a new identity. */
  guid?: string;
  isGroup?: boolean;
  alwaysFacesCamera?: boolean;
  shadowsFaceSun?: boolean;
}

export interface AddGroupOptions {
  name?: string;
  translation?: Point3;
  matrix3x3?: Matrix3x3;
  rotation?: Rotation;
  material?: number;
  layer?: number;
  attributes?: AttributeDict;
  attributeDictName?: string;
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>;
  hidden?: boolean;
}

type GroupPlacement = [Point3, Matrix3x3 | undefined, number, number, ReadonlyArray<[string, AttributeDict]>, boolean];

function toPoint3(p: readonly [number, number, number]): Point3 {
  if (
    p == null ||
    typeof p !== 'object' ||
    typeof (p as ArrayLike<number>).length !== 'number' ||
    (p as ArrayLike<number>).length !== 3
  ) {
    throw new SkpWriteError('expected a 3-element point or vector');
  }
  return [Number(p[0]), Number(p[1]), Number(p[2])];
}

function finitePoint3(p: readonly [number, number, number], caller: string): Point3 {
  const pt = toPoint3(p);
  if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1]) || !Number.isFinite(pt[2])) {
    throw new SkpWriteError(`${caller}: coordinates must be finite`);
  }
  return pt;
}

function prepareText(
  text: string,
  point: Point3,
  leader: Point3,
  options: TextOptions
): [Point3, Point3, [number, number], number, number, boolean] {
  if (typeof text !== 'string') {
    throw new SkpWriteError('addText: text must be a string');
  }
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= text.length || text.charCodeAt(i + 1) < 0xdc00 || text.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError('addText: text contains an unpaired UTF-16 surrogate');
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new SkpWriteError('addText: text contains an unpaired UTF-16 surrogate');
    }
  }
  if (text.length >= 0xffffffff) {
    throw new SkpWriteError('string too long to encode');
  }
  const p = finitePoint3(point, 'addText');
  const lb = finitePoint3(leader, 'addText');
  const rawLeaderType = options.leaderType ?? 2;
  const arrowType = options.arrowType ?? 3;
  if (
    typeof rawLeaderType !== 'number' || !Number.isInteger(rawLeaderType) || rawLeaderType < 0 || rawLeaderType > 2 ||
    typeof arrowType !== 'number' || !Number.isInteger(arrowType) || arrowType < 0 || arrowType > 4
  ) {
    throw new SkpWriteError('addText invalid leader or arrow type');
  }
  let screen: [number, number] = [0.0, 0.0];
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
    Boolean(options.displayLeader ?? true) && (options.screenPosition !== undefined || rawLeaderType !== 0);
  return [p, lb, screen, effLeaderType, arrowType, effDisplayLeader];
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
    const length = Math.hypot(dx, dy, dz);
    if (!Number.isFinite(length) || length === 0.0) {
      throw new SkpWriteError('addConstructionLine: point and point2 coincide');
    }
    return [p, [dx / length, dy / length, dz / length], 0.0, length];
  }
  const d = finitePoint3(direction as Point3, 'addConstructionLine');
  const dlen = Math.hypot(d[0], d[1], d[2]);
  if (!Number.isFinite(dlen) || dlen === 0.0) {
    throw new SkpWriteError('addConstructionLine: direction must be finite and nonzero');
  }
  return [p, [d[0] / dlen, d[1] / dlen, d[2] / dlen], -CLINE_INFINITE, CLINE_INFINITE];
}

function validateDimensionText(text: string): string {
  if (typeof text !== 'string') {
    throw new SkpWriteError('addDimension: text must be a string');
  }
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= text.length || text.charCodeAt(i + 1) < 0xdc00 || text.charCodeAt(i + 1) > 0xdfff) {
        throw new SkpWriteError('addDimension: text contains an unpaired UTF-16 surrogate');
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new SkpWriteError('addDimension: text contains an unpaired UTF-16 surrogate');
    }
  }
  if (text.length >= 0xffffffff) {
    throw new SkpWriteError('string too long to encode');
  }
  return text;
}

function prepareSectionPlane(point: Point3, normal: Point3): [number, number, number, number] {
  const p = finitePoint3(point, 'addSectionPlane');
  const n = finitePoint3(normal, 'addSectionPlane');
  const nlen = Math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
  if (!Number.isFinite(nlen) || nlen === 0.0) {
    throw new SkpWriteError('addSectionPlane: normal must be nonzero');
  }
  const a = n[0] / nlen;
  const b = n[1] / nlen;
  const c = n[2] / nlen;
  const d = -(a * p[0] + b * p[1] + c * p[2]);
  if (!Number.isFinite(d)) {
    throw new SkpWriteError('addSectionPlane: section plane offset must be finite');
  }
  return [a, b, c, d];
}

function attributeDictsFrom(
  attributes: AttributeDict | undefined,
  name: string,
  attributeDicts?: ReadonlyArray<readonly [string, AttributeDict]>
): Array<[string, AttributeDict]> {
  const hasAttributes = attributes !== undefined && Object.keys(attributes).length > 0;
  const hasAttributeDicts = attributeDicts !== undefined && attributeDicts.length > 0;
  if (hasAttributes && hasAttributeDicts) {
    throw new SkpWriteError('pass either attributes/attributeDictName or attributeDicts, not both');
  }
  if (hasAttributes) {
    return [[name, attributes]];
  }
  if (attributeDicts !== undefined) {
    return attributeDicts.map(([dictName, entries]) => [dictName, entries]);
  }
  return attributes ? [[name, attributes]] : [];
}

/**
 * Accumulates one component/group definition's geometry. Construct via
 * `SkpBuilder.addComponentDefinition`/`SkpBuilder.addGroup`, not
 * directly - the build callback runs synchronously; use the returned
 * (already-closed) builder for `addInstance`.
 *
 * ```ts
 * const chair = builder.addComponentDefinition('Chair', (def) => {
 *   def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]);
 * });
 * builder.addInstance(chair, { translation: [100, 0, 0] });
 * ```
 */
export class ComponentDefinitionBuilder {
  readonly slot: number;
  readonly name: string;
  /** @internal */
  _skp: SkpBuilder;
  private countPatchPos: number;
  private vertexSlots = new Map<string, number>();
  private edgeRegistry = new Map<string, [number, number]>();
  private newEntityCount = 0;
  private closed = false;
  private groupPlacement?: GroupPlacement;
  /** @internal */
  _groupFlagPos?: number;
  private guidBytes: number[];
  private isGroupFlag: boolean;
  private alwaysFacesCamera: boolean;
  private shadowsFaceSun: boolean;

  /** @internal */
  constructor(
    skp: SkpBuilder,
    slot: number,
    name: string,
    countPatchPos: number,
    groupPlacement?: GroupPlacement,
    guidBytes?: number[],
    isGroupFlag = false,
    alwaysFacesCamera = false,
    shadowsFaceSun = false
  ) {
    this._skp = skp;
    this.slot = slot;
    this.name = name;
    this.countPatchPos = countPatchPos;
    this.groupPlacement = groupPlacement;
    this.guidBytes = guidBytes ?? archiveUuid();
    this.isGroupFlag = isGroupFlag || groupPlacement !== undefined;
    this.alwaysFacesCamera = alwaysFacesCamera;
    this.shadowsFaceSun = shadowsFaceSun;
  }

  private checkWritable(action: string): void {
    if (this.closed) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(this.name)} has already closed - cannot add more ${action} to it`
      );
    }
  }

  addFace(points: readonly Point3[], options: AddFaceOptions = {}): void {
    this.checkWritable('faces');
    this._skp._checkMaterialHandle(options.material, 'material');
    this._skp._checkMaterialHandle(options.backMaterial, 'backMaterial');
    this._skp._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'face');
    if (pts.length < 3) throw new SkpWriteError('a face needs at least 3 points');
    const holes = (options.holes ?? []).map((h) => finitePoints(h, 'face hole'));
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const frontUv = scalePins(options.frontUv, options.material !== undefined ? this._skp._appliedSizes.get(options.material) : undefined);
    const backUv = scalePins(options.backUv, options.backMaterial !== undefined ? this._skp._appliedSizes.get(options.backMaterial) : undefined);
    this.newEntityCount += writeFaceOrTriangulate({
      writer: this._skp._definitionWriter(),
      points: pts, vertexSlots: this.vertexSlots, edgeRegistry: this.edgeRegistry,
      material: options.material ?? 0, layer: options.layer ?? 0, backMaterial: options.backMaterial ?? 0,
      hidden: options.hidden ?? false, softEdges: options.softEdges ?? false, smoothEdges: options.smoothEdges ?? false,
      hiddenEdges: options.hiddenEdges ?? false, frontUv, backUv,
      attributeDicts, autoTriangulate: options.autoTriangulate ?? false, holes,
    });
  }

  addCircle(center: Point3, normal: Point3, radius: number, options: AddCircleOptions = {}): void {
    this.checkWritable('faces');
    this._skp._checkMaterialHandle(options.material, 'material');
    this._skp._checkMaterialHandle(options.backMaterial, 'backMaterial');
    this._skp._checkLayerHandle(options.layer);
    const numSegments = options.numSegments ?? 24;
    if (!(numSegments >= 3 && numSegments <= 255)) {
      throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
    }
    const c = toPoint3(center);
    const n = normalize3(toPoint3(normal));
    radius = positiveRadius(radius);
    checkFiniteCurve(c, n, radius);
    const [u, w] = circleBasis(n);
    const xaxis: Point3 = [radius * u[0], radius * u[1], radius * u[2]];
    const curveParams: CurveParams = { center: c, normal: n, xaxis, startAngle: 0, endAngle: 2 * Math.PI, radius, numSegments };
    const points = circlePoints(c, radius, numSegments, u, w);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const frontUv = scalePins(options.frontUv, options.material !== undefined ? this._skp._appliedSizes.get(options.material) : undefined);
    const backUv = scalePins(options.backUv, options.backMaterial !== undefined ? this._skp._appliedSizes.get(options.backMaterial) : undefined);
    this.newEntityCount += this._skp._definitionWriter().writeFace(
      points, this.vertexSlots, this.edgeRegistry,
      options.material ?? 0, options.layer ?? 0, options.backMaterial ?? 0,
      options.hidden ?? false, false, false, false,
      frontUv, backUv, attributeDicts, curveParams
    );
  }

  addArc(center: Point3, normal: Point3, radius: number, startAngle: number, endAngle: number, options: AddArcOptions = {}): void {
    this.checkWritable('arcs');
    const numSegments = options.numSegments ?? 24;
    if (!(numSegments >= 3 && numSegments <= 255)) {
      throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
    }
    if (endAngle === startAngle) {
      throw new SkpWriteError('start_angle and end_angle must differ - use addCircle for a full circle');
    }
    const c = toPoint3(center);
    const n = normalize3(toPoint3(normal));
    radius = positiveRadius(radius);
    checkFiniteCurve(c, n, radius, startAngle, endAngle);
    const [u, w] = circleBasis(n);
    const xaxis: Point3 = [radius * u[0], radius * u[1], radius * u[2]];
    const curveParams: CurveParams = { center: c, normal: n, xaxis, startAngle, endAngle, radius, numSegments };
    const points = arcPoints(c, radius, numSegments, u, w, startAngle, endAngle);
    this.newEntityCount += this._skp._definitionWriter().writeArc(
      points, this.vertexSlots, this.edgeRegistry, curveParams,
      options.hiddenEdges ?? false, options.softEdges ?? false, options.smoothEdges ?? false
    );
  }

  /** Join consecutive points without creating a curve. Existing edges keep their flags and layer. */
  addEdges(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this.checkWritable('edges');
    this._skp._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'edge');
    if (pts.length < 2) throw new SkpWriteError('edges need at least 2 points');
    const added = this._skp._definitionWriter().writeEdges(
      pts, this.vertexSlots, this.edgeRegistry, options
    );
    this.newEntityCount += added;
  }

  addPolyline(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this.checkWritable('polylines');
    this._skp._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'polyline');
    if (pts.length < 2) throw new SkpWriteError('a polyline needs at least 2 points');
    this.newEntityCount += this._skp._definitionWriter().writePolyline(
      pts, this.vertexSlots, this.edgeRegistry,
      options.closed ?? false, options.hiddenEdges ?? false, options.softEdges ?? false, options.smoothEdges ?? false,
      options.layer ?? 0
    );
  }

  addConstructionLine(point: Point3, options: AddConstructionLineOptions = {}): void {
    this.checkWritable('construction lines');
    this._skp._checkLayerHandle(options.layer);
    this._skp._definitionWriter().writeConstructionLine(
      toPoint3(point),
      options.point2 !== undefined ? toPoint3(options.point2) : undefined,
      options.direction !== undefined ? toPoint3(options.direction) : undefined,
      options.layer ?? 0,
      options.hidden ?? false
    );
    this.newEntityCount += 1;
  }

  addConstructionPoint(position: Point3, options: GuideOptions = {}): void {
    this.checkWritable('construction points');
    this._skp._checkLayerHandle(options.layer);
    this._skp._definitionWriter().writeConstructionPoint(
      toPoint3(position),
      options.layer ?? 0,
      options.hidden ?? false
    );
    this.newEntityCount += 1;
  }

  /** Add a section plane inside this component definition. */
  addSectionPlane(point: Point3, normal: Point3, options: SectionPlaneOptions = {}): void {
    this.checkWritable('section planes');
    this._skp._checkLayerHandle(options.layer);
    this._skp._definitionWriter().writeSectionPlane(toPoint3(point), toPoint3(normal), options);
    this.newEntityCount += 1;
  }

  /** Place one instance of another, already-closed component definition
   * inside this one - the same nesting real SketchUp supports.
   * `definition` must come from this same builder, and be a different,
   * already-closed definition (never `this`). */
  addInstance(definition: ComponentDefinitionBuilder, options: AddInstanceOptions = {}): void {
    this.checkWritable('instances');
    this._skp._checkMaterialHandle(options.material, 'material');
    this._skp._checkLayerHandle(options.layer);
    if (definition._skp !== this._skp) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(definition.name)} belongs to a different builder (a different create() call) - its slot number is meaningless here`
      );
    }
    if (definition === (this as unknown as ComponentDefinitionBuilder)) {
      throw new SkpWriteError(`component definition ${JSON.stringify(this.name)} cannot nest an instance of itself`);
    }
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    this.newEntityCount += this._skp._definitionWriter().writeInstance(
      definition.slot, options.name ?? definition.name, translation, matrix3x3,
      options.material ?? 0, options.layer ?? 0, attributeDicts, options.hidden ?? false
    );
  }

  /** Place another, already-closed component definition inside this one
   * as a *group* rather than a component instance. A nested group can't
   * be declared inline - build the group's geometry with a normal
   * `addComponentDefinition` first, then place it here. */
  addGroupInstance(definition: ComponentDefinitionBuilder, options: AddGroupInstanceOptions = {}): void {
    this.checkWritable('groups');
    this._skp._checkMaterialHandle(options.material, 'material');
    this._skp._checkLayerHandle(options.layer);
    if (definition._skp !== this._skp) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(definition.name)} belongs to a different builder (a different create() call) - its slot number is meaningless here`
      );
    }
    if (definition === (this as unknown as ComponentDefinitionBuilder)) {
      throw new SkpWriteError(`component definition ${JSON.stringify(this.name)} cannot nest a group instance of itself`);
    }
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    this.newEntityCount += this._skp._definitionWriter().writeGroup(
      definition.slot, options.name ?? definition.name, translation, matrix3x3,
      options.material ?? 0, options.layer ?? 0, attributeDicts, options.hidden ?? false
    );
    // the definition behind a group is a group's definition to SketchUp: flag it (it closed earlier in the same definition buffer, which is only copied out on save). A definition placed both as a group and as a component instance reads as a group.
    if (definition._groupFlagPos !== undefined) this._skp._patchDefinitionCount(definition._groupFlagPos, 1);
  }

  /** Add a FREE linear dimension between two explicit points (inches,
   * definition-local space). Pass a signed scalar `offset` or a 3D
   * `offsetVector` whose component perpendicular to `p1 -> p2` determines
   * the plane and side of the dimension line. */
  addDimension(p1: Point3, p2: Point3, offset?: number, options?: DimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, offsetVector: Point3, options?: DimensionOptions): void;
  addDimension(
    p1: Point3,
    p2: Point3,
    offsetOrVector: number | Point3 = 10.0,
    options: DimensionOptions = {}
  ): void {
    this.checkWritable('dimensions');
    this._skp._checkLayerHandle(options.layer);
    if (typeof offsetOrVector === 'number') {
      this._skp._definitionWriter().writeDimension(toPoint3(p1), toPoint3(p2), offsetOrVector, undefined, options);
    } else {
      this._skp._definitionWriter().writeDimension(toPoint3(p1), toPoint3(p2), 0.0, toPoint3(offsetOrVector), options);
    }
    this.newEntityCount += 1;
  }

  /** Add owner-local leader or screen text, with optional tag and hidden state. */
  addText(
    text: string,
    point: Point3,
    leader: Point3 = [15.0, 15.0, 15.0],
    options: TextOptions = {}
  ): void {
    this.checkWritable('text');
    this._skp._checkLayerHandle(options.layer);
    this._skp._definitionWriter().writeText(text, toPoint3(point), toPoint3(leader), options);
    this.newEntityCount += 1;
  }

  /** @internal called automatically once the defining callback (passed
   * to addComponentDefinition/addGroup) returns. */
  _close(): void {
    if (this.newEntityCount === 0) {
      throw new SkpWriteError(`component definition ${JSON.stringify(this.name)} has no geometry - add at least one face`);
    }
    const writer = this._skp._definitionWriter();
    this._skp._patchDefinitionCount(this.countPatchPos, this.newEntityCount);
    this._groupFlagPos = writer.writeDefinitionTail(
      this.name,
      this.isGroupFlag,
      this.guidBytes,
      this.alwaysFacesCamera,
      this.shadowsFaceSun
    );
    this.closed = true;
    this._skp._clearOpenDefinition();
    if (this.groupPlacement !== undefined) {
      // Deferred rather than written here - see SkpBuilder._ensureGeometryWriter.
      this._skp._pushPendingGroup(this, this.groupPlacement);
    }
  }
}

/**
 * Accumulates geometry and writes it into a new legacy-format (v17)
 * `.skp` file. Construct via `create()`, not directly.
 */
export class SkpBuilder {
  private doc: BlankDocument;
  private data: Uint8Array;
  private materialInsertPos: number;
  private base: number;
  private layerCountPos: number;
  private origLayerCount: number;
  private layerInsertPos: number;
  private defCountPos: number;
  private origDefCount: number;
  private rootCountPos: number;
  private origRootCount: number;
  private tailPos: number;
  private scaffoldNextSlot: number;
  private scaffoldClassSlot: Record<string, number>;
  private dimFontPayload: Uint8Array;

  private materialWriter: ArchiveWriter;
  /** Every material registered so far, by name - populated by
   * addMaterial/addTextureMaterial as a side effect. */
  readonly materialsByName = new Map<string, number>();
  /** @internal */
  readonly _appliedSizes = new Map<number, [number, number]>();
  private materialCount = 0;

  private layerWriterBase: number;
  private layerWriter: ArchiveWriter | null = null;
  private layerWriterStart: number | null = null;
  /** Every layer registered so far, by name - populated by addLayer. */
  readonly layersByName = new Map<string, number>();
  private layerCount = 0;
  private scenes: StoredScene[] = [];
  private modelCamera: StoredCamera | null = null;

  private definitionWriterInstance: ArchiveWriter | null = null;
  private definitionWriterStart: number | null = null;
  private definitionCount = 0;
  private openDefinition: ComponentDefinitionBuilder | null = null;
  private pendingGroups: Array<[ComponentDefinitionBuilder, GroupPlacement]> = [];

  private geometryWriter: ArchiveWriter | null = null;
  private vertexSlots = new Map<string, number>();
  private edgeRegistry = new Map<string, [number, number]>();
  private newEntityCount = 0;
  private faceCount = 0;
  private documentOptions: NormalizedDocumentOptions | null = null;
  private modelGuid: number[] | null = null;

  /** First persistent id this builder hands out: the blank document's initial counter. */
  private pidStart: number;

  constructor(doc: BlankDocument = BLANK_DOC, preserveDocGuid = false) {
    this.doc = doc;
    let hasCustomDocGuid = preserveDocGuid;
    if (!hasCustomDocGuid && doc !== BLANK_DOC) {
      for (let i = 0; i < 16; i++) {
        if (doc.data[doc.modelGuidOffset + i] !== BLANK_DOC.data[BLANK_DOC.modelGuidOffset + i]) {
          hasCustomDocGuid = true;
          break;
        }
      }
    }
    this.modelGuid = hasCustomDocGuid ? null : archiveUuid('');
    this.data = doc.data;
    this.materialInsertPos = doc.materialInsertPos;
    this.base = doc.materialBaseSlot;
    this.layerCountPos = doc.layerCountPos;
    this.origLayerCount = doc.origLayerCount;
    this.layerInsertPos = doc.layerInsertPos;
    this.defCountPos = doc.defCountPos;
    this.origDefCount = doc.origDefCount;
    this.rootCountPos = doc.rootCountPos;
    this.origRootCount = doc.origRootCount;
    this.tailPos = doc.tailPos;
    this.scaffoldNextSlot = doc.scaffoldNextSlot;
    this.scaffoldClassSlot = { ...doc.scaffoldClassSlot };
    this.layerWriterBase = doc.layerWriterBaseSlot;
    this.dimFontPayload = packSkFontBody(
      doc.dimFontName,
      doc.dimFontPointSize,
      doc.dimFontFlags,
      doc.dimFontUseWorldSize,
      doc.dimFontWorldSize
    );
    this.pidStart = readU64(this.data, doc.pidCounterOffset);
    this.materialWriter = new ArchiveWriter(this.base, {}, this.pidStart, this.dimFontPayload);
  }

  /** The next free persistent ID: sections are written in order (materials,
   * layers, definitions, root geometry), each continuing where the previous
   * one stopped. */
  private nextPid(): number {
    return (this.geometryWriter ?? this.definitionWriterInstance ?? this.layerWriter ?? this.materialWriter).nextPid;
  }

  /** Set decimal display units and working/saved style values without scaling geometry. */
  setDocumentOptions(options: DocumentOptions): void {
    const lengthUnit = options.lengthUnit ?? 0;
    const lengthPrecision = options.lengthPrecision ?? 3;
    if (
      !Number.isInteger(lengthUnit) ||
      lengthUnit < 0 ||
      lengthUnit > 5 ||
      !Number.isInteger(lengthPrecision) ||
      lengthPrecision < 0 ||
      lengthPrecision > 6
    ) {
      throw new SkpWriteError('invalid decimal display units or precision');
    }
    const styleItems = new Map<number, number>();
    if (options.styleItems instanceof Map) {
      for (const [k, v] of options.styleItems.entries()) {
        if (!Number.isFinite(v) || v < -2147483648.0 || v > 4294967295.0) {
          throw new SkpWriteError('style scalar is out of range');
        }
        styleItems.set(Math.trunc(k), v);
      }
    } else if (options.styleItems !== undefined) {
      for (const [k, v] of Object.entries(options.styleItems)) {
        if (!Number.isFinite(v) || v < -2147483648.0 || v > 4294967295.0) {
          throw new SkpWriteError('style scalar is out of range');
        }
        styleItems.set(Number(k), v);
      }
    }
    this.documentOptions = { lengthUnit, lengthPrecision, styleItems };
  }

  addMaterial(name: string, rgba: readonly number[], opacityOrOptions?: number | AddMaterialOptions): number {
    if (this.geometryWriter !== null) throw new SkpWriteError('addMaterial must be called before any addFace calls');
    if (this.layerWriter !== null) throw new SkpWriteError('addMaterial must be called before any addLayer calls');
    if (this.definitionWriterInstance !== null) {
      throw new SkpWriteError('addMaterial must be called before any addComponentDefinition calls');
    }
    if (this.materialsByName.has(name)) return this.materialsByName.get(name)!;
    let full = rgba;
    if (full.length === 3) full = [...full, 255];
    if (full.length !== 4 || !full.every((c) => Number.isInteger(c) && c >= 0 && c <= 255)) {
      throw new SkpWriteError('rgba must be 3 or 4 integers in 0-255');
    }
    const opts: AddMaterialOptions =
      typeof opacityOrOptions === 'number' ? { opacity: opacityOrOptions } : (opacityOrOptions ?? {});
    let opacity = opts.opacity;
    if (full[3] < 255) {
      if (opacity === undefined) opacity = full[3] / 255.0;
      full = [full[0], full[1], full[2], 255];
    }
    const attributeDicts = attributeDictsFrom(opts.attributes, opts.attributeDictName ?? 'attributes', opts.attributeDicts);
    const slot = this.materialWriter.writeMaterial(
      name,
      full as [number, number, number, number],
      opacity,
      attributeDicts
    );
    this.materialsByName.set(name, slot);
    this.materialCount += 1;
    return slot;
  }

  /** Register an image-textured material and return a handle to pass as
   * addFace's `material` option. Unlike Python's `add_texture_material`
   * (which reads a file path), this takes the image bytes directly - a
   * deliberate adaptation since this package targets the browser as well
   * as Node, where there's no universal way to read an arbitrary file
   * path. `texturePath`, if given, is stored as-is in the material
   * record (SketchUp shows it as the texture's original file path); it
   * has no effect on the embedded image bytes themselves.
   *
   * `appliedHeight`/`appliedWidth`, if given, are the applied size in
   * INCHES - how much model space one tile of the image covers. Both
   * default to 1.0. A texture applied without positioning carries no
   * per-face UV record, so this pair IS its mapping - and see
   * writeTexturedMaterial's own comment for why it matters even for
   * addFace's `frontUv`/`backUv` pinning (a positioned mapping still
   * divides by it). `appliedWidth` and `opacity` sit after `appliedHeight`
   * (not alongside it) so an existing positional call passing
   * `appliedHeight` as the 4th argument keeps meaning what it always
   * meant. */
  addTextureMaterial(
    name: string,
    imageBytes: Uint8Array,
    texturePath = '',
    appliedHeight?: number,
    appliedWidth?: number,
    opacity?: number,
    options: Omit<AddMaterialOptions, 'opacity'> = {}
  ): number {
    if (this.geometryWriter !== null) {
      throw new SkpWriteError('addTextureMaterial must be called before any addFace calls');
    }
    if (this.layerWriter !== null) {
      throw new SkpWriteError('addTextureMaterial must be called before any addLayer calls');
    }
    if (this.definitionWriterInstance !== null) {
      throw new SkpWriteError('addTextureMaterial must be called before any addComponentDefinition calls');
    }
    if (this.materialsByName.has(name)) return this.materialsByName.get(name)!;
    const subtype = detectImageSubtype(imageBytes);
    const attributeDicts = attributeDictsFrom(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    const slot = this.materialWriter.writeTexturedMaterial(
      name,
      imageBytes,
      texturePath,
      subtype,
      appliedHeight,
      appliedWidth,
      opacity,
      attributeDicts
    );
    this.materialsByName.set(name, slot);
    this._appliedSizes.set(slot, [appliedWidth ?? 1.0, appliedHeight ?? 1.0]);
    this.materialCount += 1;
    return slot;
  }

  /** Register an image-textured material from PNG, JPEG, or TIFF bytes in
   * memory using an options object. An omitted `options.filename` stores
   * `name` plus `.png`, `.jpg`, or `.tif` according to the detected format. */
  addTextureMaterialBytes(
    name: string,
    imageBytes: Uint8Array,
    options: AddTextureMaterialOptions = {}
  ): number {
    if (this.geometryWriter !== null) {
      throw new SkpWriteError('addTextureMaterialBytes must be called before any addFace calls');
    }
    if (this.layerWriter !== null) {
      throw new SkpWriteError('addTextureMaterialBytes must be called before any addLayer calls');
    }
    if (this.definitionWriterInstance !== null) {
      throw new SkpWriteError('addTextureMaterialBytes must be called before any addComponentDefinition calls');
    }
    if (this.materialsByName.has(name)) return this.materialsByName.get(name)!;
    if (imageBytes.length === 0) {
      throw new SkpWriteError(`empty texture image bytes for material: ${name}`);
    }
    const subtype = detectImageSubtype(imageBytes);
    const ext = subtype === 1 ? '.jpg' : subtype === 3 ? '.tif' : '.png';
    const storedPath = options.filename !== undefined ? options.filename : `${name}${ext}`;
    const appliedWidth =
      options.appliedWidth !== undefined
        ? options.appliedWidth
        : options.width !== undefined && options.width > 0
          ? options.width
          : undefined;
    const appliedHeight = options.appliedHeight ?? options.height;
    const attributeDicts = attributeDictsFrom(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    const slot = this.materialWriter.writeTexturedMaterial(
      name,
      imageBytes,
      storedPath,
      subtype,
      appliedHeight,
      appliedWidth,
      options.opacity,
      attributeDicts
    );
    this.materialsByName.set(name, slot);
    this._appliedSizes.set(slot, [appliedWidth ?? 1.0, appliedHeight ?? 1.0]);
    this.materialCount += 1;
    return slot;
  }

  /** @internal Bind `"Layer0"` in `layersByName` to the scaffold's built-in `Layer0` slot (shifted by materials). */
  _registerBuiltInLayer0(): number {
    const materialShift = this.materialWriter.nextSlot - this.base;
    const rawSlot = (this.data[this.doc.activeLayerRefPos] | (this.data[this.doc.activeLayerRefPos + 1] << 8)) & 0x7fff;
    const slot = rawSlot + materialShift;
    this.layersByName.set('Layer0', slot);
    return slot;
  }

  addLayer(name: string, options: AddLayerOptions = {}): number {
    if (this.geometryWriter !== null) throw new SkpWriteError('addLayer must be called before any addFace calls');
    if (this.definitionWriterInstance !== null) {
      throw new SkpWriteError('addLayer must be called before any addComponentDefinition calls');
    }
    if (this.layersByName.has(name)) return this.layersByName.get(name)!;
    let rgba: [number, number, number, number] | undefined;
    if (options.color !== undefined) {
      let c = options.color;
      if (c.length === 3) c = [...c, 255];
      if (c.length !== 4 || !c.every((v) => Number.isInteger(v) && v >= 0 && v <= 255)) {
        throw new SkpWriteError('color must be 3 or 4 integers in 0-255');
      }
      rgba = c as [number, number, number, number];
    }
    const attributeDicts = attributeDictsFrom(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    if (this.layerWriter === null) {
      const materialShift = this.materialWriter.nextSlot - this.base;
      this.layerWriterStart = this.layerWriterBase + materialShift;
      this.layerWriter = new ArchiveWriter(
        this.layerWriterStart,
        this.materialShiftedClassSlot(),
        this.materialWriter.nextPid,
        this.dimFontPayload
      );
    }
    const slot = this.layerWriter.writeLayer(name, true, options.hidden ?? false, rgba, attributeDicts);
    this.layersByName.set(name, slot);
    this.layerCount += 1;
    return slot;
  }

  /** @internal Reject a material/backMaterial option that isn't a handle
   * this builder's own addMaterial()/addTextureMaterial() actually
   * returned. Without this, a stray value - most commonly a layer handle
   * passed to the wrong option by mistake - gets written straight into
   * the file as a material reference: this project's own reader tolerates
   * the dangling reference silently, but real SketchUp rejects the whole
   * file as corrupt on open, with no indication of which call caused it. */
  _checkMaterialHandle(value: number | undefined, param: string): void {
    if (value && ![...this.materialsByName.values()].includes(value)) {
      throw new SkpWriteError(
        `${param}=${value} is not a handle this builder's addMaterial()/addTextureMaterial() ` +
          'returned - passing an unrelated value (e.g. a layer handle by mistake) would silently ' +
          'write an invalid material reference that real SketchUp rejects on open'
      );
    }
  }

  /** @internal Reject a layer option that isn't a handle this builder's
   * own addLayer() actually returned - see `_checkMaterialHandle` for why
   * this matters. */
  _checkLayerHandle(value: number | undefined, param = 'layer'): void {
    if (value && ![...this.layersByName.values()].includes(value)) {
      throw new SkpWriteError(
        `${param}=${value} is not a handle this builder's addLayer() returned - passing an ` +
          'unrelated value (e.g. a material handle by mistake) would silently write an invalid ' +
          'layer reference that real SketchUp rejects on open'
      );
    }
  }

  private materialShiftedClassSlot(): Record<string, number> {
    const materialShift = this.materialWriter.nextSlot - this.base;
    const out: Record<string, number> = {};
    for (const [n, s] of Object.entries(this.scaffoldClassSlot)) out[n] = s + materialShift;
    return out;
  }

  private layerShift(): number {
    if (this.layerWriter === null) return 0;
    return this.layerWriter.nextSlot - (this.layerWriterStart as number);
  }

  private postLayerClassSlot(): Record<string, number> {
    if (this.layerWriter !== null) return { ...this.layerWriter.classSlot };
    return this.materialShiftedClassSlot();
  }

  /** Set the file/model UUID (also its identity when imported as a component).
   * Accepts 32 hex digits or 8-4-4-4-12, case-insensitive; invalid values throw
   * SkpWriteError; empty generates a new UUID. */
  setGuid(guid: string): void {
    this.modelGuid = archiveUuid(guid);
  }

  private startDefinition(
    name: string,
    caller: string,
    groupPlacement?: GroupPlacement,
    attributeDicts: ReadonlyArray<[string, AttributeDict]> = [],
    guidBytes?: number[],
    isGroup = false,
    alwaysFacesCamera = false,
    shadowsFaceSun = false
  ): ComponentDefinitionBuilder {
    if (this.geometryWriter !== null) {
      throw new SkpWriteError(`${caller} must be called before any addFace/addInstance calls`);
    }
    if (this.openDefinition !== null) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(this.openDefinition.name)} is still open - close it before starting another`
      );
    }
    if (this.definitionWriterInstance === null) {
      this.definitionWriterStart =
        this.scaffoldNextSlot + (this.materialWriter.nextSlot - this.base) + this.layerShift();
      this.definitionWriterInstance = new ArchiveWriter(
        this.definitionWriterStart,
        this.postLayerClassSlot(),
        this.nextPid(),
        this.dimFontPayload
      );
    }
    const [slot, countPatchPos] = this.definitionWriterInstance.writeDefinitionHeader(attributeDicts);
    this.definitionCount += 1;
    const comp = new ComponentDefinitionBuilder(
      this,
      slot,
      name,
      countPatchPos,
      groupPlacement,
      guidBytes,
      isGroup,
      alwaysFacesCamera,
      shadowsFaceSun
    );
    this.openDefinition = comp;
    return comp;
  }

  /** Start a new reusable component definition. `build` runs
   * synchronously; add geometry to the definition inside it (via
   * `.addFace` etc.) - the returned, already-closed builder can then be
   * passed to `addInstance` to place copies of it in the model.
   *
   * ```ts
   * const chair = builder.addComponentDefinition('Chair', (def) => {
   *   def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]);
   * });
   * builder.addInstance(chair, { translation: [100, 0, 0] });
   * ```
   *
   * Must be called before any addFace/addInstance call on the builder
   * itself - component definitions splice in after materials and
   * layers, before root-level geometry. */
  addComponentDefinition(
    name: string, build: (def: ComponentDefinitionBuilder) => void, options: AddComponentDefinitionOptions = {}
  ): ComponentDefinitionBuilder {
    const guidBytes = archiveUuid(options.guid);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const def = this.startDefinition(
      name,
      'addComponentDefinition',
      undefined,
      attributeDicts,
      guidBytes,
      options.isGroup ?? false,
      options.alwaysFacesCamera ?? false,
      options.shadowsFaceSun ?? false
    );
    build(def);
    def._close();
    return def;
  }

  /** Start a new group. `build` runs synchronously; add geometry inside
   * it - the group is placed at `translation`/`matrix3x3` automatically
   * once `build` returns, unlike `addComponentDefinition` there is no
   * separate placement call.
   *
   * ```ts
   * builder.addGroup((table) => {
   *   table.addFace([[0, 0, 0], [30, 0, 0], [30, 30, 0], [0, 30, 0]]);
   * }, { name: 'Table', translation: [50, 0, 0] });
   * ``` */
  addGroup(build: (def: ComponentDefinitionBuilder) => void, options: AddGroupOptions = {}): ComponentDefinitionBuilder {
    this._checkMaterialHandle(options.material, 'material');
    this._checkLayerHandle(options.layer);
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const placement: GroupPlacement = [
      translation, matrix3x3, options.material ?? 0, options.layer ?? 0, attributeDicts, options.hidden ?? false,
    ];
    const def = this.startDefinition(options.name ?? 'Group', 'addGroup', placement);
    build(def);
    def._close();
    return def;
  }

  private definitionShift(): number {
    if (this.definitionWriterInstance === null) return 0;
    return this.definitionWriterInstance.nextSlot - (this.definitionWriterStart as number);
  }

  private postDefinitionClassSlot(): Record<string, number> {
    if (this.definitionWriterInstance !== null) return { ...this.definitionWriterInstance.classSlot };
    return this.postLayerClassSlot();
  }

  /** Place one instance of `definition` (from addComponentDefinition,
   * already closed) in the model. `rotation`, if given, is an
   * alternative to `matrix3x3` for the common case of a pure rotation. */
  addInstance(definition: ComponentDefinitionBuilder, options: AddInstanceOptions = {}): void {
    this._checkMaterialHandle(options.material, 'material');
    this._checkLayerHandle(options.layer);
    if (definition._skp !== this) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(definition.name)} belongs to a different builder (a different create() call) - its slot number is meaningless here`
      );
    }
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    this.ensureGeometryWriter();
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writeInstance(
      definition.slot, options.name ?? definition.name, translation, matrix3x3,
      options.material ?? 0, options.layer ?? 0, attributeDicts, options.hidden ?? false
    );
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Place one root-level `CGroup` referencing an already-closed `definition` and flag `definition` as a group. */
  addGroupInstance(definition: ComponentDefinitionBuilder, options: AddGroupInstanceOptions = {}): void {
    this._checkMaterialHandle(options.material, 'material');
    this._checkLayerHandle(options.layer);
    if (definition._skp !== this) {
      throw new SkpWriteError(
        `component definition ${JSON.stringify(definition.name)} belongs to a different builder (a different create() call) - its slot number is meaningless here`
      );
    }
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const attributeDicts = attributeDictsFrom(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    this.ensureGeometryWriter();
    if (definition._groupFlagPos !== undefined) {
      this._patchDefinitionCount(definition._groupFlagPos, 1);
    }
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writeGroup(
      definition.slot,
      options.name ?? definition.name,
      translation,
      matrix3x3,
      options.material ?? 0,
      options.layer ?? 0,
      attributeDicts,
      options.hidden ?? false
    );
    this.faceCount += 1;
  }

  /** Place a SketchUp Image entity (File > Import > Image) - a picture
   * placed as its own object, distinct from painting a texture material
   * onto an ordinary face (an Image gets its own Outliner classification
   * and explode behavior a plain textured face doesn't).
   *
   * `width`/`height` size the image's quad in inches; the image covers it
   * edge to edge, undistorted regardless of the source file's own pixel
   * aspect ratio (get the ratio right yourself if that matters). Unlike
   * `addTextureMaterial`, this takes the image bytes directly (browser
   * compatibility - see addTextureMaterial's own note).
   *
   * ```ts
   * builder.addImage(photoBytes, 48, 36, {
   *   translation: [0, 0, 40],
   *   rotation: { axis: [1, 0, 0], angleRadians: Math.PI / 2 },
   * });
   * ```
   *
   * Must be called before any addLayer/addComponentDefinition/addGroup/
   * addFace/addInstance call - like addTextureMaterial (which this calls
   * internally to register the image itself), it needs a material, and
   * this writer's file format requires every material to be registered
   * before any geometry section begins.
   *
   * The image's quad and UV mapping are pinned explicitly (addFace's
   * `frontUv`), not left to the default per-material tile-size projection
   * - the read-side UV formula divides by the material's applied height
   * even for a pinned mapping, and addTextureMaterial's default height
   * (1.0) makes that division a no-op against this method's own 0..1
   * pins.
   *
   * ⚠️ Unlike every other entity this writer produces, CImage's exact
   * binary schema version (see IMAGE_SCHEMA) is a best-effort guess, not
   * calibrated against a real SketchUp-authored Image entity - none was
   * available. This project's own reader round-trips the result
   * correctly, but real SketchUp's acceptance of the file is unverified
   * beyond the Python port's own real-SketchUp test (placement/
   * orientation/texture all confirmed correct there - see CHECKLIST.md). */
  addImage(imageBytes: Uint8Array, width: number, height: number, options: AddImageOptions = {}): void {
    this._checkLayerHandle(options.layer);
    const translation: Point3 = options.translation ?? [0, 0, 0];
    const matrix3x3 = resolvePlacement(translation, options.matrix3x3, options.rotation);
    const mat = this.addTextureMaterial(`__openskp_image_${this.materialCount}`, imageBytes, options.texturePath ?? '');
    const imageDef = this.addComponentDefinition(`Image${this.definitionCount}`, (def) => {
      // Standard (0,0)-at-bottom-left, V increasing upward - no vertical
      // flip. Every other UV-related fact in this file is calibrated
      // against real SketchUp output; this one specific sense is NOT (no
      // ground truth available) and could come out upside down in real
      // SketchUp if its texture sampling flips V the other way.
      def.addFace(
        [[0, 0, 0], [width, 0, 0], [width, height, 0], [0, height, 0]],
        {
          material: mat,
          frontUv: [
            [[0, 0, 0], [0, 0]],
            [[width, 0, 0], [1, 0]],
            [[0, height, 0], [0, 1]],
          ],
        }
      );
    });
    this.ensureGeometryWriter();
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writeImage(
      imageDef.slot, translation, matrix3x3, options.layer ?? 0, options.hidden ?? false
    );
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  private ensureGeometryWriter(): void {
    if (this.geometryWriter !== null) return;
    if (this.openDefinition !== null) {
      // Calling this while a definition/group is still open would lock in
      // the geometry writer's starting slot before that definition
      // finishes growing definitionWriterInstance - corrupting every
      // back-reference root-level geometry makes.
      throw new SkpWriteError(
        `component definition ${JSON.stringify(this.openDefinition.name)} is still open - close it before adding root-level geometry`
      );
    }
    const materialShift = this.materialWriter.nextSlot - this.base;
    this.geometryWriter = new ArchiveWriter(
      this.scaffoldNextSlot + materialShift + this.layerShift() + this.definitionShift(),
      this.postDefinitionClassSlot(),
      this.nextPid(),
      this.dimFontPayload
    );
    if (this.definitionWriterInstance !== null) {
      this.geometryWriter.dimFontSlot = this.definitionWriterInstance.dimFontSlot;
    }
    // Flush any groups that closed earlier, in the order they were
    // created - deferred until now so closing one group doesn't lock in
    // root-level slot numbering before a later addGroup/
    // addComponentDefinition call has had a chance to run.
    for (const [comp, [translation, matrix3x3, mat, layer, attributeDicts, hidden]] of this.pendingGroups) {
      this.newEntityCount += this.geometryWriter.writeGroup(comp.slot, comp.name, translation, matrix3x3, mat, layer, attributeDicts, hidden);
      this.faceCount += 1;
    }
    this.pendingGroups = [];
  }

  /** Add one planar face, defined by 3+ coplanar points (inches) forming
   * a closed polygon in order - do not repeat the first point. Vertices
   * and edges are automatically shared with previously-added faces
   * wherever a point's coordinates match exactly. */
  addFace(points: readonly Point3[], options: AddFaceOptions = {}): void {
    this._checkMaterialHandle(options.material, 'material');
    this._checkMaterialHandle(options.backMaterial, 'backMaterial');
    this._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'face');
    if (pts.length < 3) throw new SkpWriteError('a face needs at least 3 points');
    const holes = (options.holes ?? []).map((h) => finitePoints(h, 'face hole'));
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const frontUv = scalePins(options.frontUv, options.material !== undefined ? this._appliedSizes.get(options.material) : undefined);
    const backUv = scalePins(options.backUv, options.backMaterial !== undefined ? this._appliedSizes.get(options.backMaterial) : undefined);
    this.ensureGeometryWriter();
    this.newEntityCount += writeFaceOrTriangulate({
      writer: this.geometryWriter as ArchiveWriter,
      points: pts, vertexSlots: this.vertexSlots, edgeRegistry: this.edgeRegistry,
      material: options.material ?? 0, layer: options.layer ?? 0, backMaterial: options.backMaterial ?? 0,
      hidden: options.hidden ?? false, softEdges: options.softEdges ?? false, smoothEdges: options.smoothEdges ?? false,
      hiddenEdges: options.hiddenEdges ?? false, frontUv, backUv,
      attributeDicts, autoTriangulate: options.autoTriangulate ?? false, holes,
    });
    this.faceCount += 1;
  }

  /** Add one circular face - a true SketchUp circle (editable by radius,
   * re-tessellatable), not `numSegments` disconnected straight edges. */
  addCircle(center: Point3, normal: Point3, radius: number, options: AddCircleOptions = {}): void {
    this._checkMaterialHandle(options.material, 'material');
    this._checkMaterialHandle(options.backMaterial, 'backMaterial');
    this._checkLayerHandle(options.layer);
    const numSegments = options.numSegments ?? 24;
    if (!(numSegments >= 3 && numSegments <= 255)) {
      throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
    }
    const c = toPoint3(center);
    const n = normalize3(toPoint3(normal));
    radius = positiveRadius(radius);
    checkFiniteCurve(c, n, radius);
    const attributeDicts = attributeDictsFrom(options.attributes, options.attributeDictName ?? 'attributes', options.attributeDicts);
    const frontUv = scalePins(options.frontUv, options.material !== undefined ? this._appliedSizes.get(options.material) : undefined);
    const backUv = scalePins(options.backUv, options.backMaterial !== undefined ? this._appliedSizes.get(options.backMaterial) : undefined);
    this.ensureGeometryWriter();
    const [u, w] = circleBasis(n);
    const xaxis: Point3 = [radius * u[0], radius * u[1], radius * u[2]];
    const curveParams: CurveParams = { center: c, normal: n, xaxis, startAngle: 0, endAngle: 2 * Math.PI, radius, numSegments };
    const points = circlePoints(c, radius, numSegments, u, w);
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writeFace(
      points, this.vertexSlots, this.edgeRegistry,
      options.material ?? 0, options.layer ?? 0, options.backMaterial ?? 0,
      options.hidden ?? false, false, false, false,
      frontUv, backUv, attributeDicts, curveParams
    );
    this.faceCount += 1;
  }

  /** Add one partial (open) arc - a genuine SketchUp arc entity, edges
   * only, no face. `startAngle`/`endAngle` (radians) measure the sweep
   * from an arbitrary but fixed reference direction in the arc's plane. */
  addArc(center: Point3, normal: Point3, radius: number, startAngle: number, endAngle: number, options: AddArcOptions = {}): void {
    const numSegments = options.numSegments ?? 24;
    if (!(numSegments >= 3 && numSegments <= 255)) {
      throw new SkpWriteError(`num_segments must be between 3 and 255, got ${numSegments}`);
    }
    if (endAngle === startAngle) {
      throw new SkpWriteError('start_angle and end_angle must differ - use addCircle for a full circle');
    }
    const c = toPoint3(center);
    const n = normalize3(toPoint3(normal));
    radius = positiveRadius(radius);
    checkFiniteCurve(c, n, radius, startAngle, endAngle);
    this.ensureGeometryWriter();
    const [u, w] = circleBasis(n);
    const xaxis: Point3 = [radius * u[0], radius * u[1], radius * u[2]];
    const curveParams: CurveParams = { center: c, normal: n, xaxis, startAngle, endAngle, radius, numSegments };
    const points = arcPoints(c, radius, numSegments, u, w, startAngle, endAngle);
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writeArc(
      points, this.vertexSlots, this.edgeRegistry, curveParams,
      options.hiddenEdges ?? false, options.softEdges ?? false, options.smoothEdges ?? false
    );
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Join consecutive points without creating a curve. Existing edges keep their flags and layer. */
  addEdges(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'edge');
    if (pts.length < 2) throw new SkpWriteError('edges need at least 2 points');
    this.ensureGeometryWriter();
    const added = (this.geometryWriter as ArchiveWriter).writeEdges(
      pts, this.vertexSlots, this.edgeRegistry, options
    );
    this.newEntityCount += added;
    if (added > 0) this.faceCount += 1; // Allow an edge-only model in toBytes.
  }

  /** Add one freeform polyline curve - a chain of straight edges grouped
   * into one genuine SketchUp "Curve" entity, no face. */
  addPolyline(points: readonly Point3[], options: AddPolylineOptions = {}): void {
    this._checkLayerHandle(options.layer);
    const pts = finitePoints(points, 'polyline');
    if (pts.length < 2) throw new SkpWriteError('a polyline needs at least 2 points');
    this.ensureGeometryWriter();
    this.newEntityCount += (this.geometryWriter as ArchiveWriter).writePolyline(
      pts, this.vertexSlots, this.edgeRegistry,
      options.closed ?? false, options.hiddenEdges ?? false, options.softEdges ?? false, options.smoothEdges ?? false,
      options.layer ?? 0
    );
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Add a FREE linear dimension between two explicit points (inches,
   * world space). `offset` is either a signed scalar distance in inches or
   * a 3D offset vector whose component perpendicular to `p1 -> p2`
   * determines the plane and side of the dimension line. See
   * ArchiveWriter.writeDimension for the record's ground truth. */
  addDimension(p1: Point3, p2: Point3, offset?: number, options?: DimensionOptions): void;
  addDimension(p1: Point3, p2: Point3, offsetVector: Point3, options?: DimensionOptions): void;
  addDimension(
    p1: Point3,
    p2: Point3,
    offsetOrVector: number | Point3 = 10.0,
    options: DimensionOptions = {}
  ): void {
    this._checkLayerHandle(options.layer);
    validateDimensionText(options.text ?? '');
    const a = toPoint3(p1);
    const b = toPoint3(p2);
    if (typeof offsetOrVector === 'number') {
      for (let i = 0; i < 3; i++) {
        if (!Number.isFinite(a[i]) || !Number.isFinite(b[i]) || !Number.isFinite(offsetOrVector)) {
          throw new SkpWriteError('addDimension coordinates must be finite');
        }
      }
      if (a[0] === b[0] && a[1] === b[1] && a[2] === b[2]) {
        throw new SkpWriteError('addDimension endpoints coincide');
      }
      this.ensureGeometryWriter();
      (this.geometryWriter as ArchiveWriter).writeDimension(a, b, offsetOrVector, undefined, options);
    } else {
      const ov = toPoint3(offsetOrVector);
      for (let i = 0; i < 3; i++) {
        if (!Number.isFinite(a[i]) || !Number.isFinite(b[i]) || !Number.isFinite(ov[i])) {
          throw new SkpWriteError('addDimension coordinates must be finite');
        }
      }
      if (a[0] === b[0] && a[1] === b[1] && a[2] === b[2]) {
        throw new SkpWriteError('addDimension endpoints coincide');
      }
      const length = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      if (!Number.isFinite(length) || length === 0) {
        throw new SkpWriteError('addDimension segment length must be finite and nonzero');
      }
      this.ensureGeometryWriter();
      (this.geometryWriter as ArchiveWriter).writeDimension(a, b, 0.0, ov, options);
    }
    this.newEntityCount += 1;
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Add a leader or screen text anchored at `point` (inches, world space),
   * with the label floating at `point + leader` and a leader line joining them. */
  addText(
    text: string,
    point: Point3,
    leader: Point3 = [15.0, 15.0, 15.0],
    options: TextOptions = {}
  ): void {
    this._checkLayerHandle(options.layer);
    prepareText(text, point, leader, options);
    this.ensureGeometryWriter();
    (this.geometryWriter as ArchiveWriter).writeText(text, point, leader, options);
    this.newEntityCount += 1;
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Add a construction/guide line (SketchUp's Construction Line tool).
   * Pass exactly one of `point2` (a bounded segment between `point` and
   * `point2`, matching `Entities#add_cline(p1, p2)`) or `direction` (an
   * unbounded guide line through `point`, matching
   * `Entities#add_cline(point, vector)`). See
   * ArchiveWriter.writeConstructionLine for the record's ground truth. */
  addConstructionLine(point: Point3, options: AddConstructionLineOptions = {}): void {
    this._checkLayerHandle(options.layer);
    const p = toPoint3(point);
    const p2 = options.point2 !== undefined ? toPoint3(options.point2) : undefined;
    const dir = options.direction !== undefined ? toPoint3(options.direction) : undefined;
    resolveConstructionLineParams(p, p2, dir);
    this.ensureGeometryWriter();
    (this.geometryWriter as ArchiveWriter).writeConstructionLine(
      p,
      p2,
      dir,
      options.layer ?? 0,
      options.hidden ?? false
    );
    this.newEntityCount += 1;
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Add a construction/guide point (SketchUp's Construction Point tool)
   * at `position` (inches, world space). See
   * ArchiveWriter.writeConstructionPoint for the record's ground truth. */
  addConstructionPoint(position: Point3, options: GuideOptions = {}): void {
    this._checkLayerHandle(options.layer);
    const pos = finitePoint3(position, 'addConstructionPoint');
    this.ensureGeometryWriter();
    (this.geometryWriter as ArchiveWriter).writeConstructionPoint(
      pos,
      options.layer ?? 0,
      options.hidden ?? false
    );
    this.newEntityCount += 1;
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /** Add a section plane (SketchUp's Section Plane tool) through `point`
   * with the given `normal` (need not be unit length), matching
   * `Entities#add_section_plane([point, normal])`. See
   * ArchiveWriter.writeSectionPlane for the record's ground truth. */
  addSectionPlane(point: Point3, normal: Point3, options: SectionPlaneOptions = {}): void {
    this._checkLayerHandle(options.layer);
    prepareSectionPlane(toPoint3(point), toPoint3(normal));
    this.ensureGeometryWriter();
    (this.geometryWriter as ArchiveWriter).writeSectionPlane(toPoint3(point), toPoint3(normal), options);
    this.newEntityCount += 1;
    this.faceCount += 1; // reuses the "at least one root entity" check in toBytes
  }

  /**
   * Add a scene (SketchUp's Scenes tabs; a "page" in the SDK): a named camera
   * plus the layers (tags) it hides. Captures everything (flags `0x7F`), keeps
   * insertion order, and selects the first scene without changing the model
   * start camera.
   */
  addScene(
    name: string,
    eye: Point3,
    target: Point3,
    upOrOptions?: Point3 | AddSceneOptions,
    maybeOptions?: AddSceneOptions
  ): void {
    let upArg: Point3 | undefined;
    let opts: AddSceneOptions = {};
    if (Array.isArray(upOrOptions)) {
      upArg = upOrOptions as Point3;
      opts = maybeOptions ?? {};
    } else if (upOrOptions !== undefined) {
      opts = upOrOptions as AddSceneOptions;
      upArg = opts.up;
    }
    if (typeof name !== 'string' || name.length === 0) {
      throw new SkpWriteError('a scene needs a name');
    }
    checkNoUnpairedSurrogateText(name, 'scene name');
    if (name.length >= 0xff) {
      throw new SkpWriteError('scene name too long to encode (255 char limit)');
    }
    if (this.scenes.some((s) => s.name === name)) {
      throw new SkpWriteError(`a scene named ${JSON.stringify(name)} already exists`);
    }
    const known = new Set(this.layersByName.values());
    const seen = new Set<number>();
    const hidden: number[] = [];
    const unknown: number[] = [];
    if (opts.hiddenLayers !== undefined) {
      for (const h of opts.hiddenLayers) {
        if (!Number.isInteger(h) || !known.has(h)) {
          unknown.push(h);
        } else if (!seen.has(h)) {
          seen.add(h);
          hidden.push(h);
        }
      }
    }
    if (unknown.length > 0) {
      throw new SkpWriteError(`hidden_layers has handles addLayer never returned: ${JSON.stringify(unknown)}`);
    }
    this.scenes.push({ name, ...this.resolveCamera(eye, target, upArg, opts), hiddenLayers: hidden });
  }

  /**
   * Set the model's start camera: the view the file opens with. Without this
   * call the file keeps the blank document's view, which can leave a large
   * model, or one far from the origin, out of sight. Same arguments and
   * defaults as `setCamera` of `createVff()`; the last call wins. Scenes keep
   * their own cameras.
   */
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
    this.modelCamera = this.resolveCamera(eye, target, up, opts);
  }

  /** Check a camera and fill in its defaults, for `addScene` and `setCamera`. */
  private resolveCamera(
    eye: Point3,
    target: Point3,
    upArg: Point3 | undefined,
    opts: SetCameraOptions
  ): StoredCamera {
    const eyePt = toPoint3(eye);
    const targetPt = toPoint3(target);
    const fov = opts.fov !== undefined ? Number(opts.fov) : 35.0;
    const orthoHeight = opts.orthoHeight !== undefined ? Number(opts.orthoHeight) : 200.0;
    const perspective = opts.perspective ?? true;
    const upPtRaw = upArg !== undefined ? toPoint3(upArg) : undefined;
    const nums = [...eyePt, ...targetPt, fov, orthoHeight, ...(upPtRaw ?? [])];
    if (!nums.every((v) => Number.isFinite(v))) {
      throw new SkpWriteError('scene camera values must be finite numbers');
    }
    const dx = targetPt[0] - eyePt[0];
    const dy = targetPt[1] - eyePt[1];
    const dz = targetPt[2] - eyePt[2];
    const dlen = Math.hypot(dx, dy, dz);
    if (dlen === 0 || !Number.isFinite(dlen)) {
      throw new SkpWriteError('scene camera eye and target coincide');
    }
    const upPt = upPtRaw ?? defaultSceneUp(eyePt, targetPt);
    const cx = dy * upPt[2] - dz * upPt[1];
    const cy = dz * upPt[0] - dx * upPt[2];
    const cz = dx * upPt[1] - dy * upPt[0];
    if (Math.hypot(cx, cy, cz) <= 1e-9 * dlen * Math.max(Math.hypot(upPt[0], upPt[1], upPt[2]), 1e-300)) {
      throw new SkpWriteError('scene up vector is zero or parallel to the view direction');
    }
    if (!(fov > 0 && fov < 180)) {
      throw new SkpWriteError('scene field of view must be between 0 and 180 degrees');
    }
    if (!(orthoHeight > 0)) {
      throw new SkpWriteError('scene ortho_height must be positive');
    }
    return { eye: eyePt, target: targetPt, up: upPt, perspective, fov, orthoHeight };
  }

  private serializeScenes(
    firstSlot: number,
    nextPid: number,
    patchedPrefix: readonly number[],
    patchedTail: readonly number[]
  ): SceneBlock {
    const doc = this.doc;
    const roOff = doc.renderingOptionsOffset;
    const roLen = doc.renderingOptionsLen;
    const rendering = patchedPrefix.slice(roOff, roOff + roLen);
    const shOff = doc.shadowInfoTailRel;
    const shLen = doc.shadowInfoLen;
    const shadow = patchedTail.slice(shOff, shOff + shLen);
    const styleObject = patchedTail.slice(doc.styleObjectTailRel, doc.styleTailRefs[0]);
    const styleOk =
      styleObject.length >= STYLE_DECL_PREFIX.length &&
      STYLE_DECL_PREFIX.every((b, idx) => styleObject[idx] === b);
    if (rendering.length !== roLen || shadow.length !== shLen || !styleOk) {
      throw new SkpWriteError('scaffold layout not as expected for scenes');
    }
    const sw = new ArchiveWriter(firstSlot, {}, nextPid, this.dimFontPayload);
    const { firstSceneSlot, styleSlot, styleClassSlot } = sw.writeScenes(
      this.scenes,
      doc.ccameraSlot,
      rendering,
      shadow,
      styleObject
    );
    return {
      data: sw.bytes.view(),
      slotsUsed: sw.nextSlot - firstSlot,
      firstSceneSlot,
      styleSlot,
      styleClassSlot,
      nextPid: sw.nextPid,
    };
  }

  /** Return the finished file's bytes. */
  toBytes(): Uint8Array {
    if (this.pendingGroups.length > 0) {
      // A file with only groups (no addFace/addInstance call) would
      // otherwise never flush them.
      this.ensureGeometryWriter();
    }
    if (this.faceCount === 0) throw new SkpWriteError('no geometry added - call addFace at least once before saving');

    const materialShift = this.materialWriter.nextSlot - this.base;
    const layerShift = this.layerShift();
    const definitionShift = this.definitionShift();
    const geometryInitialSlot = this.scaffoldNextSlot + materialShift + layerShift + definitionShift;
    const geometryShift = (this.geometryWriter as ArchiveWriter).nextSlot - geometryInitialSlot;
    const newRootCount = this.origRootCount + this.newEntityCount;
    const totalTailShift = materialShift + layerShift + definitionShift + geometryShift;

    // Collect the archive's pieces and assemble them into one exact-size
    // buffer at the end: no intermediate number[] of the whole file.
    const parts: Uint8Array[] = [];
    const out = {
      push: (part: ArrayLike<number>) => {
        parts.push(part instanceof Uint8Array ? part : Uint8Array.from(part));
      },
    };

    // The 4 bytes right before the material insertion point are a
    // reserved (always-present) mat_count field - zero/implicit in the
    // zero-material scaffold, not a gap that needs new bytes inserted.
    // Real SketchUp overwrites them in place rather than growing the
    // file by 4 extra bytes here.
    const doc = this.doc;
    const prefix = Array.from(this.data.subarray(0, doc.materialCountPos));
    if (this.modelGuid !== null) {
      for (let i = 0; i < 16; i++) prefix[doc.modelGuidOffset + i] = this.modelGuid[i];
    }
    if (this.documentOptions !== null) {
      patchDocumentPrefix(prefix, this.documentOptions, doc);
    }
    if (this.modelCamera !== null) {
      const body = storedCameraBody(this.modelCamera);
      if (body.length !== doc.cameraBodyLen) {
        throw new SkpWriteError(
          `packed camera body size (${body.length}) does not match the document (${doc.cameraBodyLen})`
        );
      }
      for (let i = 0; i < body.length; i++) prefix[doc.cameraBodyOffset + i] = body[i];
    }

    const tail = Array.from(this.data.subarray(this.tailPos));
    if (this.documentOptions !== null) {
      patchStyleItems(tail, doc.savedStyleItemsTailRel, this.documentOptions, doc);
      patchStyleItems(tail, doc.workingStyleItemsTailRel, this.documentOptions, doc);
    }

    let sceneBlock: SceneBlock | null = null;
    if (this.scenes.length > 0) {
      sceneBlock = this.serializeScenes(
        this.scaffoldNextSlot + totalTailShift,
        this.nextPid(),
        prefix,
        tail
      );
    }

    // The model's 64-bit next-persistent-ID counter: the next unused pid
    // after every section has allocated its entities.
    writeU64At(prefix, doc.pidCounterOffset, sceneBlock ? sceneBlock.nextPid : this.nextPid());
    out.push(prefix);
    out.push(u32Bytes(this.materialCount));
    out.push(this.materialWriter.bytes.view());

    // materialInsertPos -> layerInsertPos: Layer0 (and any other already-
    // existing layers) plus the layer_count field, unmodified except for
    // that count.
    const middle1 = Array.from(this.data.subarray(this.materialInsertPos, this.layerInsertPos));
    const layerCountRel = this.layerCountPos - this.materialInsertPos;
    writeU32At(middle1, layerCountRel, this.origLayerCount + this.layerCount);
    out.push(middle1);
    if (this.layerWriter !== null) out.push(this.layerWriter.bytes.view());

    // layerInsertPos -> defCountPos: just the active-layer anchor, which
    // needs +materialShift (never +layerShift - Layer0 itself never moves
    // just because more layers are appended after it).
    const middle2a = Array.from(this.data.subarray(this.layerInsertPos, this.defCountPos));
    if (materialShift) shiftRef(middle2a, doc.activeLayerRefPos - doc.layerInsertPos, materialShift);
    out.push(middle2a);

    out.push(u32Bytes(this.origDefCount + this.definitionCount));
    if (this.definitionWriterInstance !== null) out.push(this.definitionWriterInstance.bytes.view());

    // defCountPos+4 -> rootCountPos: any already-existing definitions
    // (none, in the blank scaffold), unmodified.
    out.push(this.data.subarray(this.defCountPos + 4, this.rootCountPos));

    out.push(u32Bytes(newRootCount));
    out.push(this.data.subarray(this.rootCountPos + 4, this.tailPos));
    out.push((this.geometryWriter as ArchiveWriter).bytes.view());

    const tailRefs = [...doc.tailRefPositions].sort((a, b) => a - b);
    const shifts = new Map<number, number>();
    for (const pos of tailRefs) shifts.set(pos, totalTailShift);
    if (sceneBlock !== null) {
      for (const pos of doc.fontTailRefs) {
        shifts.set(pos, (shifts.get(pos) ?? totalTailShift) + sceneBlock.slotsUsed);
      }
      const scaffoldStyle = readU16(tail, doc.styleTailRefs[0]);
      const scaffoldClass = readU16(tail, doc.styleTailRefs[1]) & 0x7fff;
      shifts.set(doc.styleTailRefs[0], sceneBlock.styleSlot - scaffoldStyle);
      shifts.set(doc.styleTailRefs[1], sceneBlock.styleClassSlot - scaffoldClass);
    }
    let growth = 0;
    let styleStart = doc.styleObjectTailRel;
    let styleEnd = 0;
    for (const pos of tailRefs) {
      const here = pos + growth;
      if (pos === doc.styleTailRefs[0]) styleEnd = here;
      growth += shiftRef(tail, here, shifts.get(pos)!);
      if (pos < doc.styleObjectTailRel) styleStart = doc.styleObjectTailRel + growth;
    }
    if (sceneBlock !== null) {
      const countPos = doc.pageListTailRel + 4;
      if (
        !(
          countPos + 6 <= styleStart &&
          styleStart < styleEnd &&
          tail[styleStart] === 0xff &&
          tail[styleStart + 1] === 0xff
        )
      ) {
        throw new SkpWriteError('scaffold style object not where expected');
      }
      for (let i = 0; i < 6; i++) {
        if (tail[countPos + i] !== 0) {
          throw new SkpWriteError('scaffold scene list is not empty where expected');
        }
      }
      out.push(tail.slice(0, countPos));
      out.push(u32Bytes(this.scenes.length));
      out.push(sceneBlock.data);
      out.push(backrefBytes(sceneBlock.firstSceneSlot));
      out.push(tail.slice(countPos + 6, styleStart));
      out.push(backrefBytes(sceneBlock.styleSlot));
      out.push(tail.slice(styleEnd));
    } else {
      out.push(tail);
    }
    let total = 0;
    for (const part of parts) total += part.length;
    const result = new Uint8Array(total);
    let offset = 0;
    for (const part of parts) {
      result.set(part, offset);
      offset += part.length;
    }
    return result;
  }

  /** Write the finished file to `path` (Node.js only). */
  save(path: string): void {
    if (typeof process === 'undefined' || !process.versions || !process.versions.node) {
      throw new Error('SkpBuilder.save is only supported in Node.js environments - use toBytes() elsewhere');
    }
    const fs = nodeFs();
    fs.writeFileSync(path, Buffer.from(this.toBytes()));
  }

  // -- internals used by ComponentDefinitionBuilder --

  /** @internal */
  _definitionWriter(): ArchiveWriter {
    return this.definitionWriterInstance as ArchiveWriter;
  }

  /** @internal */
  _patchDefinitionCount(countPatchPos: number, count: number): void {
    const writer = this.definitionWriterInstance as ArchiveWriter;
    writeU32At(writer.bytes.buf, countPatchPos, count);
  }

  /** @internal */
  _clearOpenDefinition(): void {
    this.openDefinition = null;
  }

  /** @internal */
  _pushPendingGroup(comp: ComponentDefinitionBuilder, placement: GroupPlacement): void {
    this.pendingGroups.push([comp, placement]);
  }
}

/**
 * Start building a new legacy-format (v17) `.skp` file from scratch.
 *
 * ```ts
 * const builder = create();
 * const red = builder.addMaterial('Red', [255, 0, 0]);
 * const roof = builder.addLayer('Roof');
 * builder.addFace([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]], { material: red, layer: roof });
 * builder.save('output.skp');
 * ```
 *
 * See this module's own docstring for the current scope and limitations
 * (no inline-declared nested groups; inches only).
 */
export function create(options?: CreateOptions): SkpBuilder {
  if (options !== undefined) {
    const resolved = attributeDictsFrom(
      options.attributes,
      options.attributeDictName ?? 'attributes',
      options.attributeDicts
    );
    if (resolved.length > 0) {
      const validator = new ArchiveWriter(1, {});
      for (const [, entries] of resolved) validator.validateAttributeEntries(entries);
      return new SkpBuilder(buildBlankV17({ modelAttributeDicts: encodeClassicAttrDicts(resolved) }));
    }
  }
  return new SkpBuilder();
}

/** @internal Exposed only for this package's own test suite - not part of
 * the public API (not re-exported from index.ts). Mirrors how Python's
 * test suite reaches into create.py's underscore-prefixed internals
 * directly via the module object (e.g. `create_module._ArchiveWriter`,
 * `create_module._shift_ref`) for the slot-0x7FFF boundary-encoding
 * tests specifically. */
export const _internal = {
  ArchiveWriter,
  GrowableBytes,
  shiftRef,
  planeFromPolygon,
  isCoplanar,
};
