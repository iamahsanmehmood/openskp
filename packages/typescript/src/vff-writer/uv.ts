/**
 * Per-face texture placement for the VFF writer.
 *
 * SketchUp stores a positioned texture as a projective 3x3 matrix in the face's
 * attribute block (`0x05dd > 0x36b1 > 0x36b2 > 0x2710 > 0x2711` front /
 * `0x2712` back -> `0x2713 > 0x2715`).
 */
import { VffRecord, f64s, record, sum3, u32 } from './tlv';

export const IDENTITY_MATRIX: readonly number[] = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];

export const T_UV_ATTR = 0x05dd;
export const T_UV_LIST = 0x36b1;
export const T_UV_SET = 0x36b2;
export const T_UV_COORDS = 0x2710;
export const T_UV_EMPTY = 0x36b0;
export const T_UV_FRONT = 0x2711;
export const T_UV_BACK = 0x2712;
export const T_UV_SIDE = 0x2713;
export const T_UV_FLAGS = 0x2714;
export const T_UV_MATRIX = 0x2715;
export const T_UV_OFFSET = 0x2716;
export const T_UV_PINS = 0x2717;

export type VffUvPin = readonly [readonly number[], readonly [number, number]];

export function faceUvBasis(
  normal: readonly number[]
): [[number, number, number], [number, number, number]] {
  const nx = Number(normal[0]);
  const ny = Number(normal[1]);
  const nz = Number(normal[2]);
  const cx = -ny;
  const cy = nx;
  const length = Math.sqrt(cx * cx + cy * cy);
  if (length < 1e-3) {
    const xr: [number, number, number] = [nz >= 0 ? 1.0 : -1.0, 0.0, 0.0];
    const yr: [number, number, number] = [0.0, 1.0, 0.0];
    return [xr, yr];
  }
  const xr: [number, number, number] = [cx / length, cy / length, 0.0];
  const yr: [number, number, number] = [
    ny * xr[2] - nz * xr[1],
    nz * xr[0] - nx * xr[2],
    nx * xr[1] - ny * xr[0],
  ];
  return [xr, yr];
}

export function invert3(matrix: readonly number[]): number[] {
  const [a, b, c, d, e, f, g, h, i] = matrix.map(Number);
  const det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
  if (Math.abs(det) < 1e-15) {
    throw new Error('texture placement is degenerate (singular matrix)');
  }
  return [
    (e * i - f * h) / det + 0.0,
    (c * h - b * i) / det + 0.0,
    (b * f - c * e) / det + 0.0,
    (f * g - d * i) / det + 0.0,
    (a * i - c * g) / det + 0.0,
    (c * d - a * f) / det + 0.0,
    (d * h - e * g) / det + 0.0,
    (b * g - a * h) / det + 0.0,
    (a * e - b * d) / det + 0.0,
  ];
}

function solveAffine(
  points: ReadonlyArray<readonly [number, number]>,
  values: readonly number[]
): [number, number, number] {
  if (points.length !== 3 || values.length !== 3) {
    throw new Error('texture positioning needs exactly 3 (point, uv) pairs');
  }
  const [[x0, y0], [x1, y1], [x2, y2]] = points;
  const det = x0 * (y1 - y2) - y0 * (x1 - x2) + (x1 * y2 - x2 * y1);
  if (Math.abs(det) < 1e-15) {
    throw new Error('texture pins must not be collinear');
  }
  const [v0, v1, v2] = values.map(Number);
  const a = (v0 * (y1 - y2) - y0 * (v1 - v2) + (v1 * y2 - v2 * y1)) / det;
  const b = (x0 * (v1 - v2) - v0 * (x1 - x2) + (x1 * v2 - x2 * v1)) / det;
  const c = (x0 * (y1 * v2 - y2 * v1) - y0 * (x1 * v2 - x2 * v1) + v0 * (x1 * y2 - x2 * y1)) / det;
  return [a + 0.0, b + 0.0, c + 0.0];
}

export function uvMatrixFromPins(
  pins: readonly VffUvPin[],
  normal: readonly number[],
  tileWidth: number,
  tileHeight: number
): number[] {
  if (!Number.isFinite(tileWidth) || !Number.isFinite(tileHeight)) {
    throw new Error('a textured material needs a finite applied size');
  }
  if (Math.abs(tileWidth) < 1e-12 || Math.abs(tileHeight) < 1e-12) {
    throw new Error('a textured material needs a non-zero applied size');
  }
  if (pins.length !== 3) {
    throw new Error('texture positioning needs exactly 3 (point, uv) pairs');
  }
  for (const pair of pins) {
    if (
      !Array.isArray(pair) ||
      pair.length !== 2 ||
      !Array.isArray(pair[0]) ||
      pair[0].length !== 3 ||
      !Array.isArray(pair[1]) ||
      pair[1].length !== 2
    ) {
      throw new Error('texture positioning needs (point3, (u, v)) pairs');
    }
    const [point, uv] = pair;
    if (
      !point.every((v) => Number.isFinite(Number(v))) ||
      !uv.every((v) => Number.isFinite(Number(v)))
    ) {
      throw new Error('texture pins must contain only finite numbers');
    }
  }
  if (!normal.every((v) => Number.isFinite(Number(v)))) {
    throw new Error('face normal must contain only finite numbers');
  }
  const [xr, yr] = faceUvBasis(normal);
  const planePoints: Array<[number, number]> = [];
  for (const [point] of pins) {
    const x = sum3(Number(point[0]) * xr[0], Number(point[1]) * xr[1], Number(point[2]) * xr[2]);
    const y = sum3(Number(point[0]) * yr[0], Number(point[1]) * yr[1], Number(point[2]) * yr[2]);
    planePoints.push([x, y]);
  }
  const qx = pins.map(([, [u]]) => Number(u) * tileWidth);
  const qy = pins.map(([, [, v]]) => Number(v) * tileHeight);
  const [a, b, e] = solveAffine(planePoints, qx);
  const [c, d, f] = solveAffine(planePoints, qy);
  return invert3([a, c, 0.0, b, d, 0.0, e, f, 1.0]);
}

function sideRecord(matrix: readonly number[], positioned: boolean): VffRecord {
  return new VffRecord(T_UV_SIDE, new Uint8Array(0), [
    record(T_UV_FLAGS, u32(positioned ? 1 : 0)),
    record(T_UV_MATRIX, f64s(matrix.map(Number))),
    record(T_UV_OFFSET, f64s([0.0, 0.0, 0.0])),
    record(T_UV_PINS, new Uint8Array(0)),
  ]);
}

export function uvAttribute(front?: readonly number[] | null, back?: readonly number[] | null): VffRecord {
  const hasFront = front != null;
  const hasBack = back != null;
  return new VffRecord(T_UV_COORDS, new Uint8Array(0), [
    record(T_UV_EMPTY, new Uint8Array(0)),
    new VffRecord(T_UV_FRONT, new Uint8Array(0), [sideRecord(hasFront ? front! : IDENTITY_MATRIX, hasFront)]),
    new VffRecord(T_UV_BACK, new Uint8Array(0), [sideRecord(hasBack ? back! : IDENTITY_MATRIX, hasBack)]),
  ]);
}
