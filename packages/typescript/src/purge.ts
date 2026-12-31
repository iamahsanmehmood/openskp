/**
 * Remove unused definitions, materials, tags, empty tag folders, styles, and
 * thumbnails from SketchUp 2021+ (VFF) `.skp` files.
 *
 * Mirrors Python's `openskp.purge`: every kept record and archive entry is
 * copied byte for byte without rebuilding the model, works in both browsers
 * and Node.js on raw bytes (`Uint8Array` / `ArrayBuffer`), and never modifies
 * the input buffer or input file.
 */
import { deflateSync, inflateSync } from 'fflate';
import { BinaryInput, toUint8ArrayView } from './binary-input';
import { SkpParseError } from './errors';
import { nodeFs, nodePath } from './node-builtins';
import {
  VFF_TRAILER_PREFIX,
  ZIP_LOCAL,
  crc32Bytes,
  findSubarray,
  headerWordOffset,
  vffIntegrityWordFromCrcs,
} from './vff-writer/archive';
import { concatBytes } from './vff-writer/tlv';

const T_F401 = 0x01f4; // model.dat's single top-level record
const T_F701 = 0x01f7; // materials section
const T_F801 = 0x01f8; // layers (tags & tag folders) section
const T_F901 = 0x01f9; // definitions section
const T_0602 = 0x0206; // styles section
const T_0702 = 0x0207; // scenes (pages) section
const T_7017 = 0x1770; // definitions wrapper
const T_7117 = 0x1771; // list of definitions
const T_7C15 = 0x157c; // one component, group, or image definition
const T_SIZE_HIGH = 0x0063; // upper 32 bits of enclosing container size
const T_05DC = 0x05dc;
const T_05DE = 0x05de;
const T_D430 = 0x30d4;
const T_D530 = 0x30d5;
const T_D630 = 0x30d6;
const T_C832 = 0x32c8;
const T_CA32 = 0x32ca;
const T_CC32 = 0x32cc;
const T_3A98 = 0x3a98;
const T_3A99 = 0x3a99;
const T_3A9A = 0x3a9a;
const T_3A9B = 0x3a9b;
const T_3C8C = 0x3c8c;
const T_3C8D = 0x3c8d;
const T_3C8F = 0x3c8f;
const T_3E80 = 0x3e80;
const T_3E81 = 0x3e81;
const T_3E82 = 0x3e82;
const T_3E83 = 0x3e83;
const T_3E84 = 0x3e84;
const T_3E85 = 0x3e85;
const KNOWN_FOLDER_TAGS = new Set<number>([T_05DC, T_3E81, T_3E82, T_3E83, T_3E84, T_3E85]);
const T_6978 = 0x6978;
const T_6979 = 0x6979;
const T_697A = 0x697a;
const T_697B = 0x697b;
const T_6B6C = 0x6b6c;
const T_6B6F = 0x6b6f;
const T_6D60 = 0x6d60;
const T_6D61 = 0x6d61;
const T_7148 = 0x7148;
const T_714B = 0x714b;
const T_714C = 0x714c;
const T_7150 = 0x7150;
const T_7159 = 0x7159;

const WRAP_4GIB = 0x100000000;
const ZIP_LOCAL_SIG = 0x04034b50;
const ZIP_CENTRAL_SIG = 0x02014b50;
const ZIP_END_SIG = 0x06054b50;
const ZIP_VERSION_NEEDED = 45;
const ZIP_CENTRAL_VERSION_NEEDED = 20;
const ZIP_DOS_DATE = 0x0020;
const ZIP64_EXTRA = (() => {
  const b = new Uint8Array(20);
  b[0] = 0x01;
  b[2] = 0x10;
  return b;
})();

const UTF8_DECODER_FATAL = new TextDecoder('utf-8', { fatal: true });
const UTF8_DECODER_LOOSE = new TextDecoder('utf-8', { fatal: false });

export interface PurgeOptions {
  /** Report what would be removed without building the output `.skp` bytes. */
  dryRun?: boolean;
}

export interface PurgeResult {
  /** Purged `.skp` bytes, or `null` when `dryRun` is `true`. */
  data: Uint8Array | null;
  written: boolean;
  inputBytes: number;
  outputBytes: number | null;
  modelDataBytesBefore: number;
  modelDataBytesAfter: number;
  definitionsBefore: number;
  definitionsRemoved: number;
  definitionBytesRemoved: number;
  materialsBefore: number;
  materialsRemoved: number;
  tagsBefore: number;
  tagsRemoved: number;
  tagFoldersBefore: number;
  tagFoldersRemoved: number;
  stylesBefore: number;
  stylesRemoved: number;
  archiveEntriesRemoved: number;
  notes: string[];
}

export interface PurgeFileResult extends Omit<PurgeResult, 'data'> {
  inputPath: string;
  outputPath: string | null;
}

export interface PurgeCheckDict {
  inputPath: string | null;
  modelDataBytes: number;
  definitions: number;
  unusedDefinitions: number;
  unusedDefinitionBytes: number;
  unusedShare: number;
}

/**
 * Summary returned by `purgeCheck` / `purgeCheckFile`: how much of `model.dat`
 * is taken by unused component/group definitions.
 */
export class PurgeCheck {
  readonly inputPath: string | null;
  readonly modelDataBytes: number;
  readonly definitions: number;
  readonly unusedDefinitions: number;
  readonly unusedDefinitionBytes: number;

  constructor(fields: {
    inputPath?: string | null;
    modelDataBytes: number;
    definitions: number;
    unusedDefinitions: number;
    unusedDefinitionBytes: number;
  }) {
    this.inputPath = fields.inputPath ?? null;
    this.modelDataBytes = fields.modelDataBytes;
    this.definitions = fields.definitions;
    this.unusedDefinitions = fields.unusedDefinitions;
    this.unusedDefinitionBytes = fields.unusedDefinitionBytes;
  }

  /** Share of `model.dat` taken by unused definitions, from 0.0 to 1.0. */
  get unusedShare(): number {
    return this.modelDataBytes > 0 ? this.unusedDefinitionBytes / this.modelDataBytes : 0;
  }

  /** Return `true` when `unusedShare` is above `minShare` (0.3 means 30%). */
  worthPurging(minShare: number): boolean {
    return this.unusedShare > minShare;
  }

  /** Return a plain JSON-serializable object containing all summary fields. */
  toJSON(): PurgeCheckDict {
    return {
      inputPath: this.inputPath,
      modelDataBytes: this.modelDataBytes,
      definitions: this.definitions,
      unusedDefinitions: this.unusedDefinitions,
      unusedDefinitionBytes: this.unusedDefinitionBytes,
      unusedShare: this.unusedShare,
    };
  }
}

export type PurgeCheckFileResult = PurgeCheck & { readonly inputPath: string };

const EMPTY_BIGINT_SET: Set<bigint> = new Set();
const EMPTY_STRING_ARRAY: string[] = [];

interface RawZipEntry {
  nameBytes: Uint8Array;
  u8Name: string;
  flag: number;
  method: number;
  crc: number;
  csize: number;
  usize: number;
  internalAttr: number;
  compressed: Uint8Array;
}

interface TlvChild {
  tag: number;
  body: Uint8Array;
}

interface DefSurvey {
  size: number;
  record: Uint8Array;
  children: bigint[];
  materials: Set<bigint>;
  layers: Set<bigint>;
  thumbnails: string[];
}

interface ModelSurvey {
  total: number;
  f4HasSizeWord: boolean;
  f9HasSizeWord: boolean;
  w70HasSizeWord: boolean;
  l71HasSizeWord: boolean;
  before: TlvChild[];
  after: TlvChild[];
  hasDefinitions: boolean;
  definitionsStart: number;
  definitionsEnd: number;
  order: Array<{ ident: bigint | null; record: Uint8Array }>;
  definitions: Map<bigint, DefSurvey>;
  rootDefinitions: Set<bigint>;
  rootMaterials: Set<bigint>;
  rootLayers: Set<bigint>;
  rootThumbnails: Set<string>;
  externalMaterialFolders: Set<string>;
}

function bad(message: string): SkpParseError {
  return new SkpParseError(`cannot purge: ${message}`, { stage: 'purge' });
}

function formatBytes(n: number): string {
  const units = ['B', 'KiB', 'MiB', 'GiB'];
  let value = n;
  for (const unit of units) {
    if (value < 1024 || unit === units[units.length - 1]) {
      return unit === 'B' ? `${Math.round(value)} B` : `${value.toFixed(1)} ${unit}`;
    }
    value /= 1024;
  }
  return `${n} B`;
}

function decodeZipName(nameBytes: Uint8Array, flag: number): string {
  if ((flag & 0x0800) !== 0) {
    return UTF8_DECODER_LOOSE.decode(nameBytes);
  }
  try {
    return UTF8_DECODER_FATAL.decode(nameBytes);
  } catch {
    let out = '';
    for (let i = 0; i < nameBytes.length; i++) {
      out += String.fromCharCode(nameBytes[i]);
    }
    return out;
  }
}

function readLeBigInt(buf: Uint8Array, offset: number, length: number): bigint {
  let acc = 0n;
  for (let i = length - 1; i >= 0; i--) {
    acc = (acc << 8n) | BigInt(buf[offset + i]);
  }
  return acc;
}

function readZipEntries(raw: Uint8Array, zipAt: number): RawZipEntry[] {
  const len = raw.length;
  if (len < zipAt + 22) {
    throw bad('the archive inside the file is truncated');
  }
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const minEocd = Math.max(zipAt, len - 22 - 65535);
  let eocdPos = -1;
  for (let p = len - 22; p >= minEocd; p--) {
    if (view.getUint32(p, true) === ZIP_END_SIG) {
      const commentLen = view.getUint16(p + 20, true);
      if (p + 22 + commentLen === len) {
        eocdPos = p;
        break;
      }
    }
  }
  if (eocdPos < 0) {
    throw bad('the archive inside the file has no central directory');
  }

  let entryCount = view.getUint16(eocdPos + 10, true);
  let cdSize = view.getUint32(eocdPos + 12, true);
  let cdOffsetRel = view.getUint32(eocdPos + 16, true);

  // Support ZIP64 EOCD locator immediately preceding EOCD.
  if (
    (entryCount === 0xffff || cdSize === 0xffffffff || cdOffsetRel === 0xffffffff) &&
    eocdPos >= zipAt + 20 &&
    view.getUint32(eocdPos - 20, true) === 0x07064b50
  ) {
    const e64Rel = Number(view.getBigUint64(eocdPos - 12, true));
    let e64Pos = zipAt + e64Rel;
    if (e64Pos + 56 > len || view.getUint32(e64Pos, true) !== 0x06064b50) {
      e64Pos = e64Rel;
    }
    if (e64Pos + 56 <= len && view.getUint32(e64Pos, true) === 0x06064b50) {
      entryCount = Number(view.getBigUint64(e64Pos + 32, true));
      cdSize = Number(view.getBigUint64(e64Pos + 40, true));
      cdOffsetRel = Number(view.getBigUint64(e64Pos + 48, true));
    }
  }

  let cdPos = zipAt + cdOffsetRel;
  if (cdPos + cdSize > len || (entryCount > 0 && view.getUint32(cdPos, true) !== ZIP_CENTRAL_SIG)) {
    if (cdOffsetRel + cdSize <= len && (entryCount === 0 || view.getUint32(cdOffsetRel, true) === ZIP_CENTRAL_SIG)) {
      cdPos = cdOffsetRel;
    } else {
      throw bad('the archive central directory offset is invalid');
    }
  }

  const entries: RawZipEntry[] = [];
  let pos = cdPos;
  const cdEnd = cdPos + cdSize;
  for (let i = 0; i < entryCount; i++) {
    if (pos + 46 > cdEnd || view.getUint32(pos, true) !== ZIP_CENTRAL_SIG) {
      throw bad('the archive central directory is damaged');
    }
    const flag = view.getUint16(pos + 8, true);
    const method = view.getUint16(pos + 10, true);
    const crc = view.getUint32(pos + 16, true);
    let csize = view.getUint32(pos + 20, true);
    let usize = view.getUint32(pos + 24, true);
    const nlen = view.getUint16(pos + 28, true);
    const xlen = view.getUint16(pos + 30, true);
    const clen = view.getUint16(pos + 32, true);
    const internalAttr = view.getUint16(pos + 36, true);
    let localOffRel = view.getUint32(pos + 42, true);
    if (pos + 46 + nlen + xlen + clen > cdEnd) {
      throw bad('a central directory record is truncated');
    }
    // Parse ZIP64 extra field in CD if any 32-bit field is sentinel.
    if (usize === 0xffffffff || csize === 0xffffffff || localOffRel === 0xffffffff) {
      let ep = pos + 46 + nlen;
      const eEnd = ep + xlen;
      while (ep + 4 <= eEnd) {
        const etag = view.getUint16(ep, true);
        const esz = view.getUint16(ep + 2, true);
        ep += 4;
        if (ep + esz > eEnd) break;
        if (etag === 0x0001) {
          let p64 = ep;
          if (usize === 0xffffffff && p64 + 8 <= ep + esz) {
            usize = Number(view.getBigUint64(p64, true));
            p64 += 8;
          }
          if (csize === 0xffffffff && p64 + 8 <= ep + esz) {
            csize = Number(view.getBigUint64(p64, true));
            p64 += 8;
          }
          if (localOffRel === 0xffffffff && p64 + 8 <= ep + esz) {
            localOffRel = Number(view.getBigUint64(p64, true));
          }
          break;
        }
        ep += esz;
      }
    }

    let lpos = zipAt + localOffRel;
    if (lpos + 30 > len || view.getUint32(lpos, true) !== ZIP_LOCAL_SIG) {
      lpos = localOffRel;
    }
    if (lpos + 30 > len || view.getUint32(lpos, true) !== ZIP_LOCAL_SIG) {
      throw bad('an archive entry has no local header');
    }
    const lFlag = view.getUint16(lpos + 6, true);
    const lNlen = view.getUint16(lpos + 26, true);
    const lXlen = view.getUint16(lpos + 28, true);
    const lNameStart = lpos + 30;
    const payloadStart = lNameStart + lNlen + lXlen;
    if (payloadStart + csize > len) {
      throw bad('an archive entry is cut short');
    }
    const nameBytes = raw.subarray(lNameStart, lNameStart + lNlen);
    const u8Name = decodeZipName(nameBytes, lFlag);
    const compressed = raw.subarray(payloadStart, payloadStart + csize);
    entries.push({
      nameBytes,
      u8Name,
      flag: flag & ~0x0008,
      method,
      crc,
      csize,
      usize,
      internalAttr,
      compressed,
    });
    pos += 46 + nlen + xlen + clen;
  }
  return entries;
}

function inflateEntry(entry: RawZipEntry, verifyCrc: boolean): Uint8Array {
  let plain: Uint8Array;
  if (entry.method === 0) {
    plain = entry.compressed;
  } else if (entry.method === 8) {
    try {
      plain = inflateSync(entry.compressed);
    } catch (err) {
      throw bad(`the archive entry '${entry.u8Name}' is damaged (${(err as Error).message})`);
    }
  } else {
    throw bad(`unsupported ZIP compression method ${entry.method} on '${entry.u8Name}'`);
  }
  if (verifyCrc) {
    if (plain.length !== entry.usize) {
      throw bad(`archive entry '${entry.u8Name}' uncompressed size mismatch`);
    }
    if (crc32Bytes(plain) !== (entry.crc >>> 0)) {
      throw bad(`archive entry '${entry.u8Name}' CRC mismatch`);
    }
  }
  return plain;
}

function parseChildren(buf: Uint8Array): TlvChild[] | null {
  const out: TlvChild[] = [];
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  let pos = 0;
  const len = buf.length;
  while (pos < len) {
    if (pos + 6 > len) return null;
    const tag = view.getUint16(pos, true);
    const size = view.getUint32(pos + 2, true);
    if (pos + 6 + size > len) return null;
    out.push({ tag, body: buf.subarray(pos + 6, pos + 6 + size) });
    pos += 6 + size;
  }
  return out;
}

function packRecord(tag: number, payload: Uint8Array): Uint8Array {
  const out = new Uint8Array(6 + payload.length);
  const view = new DataView(out.buffer);
  view.setUint16(0, tag, true);
  view.setUint32(2, payload.length >>> 0, true);
  out.set(payload, 6);
  return out;
}

function packContainerHead(tag: number, payloadSize: number, withSizeWord: boolean): Uint8Array {
  if (!withSizeWord) {
    const out = new Uint8Array(6);
    const view = new DataView(out.buffer);
    view.setUint16(0, tag, true);
    view.setUint32(2, payloadSize >>> 0, true);
    return out;
  }
  const out = new Uint8Array(16);
  const view = new DataView(out.buffer);
  const low = payloadSize >>> 0;
  const high = Math.floor(payloadSize / WRAP_4GIB) >>> 0;
  view.setUint16(0, tag, true);
  view.setUint32(2, low, true);
  view.setUint16(6, T_SIZE_HIGH, true);
  view.setUint32(8, 4, true);
  view.setUint32(12, high, true);
  return out;
}

function entityIdAndRaw(fields: readonly TlvChild[]): { ident: bigint | null; raw: Uint8Array | null } {
  for (const { tag, body } of fields) {
    if (tag === T_05DC) {
      const sub = parseChildren(body);
      if (sub !== null) {
        for (const { tag: stag, body: sbody } of sub) {
          if (stag === T_05DE && sbody.length > 0 && sbody.length <= 8) {
            return { ident: readLeBigInt(sbody, 0, sbody.length), raw: sbody };
          }
        }
      } else if (body.length > 0 && body.length <= 8) {
        return { ident: readLeBigInt(body, 0, body.length), raw: body };
      }
    } else if (tag === T_05DE && body.length > 0 && body.length <= 8) {
      return { ident: readLeBigInt(body, 0, body.length), raw: body };
    }
  }
  return { ident: null, raw: null };
}

const DEF_ID_CONTAINERS = new Set<number>([
  0x07d0, // D007
  0x1388, // 8813
  0x1389, // 8913
  0x138a, // 8A13
  0x138b, // 8B13
  0x138c, // 8C13
  0x138d, // 8D13
]);

function entityIdFromTlvSpan(buf: Uint8Array, start: number, end: number, depth = 0): bigint | null {
  if (depth > 24 || start + 6 > end) return null;
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const kids: Array<{ off: number; tag: number; sz: number }> = [];
  let pos = start + 6;
  while (pos + 6 <= end) {
    const tag = view.getUint16(pos, true);
    const sz = view.getUint32(pos + 2, true);
    if (pos + 6 + sz > end) break;
    kids.push({ off: pos, tag, sz });
    pos += 6 + sz;
  }
  for (const k of kids) {
    if (k.tag === T_05DE && k.sz > 0 && k.sz <= 8) {
      return readLeBigInt(buf, k.off + 6, k.sz);
    }
    if (k.tag === T_05DC && k.sz >= 6 && buf[k.off + 6] === 0xde && buf[k.off + 7] === 0x05) {
      const z = view.getUint32(k.off + 8, true);
      if (z > 0 && z <= 8 && z <= k.sz - 6) {
        return readLeBigInt(buf, k.off + 12, z);
      }
    }
  }
  for (const k of kids) {
    if (!DEF_ID_CONTAINERS.has(k.tag)) continue;
    const found = entityIdFromTlvSpan(buf, k.off, k.off + 6 + k.sz, depth + 1);
    if (found !== null) return found;
  }
  return null;
}

function scanRefs(buf: Uint8Array, kind: 'def' | 'mat' | 'layer'): Set<bigint> {
  const out = new Set<bigint>();
  const n = buf.length;
  for (let i = 0; i + 6 <= n; i++) {
    const b0 = buf[i];
    const b1 = buf[i + 1];
    const match =
      kind === 'def'
        ? b0 === 0x67 && b1 === 0x19
        : kind === 'mat'
          ? (b0 === 0xd1 && b1 === 0x07) || (b0 === 0xaf && b1 === 0x0d)
          : b0 === 0xd2 && b1 === 0x07;
    if (!match) continue;
    const lenByte = buf[i + 2];
    if (
      lenByte >= 1 &&
      lenByte <= 8 &&
      buf[i + 3] === 0 &&
      buf[i + 4] === 0 &&
      buf[i + 5] === 0 &&
      i + 6 + lenByte <= n
    ) {
      out.add(readLeBigInt(buf, i + 6, lenByte));
    }
  }
  return out;
}

function scanThumbnailRefs(buf: Uint8Array): Set<string> {
  const out = new Set<string>();
  const n = buf.length;
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  for (let i = 0; i + 6 <= n; i++) {
    if (buf[i] !== 0x2a || buf[i + 1] !== 0x23) continue;
    const slen = view.getUint32(i + 2, true);
    if (slen > 0 && slen <= 1024 && i + 6 + slen <= n) {
      let s = UTF8_DECODER_LOOSE.decode(buf.subarray(i + 6, i + 6 + slen));
      if (s.startsWith('./thumbnails/')) s = s.slice(2);
      if (s.startsWith('thumbnails/')) out.add(s);
    }
  }
  return out;
}

function scanCc32Strings(buf: Uint8Array): Set<string> {
  const out = new Set<string>();
  const n = buf.length;
  const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  for (let i = 0; i + 6 <= n; i++) {
    if (buf[i] !== 0xcc || buf[i + 1] !== 0x32) continue;
    const slen = view.getUint32(i + 2, true);
    if (slen > 0 && slen <= 512 && i + 6 + slen <= n) {
      out.add(UTF8_DECODER_LOOSE.decode(buf.subarray(i + 6, i + 6 + slen)));
    }
  }
  return out;
}

/** @internal Exposed for unit tests that assert `purgeCheck` only scans definition refs. */
export const _purgeScanners = {
  scanRefs,
  scanThumbnailRefs,
  scanCc32Strings,
};

function filterIdRuns(
  raw: Uint8Array,
  opts: { keepIds?: Set<bigint>; dropIds?: Set<bigint> }
): { data: Uint8Array; kept: number } | null {
  const parts: Uint8Array[] = [];
  let kept = 0;
  let pos = 0;
  const n = raw.length;
  while (pos < n) {
    const ln = raw[pos];
    if (ln === 0 || ln > 8 || pos + 1 + ln > n) return null;
    const val = readLeBigInt(raw, pos + 1, ln);
    const keep =
      opts.keepIds !== undefined
        ? opts.keepIds.has(val)
        : opts.dropIds === undefined || !opts.dropIds.has(val);
    if (keep) {
      parts.push(raw.subarray(pos, pos + 1 + ln));
      kept++;
    }
    pos += 1 + ln;
  }
  return { data: concatBytes(parts), kept };
}

function readContainerEnd(
  buf: Uint8Array,
  view: DataView,
  pos: number,
  expectedTag: number
): { end: number; nextPos: number; hasSizeWord: boolean } {
  if (pos + 6 > buf.length) {
    throw bad(`model data ends early at offset ${pos}`);
  }
  const tag = view.getUint16(pos, true);
  const low = view.getUint32(pos + 2, true);
  if (tag !== expectedTag) {
    throw bad(`expected record ${expectedTag.toString(16).padStart(4, '0')} at offset ${pos}, found ${tag.toString(16).padStart(4, '0')}`);
  }
  if (pos + 16 <= buf.length) {
    const htag = view.getUint16(pos + 6, true);
    const hsize = view.getUint32(pos + 8, true);
    if (htag === T_SIZE_HIGH && hsize === 4) {
      const high = view.getUint32(pos + 12, true);
      const end = pos + 6 + high * WRAP_4GIB + low;
      return { end, nextPos: pos + 16, hasSizeWord: true };
    }
  }
  return { end: pos + 6 + low, nextPos: pos + 6, hasSizeWord: false };
}

function surveyModelDat(md: Uint8Array, definitionsOnly = false): ModelSurvey {
  const total = md.length;
  const view = new DataView(md.buffer, md.byteOffset, md.byteLength);
  const rootC = readContainerEnd(md, view, 0, T_F401);
  if (rootC.end !== total) {
    throw bad(`the model data is ${total} bytes but its top record says ${rootC.end}; the file is damaged`);
  }

  const survey: ModelSurvey = {
    total,
    f4HasSizeWord: rootC.hasSizeWord,
    f9HasSizeWord: false,
    w70HasSizeWord: false,
    l71HasSizeWord: false,
    before: [],
    after: [],
    hasDefinitions: false,
    definitionsStart: 0,
    definitionsEnd: 0,
    order: [],
    definitions: new Map(),
    rootDefinitions: new Set(),
    rootMaterials: new Set(),
    rootLayers: new Set(),
    rootThumbnails: new Set(),
    externalMaterialFolders: new Set(),
  };

  let target = survey.before;
  let pos = rootC.nextPos;
  while (pos < rootC.end) {
    if (pos + 6 > rootC.end) {
      throw bad(`model data ends early at offset ${pos}`);
    }
    const tag = view.getUint16(pos, true);
    const low = view.getUint32(pos + 2, true);
    if (tag !== T_F901) {
      if (pos + 6 + low > rootC.end) {
        throw bad(`a record at offset ${pos} declares more bytes than the file holds`);
      }
      const payload = md.subarray(pos + 6, pos + 6 + low);
      if (!definitionsOnly) {
        target.push({ tag, body: payload });
      }
      if (tag !== T_F701 && tag !== T_F801 && tag !== T_0602) {
        for (const id of _purgeScanners.scanRefs(payload, 'def')) survey.rootDefinitions.add(id);
        if (!definitionsOnly) {
          for (const id of _purgeScanners.scanRefs(payload, 'mat')) survey.rootMaterials.add(id);
          for (const t of _purgeScanners.scanThumbnailRefs(payload)) survey.rootThumbnails.add(t);
          for (const f of _purgeScanners.scanCc32Strings(payload)) survey.externalMaterialFolders.add(f);
          if (tag !== T_0702) {
            for (const id of _purgeScanners.scanRefs(payload, 'layer')) survey.rootLayers.add(id);
          }
        }
      }
      pos += 6 + low;
      continue;
    }

    if (survey.hasDefinitions) {
      throw bad('the file has two definition sections');
    }
    survey.hasDefinitions = true;
    const f9 = readContainerEnd(md, view, pos, T_F901);
    const c70 = readContainerEnd(md, view, f9.nextPos, T_7017);
    const c71 = readContainerEnd(md, view, c70.nextPos, T_7117);
    survey.f9HasSizeWord = f9.hasSizeWord;
    survey.w70HasSizeWord = c70.hasSizeWord;
    survey.l71HasSizeWord = c71.hasSizeWord;
    if (!(c71.end === c70.end && c70.end === f9.end) || c71.end > rootC.end) {
      throw bad('the definitions section holds more than the list of definitions');
    }
    survey.definitionsStart = c71.nextPos;
    survey.definitionsEnd = c71.end;
    let dpos = c71.nextPos;
    while (dpos < c71.end) {
      if (dpos + 6 > c71.end) {
        throw bad(`definition header truncated at offset ${dpos}`);
      }
      const dtag = view.getUint16(dpos, true);
      const dsize = view.getUint32(dpos + 2, true);
      if (dtag !== T_7C15) {
        throw bad(`unexpected record ${dtag.toString(16).padStart(4, '0')} in the list of definitions`);
      }
      if (dpos + 6 + dsize > c71.end) {
        throw bad(`a definition at offset ${dpos} declares more bytes than the section holds`);
      }
      const record = md.subarray(dpos, dpos + 6 + dsize);
      const ident = entityIdFromTlvSpan(record, 0, record.length);
      if (ident !== null && survey.definitions.has(ident)) {
        throw bad(`two definitions share the id ${ident.toString()}`);
      }
      survey.order.push({ ident, record });
      if (ident === null) {
        for (const id of _purgeScanners.scanRefs(record, 'def')) survey.rootDefinitions.add(id);
        if (!definitionsOnly) {
          for (const id of _purgeScanners.scanRefs(record, 'mat')) survey.rootMaterials.add(id);
          for (const id of _purgeScanners.scanRefs(record, 'layer')) survey.rootLayers.add(id);
          for (const t of _purgeScanners.scanThumbnailRefs(record)) survey.rootThumbnails.add(t);
          for (const f of _purgeScanners.scanCc32Strings(record)) survey.externalMaterialFolders.add(f);
        }
      } else {
        const childDefs = _purgeScanners.scanRefs(record, 'def');
        childDefs.delete(ident);
        if (definitionsOnly) {
          survey.definitions.set(ident, {
            size: record.length,
            record,
            children: Array.from(childDefs),
            materials: EMPTY_BIGINT_SET,
            layers: EMPTY_BIGINT_SET,
            thumbnails: EMPTY_STRING_ARRAY,
          });
        } else {
          survey.definitions.set(ident, {
            size: record.length,
            record,
            children: Array.from(childDefs),
            materials: _purgeScanners.scanRefs(record, 'mat'),
            layers: _purgeScanners.scanRefs(record, 'layer'),
            thumbnails: Array.from(_purgeScanners.scanThumbnailRefs(record)),
          });
        }
      }
      dpos += 6 + dsize;
    }
    pos = c71.end;
    target = survey.after;
  }

  return survey;
}

function reachableDefinitionIds(
  rootIds: Set<bigint>,
  childrenByDef: Map<bigint, DefSurvey>
): Set<bigint> {
  const visited = new Set<bigint>();
  const queue: bigint[] = [];
  for (const id of rootIds) {
    if (childrenByDef.has(id) && !visited.has(id)) {
      visited.add(id);
      queue.push(id);
    }
  }
  for (let qi = 0; qi < queue.length; qi++) {
    const cur = queue[qi];
    const def = childrenByDef.get(cur);
    if (!def) continue;
    for (const child of def.children) {
      if (childrenByDef.has(child) && !visited.has(child)) {
        visited.add(child);
        queue.push(child);
      }
    }
  }
  return visited;
}

function filterMaterials(
  payload: Uint8Array,
  used: Set<bigint>,
  keepSelected = true
): { payload: Uint8Array; total: number; removed: string[]; kept: string[] } | null {
  const top = parseChildren(payload);
  if (top === null || top.length !== 1 || top[0].tag !== T_D430) return null;
  const manager = parseChildren(top[0].body);
  if (manager === null) return null;

  const selectedIds = new Set<bigint>();
  for (const { tag, body } of manager) {
    if (tag === T_D630 && body.length > 0 && body.length <= 8) {
      selectedIds.add(readLeBigInt(body, 0, body.length));
    }
  }

  let total = 0;
  const removed: string[] = [];
  const kept: string[] = [];
  const keptIds = new Set<bigint>();
  const filteredLists = new Map<number, Uint8Array>();

  for (let idx = 0; idx < manager.length; idx++) {
    const { tag, body } = manager[idx];
    if (tag !== T_D530) continue;
    const materials = parseChildren(body);
    if (materials === null) return null;
    const parts: Uint8Array[] = [];
    for (const { tag: mtag, body: record } of materials) {
      if (mtag !== T_C832) {
        parts.push(packRecord(mtag, record));
        continue;
      }
      total++;
      const fields = parseChildren(record);
      const ident = fields !== null ? entityIdAndRaw(fields).ident : null;
      if (fields === null || ident === null) {
        parts.push(packRecord(mtag, record));
        if (ident !== null) keptIds.add(ident);
        continue;
      }
      let folder = '';
      let ownerNonZero = true;
      for (const f of fields) {
        if (f.tag === T_CC32) folder = UTF8_DECODER_LOOSE.decode(f.body);
        if (f.tag === T_CA32) {
          ownerNonZero = !(f.body.length === 1 && f.body[0] === 0);
        }
      }
      const keepThis =
        used.has(ident) || (keepSelected && selectedIds.has(ident)) || ownerNonZero;
      if (keepThis) {
        parts.push(packRecord(mtag, record));
        keptIds.add(ident);
        if (folder) kept.push(folder);
      } else {
        removed.push(folder);
      }
    }
    filteredLists.set(idx, concatBytes(parts));
  }

  const rebuilt: Uint8Array[] = [];
  for (let idx = 0; idx < manager.length; idx++) {
    const { tag, body } = manager[idx];
    if (tag === T_D530) {
      rebuilt.push(packRecord(T_D530, filteredLists.get(idx)!));
    } else if (tag === T_D630 && body.length > 0 && body.length <= 8) {
      const selId = readLeBigInt(body, 0, body.length);
      if (keptIds.has(selId)) {
        rebuilt.push(packRecord(T_D630, body));
      }
    } else {
      rebuilt.push(packRecord(tag, body));
    }
  }
  return { payload: packRecord(T_D430, concatBytes(rebuilt)), total, removed, kept };
}

function filterFolderNode(
  body: Uint8Array,
  keptLayerIds: Set<bigint>,
  isRoot: boolean,
  counts: [number, number],
  removedFolderIds: Set<bigint>
): { data: Uint8Array | null; hasContent: boolean } | null {
  const fields = parseChildren(body);
  if (fields === null) return null;
  if (!isRoot) counts[0]++;

  const { ident: folderId } = entityIdAndRaw(fields);
  let hasUnknownContent = false;
  let keptChildFolders = 0;
  let keptDirectLayers = 0;
  const rebuilt: Uint8Array[] = [];

  for (const { tag, body: val } of fields) {
    if (tag === T_3E83) {
      const subFolders = parseChildren(val);
      if (subFolders === null) return null;
      const outSub: Uint8Array[] = [];
      for (const { tag: stag, body: sbody } of subFolders) {
        if (stag !== T_3E80) {
          outSub.push(packRecord(stag, sbody));
          hasUnknownContent = true;
          continue;
        }
        const childRes = filterFolderNode(sbody, keptLayerIds, false, counts, removedFolderIds);
        if (childRes === null) return null;
        if (childRes.data !== null) {
          outSub.push(packRecord(T_3E80, childRes.data));
          keptChildFolders++;
        }
      }
      rebuilt.push(packRecord(T_3E83, concatBytes(outSub)));
    } else if (tag === T_3E84) {
      const filteredRuns = filterIdRuns(val, { keepIds: keptLayerIds });
      if (filteredRuns === null) return null;
      keptDirectLayers += filteredRuns.kept;
      rebuilt.push(packRecord(T_3E84, filteredRuns.data));
    } else {
      if (!KNOWN_FOLDER_TAGS.has(tag) && val.length > 0) {
        hasUnknownContent = true;
      }
      rebuilt.push(packRecord(tag, val));
    }
  }

  const hasContent = keptChildFolders > 0 || keptDirectLayers > 0 || hasUnknownContent;
  if (!isRoot && !hasContent) {
    counts[1]++;
    if (folderId !== null) removedFolderIds.add(folderId);
    return { data: null, hasContent: false };
  }
  return { data: concatBytes(rebuilt), hasContent };
}

function filterLayers(
  payload: Uint8Array,
  usedLayers: Set<bigint>
): {
  payload: Uint8Array;
  tagsBefore: number;
  tagsRemoved: number;
  foldersBefore: number;
  foldersRemoved: number;
  removedLayerIds: Set<bigint>;
  removedFolderIds: Set<bigint>;
  removedMatFolders: string[];
  keptMatFolders: string[];
} | null {
  const top = parseChildren(payload);
  if (top === null || top.length !== 1 || top[0].tag !== T_3A98) return null;
  const manager = parseChildren(top[0].body);
  if (manager === null) return null;

  let tagsBefore = 0;
  let tagsRemoved = 0;
  const keptLayerIds = new Set<bigint>();
  const removedLayerIds = new Set<bigint>();
  const keptMatFolders: string[] = [];
  const removedMatFolders: string[] = [];
  let layer0Id: bigint | null = null;
  let layer0Raw: Uint8Array | null = null;
  let firstId: bigint | null = null;
  let firstRaw: Uint8Array | null = null;

  const parsedLists = new Map<number, TlvChild[]>();
  for (let idx = 0; idx < manager.length; idx++) {
    const { tag, body } = manager[idx];
    if (tag !== T_3A99) continue;
    const layers = parseChildren(body);
    if (layers === null) return null;
    parsedLists.set(idx, layers);
    for (const { tag: ltag, body: rec } of layers) {
      if (ltag !== T_3C8C) continue;
      const fields = parseChildren(rec);
      if (fields === null) continue;
      const { ident, raw } = entityIdAndRaw(fields);
      let name = '';
      for (const f of fields) {
        if (f.tag === T_3C8D) {
          name = UTF8_DECODER_LOOSE.decode(f.body);
          break;
        }
      }
      if (firstId === null && ident !== null && raw !== null) {
        firstId = ident;
        firstRaw = raw;
      }
      if (name === 'Layer0' && ident !== null && raw !== null) {
        layer0Id = ident;
        layer0Raw = raw;
      }
    }
  }

  if (layer0Id === null) {
    layer0Id = firstId;
    layer0Raw = firstRaw;
  }
  if (layer0Id === null || layer0Raw === null) return null;

  const filteredLists = new Map<number, Uint8Array>();
  for (const [idx, layers] of parsedLists.entries()) {
    const parts: Uint8Array[] = [];
    for (const { tag: ltag, body: rec } of layers) {
      if (ltag !== T_3C8C) {
        parts.push(packRecord(ltag, rec));
        continue;
      }
      tagsBefore++;
      const fields = parseChildren(rec);
      if (fields === null) {
        parts.push(packRecord(ltag, rec));
        for (const f of scanCc32Strings(rec)) keptMatFolders.push(f);
        continue;
      }
      const { ident } = entityIdAndRaw(fields);
      let name = '';
      const matFolders: string[] = [];
      for (const f of fields) {
        if (f.tag === T_3C8D && !name) name = UTF8_DECODER_LOOSE.decode(f.body);
        if (f.tag === T_3C8F) {
          for (const folder of scanCc32Strings(f.body)) matFolders.push(folder);
        }
      }
      const keepThis =
        ident === null || name === 'Layer0' || ident === layer0Id || usedLayers.has(ident);
      if (keepThis) {
        parts.push(packRecord(ltag, rec));
        if (ident !== null) keptLayerIds.add(ident);
        keptMatFolders.push(...matFolders);
      } else {
        tagsRemoved++;
        removedLayerIds.add(ident);
        removedMatFolders.push(...matFolders);
      }
    }
    filteredLists.set(idx, concatBytes(parts));
  }

  if (keptLayerIds.size === 0) return null;

  const folderCounts: [number, number] = [0, 0];
  const removedFolderIds = new Set<bigint>();
  const rebuilt: Uint8Array[] = [];
  for (let idx = 0; idx < manager.length; idx++) {
    const { tag, body } = manager[idx];
    if (tag === T_3A99) {
      rebuilt.push(packRecord(T_3A99, filteredLists.get(idx)!));
    } else if (tag === T_3A9A) {
      if (body.length > 0 && body.length <= 8) {
        const activeId = readLeBigInt(body, 0, body.length);
        rebuilt.push(packRecord(T_3A9A, keptLayerIds.has(activeId) ? body : layer0Raw));
      } else {
        rebuilt.push(packRecord(T_3A9A, body));
      }
    } else if (tag === T_3A9B) {
      const roots = parseChildren(body);
      if (roots === null) return null;
      const outRoots: Uint8Array[] = [];
      for (const { tag: rtag, body: rbody } of roots) {
        if (rtag !== T_3E80) {
          outRoots.push(packRecord(rtag, rbody));
          continue;
        }
        const resRoot = filterFolderNode(rbody, keptLayerIds, true, folderCounts, removedFolderIds);
        if (resRoot === null || resRoot.data === null) return null;
        outRoots.push(packRecord(T_3E80, resRoot.data));
      }
      rebuilt.push(packRecord(T_3A9B, concatBytes(outRoots)));
    } else {
      rebuilt.push(packRecord(tag, body));
    }
  }

  return {
    payload: packRecord(T_3A98, concatBytes(rebuilt)),
    tagsBefore,
    tagsRemoved,
    foldersBefore: folderCounts[0],
    foldersRemoved: folderCounts[1],
    removedLayerIds,
    removedFolderIds,
    removedMatFolders,
    keptMatFolders,
  };
}

function collectSceneStyleIds(records: readonly TlvChild[]): Set<bigint> {
  const used = new Set<bigint>();
  for (const { tag, body } of records) {
    if (tag !== T_0702) continue;
    for (const { tag: t60, body: p60 } of parseChildren(body) ?? []) {
      if (t60 !== T_6D60) continue;
      for (const { tag: t61, body: p61 } of parseChildren(p60) ?? []) {
        if (t61 !== T_6D61) continue;
        for (const { tag: t48, body: p48 } of parseChildren(p61) ?? []) {
          if (t48 !== T_7148) continue;
          for (const { tag: k, body: v } of parseChildren(p48) ?? []) {
            if (k === T_714C && v.length > 0 && v.length <= 8) {
              used.add(readLeBigInt(v, 0, v.length));
            }
          }
        }
      }
    }
  }
  return used;
}

function collectSceneHiddenEntityIds(records: readonly TlvChild[]): Set<bigint> {
  const ids = new Set<bigint>();
  for (const { tag, body } of records) {
    if (tag !== T_0702) continue;
    for (const { tag: t60, body: p60 } of parseChildren(body) ?? []) {
      if (t60 !== T_6D60) continue;
      for (const { tag: t61, body: p61 } of parseChildren(p60) ?? []) {
        if (t61 !== T_6D61) continue;
        for (const { tag: t48, body: p48 } of parseChildren(p61) ?? []) {
          if (t48 !== T_7148) continue;
          for (const { tag: k, body: v } of parseChildren(p48) ?? []) {
            if (k !== T_714B || v.length === 0) continue;
            let pos = 0;
            while (pos < v.length) {
              const ln = v[pos];
              if (ln === 0 || ln > 8 || pos + 1 + ln > v.length) break;
              ids.add(readLeBigInt(v, pos + 1, ln));
              pos += 1 + ln;
            }
          }
        }
      }
    }
  }
  return ids;
}

function collectRemovedDefinitionEntityIds(
  survey: ModelSurvey,
  used: Set<bigint>,
  candidates: Set<bigint>
): Set<bigint> {
  const found = new Set<bigint>();
  if (candidates.size === 0 || !survey.hasDefinitions) return found;
  for (const item of survey.order) {
    if (item.ident === null || used.has(item.ident)) continue;
    const rec = item.record;
    const limit = rec.length - 6;
    for (let i = 0; i <= limit; i++) {
      if (rec[i] === 0xde && rec[i + 1] === 0x05) {
        const ln = rec[i + 2];
        if (ln >= 1 && ln <= 8 && rec[i + 3] === 0 && rec[i + 4] === 0 && rec[i + 5] === 0) {
          if (i + 6 + ln <= rec.length) {
            const eid = readLeBigInt(rec, i + 6, ln);
            if (candidates.has(eid)) {
              found.add(eid);
              if (found.size === candidates.size) return found;
            }
          }
        }
      }
    }
  }
  return found;
}

function filterPages(
  payload: Uint8Array,
  removedLayerIds: Set<bigint>,
  removedFolderIds: Set<bigint>,
  removedEntityIds: Set<bigint>
): Uint8Array | null {
  if (removedLayerIds.size === 0 && removedFolderIds.size === 0 && removedEntityIds.size === 0) {
    return payload;
  }
  const top = parseChildren(payload);
  if (top === null) return null;
  const outTop: Uint8Array[] = [];
  for (const { tag: t60, body: p60 } of top) {
    if (t60 !== T_6D60) {
      outTop.push(packRecord(t60, p60));
      continue;
    }
    const kids60 = parseChildren(p60);
    if (kids60 === null) return null;
    const out60: Uint8Array[] = [];
    for (const { tag: t61, body: p61 } of kids60) {
      if (t61 !== T_6D61) {
        out60.push(packRecord(t61, p61));
        continue;
      }
      const kids61 = parseChildren(p61);
      if (kids61 === null) return null;
      const out61: Uint8Array[] = [];
      for (const { tag: t48, body: p48 } of kids61) {
        if (t48 !== T_7148) {
          out61.push(packRecord(t48, p48));
          continue;
        }
        const kids48 = parseChildren(p48);
        if (kids48 === null) return null;
        const out48: Uint8Array[] = [];
        for (const { tag: k, body: v } of kids48) {
          if (k === T_714B && removedEntityIds.size > 0 && v.length > 0) {
            const res = filterIdRuns(v, { dropIds: removedEntityIds });
            out48.push(packRecord(k, res !== null ? res.data : v));
          } else if (k === T_7150 && removedLayerIds.size > 0 && v.length > 0) {
            const res = filterIdRuns(v, { dropIds: removedLayerIds });
            out48.push(packRecord(k, res !== null ? res.data : v));
          } else if (k === T_7159 && removedFolderIds.size > 0 && v.length > 0) {
            const res = filterIdRuns(v, { dropIds: removedFolderIds });
            out48.push(packRecord(k, res !== null ? res.data : v));
          } else {
            out48.push(packRecord(k, v));
          }
        }
        out61.push(packRecord(T_7148, concatBytes(out48)));
      }
      out60.push(packRecord(T_6D61, concatBytes(out61)));
    }
    outTop.push(packRecord(T_6D60, concatBytes(out60)));
  }
  return concatBytes(outTop);
}

function filterStyles(
  payload: Uint8Array,
  sceneStyleIds: Set<bigint>
): {
  payload: Uint8Array;
  stylesBefore: number;
  stylesRemoved: number;
  removedFolders: string[];
  keptFolders: string[];
} | null {
  const top = parseChildren(payload);
  if (top === null || top.length !== 1 || top[0].tag !== T_6978) return null;
  const manager = parseChildren(top[0].body);
  if (manager === null) return null;

  const usedStyleIds = new Set<bigint>(sceneStyleIds);
  const workingFolders: string[] = [];
  for (const { tag, body } of manager) {
    if (tag === T_697A && body.length > 0 && body.length <= 8) {
      usedStyleIds.add(readLeBigInt(body, 0, body.length));
    } else if (tag === T_697B) {
      for (const { tag: wtag, body: wbody } of parseChildren(body) ?? []) {
        if (wtag !== T_6B6C) continue;
        for (const { tag: ft, body: fb } of parseChildren(wbody) ?? []) {
          if (ft === T_6B6F && fb.length > 0) {
            workingFolders.push(UTF8_DECODER_LOOSE.decode(fb));
          }
        }
      }
    }
  }

  if (usedStyleIds.size === 0) return null;

  let stylesBefore = 0;
  let stylesRemoved = 0;
  let keptCount = 0;
  const removedFolders: string[] = [];
  const keptFolders = [...workingFolders];
  const rebuilt: Uint8Array[] = [];

  for (const { tag, body } of manager) {
    if (tag !== T_6979) {
      rebuilt.push(packRecord(tag, body));
      continue;
    }
    const catalog = parseChildren(body);
    if (catalog === null) return null;
    const out: Uint8Array[] = [];
    for (const { tag: stag, body: rec } of catalog) {
      if (stag !== T_6B6C) {
        out.push(packRecord(stag, rec));
        continue;
      }
      stylesBefore++;
      const fields = parseChildren(rec);
      if (fields === null) {
        out.push(packRecord(stag, rec));
        keptCount++;
        continue;
      }
      const { ident } = entityIdAndRaw(fields);
      let folder = '';
      for (const f of fields) {
        if (f.tag === T_6B6F) {
          folder = UTF8_DECODER_LOOSE.decode(f.body);
          break;
        }
      }
      if (ident === null || usedStyleIds.has(ident)) {
        out.push(packRecord(stag, rec));
        keptCount++;
        if (folder) keptFolders.push(folder);
      } else {
        stylesRemoved++;
        if (folder) removedFolders.push(folder);
      }
    }
    rebuilt.push(packRecord(T_6979, concatBytes(out)));
  }

  if (stylesBefore > 0 && keptCount === 0) return null;
  return {
    payload: packRecord(T_6978, concatBytes(rebuilt)),
    stylesBefore,
    stylesRemoved,
    removedFolders,
    keptFolders,
  };
}

function extractRawMaterialXmlName(xmlText: string): string | null {
  const m = /<mat:material\b[^>]*\bname="([^"]*)"/.exec(xmlText);
  if (!m) return null;
  return m[1]
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

function safeDecodeUri(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

function buildPurgedArchive(
  header: Uint8Array,
  keptEntries: readonly RawZipEntry[],
  newModelDat: Uint8Array,
  origCrcs: readonly number[],
  notes: string[]
): Uint8Array {
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  const newCrcs: number[] = [];
  let offset = 0;

  for (const entry of keptEntries) {
    let flag = entry.flag;
    let method = entry.method;
    let crc = entry.crc >>> 0;
    let csize = entry.csize;
    let usize = entry.usize;
    let payload: Uint8Array = entry.compressed;

    if (entry.u8Name === 'model.dat') {
      flag = 0;
      method = 8;
      payload = deflateSync(newModelDat, { level: 6 });
      crc = crc32Bytes(newModelDat);
      csize = payload.length;
      usize = newModelDat.length;
    }

    if (csize >= 0xffffffff || usize >= 0xffffffff || offset >= 0xffffffff) {
      throw bad('the purged archive exceeds 4 GiB, which the in-memory TypeScript purger cannot write');
    }

    const localHeader = new Uint8Array(30);
    const lv = new DataView(localHeader.buffer);
    lv.setUint32(0, ZIP_LOCAL_SIG, true);
    lv.setUint16(4, ZIP_VERSION_NEEDED, true);
    lv.setUint16(6, flag, true);
    lv.setUint16(8, method, true);
    lv.setUint16(10, 0, true);
    lv.setUint16(12, ZIP_DOS_DATE, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, csize >>> 0, true);
    lv.setUint32(22, usize >>> 0, true);
    lv.setUint16(26, entry.nameBytes.length, true);
    lv.setUint16(28, ZIP64_EXTRA.length, true);
    localParts.push(localHeader, entry.nameBytes, ZIP64_EXTRA, payload);

    const centralHeader = new Uint8Array(46);
    const cv = new DataView(centralHeader.buffer);
    cv.setUint32(0, ZIP_CENTRAL_SIG, true);
    cv.setUint16(4, 0, true);
    cv.setUint16(6, ZIP_CENTRAL_VERSION_NEEDED, true);
    cv.setUint16(8, flag, true);
    cv.setUint16(10, method, true);
    cv.setUint16(12, 0, true);
    cv.setUint16(14, ZIP_DOS_DATE, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, csize >>> 0, true);
    cv.setUint32(24, usize >>> 0, true);
    cv.setUint16(28, entry.nameBytes.length, true);
    cv.setUint16(30, 0, true);
    cv.setUint16(32, 0, true);
    cv.setUint16(34, 0, true);
    cv.setUint16(36, entry.internalAttr, true);
    cv.setUint32(38, 0, true);
    cv.setUint32(42, offset >>> 0, true);
    centralParts.push(centralHeader, entry.nameBytes);

    newCrcs.push(crc);
    offset += 30 + entry.nameBytes.length + ZIP64_EXTRA.length + payload.length;
  }

  const centralBytes = concatBytes(centralParts);
  const endHeader = new Uint8Array(22);
  const ev = new DataView(endHeader.buffer);
  ev.setUint32(0, ZIP_END_SIG, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, newCrcs.length, true);
  ev.setUint16(10, newCrcs.length, true);
  ev.setUint32(12, centralBytes.length >>> 0, true);
  ev.setUint32(16, offset >>> 0, true);
  ev.setUint16(20, 0, true);

  const patchedHeader = header.slice();
  try {
    const woff = headerWordOffset(patchedHeader);
    const hv = new DataView(patchedHeader.buffer, patchedHeader.byteOffset, patchedHeader.byteLength);
    const stored = hv.getUint32(woff, true);
    if (vffIntegrityWordFromCrcs(origCrcs) !== stored) {
      notes.push(
        "the input's integrity word does not follow the known rule; the output's was written by that rule"
      );
    }
    hv.setUint32(woff, vffIntegrityWordFromCrcs(newCrcs), true);
  } catch {
    notes.push('the file header has no integrity word; none was written');
  }

  return concatBytes([patchedHeader, ...localParts, centralBytes, endHeader]);
}

function readVffModelDat(
  raw: Uint8Array,
  label = 'input'
): { header: Uint8Array; entries: RawZipEntry[]; md: Uint8Array } {
  const scanLimit = Math.min(raw.length, 4096);
  const head = raw.subarray(0, scanLimit);
  const zipAt = findSubarray(head, ZIP_LOCAL);
  if (zipAt < 0 || findSubarray(head, VFF_TRAILER_PREFIX) < 0) {
    throw new Error(`${label} is not a SketchUp 2021+ file; purge does not support older files yet`);
  }
  const header = raw.subarray(0, zipAt);
  const entries = readZipEntries(raw, zipAt);
  const modelEntry = entries.find((e) => e.u8Name === 'model.dat');
  const metaEntry = entries.find((e) => e.u8Name === 'meta/meta.dat');
  if (!modelEntry || !metaEntry) {
    throw bad('the file has no model.dat or no meta/meta.dat');
  }
  if (modelEntry.usize >= WRAP_4GIB) {
    throw bad('model.dat is 4 GiB or larger; use the Python CLI (openskp purge) for >4 GiB files');
  }
  const md = inflateEntry(modelEntry, true);
  return { header, entries, md };
}

function summarizeUnusedDefinitions(survey: ModelSurvey): {
  used: Set<bigint>;
  unusedDefinitions: number;
  unusedDefinitionBytes: number;
} {
  const used = reachableDefinitionIds(survey.rootDefinitions, survey.definitions);
  let unusedDefinitions = 0;
  let unusedDefinitionBytes = 0;
  for (const [ident, def] of survey.definitions.entries()) {
    if (!used.has(ident)) {
      unusedDefinitions++;
      unusedDefinitionBytes += def.size;
    }
  }
  return { used, unusedDefinitions, unusedDefinitionBytes };
}

function runPurgeCheck(input: BinaryInput, inputPath: string | null): PurgeCheck {
  const raw = toUint8ArrayView(input);
  const { md } = readVffModelDat(raw, inputPath ?? 'input');
  const survey = surveyModelDat(md, true);
  const { unusedDefinitions, unusedDefinitionBytes } = summarizeUnusedDefinitions(survey);
  return new PurgeCheck({
    inputPath,
    modelDataBytes: survey.total,
    definitions: survey.order.length,
    unusedDefinitions,
    unusedDefinitionBytes,
  });
}

/**
 * Tell quickly how much of a SketchUp 2021+ (VFF) `.skp` buffer is unused
 * definitions, to decide whether to `purge` it.
 *
 * Finds the same unused definitions as `purge(input, { dryRun: true })`, but
 * does not inspect materials, tags, styles, or thumbnails. Works in both
 * browsers and Node.js without mutating the input buffer.
 */
export function purgeCheck(input: BinaryInput): PurgeCheck {
  return runPurgeCheck(input, null);
}

/**
 * Node.js file helper matching Python's `openskp.purge_check(src)`.
 * Reads `srcPath` without modifying it or writing any files.
 */
export function purgeCheckFile(srcPath: string): PurgeCheckFileResult {
  const fs = nodeFs();
  const raw = new Uint8Array(fs.readFileSync(srcPath));
  return runPurgeCheck(raw, srcPath) as PurgeCheckFileResult;
}

/**
 * Purge unused definitions, paint materials, tags, empty tag folders, styles,
 * and thumbnails from a SketchUp 2021+ (VFF) `.skp` buffer.
 *
 * Works in both browsers and Node.js without modifying the input buffer.
 */
export function purge(input: BinaryInput, options: PurgeOptions = {}): PurgeResult {
  const raw = toUint8ArrayView(input);
  const dryRun = Boolean(options.dryRun);
  const { header, entries, md } = readVffModelDat(raw);
  const notes: string[] = [];

  const survey = surveyModelDat(md);

  const {
    used,
    unusedDefinitions: definitionsRemoved,
    unusedDefinitionBytes: removedBytes,
  } = summarizeUnusedDefinitions(survey);

  const usedMaterials = new Set<bigint>(survey.rootMaterials);
  const usedLayers = new Set<bigint>(survey.rootLayers);
  const usedThumbnails = new Set<string>(survey.rootThumbnails);
  const droppedThumbnails = new Set<string>();
  for (const [ident, def] of survey.definitions.entries()) {
    if (used.has(ident)) {
      for (const m of def.materials) usedMaterials.add(m);
      for (const l of def.layers) usedLayers.add(l);
      for (const t of def.thumbnails) usedThumbnails.add(t);
    } else {
      for (const t of def.thumbnails) droppedThumbnails.add(t);
    }
  }
  for (const t of usedThumbnails) droppedThumbnails.delete(t);

  const before = survey.before.map((r) => ({ ...r }));
  const after = survey.after.map((r) => ({ ...r }));

  // 1. Filter paint materials (F701)
  let materialsBefore = 0;
  let removedMaterials: string[] = [];
  let keptMaterials: string[] = [];
  for (const section of [before, after]) {
    for (let i = 0; i < section.length; i++) {
      if (section[i].tag !== T_F701) continue;
      const filtered = filterMaterials(section[i].body, usedMaterials);
      if (filtered === null) {
        notes.push('materials were left as they are: their record has an unknown layout');
        continue;
      }
      section[i] = { tag: T_F701, body: filtered.payload };
      materialsBefore = filtered.total;
      removedMaterials = filtered.removed;
      keptMaterials = filtered.kept;
    }
  }

  // 2. Filter tags and empty tag folders (F801)
  let tagsBefore = 0;
  let tagsRemoved = 0;
  let tagFoldersBefore = 0;
  let tagFoldersRemoved = 0;
  let removedLayerIds = new Set<bigint>();
  let removedFolderIds = new Set<bigint>();
  let removedLayerMatFolders: string[] = [];
  const keptLayerMatFolders: string[] = [];
  for (const section of [before, after]) {
    for (let i = 0; i < section.length; i++) {
      if (section[i].tag !== T_F801) continue;
      const filtered = filterLayers(section[i].body, usedLayers);
      if (filtered === null) {
        notes.push('tags were left as they are: their record has an unknown layout');
        for (const f of scanCc32Strings(section[i].body)) keptLayerMatFolders.push(f);
        continue;
      }
      section[i] = { tag: T_F801, body: filtered.payload };
      tagsBefore = filtered.tagsBefore;
      tagsRemoved = filtered.tagsRemoved;
      tagFoldersBefore = filtered.foldersBefore;
      tagFoldersRemoved = filtered.foldersRemoved;
      removedLayerIds = filtered.removedLayerIds;
      removedFolderIds = filtered.removedFolderIds;
      removedLayerMatFolders = filtered.removedMatFolders;
      keptLayerMatFolders.push(...filtered.keptMatFolders);
    }
  }

  // 3. Strip removed entity/tag/folder IDs from scenes (0702) and collect scene style IDs
  const sceneStyleIds = collectSceneStyleIds(before);
  for (const id of collectSceneStyleIds(after)) sceneStyleIds.add(id);
  let removedSceneEntityIds = new Set<bigint>();
  if (definitionsRemoved > 0) {
    const sceneHiddenEntities = collectSceneHiddenEntityIds(before);
    for (const id of collectSceneHiddenEntityIds(after)) sceneHiddenEntities.add(id);
    if (sceneHiddenEntities.size > 0) {
      removedSceneEntityIds = collectRemovedDefinitionEntityIds(survey, used, sceneHiddenEntities);
    }
  }
  if (
    removedLayerIds.size > 0 ||
    removedFolderIds.size > 0 ||
    removedSceneEntityIds.size > 0
  ) {
    for (const section of [before, after]) {
      for (let i = 0; i < section.length; i++) {
        if (section[i].tag !== T_0702) continue;
        const newPages = filterPages(
          section[i].body,
          removedLayerIds,
          removedFolderIds,
          removedSceneEntityIds
        );
        if (newPages !== null) {
          section[i] = { tag: T_0702, body: newPages };
        }
      }
    }
  }

  // 4. Filter unused styles (0602)
  let stylesBefore = 0;
  let stylesRemoved = 0;
  let removedStyleFolders: string[] = [];
  let keptStyleFolders: string[] = [];
  for (const section of [before, after]) {
    for (let i = 0; i < section.length; i++) {
      if (section[i].tag !== T_0602) continue;
      const filtered = filterStyles(section[i].body, sceneStyleIds);
      if (filtered === null) {
        notes.push('styles were left as they are: their record has an unknown layout');
        continue;
      }
      section[i] = { tag: T_0602, body: filtered.payload };
      stylesBefore = filtered.stylesBefore;
      stylesRemoved = filtered.stylesRemoved;
      removedStyleFolders = filtered.removedFolders;
      keptStyleFolders = filtered.keptFolders;
    }
  }

  // 5. Determine which material/style/thumbnail archive entries can be removed safely
  const protectedFolders = new Set<string>([
    ...keptMaterials,
    ...keptLayerMatFolders,
    ...survey.externalMaterialFolders,
  ]);
  const xmlText = new Map<string, string>();
  const xmlNameToFolders = new Map<string, Set<string>>();
  const styleXmlText = new Map<string, string>();

  for (const entry of entries) {
    if (entry.u8Name.startsWith('materials/') && entry.u8Name.endsWith('/material.xml')) {
      const parts = entry.u8Name.split('/');
      if (parts.length === 3) {
        const folder = parts[1];
        const text = UTF8_DECODER_LOOSE.decode(inflateEntry(entry, false));
        xmlText.set(folder, text);
        const rawName = extractRawMaterialXmlName(text);
        if (rawName !== null) {
          let s = xmlNameToFolders.get(rawName);
          if (!s) {
            s = new Set<string>();
            xmlNameToFolders.set(rawName, s);
          }
          s.add(folder);
        }
      }
    } else if (entry.u8Name.startsWith('styles/') && entry.u8Name.endsWith('/style.xml')) {
      const parts = entry.u8Name.split('/');
      if (parts.length === 3) {
        styleXmlText.set(parts[1], UTF8_DECODER_LOOSE.decode(inflateEntry(entry, false)));
      }
    }
  }

  const dropMatFolders = new Set<string>();
  const candidateMatFolders = new Set<string>();
  for (const f of removedMaterials) if (f && !protectedFolders.has(f)) candidateMatFolders.add(f);
  for (const f of removedLayerMatFolders) if (f && !protectedFolders.has(f)) candidateMatFolders.add(f);
  for (const cand of candidateMatFolders) {
    if (xmlText.has(cand)) {
      dropMatFolders.add(cand);
    } else {
      const matches = xmlNameToFolders.get(cand);
      if (matches && matches.size === 1) {
        const onlyFolder = Array.from(matches)[0];
        if (!protectedFolders.has(onlyFolder)) {
          dropMatFolders.add(onlyFolder);
        }
      }
    }
  }

  const keptXmlFolders = new Set<string>();
  for (const [folder, text] of xmlText.entries()) {
    if (!dropMatFolders.has(folder)) {
      keptXmlFolders.add(folder);
      const re = /materials\/([^/"<>]+)\//g;
      let m: RegExpExecArray | null;
      while ((m = re.exec(text)) !== null) {
        keptXmlFolders.add(m[1]);
        keptXmlFolders.add(safeDecodeUri(m[1]));
      }
    }
  }
  for (const f of keptXmlFolders) dropMatFolders.delete(f);
  for (const f of protectedFolders) dropMatFolders.delete(f);

  const protectedStyleFolders = new Set<string>(keptStyleFolders);
  const dropStyleFolders = new Set<string>();
  for (const f of removedStyleFolders) {
    if (f && !protectedStyleFolders.has(f)) dropStyleFolders.add(f);
  }
  for (const [folder, text] of styleXmlText.entries()) {
    if (!dropStyleFolders.has(folder)) {
      protectedStyleFolders.add(folder);
      const re = /styles\/([^/"<>]+)\//g;
      let m: RegExpExecArray | null;
      while ((m = re.exec(text)) !== null) {
        protectedStyleFolders.add(m[1]);
        protectedStyleFolders.add(safeDecodeUri(m[1]));
      }
    }
  }
  for (const f of protectedStyleFolders) dropStyleFolders.delete(f);

  const isDropped = (u8Name: string): boolean => {
    if (droppedThumbnails.has(u8Name)) return true;
    const parts = u8Name.split('/');
    if (parts.length >= 3) {
      if (parts[0] === 'materials' && dropMatFolders.has(parts[1])) return true;
      if (parts[0] === 'styles' && dropStyleFolders.has(parts[1])) return true;
    }
    return false;
  };

  const keptEntries = entries.filter((e) => !isDropped(e.u8Name));
  const archiveEntriesRemoved = entries.length - keptEntries.length;

  let keptDefBytes = 0;
  for (const id of used) {
    const def = survey.definitions.get(id);
    if (def) keptDefBytes += def.size;
  }
  let allDefBytes = 0;
  for (const def of survey.definitions.values()) allDefBytes += def.size;
  const listed = survey.definitionsEnd - survey.definitionsStart;
  const anonymousBytes = listed - allDefBytes;
  const l71Word = survey.l71HasSizeWord ? 10 : 0;
  const w70Word = survey.w70HasSizeWord ? 10 : 0;
  const f9Word = survey.f9HasSizeWord ? 10 : 0;
  const f4Word = survey.f4HasSizeWord ? 10 : 0;
  const listPayload = l71Word + keptDefBytes + anonymousBytes;
  const wrapperPayload = w70Word + 6 + listPayload;
  const sectionPayload = f9Word + 6 + wrapperPayload;

  const beforeParts = before.map((r) => packRecord(r.tag, r.body));
  const afterParts = after.map((r) => packRecord(r.tag, r.body));
  const beforeLen = beforeParts.reduce((s, p) => s + p.length, 0);
  const afterLen = afterParts.reduce((s, p) => s + p.length, 0);
  const rootPayload = survey.hasDefinitions
    ? f4Word + beforeLen + 6 + sectionPayload + afterLen
    : f4Word + beforeLen + afterLen;
  const newTotal = 6 + rootPayload;

  const result: PurgeResult = {
    data: null,
    written: false,
    inputBytes: raw.length,
    outputBytes: null,
    modelDataBytesBefore: survey.total,
    modelDataBytesAfter: newTotal,
    definitionsBefore: survey.order.length,
    definitionsRemoved,
    definitionBytesRemoved: removedBytes,
    materialsBefore,
    materialsRemoved: removedMaterials.length,
    tagsBefore,
    tagsRemoved,
    tagFoldersBefore,
    tagFoldersRemoved,
    stylesBefore,
    stylesRemoved,
    archiveEntriesRemoved,
    notes,
  };

  if (dryRun) {
    return result;
  }
  if (newTotal >= WRAP_4GIB) {
    throw bad('the purged model.dat is still 4 GiB or larger, which cannot be written in memory');
  }

  const mdParts: Uint8Array[] = [
    packContainerHead(T_F401, rootPayload, survey.f4HasSizeWord),
    ...beforeParts,
  ];
  if (survey.hasDefinitions) {
    mdParts.push(
      packContainerHead(T_F901, sectionPayload, survey.f9HasSizeWord),
      packContainerHead(T_7017, wrapperPayload, survey.w70HasSizeWord),
      packContainerHead(T_7117, listPayload, survey.l71HasSizeWord)
    );
    for (const item of survey.order) {
      if (item.ident === null || used.has(item.ident)) {
        mdParts.push(item.record);
      }
    }
  }
  mdParts.push(...afterParts);
  const newModelDat = concatBytes(mdParts);
  if (newModelDat.length !== newTotal) {
    throw bad('internal error: the written model data has the wrong size');
  }

  const origCrcs = entries.map((e) => e.crc >>> 0);
  const outBytes = buildPurgedArchive(header, keptEntries, newModelDat, origCrcs, notes);
  result.data = outBytes;
  result.written = true;
  result.outputBytes = outBytes.length;
  return result;
}

/** Format a `PurgeResult` or `PurgeFileResult` as plain ASCII text (matching Python's CLI). */
export function formatPurgeResult(
  result: Omit<PurgeResult, 'data'>,
  labels: { inputPath?: string; outputPath?: string | null } = {}
): string {
  const fmt = (n: number | null) => (n === null ? '-' : formatBytes(n));
  const inputLabel = labels.inputPath ?? '<buffer>';
  const outputLabel = labels.outputPath ?? '<buffer>';
  const lines = [
    `Input:        ${inputLabel} (${fmt(result.inputBytes)})`,
    `Model data:   ${fmt(result.modelDataBytesBefore)} -> ${fmt(result.modelDataBytesAfter)}`,
    `Definitions:  ${result.definitionsBefore.toLocaleString('en-US')} -> ${(result.definitionsBefore - result.definitionsRemoved).toLocaleString('en-US')} (${result.definitionsRemoved.toLocaleString('en-US')} unused, ${fmt(result.definitionBytesRemoved)})`,
    `Materials:    ${result.materialsBefore.toLocaleString('en-US')} -> ${(result.materialsBefore - result.materialsRemoved).toLocaleString('en-US')} (${result.materialsRemoved.toLocaleString('en-US')} unused)`,
    `Tags:         ${result.tagsBefore.toLocaleString('en-US')} -> ${(result.tagsBefore - result.tagsRemoved).toLocaleString('en-US')} (${result.tagsRemoved.toLocaleString('en-US')} unused)`,
    `Tag folders:  ${result.tagFoldersBefore.toLocaleString('en-US')} -> ${(result.tagFoldersBefore - result.tagFoldersRemoved).toLocaleString('en-US')} (${result.tagFoldersRemoved.toLocaleString('en-US')} empty)`,
    `Styles:       ${result.stylesBefore.toLocaleString('en-US')} -> ${(result.stylesBefore - result.stylesRemoved).toLocaleString('en-US')} (${result.stylesRemoved.toLocaleString('en-US')} unused)`,
    `Other files:  ${result.archiveEntriesRemoved.toLocaleString('en-US')} removed`,
  ];
  if (result.written) {
    lines.push(`Output:       ${outputLabel} (${fmt(result.outputBytes)})`);
  } else {
    lines.push('Output:       not written (dry run)');
  }
  for (const n of result.notes) {
    lines.push(`Note:         ${n}`);
  }
  return lines.join('\n');
}

/**
 * Node.js file-to-file helper matching Python's `openskp.purge(src, dst, dry_run=...)`.
 * Never modifies `srcPath`, refuses to overwrite `srcPath`, and writes atomically.
 */
export function purgeFile(
  srcPath: string,
  dstPath: string | null = null,
  options: PurgeOptions = {}
): PurgeFileResult {
  const fs = nodeFs();
  const path = nodePath();
  const dryRun = Boolean(options.dryRun) || dstPath === null;

  if (dstPath !== null) {
    const resolvedSrc = path.resolve(srcPath);
    const resolvedDst = path.resolve(dstPath);
    let same = resolvedSrc === resolvedDst;
    if (!same && fs.existsSync(dstPath) && fs.existsSync(srcPath)) {
      try {
        same = fs.realpathSync(srcPath) === fs.realpathSync(dstPath);
      } catch {
        // ignore realpath errors
      }
    }
    if (same) {
      throw new Error(`Refusing to overwrite input file: ${dstPath} is the input ${srcPath}`);
    }
  }

  const raw = new Uint8Array(fs.readFileSync(srcPath));
  const res = purge(raw, { dryRun });
  if (!dryRun && dstPath !== null && res.data !== null) {
    const dir = path.dirname(dstPath);
    if (dir && !fs.existsSync(dir)) {
      fs.mkdirSync(dir, { recursive: true });
    }
    const tmpPath = `${dstPath}.purge-tmp`;
    try {
      fs.writeFileSync(tmpPath, res.data);
      fs.renameSync(tmpPath, dstPath);
    } catch (err) {
      try {
        if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
      } catch {
        // ignore cleanup failure
      }
      throw err;
    }
  }

  const { data: _omitted, ...rest } = res;
  void _omitted;
  return {
    ...rest,
    inputPath: srcPath,
    outputPath: dstPath,
  };
}
