/**
 * Minimal record-tree primitives for the SketchUp VFF `model.dat` format.
 *
 * Every VFF record is `<tag:u16le><length:u32le><payload>`. A container's
 * payload is an exact tiling of child records; unknown tags stay opaque bytes
 * so existing template records survive a round trip byte-for-byte.
 */

const UTF8_ENCODER = new TextEncoder();
const UTF8_DECODER = new TextDecoder('utf-8', { fatal: false });
const UTF8_STRICT_DECODER = new TextDecoder('utf-8', { fatal: true });

export function utf8Encode(text: string): Uint8Array {
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 >= text.length || text.charCodeAt(i + 1) < 0xdc00 || text.charCodeAt(i + 1) > 0xdfff) {
        throw new Error('string contains an unpaired UTF-16 surrogate');
      }
      i++;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new Error('string contains an unpaired UTF-16 surrogate');
    }
  }
  return UTF8_ENCODER.encode(text);
}

export function utf8Decode(bytes: Uint8Array, strict = false): string {
  return strict ? UTF8_STRICT_DECODER.decode(bytes) : UTF8_DECODER.decode(bytes);
}

export function concatBytes(parts: readonly Uint8Array[]): Uint8Array {
  if (parts.length === 0) return new Uint8Array(0);
  if (parts.length === 1) return parts[0];
  let total = 0;
  for (const part of parts) total += part.length;
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

export class VffRecord {
  tag: number;
  payload: Uint8Array;
  children: VffRecord[] | null;

  constructor(tag: number, payload: Uint8Array = new Uint8Array(0), children: VffRecord[] | null = null) {
    if (!Number.isInteger(tag) || tag < 0 || tag > 0xffff) {
      throw new Error(`record tag out of range: ${tag}`);
    }
    this.tag = tag;
    if (children !== null) {
      this.payload = new Uint8Array(0);
      this.children = children;
    } else {
      this.payload = payload instanceof Uint8Array ? payload : new Uint8Array(payload);
      this.children = null;
    }
  }

  get isContainer(): boolean {
    return this.children !== null;
  }

  private encodedByteLength(): number {
    if (this.children === null) {
      return 6 + this.payload.length;
    }
    let bodyLen = 0;
    for (const child of this.children) {
      bodyLen += child.encodedByteLength();
    }
    if (bodyLen > 0xffffffff) {
      throw new Error('TLV record payload exceeds 4 GiB');
    }
    return 6 + bodyLen;
  }

  private writeInto(dst: Uint8Array, view: DataView, offset: number): number {
    if (this.children === null) {
      const len = this.payload.length;
      view.setUint16(offset, this.tag, true);
      view.setUint32(offset + 2, len >>> 0, true);
      dst.set(this.payload, offset + 6);
      return offset + 6 + len;
    }
    const start = offset;
    let cursor = offset + 6;
    for (const child of this.children) {
      cursor = child.writeInto(dst, view, cursor);
    }
    const bodyLen = cursor - (start + 6);
    view.setUint16(start, this.tag, true);
    view.setUint32(start + 2, bodyLen >>> 0, true);
    return cursor;
  }

  value(): Uint8Array {
    if (this.children === null) {
      return this.payload;
    }
    return encodeRecords(this.children);
  }

  encode(): Uint8Array {
    const total = this.encodedByteLength();
    const out = new Uint8Array(total);
    const view = new DataView(out.buffer, out.byteOffset, out.byteLength);
    this.writeInto(out, view, 0);
    return out;
  }

  child(tag: number): VffRecord | null {
    if (this.children === null) return null;
    for (const candidate of this.children) {
      if (candidate.tag === tag) return candidate;
    }
    return null;
  }

  childrenWith(tag: number): VffRecord[] {
    if (this.children === null) return [];
    return this.children.filter((c) => c.tag === tag);
  }
}

function tryParse(
  data: Uint8Array,
  view: DataView,
  start: number,
  end: number,
  containers: ReadonlySet<number>,
  depth: number
): VffRecord[] | null {
  if (depth > 64) return null;
  const records: VffRecord[] = [];
  let pos = start;
  while (pos < end) {
    if (end - pos < 6) return null;
    const tag = view.getUint16(pos, true);
    const size = view.getUint32(pos + 2, true);
    const bodyStart = pos + 6;
    const bodyEnd = bodyStart + size;
    if (bodyEnd > end) return null;
    let children: VffRecord[] | null = null;
    if (size > 0 && containers.has(tag)) {
      children = tryParse(data, view, bodyStart, bodyEnd, containers, depth + 1);
    }
    if (children === null) {
      records.push(new VffRecord(tag, data.slice(bodyStart, bodyEnd)));
    } else {
      records.push(new VffRecord(tag, new Uint8Array(0), children));
    }
    pos = bodyEnd;
  }
  return records;
}

export function parseRecords(
  data: Uint8Array,
  containers: Iterable<number> = [],
  strict = true
): VffRecord[] {
  const containerSet = containers instanceof Set ? containers : new Set(containers);
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const records = tryParse(data, view, 0, data.length, containerSet, 0);
  if (records === null) {
    if (strict) {
      throw new Error('data does not decode as VFF records');
    }
    return [new VffRecord(0, data.slice())];
  }
  return records;
}

export function encodeRecords(records: readonly VffRecord[]): Uint8Array {
  return concatBytes(records.map((r) => r.encode()));
}

export function record(tag: number, payload: Uint8Array = new Uint8Array(0)): VffRecord {
  return new VffRecord(tag, payload);
}

export function u8(value: number): Uint8Array {
  return new Uint8Array([value & 0xff]);
}

export function u16(value: number): Uint8Array {
  const out = new Uint8Array(2);
  new DataView(out.buffer).setUint16(0, value & 0xffff, true);
  return out;
}

export function u32(value: number): Uint8Array {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setUint32(0, value >>> 0, true);
  return out;
}

export function i32(value: number): Uint8Array {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setInt32(0, value | 0, true);
  return out;
}

export function u64(value: bigint | number): Uint8Array {
  const out = new Uint8Array(8);
  const big = typeof value === 'bigint' ? value : BigInt(Math.trunc(value));
  new DataView(out.buffer).setBigUint64(0, big & 0xffffffffffffffffn, true);
  return out;
}

export function f32(value: number): Uint8Array {
  const out = new Uint8Array(4);
  new DataView(out.buffer).setFloat32(0, value, true);
  return out;
}

export function f64s(values: readonly number[]): Uint8Array {
  const out = new Uint8Array(values.length * 8);
  const view = new DataView(out.buffer);
  for (let i = 0; i < values.length; i++) {
    view.setFloat64(i * 8, values[i], true);
  }
  return out;
}

export function varint(value: number): Uint8Array {
  if (!Number.isInteger(value) || value < 0) {
    throw new Error('ids are unsigned');
  }
  if (value === 0) return new Uint8Array([0]);
  const bytes: number[] = [];
  let rem = BigInt(value);
  while (rem > 0n) {
    bytes.push(Number(rem & 0xffn));
    rem >>= 8n;
  }
  return new Uint8Array(bytes);
}

export function readVarint(payload: Uint8Array): number {
  let acc = 0n;
  for (let i = payload.length - 1; i >= 0; i--) {
    acc = (acc << 8n) | BigInt(payload[i]);
  }
  return Number(acc);
}

export function idList(ids: Iterable<number>): Uint8Array {
  const parts: Uint8Array[] = [];
  for (const id of ids) {
    const encoded = varint(id);
    const entry = new Uint8Array(1 + encoded.length);
    entry[0] = encoded.length;
    entry.set(encoded, 1);
    parts.push(entry);
  }
  return concatBytes(parts);
}

export function newellNormal(points: ReadonlyArray<readonly number[]>): [number, number, number] {
  let nx = 0.0;
  let ny = 0.0;
  let nz = 0.0;
  const count = points.length;
  for (let i = 0; i < count; i++) {
    const [x1, y1, z1] = points[i];
    const [x2, y2, z2] = points[(i + 1) % count];
    nx += (y1 - y2) * (z1 + z2);
    ny += (z1 - z2) * (x1 + x2);
    nz += (x1 - x2) * (y1 + y2);
  }
  return [nx, ny, nz];
}

const SPLIT_F64 = 134217729; // 2^27 + 1 for Veltkamp-Dekker float64 splitting

function twoSum(a: number, b: number): [number, number] {
  const s = a + b;
  const v = s - a;
  return [s, a - (s - v) + (b - v)];
}

function twoProd(a: number, b: number): [number, number] {
  const p = a * b;
  const ca = SPLIT_F64 * a;
  const ah = ca - (ca - a);
  const al = a - ah;
  const cb = SPLIT_F64 * b;
  const bh = cb - (cb - b);
  const bl = b - bh;
  return [p, ah * bh - p + ah * bl + al * bh + al * bl];
}

/** Neumaier compensated 3-term float64 sum (matches Python 3.12+ `sum((a, b, c))`). */
export function sum3(a: number, b: number, c: number): number {
  if (!Number.isFinite(a) || !Number.isFinite(b) || !Number.isFinite(c)) {
    return a + b + c;
  }
  let s = a;
  let cs = 0.0;
  for (const x of [b, c]) {
    const t = s + x;
    cs += Math.abs(s) >= Math.abs(x) ? s - t + x : x - t + s;
    s = t;
  }
  return s + cs;
}

/** Compensated 3D Euclidean norm (matches Python `math.hypot(x, y, z)` to 0.5 ULP). */
export function hypot3(x: number, y: number, z: number): number {
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) {
    return Math.hypot(x, y, z);
  }
  const ax = Math.abs(x);
  const ay = Math.abs(y);
  const az = Math.abs(z);
  const max = Math.max(ax, ay, az);
  if (max === 0.0) {
    return 0.0;
  }
  const exp = Math.max(-1022, Math.min(1022, Math.floor(Math.log2(max))));
  const scale = 2 ** -exp;
  const sx = ax * scale;
  const sy = ay * scale;
  const sz = az * scale;
  const [p1, e1] = twoProd(sx, sx);
  const [p2, e2] = twoProd(sy, sy);
  const [p3, e3] = twoProd(sz, sz);
  const [s1, se1] = twoSum(p1, p2);
  const [s2, se2] = twoSum(s1, p3);
  const lo = e1 + e2 + e3 + se1 + se2;
  const hi = Math.sqrt(s2);
  const [h2, he2] = twoProd(hi, hi);
  const rem = s2 - h2 - he2 + lo;
  return (hi + rem / (2.0 * hi)) * 2 ** exp;
}

export function unitNormal(normal: readonly number[]): [number, number, number] {
  const length = Math.sqrt(sum3(normal[0] ** 2, normal[1] ** 2, normal[2] ** 2));
  if (length === 0) {
    throw new Error('degenerate polygon: zero-area normal');
  }
  return [normal[0] / length, normal[1] / length, normal[2] / length];
}
