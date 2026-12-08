/**
 * The VFF container: the embedded ZIP archive and its header integrity word.
 *
 * Mirrors `openskp._vff_writer.archive`: local headers carry a 20-byte ZIP64
 * extra field (two zero u64s), DEFLATE level 1 (`flag = 0x0006`) for `.dat`
 * and `.xml` entries, stored DEFLATE level 0 (`flag = 0x0000`, `method = 8`)
 * for images, DOS date `0x0020`, and internal attributes `1` for `.xml`
 * entries carried with non-zero flags.
 */
import { deflateSync, inflateSync } from 'fflate';
import { concatBytes, utf8Decode, utf8Encode } from './tlv';

export const ZIP_LOCAL = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);
const ZIP_LOCAL_SIG = 0x04034b50;
const ZIP_CENTRAL_SIG = 0x02014b50;
const ZIP_END_SIG = 0x06054b50;

const LOCAL_HEADER_SIZE = 30;
const CENTRAL_HEADER_SIZE = 46;
const END_HEADER_SIZE = 22;

const VERSION_NEEDED = 45;
const CENTRAL_VERSION_NEEDED = 20;
const DOS_DATE = 0x0020;

const ZIP64_EXTRA = (() => {
  const buf = new Uint8Array(20);
  buf[0] = 0x01;
  buf[1] = 0x00;
  buf[2] = 0x10;
  buf[3] = 0x00;
  return buf;
})();

export const VFF_TRAILER_PREFIX = new Uint8Array([0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00]);

export class ZipEntry {
  readonly name: string;
  readonly data: Uint8Array;
  readonly flag: number;
  readonly internalAttr: number;

  constructor(name: string, data: Uint8Array, flag = 0x0006, internalAttr?: number) {
    this.name = name;
    this.data = data instanceof Uint8Array ? data : new Uint8Array(data);
    this.flag = flag;
    if (internalAttr !== undefined) {
      this.internalAttr = internalAttr;
    } else {
      this.internalAttr = flag !== 0 && name.endsWith('.xml') ? 1 : 0;
    }
  }

  get level(): 0 | 1 | 9 {
    if (this.flag === 0x0002) return 9;
    if (this.flag === 0x0000) return 0;
    return 1;
  }
}

export function findSubarray(haystack: Uint8Array, needle: Uint8Array, fromIndex = 0): number {
  const nLen = needle.length;
  if (nLen === 0) return fromIndex;
  const limit = haystack.length - nLen;
  outer: for (let i = Math.max(0, fromIndex); i <= limit; i++) {
    for (let j = 0; j < nLen; j++) {
      if (haystack[i + j] !== needle[j]) continue outer;
    }
    return i;
  }
  return -1;
}

const POLYNOMIAL = 0xedb88320;
const CRC_TABLE: Uint32Array = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let v = i;
    for (let b = 0; b < 8; b++) {
      v = (v & 1) !== 0 ? ((v >>> 1) ^ POLYNOMIAL) >>> 0 : v >>> 1;
    }
    table[i] = v >>> 0;
  }
  return table;
})();

export function crc32Bytes(data: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < data.length; i++) {
    crc = ((crc >>> 8) ^ CRC_TABLE[(crc ^ data[i]) & 0xff]) >>> 0;
  }
  return (crc ^ 0xffffffff) >>> 0;
}

/** Reflected CRC-32 register after `data` with no pre- or post-inversion. */
export function _crcRegister(data: Uint8Array, start = 0): number {
  let reg = start >>> 0;
  for (let i = 0; i < data.length; i++) {
    reg = ((reg >>> 8) ^ CRC_TABLE[(reg ^ data[i]) & 0xff]) >>> 0;
  }
  return reg >>> 0;
}

function rewindRegisterBit(register: number, bit: number): number {
  const flag = (register >>> 31) & 1;
  const xored = flag !== 0 ? (register ^ POLYNOMIAL) >>> 0 : register >>> 0;
  const shifted = (xored << 1) >>> 0;
  return (shifted | ((flag ^ (bit & 1)) >>> 0)) >>> 0;
}

function rewindRegisterByte(register: number, byte: number): number {
  let reg = register >>> 0;
  for (let shift = 7; shift >= 0; shift--) {
    reg = rewindRegisterBit(reg, (byte >>> shift) & 1);
  }
  return reg >>> 0;
}

/** `V(k)` for `k = ceil(entries / 2)` via reflected CRC-32 register bit-rewinding. */
export function _historyConstant(k: number): number {
  if (!Number.isInteger(k) || k < 1) {
    throw new Error('k must be positive');
  }
  if (k === 1) return 0xffffffff;
  let value = 0;
  let remaining = k - 2;
  while (remaining > 0) {
    value = rewindRegisterByte(
      rewindRegisterByte(
        rewindRegisterByte(rewindRegisterByte((value ^ 0xffffffff) >>> 0, 0), 0),
        0
      ),
      0
    );
    remaining -= 1;
  }
  return value >>> 0;
}

function metaSlotValue(meta: Uint8Array, k: number): number {
  return (_historyConstant(k) ^ _crcRegister(meta.subarray(meta.length - 4))) >>> 0;
}

export function decompressEntry(raw: Uint8Array, method: number): Uint8Array {
  if (method === 0) return raw.slice();
  if (method === 8) return inflateSync(raw);
  throw new Error(`unsupported ZIP compression method ${method}`);
}

export function readZip(data: Uint8Array, offset: number): ZipEntry[] {
  const entries: ZipEntry[] = [];
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let pos = offset;
  while (
    pos + 4 <= data.length &&
    data[pos] === 0x50 &&
    data[pos + 1] === 0x4b &&
    data[pos + 2] === 0x03 &&
    data[pos + 3] === 0x04
  ) {
    if (pos + LOCAL_HEADER_SIZE > data.length) {
      throw new Error('truncated ZIP local header');
    }
    const flag = view.getUint16(pos + 6, true);
    const method = view.getUint16(pos + 8, true);
    const crc = view.getUint32(pos + 14, true);
    const compressedSize = view.getUint32(pos + 18, true);
    const nameLength = view.getUint16(pos + 26, true);
    const extraLength = view.getUint16(pos + 28, true);
    const nameStart = pos + LOCAL_HEADER_SIZE;
    if (nameStart + nameLength > data.length) {
      throw new Error('truncated ZIP entry name');
    }
    const name = utf8Decode(data.subarray(nameStart, nameStart + nameLength), true);
    const bodyStart = nameStart + nameLength + extraLength;
    const bodyEnd = bodyStart + compressedSize;
    if (bodyEnd > data.length) {
      throw new Error(`truncated ZIP entry ${JSON.stringify(name)}`);
    }
    const body = decompressEntry(data.subarray(bodyStart, bodyEnd), method);
    if (crc32Bytes(body) !== crc) {
      throw new Error(`CRC mismatch in ZIP entry ${JSON.stringify(name)}`);
    }
    entries.push(
      new ZipEntry(name, body, flag, flag !== 0 && name.endsWith('.xml') ? 1 : 0)
    );
    pos = bodyEnd;
  }
  if (entries.length === 0) {
    throw new Error('no ZIP archive found');
  }
  return entries;
}

export function buildZip(entries: readonly ZipEntry[]): Uint8Array {
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  let offset = 0;

  for (const entry of entries) {
    const nameBytes = utf8Encode(entry.name);
    const compressed = deflateSync(entry.data, { level: entry.level });
    const crc = crc32Bytes(entry.data);

    const localHeader = new Uint8Array(LOCAL_HEADER_SIZE);
    const lv = new DataView(localHeader.buffer);
    lv.setUint32(0, ZIP_LOCAL_SIG, true);
    lv.setUint16(4, VERSION_NEEDED, true);
    lv.setUint16(6, entry.flag, true);
    lv.setUint16(8, 8, true);
    lv.setUint16(10, 0, true);
    lv.setUint16(12, DOS_DATE, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, compressed.length >>> 0, true);
    lv.setUint32(22, entry.data.length >>> 0, true);
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, ZIP64_EXTRA.length, true);

    localParts.push(localHeader, nameBytes, ZIP64_EXTRA, compressed);

    const centralHeader = new Uint8Array(CENTRAL_HEADER_SIZE);
    const cv = new DataView(centralHeader.buffer);
    cv.setUint32(0, ZIP_CENTRAL_SIG, true);
    cv.setUint16(4, 0, true);
    cv.setUint16(6, CENTRAL_VERSION_NEEDED, true);
    cv.setUint16(8, entry.flag, true);
    cv.setUint16(10, 8, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, DOS_DATE, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, compressed.length >>> 0, true);
    cv.setUint32(24, entry.data.length >>> 0, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, entry.internalAttr, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset >>> 0, true);

    centralParts.push(centralHeader, nameBytes);
    offset += LOCAL_HEADER_SIZE + nameBytes.length + ZIP64_EXTRA.length + compressed.length;
  }

  const centralBytes = concatBytes(centralParts);
  const endHeader = new Uint8Array(END_HEADER_SIZE);
  const ev = new DataView(endHeader.buffer);
  ev.setUint32(0, ZIP_END_SIG, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, centralBytes.length >>> 0, true);
  ev.setUint32(16, offset >>> 0, true);
  ev.setUint16(20, 0, true);

  return concatBytes([...localParts, centralBytes, endHeader]);
}

export function integrityWord(entries: readonly ZipEntry[]): number {
  let metaIndex = -1;
  for (let i = 0; i < entries.length; i++) {
    if (entries[i].name === 'meta/meta.dat') {
      metaIndex = i;
      break;
    }
  }
  if (metaIndex < 0) {
    throw new Error('archive has no meta/meta.dat');
  }
  const meta = entries[metaIndex].data;
  if (meta.length < 4) {
    throw new Error('meta/meta.dat is shorter than 4 bytes');
  }
  const n = entries.length;
  const words = entries.map((entry, idx) => {
    const crc = crc32Bytes(entry.data);
    return idx % 2 === 0 ? crc : (crc - 42) >>> 0;
  });
  words[metaIndex] = metaSlotValue(meta, Math.floor((n + 1) / 2));

  const reordered: number[] = [];
  for (let i = 0; i < n; i += 2) reordered.push(words[i]);
  for (let i = 1; i < n; i += 2) reordered.push(words[i]);

  const prefixLen = meta.length - 4;
  const combined = new Uint8Array(prefixLen + reordered.length * 4);
  combined.set(meta.subarray(0, prefixLen), 0);
  const view = new DataView(combined.buffer);
  for (let i = 0; i < reordered.length; i++) {
    view.setUint32(prefixLen + i * 4, reordered[i] >>> 0, true);
  }
  return crc32Bytes(combined);
}

export function headerWordOffset(data: Uint8Array): number {
  const start = findSubarray(data, VFF_TRAILER_PREFIX);
  if (start < 0 || start + 13 > data.length) {
    throw new Error('not a VFF container (no 13-byte header)');
  }
  return start + 9;
}

/**
 * Compute SketchUp's VFF header integrity word from ZIP entry CRC-32s.
 *
 * Mirrors Python's `_vff_integrity_word_from_crcs`: applies reflected CRC-32
 * without pre-inversion and with post-inversion to each even-indexed entry's
 * CRC-32 word, then standard CRC-32 to each odd-indexed entry's
 * `(crc - 42) >>> 0` word. Matches genuine SketchUp 2021-2026 saves for any
 * entry count and any `meta/meta.dat` position.
 */
export function vffIntegrityWordFromCrcs(crcs: readonly number[]): number {
  let c = 0;
  const word = new Uint8Array(4);
  const view = new DataView(word.buffer);
  for (let i = 0; i < crcs.length; i += 2) {
    view.setUint32(0, crcs[i] >>> 0, true);
    c = (_crcRegister(word, c) ^ 0xffffffff) >>> 0;
  }
  for (let i = 1; i < crcs.length; i += 2) {
    view.setUint32(0, (crcs[i] - 42) >>> 0, true);
    let reg = (c ^ 0xffffffff) >>> 0;
    reg = _crcRegister(word, reg);
    c = (reg ^ 0xffffffff) >>> 0;
  }
  return c >>> 0;
}

export function storedIntegrityWord(data: Uint8Array): number {
  const offset = headerWordOffset(data);
  return new DataView(data.buffer, data.byteOffset + offset, 4).getUint32(0, true);
}

export function headerOffset(data: Uint8Array): number {
  return headerWordOffset(data) - 9;
}

export function verifyIntegrity(data: Uint8Array): boolean {
  const offset = findSubarray(data, ZIP_LOCAL);
  if (offset < 0) {
    throw new Error('no embedded ZIP archive');
  }
  const entries = readZip(data, offset);
  return storedIntegrityWord(data) === integrityWord(entries);
}

export function buildSkp(header: Uint8Array, entries: readonly ZipEntry[]): Uint8Array {
  if (entries.length === 0 || entries[entries.length - 1].name !== 'model.dat') {
    throw new Error('model.dat must be the last archive entry');
  }
  const word = integrityWord(entries);
  const offset = headerWordOffset(header);
  const patched = header.slice();
  new DataView(patched.buffer, patched.byteOffset, patched.byteLength).setUint32(offset, word >>> 0, true);
  return concatBytes([patched, buildZip(entries)]);
}

export function entriesOf(data: Uint8Array): ZipEntry[] {
  const offset = findSubarray(data, ZIP_LOCAL);
  if (offset < 0) {
    throw new Error('no embedded ZIP archive');
  }
  return readZip(data, offset);
}
