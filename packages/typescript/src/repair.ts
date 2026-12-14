/**
 * Repair damaged SketchUp 2021+ (VFF) `.skp` files.
 *
 * Mirrors Python's `openskp.repair`: works directly on raw bytes (`Uint8Array`
 * / `ArrayBuffer`) in both browsers and Node.js without mutating the input,
 * repairs known container/archive/header damage, and explicitly reports any
 * damage that cannot be repaired safely instead of guessing.
 */
import { deflateSync, inflateSync } from 'fflate';
import { BinaryInput, toUint8ArrayView } from './binary-input';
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

const T_F401 = 0x01f4;
const T_F701 = 0x01f7;
const T_F901 = 0x01f9;
const T_7017 = 0x1770;
const T_7117 = 0x1771;
const T_7C15 = 0x157c;
const T_SIZE_HIGH = 0x0063;
const T_05DC = 0x05dc;
const T_05DE = 0x05de;
const T_D430 = 0x30d4;
const T_D530 = 0x30d5;
const T_C832 = 0x32c8;
const T_CC32 = 0x32cc;

const WRAP_4GIB = 0x100000000;
const ZIP_LOCAL_SIG = 0x04034b50;
const ZIP_CENTRAL_SIG = 0x02014b50;
const ZIP_END_SIG = 0x06054b50;
const ZIP64_EOCD_SIG = 0x06064b50;
const ZIP64_LOCATOR_SIG = 0x07064b50;
const ZIP_VERSION_NEEDED = 45;
const ZIP_CENTRAL_VERSION_NEEDED = 20;
const ZIP_DOS_DATE = 0x0020;
const ZIP64_EXTRA = (() => {
  const b = new Uint8Array(20);
  b[0] = 0x01;
  b[2] = 0x10;
  return b;
})();

const DEF_ID_CONTAINERS = new Set<number>([
  0x07d0,
  0x1388,
  0x1389,
  0x138a,
  0x138b,
  0x138c,
  0x138d,
]);

const UTF8_DECODER_FATAL = new TextDecoder('utf-8', { fatal: true });
const UTF8_DECODER_LOOSE = new TextDecoder('utf-8', { fatal: false });

export interface RepairOptions {
  /** Inspect damage and report what would be repaired without building output bytes. */
  dryRun?: boolean;
}

export interface RepairResult {
  /** Repaired `.skp` bytes, or `null` when `dryRun` is `true` or damage cannot be repaired safely. */
  data: Uint8Array | null;
  written: boolean;
  repaired: boolean;
  inputBytes: number;
  outputBytes: number | null;
  entriesRecovered: number;
  entriesLost: number;
  fixes: string[];
  unrepaired: string[];
  notes: string[];
}

export interface RepairFileResult extends Omit<RepairResult, 'data'> {
  inputPath: string;
  outputPath: string | null;
}

interface VerifiedEntry {
  nameBytes: Uint8Array;
  u8Name: string;
  flag: number;
  method: number;
  crc: number;
  csize: number;
  usize: number;
  internalAttr: number;
  compressed: Uint8Array;
  plain: Uint8Array | null;
}

interface TlvChild {
  tag: number;
  body: Uint8Array;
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

function hex32(v: number): string {
  return `0x${(v >>> 0).toString(16).padStart(8, '0')}`;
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

function parseLocalZip64Extra(
  raw: Uint8Array,
  view: DataView,
  extraStart: number,
  extraLen: number,
  csize: number,
  usize: number
): { csize: number; usize: number } {
  let pos = extraStart;
  const end = extraStart + extraLen;
  while (pos + 4 <= end && pos + 4 <= raw.length) {
    const tag = view.getUint16(pos, true);
    const sz = view.getUint16(pos + 2, true);
    pos += 4;
    if (pos + sz > end || pos + sz > raw.length) break;
    if (tag === 0x0001) {
      let ep = pos;
      if (usize === 0xffffffff && ep + 8 <= pos + sz) {
        usize = Number(view.getBigUint64(ep, true));
        ep += 8;
      }
      if (csize === 0xffffffff && ep + 8 <= pos + sz) {
        csize = Number(view.getBigUint64(ep, true));
      }
      break;
    }
    pos += sz;
  }
  return { csize, usize };
}

function verifyStream(
  compressed: Uint8Array,
  method: number,
  expectedUsize: number,
  expectedCrc: number,
  capturePlain: boolean
): { ok: boolean; plain: Uint8Array | null; reason: string } {
  if (method !== 0 && method !== 8) {
    return { ok: false, plain: null, reason: `unsupported compression method ${method}` };
  }
  if (expectedUsize >= WRAP_4GIB || compressed.length >= WRAP_4GIB) {
    return {
      ok: false,
      plain: null,
      reason: 'entry exceeds 4 GiB in-memory limit (use the streaming Python CLI: openskp repair)',
    };
  }
  let plain: Uint8Array;
  if (method === 0) {
    plain = compressed;
  } else {
    try {
      plain = inflateSync(compressed);
    } catch (err) {
      return {
        ok: false,
        plain: null,
        reason: `corrupt DEFLATE stream (${err instanceof Error ? err.message : String(err)})`,
      };
    }
  }
  const actualCrc = crc32Bytes(plain);
  if (actualCrc !== (expectedCrc >>> 0)) {
    return {
      ok: false,
      plain: null,
      reason: `CRC-32 mismatch (stored ${hex32(expectedCrc)}, actual ${hex32(actualCrc)})`,
    };
  }
  if (plain.length !== expectedUsize) {
    return {
      ok: false,
      plain: null,
      reason: `uncompressed size mismatch (stored ${expectedUsize}, actual ${plain.length})`,
    };
  }
  return { ok: true, plain: capturePlain ? plain : null, reason: '' };
}

function walkLocalEntries(
  raw: Uint8Array,
  zipAt: number,
  unrepaired: string[]
): { entries: VerifiedEntry[]; lost: number } {
  const entries: VerifiedEntry[] = [];
  let lost = 0;
  const len = raw.length;
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  let pos = zipAt;

  while (pos + 4 <= len) {
    const sig = view.getUint32(pos, true);
    if (sig === ZIP_CENTRAL_SIG || sig === ZIP_END_SIG || sig === ZIP64_EOCD_SIG) {
      break;
    }
    if (sig !== ZIP_LOCAL_SIG) {
      if (entries.length > 0) {
        unrepaired.push(
          `unexpected bytes after last intact archive entry at offset 0x${pos.toString(16).toUpperCase()}`
        );
      }
      break;
    }
    if (pos + 30 > len) {
      unrepaired.push(`truncated ZIP local header at offset 0x${pos.toString(16).toUpperCase()}`);
      lost++;
      break;
    }
    const flag = view.getUint16(pos + 6, true);
    const method = view.getUint16(pos + 8, true);
    const crc = view.getUint32(pos + 14, true);
    let csize = view.getUint32(pos + 18, true);
    let usize = view.getUint32(pos + 22, true);
    const nlen = view.getUint16(pos + 26, true);
    const xlen = view.getUint16(pos + 28, true);

    if (pos + 30 + nlen + xlen > len) {
      unrepaired.push(
        `truncated ZIP entry header metadata at offset 0x${pos.toString(16).toUpperCase()}`
      );
      lost++;
      break;
    }
    const nameBytes = raw.subarray(pos + 30, pos + 30 + nlen);
    const u8Name = decodeZipName(nameBytes, flag);
    ({ csize, usize } = parseLocalZip64Extra(raw, view, pos + 30 + nlen, xlen, csize, usize));
    const payloadOff = pos + 30 + nlen + xlen;

    if ((flag & 0x0008) !== 0 && csize === 0 && usize === 0) {
      unrepaired.push(
        `archive entry '${u8Name}' uses a trailing data descriptor without local sizes`
      );
      lost++;
      break;
    }
    if (payloadOff + csize > len) {
      unrepaired.push(
        `archive entry '${u8Name}' is cut short (${len - payloadOff} of ${csize} compressed bytes)`
      );
      lost++;
      break;
    }
    const compressed = raw.subarray(payloadOff, payloadOff + csize);
    const check = verifyStream(compressed, method, usize, crc, u8Name === 'model.dat');
    if (!check.ok) {
      unrepaired.push(`archive entry '${u8Name}' could not be recovered: ${check.reason}`);
      lost++;
      pos = payloadOff + csize;
      continue;
    }
    entries.push({
      nameBytes,
      u8Name,
      flag: flag & ~0x0008,
      method,
      crc: crc >>> 0,
      csize,
      usize,
      internalAttr: flag !== 0 && u8Name.endsWith('.xml') ? 1 : 0,
      compressed,
      plain: check.plain,
    });
    pos = payloadOff + csize;
  }
  return { entries, lost };
}

function loadArchive(
  raw: Uint8Array,
  zipAt: number,
  unrepaired: string[]
): { entries: VerifiedEntry[]; lost: number; dirRebuilt: boolean } {
  const len = raw.length;
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);

  // First try reading via the Central Directory.
  let cdOk = false;
  let cdEntries: VerifiedEntry[] = [];
  let cdLost = 0;

  if (len >= zipAt + 22) {
    const minEocd = Math.max(zipAt, len - 22 - 65535);
    let eocdPos = -1;
    for (let p = len - 22; p >= minEocd; p--) {
      if (view.getUint32(p, true) === ZIP_END_SIG) {
        const clen = view.getUint16(p + 20, true);
        if (p + 22 + clen === len) {
          eocdPos = p;
          break;
        }
      }
    }
    if (eocdPos >= 0) {
      let entryCount = view.getUint16(eocdPos + 10, true);
      let cdSize = view.getUint32(eocdPos + 12, true);
      let cdOffRel = view.getUint32(eocdPos + 16, true);
      if (
        (entryCount === 0xffff || cdSize === 0xffffffff || cdOffRel === 0xffffffff) &&
        eocdPos >= zipAt + 20 &&
        view.getUint32(eocdPos - 20, true) === ZIP64_LOCATOR_SIG
      ) {
        const e64Rel = Number(view.getBigUint64(eocdPos - 12, true));
        let e64Pos = zipAt + e64Rel;
        if (e64Pos + 56 > len || view.getUint32(e64Pos, true) !== ZIP64_EOCD_SIG) {
          e64Pos = e64Rel;
        }
        if (e64Pos + 56 <= len && view.getUint32(e64Pos, true) === ZIP64_EOCD_SIG) {
          entryCount = Number(view.getBigUint64(e64Pos + 32, true));
          cdSize = Number(view.getBigUint64(e64Pos + 40, true));
          cdOffRel = Number(view.getBigUint64(e64Pos + 48, true));
        }
      }

      let cdPos = zipAt + cdOffRel;
      if (cdPos + cdSize > len || (entryCount > 0 && view.getUint32(cdPos, true) !== ZIP_CENTRAL_SIG)) {
        cdPos = cdOffRel;
      }

      if (
        cdPos >= zipAt &&
        cdPos + cdSize <= len &&
        (entryCount === 0 || view.getUint32(cdPos, true) === ZIP_CENTRAL_SIG)
      ) {
        let pos = cdPos;
        const cdEnd = cdPos + cdSize;
        let hadErr = false;
        const tempUnrep: string[] = [];
        const tempEntries: VerifiedEntry[] = [];
        let tempLost = 0;

        for (let i = 0; i < entryCount; i++) {
          if (pos + 46 > cdEnd || view.getUint32(pos, true) !== ZIP_CENTRAL_SIG) {
            hadErr = true;
            break;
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
            hadErr = true;
            break;
          }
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
            hadErr = true;
            break;
          }
          const lFlag = view.getUint16(lpos + 6, true);
          const lNlen = view.getUint16(lpos + 26, true);
          const lXlen = view.getUint16(lpos + 28, true);
          const payloadOff = lpos + 30 + lNlen + lXlen;
          if (payloadOff + csize > len) {
            hadErr = true;
            break;
          }
          const nameBytes = raw.subarray(lpos + 30, lpos + 30 + lNlen);
          const u8Name = decodeZipName(nameBytes, lFlag);
          const compressed = raw.subarray(payloadOff, payloadOff + csize);
          const check = verifyStream(compressed, method, usize, crc, u8Name === 'model.dat');
          if (!check.ok) {
            tempUnrep.push(`archive entry '${u8Name}' is damaged: ${check.reason}`);
            tempLost++;
          } else {
            tempEntries.push({
              nameBytes,
              u8Name,
              flag: flag & ~0x0008,
              method,
              crc: crc >>> 0,
              csize,
              usize,
              internalAttr,
              compressed,
              plain: check.plain,
            });
          }
          pos += 46 + nlen + xlen + clen;
        }

        if (!hadErr) {
          cdOk = true;
          cdEntries = tempEntries;
          cdLost = tempLost;
          unrepaired.push(...tempUnrep);
        }
      }
    }
  }

  if (cdOk) {
    return { entries: cdEntries, lost: cdLost, dirRebuilt: false };
  }

  // Fallback: rebuild archive directory from intact local headers.
  const walked = walkLocalEntries(raw, zipAt, unrepaired);
  return { entries: walked.entries, lost: walked.lost, dirRebuilt: true };
}

function readLeBigInt(buf: Uint8Array, offset: number, length: number): bigint {
  let acc = 0n;
  for (let i = length - 1; i >= 0; i--) {
    acc = (acc << 8n) | BigInt(buf[offset + i]);
  }
  return acc;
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

function scanRefs(buf: Uint8Array, kind: 'def' | 'mat'): Set<bigint> {
  const out = new Set<bigint>();
  const n = buf.length;
  for (let i = 0; i + 6 <= n; i++) {
    const b0 = buf[i];
    const b1 = buf[i + 1];
    const match =
      kind === 'def'
        ? b0 === 0x67 && b1 === 0x19
        : (b0 === 0xd1 && b1 === 0x07) || (b0 === 0xaf && b1 === 0x0d);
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

function checkDefinitionInnerRecords(
  md: Uint8Array,
  view: DataView,
  defPos: number,
  defSize: number
): string | null {
  let pos = defPos + 6;
  const end = defPos + 6 + defSize;
  while (pos + 6 <= end) {
    const ctag = view.getUint16(pos, true);
    const csz = view.getUint32(pos + 2, true);
    if (pos + 6 + csz > end) {
      return (
        `inner record ${ctag.toString(16).padStart(4, '0')} inside definition at offset ` +
        `0x${defPos.toString(16).toUpperCase()} declares ${csz} bytes but only ` +
        `${end - pos - 6} remain (not repaired)`
      );
    }
    pos += 6 + csz;
  }
  return null;
}

interface ParsedContainerHead {
  storedSize: number;
  bodyPos: number;
  hasSizeWord: boolean;
}

/**
 * Parse a container header and optional `0063` high-size record.
 * SketchUp 2021.0 and 2021.1 omit the 10-byte `0063` record on
 * `F401`, `F901`, `7017`, and `7117`.
 */
function parseContainerHead(
  view: DataView,
  total: number,
  pos: number,
  expectedTag: number
): ParsedContainerHead | null {
  if (pos + 6 > total) return null;
  const tag = view.getUint16(pos, true);
  if (tag !== expectedTag) return null;
  const low = view.getUint32(pos + 2, true);
  if (pos + 16 <= total) {
    const htag = view.getUint16(pos + 6, true);
    const hsize = view.getUint32(pos + 8, true);
    if (htag === T_SIZE_HIGH && hsize === 4) {
      const high = view.getUint32(pos + 12, true);
      return { storedSize: high * WRAP_4GIB + low, bodyPos: pos + 16, hasSizeWord: true };
    }
  }
  return { storedSize: low, bodyPos: pos + 6, hasSizeWord: false };
}

function repairModelDatContainers(
  md: Uint8Array,
  fixes: string[],
  unrepaired: string[]
): { data: Uint8Array; modified: boolean } {
  const total = md.length;
  if (total < 6) {
    unrepaired.push('model.dat is too short to hold an F401 header');
    return { data: md, modified: false };
  }
  const view = new DataView(md.buffer, md.byteOffset, md.byteLength);
  const f4 = parseContainerHead(view, total, 0, T_F401);
  if (f4 === null) {
    unrepaired.push('model.dat does not begin with an F401 container header');
    return { data: md, modified: false };
  }

  let pos = f4.bodyPos;
  let f9Info: {
    f9Pos: number;
    f9Has63: boolean;
    p70: number;
    w70Has63: boolean;
    p71: number;
    l71Has63: boolean;
    defsEnd: number;
    storedF9: number;
    stored70: number;
    stored71: number;
  } | null = null;
  const innerIssues: string[] = [];

  while (pos < total) {
    if (pos + 6 > total) {
      unrepaired.push(
        `model.dat has ${total - pos} trailing bytes at offset 0x${pos.toString(16).toUpperCase()} (container sizes not guessed)`
      );
      return { data: md, modified: false };
    }
    const tag = view.getUint16(pos, true);
    const low = view.getUint32(pos + 2, true);
    if (tag === T_F901) {
      if (f9Info !== null) {
        unrepaired.push('model.dat contains multiple F901 sections (not repaired)');
        return { data: md, modified: false };
      }
      if (pos + 18 > total) {
        unrepaired.push(`F901 section at offset 0x${pos.toString(16).toUpperCase()} is truncated`);
        return { data: md, modified: false };
      }
      const f9 = parseContainerHead(view, total, pos, T_F901);
      const c70 = f9 !== null ? parseContainerHead(view, total, f9.bodyPos, T_7017) : null;
      const c71 = c70 !== null ? parseContainerHead(view, total, c70.bodyPos, T_7117) : null;
      if (f9 === null || c70 === null || c71 === null) {
        unrepaired.push(
          `F901 at offset 0x${pos.toString(16).toUpperCase()} does not follow F901 > 7017 > 7117 layout`
        );
        return { data: md, modified: false };
      }

      let dpos = c71.bodyPos;
      while (dpos + 6 <= total) {
        const dtag = view.getUint16(dpos, true);
        const dsz = view.getUint32(dpos + 2, true);
        if (dtag !== T_7C15) break;
        if (dpos + 6 + dsz > total) {
          unrepaired.push(
            `definition 7C15 at offset 0x${dpos.toString(16).toUpperCase()} declares ${dsz} bytes ` +
              `exceeding model.dat end (${total - dpos - 6} remaining)`
          );
          return { data: md, modified: false };
        }
        const innerErr = checkDefinitionInnerRecords(md, view, dpos, dsz);
        if (innerErr !== null) innerIssues.push(innerErr);
        dpos += 6 + dsz;
      }
      f9Info = {
        f9Pos: pos,
        f9Has63: f9.hasSizeWord,
        p70: f9.bodyPos,
        w70Has63: c70.hasSizeWord,
        p71: c70.bodyPos,
        l71Has63: c71.hasSizeWord,
        defsEnd: dpos,
        storedF9: f9.storedSize,
        stored70: c70.storedSize,
        stored71: c71.storedSize,
      };
      pos = dpos;
      continue;
    }

    if (pos + 6 + low > total) {
      unrepaired.push(
        `top-level record ${tag.toString(16).padStart(4, '0')} at offset ` +
          `0x${pos.toString(16).toUpperCase()} declares ${low} bytes ` +
          `exceeding model.dat end (${total - pos - 6} remaining)`
      );
      return { data: md, modified: false };
    }
    pos += 6 + low;
  }

  if (innerIssues.length > 0) {
    unrepaired.push(...innerIssues);
  }

  const out = md.slice();
  const ov = new DataView(out.buffer, out.byteOffset, out.byteLength);
  let modified = false;

  const fixContainer = (
    name: string,
    cpos: number,
    has63: boolean,
    stored: number,
    trueSize: number
  ): void => {
    if (stored === trueSize) return;
    if (!has63 && trueSize >= WRAP_4GIB) {
      unrepaired.push(
        `${name} container at 0x${cpos.toString(16).toUpperCase()} requires ${trueSize} bytes ` +
          '(>= 4 GiB) but has no 0063 high-size word (not repaired)'
      );
      return;
    }
    ov.setUint32(cpos + 2, trueSize >>> 0, true);
    if (has63) {
      const oldHigh = Math.floor(stored / WRAP_4GIB);
      const newHigh = Math.floor(trueSize / WRAP_4GIB);
      ov.setUint32(cpos + 12, newHigh >>> 0, true);
      fixes.push(
        `recomputed ${name} container size at 0x${cpos.toString(16).toUpperCase()}: ` +
          `${stored} -> ${trueSize} bytes (0063: ${oldHigh} -> ${newHigh})`
      );
    } else {
      fixes.push(
        `recomputed ${name} container size at 0x${cpos.toString(16).toUpperCase()}: ` +
          `${stored} -> ${trueSize} bytes`
      );
    }
    modified = true;
  };

  fixContainer('F401', 0, f4.hasSizeWord, f4.storedSize, total - 6);
  if (f9Info !== null) {
    fixContainer(
      'F901',
      f9Info.f9Pos,
      f9Info.f9Has63,
      f9Info.storedF9,
      f9Info.defsEnd - f9Info.f9Pos - 6
    );
    fixContainer(
      '7017',
      f9Info.p70,
      f9Info.w70Has63,
      f9Info.stored70,
      f9Info.defsEnd - f9Info.p70 - 6
    );
    fixContainer(
      '7117',
      f9Info.p71,
      f9Info.l71Has63,
      f9Info.stored71,
      f9Info.defsEnd - f9Info.p71 - 6
    );
  }

  return { data: modified ? out : md, modified };
}

function checkUnrepairedReferences(
  md: Uint8Array,
  byName: Map<string, VerifiedEntry>,
  unrepaired: string[]
): void {
  const total = md.length;
  const view = new DataView(md.buffer, md.byteOffset, md.byteLength);
  const f4 = parseContainerHead(view, total, 0, T_F401);
  if (f4 === null) return;

  let pos = f4.bodyPos;
  const defIds = new Set<bigint>();
  const matIds = new Set<bigint>();
  const defRefs = new Set<bigint>();
  const matRefs = new Set<bigint>();
  const missingMatXml: string[] = [];

  while (pos + 6 <= total) {
    const tag = view.getUint16(pos, true);
    const sz = view.getUint32(pos + 2, true);
    if (tag === T_F901) {
      const f9 = parseContainerHead(view, total, pos, T_F901);
      const c70 = f9 !== null ? parseContainerHead(view, total, f9.bodyPos, T_7017) : null;
      const c71 = c70 !== null ? parseContainerHead(view, total, c70.bodyPos, T_7117) : null;
      if (c71 === null) return;
      let dpos = c71.bodyPos;
      while (dpos + 6 <= total) {
        const dt = view.getUint16(dpos, true);
        const ds = view.getUint32(dpos + 2, true);
        if (dt !== T_7C15 || dpos + 6 + ds > total) break;
        const rec = md.subarray(dpos, dpos + 6 + ds);
        const did = entityIdFromTlvSpan(rec, 0, rec.length);
        if (did !== null) defIds.add(did);
        for (const id of scanRefs(rec, 'def')) defRefs.add(id);
        for (const id of scanRefs(rec, 'mat')) matRefs.add(id);
        dpos += 6 + ds;
      }
      pos = dpos;
      continue;
    }
    if (pos + 6 + sz > total) return;
    const payload = md.subarray(pos + 6, pos + 6 + sz);
    if (tag === T_F701) {
      const top = parseChildren(payload);
      if (top && top.length === 1 && top[0].tag === T_D430) {
        for (const { tag: mt, body: mb } of parseChildren(top[0].body) ?? []) {
          if (mt !== T_D530) continue;
          for (const { tag: mtag, body: rec } of parseChildren(mb) ?? []) {
            if (mtag !== T_C832) continue;
            const packed = new Uint8Array(6 + rec.length);
            const pv = new DataView(packed.buffer);
            pv.setUint16(0, T_C832, true);
            pv.setUint32(2, rec.length >>> 0, true);
            packed.set(rec, 6);
            const mid = entityIdFromTlvSpan(packed, 0, packed.length);
            if (mid !== null) matIds.add(mid);
            for (const f of parseChildren(rec) ?? []) {
              if (f.tag === T_CC32) {
                const folder = UTF8_DECODER_LOOSE.decode(f.body);
                if (folder && !byName.has(`materials/${folder}/material.xml`)) {
                  missingMatXml.push(folder);
                }
              }
            }
          }
        }
      }
    } else if (tag !== 0x01f8 && tag !== 0x0206) {
      for (const id of scanRefs(payload, 'def')) defRefs.add(id);
      for (const id of scanRefs(payload, 'mat')) matRefs.add(id);
    }
    pos += 6 + sz;
  }

  const missingDefs = Array.from(defRefs)
    .filter((id) => id !== 0n && !defIds.has(id))
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  if (missingDefs.length > 0) {
    const sample = missingDefs.slice(0, 5).map(String).join(', ');
    const suffix = missingDefs.length > 5 ? ` (+${missingDefs.length - 5} more)` : '';
    unrepaired.push(
      `dangling definition reference(s) in model.dat: id ${sample}${suffix} (not yet repaired)`
    );
  }
  const missingMats = Array.from(matRefs)
    .filter((id) => id !== 0n && !matIds.has(id))
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  if (missingMats.length > 0) {
    const sample = missingMats.slice(0, 5).map(String).join(', ');
    const suffix = missingMats.length > 5 ? ` (+${missingMats.length - 5} more)` : '';
    unrepaired.push(
      `dangling material reference(s) in model.dat: id ${sample}${suffix} (not yet repaired)`
    );
  }
  if (missingMatXml.length > 0) {
    const sample = missingMatXml
      .slice(0, 5)
      .map((f) => `'${f}'`)
      .join(', ');
    const suffix = missingMatXml.length > 5 ? ` (+${missingMatXml.length - 5} more)` : '';
    unrepaired.push(
      `missing material.xml archive ${missingMatXml.length === 1 ? 'entry' : 'entries'} for ${sample}${suffix} (not yet repaired)`
    );
  }
}

function buildRepairedArchive(
  header: Uint8Array,
  entries: readonly VerifiedEntry[],
  newModelDat: Uint8Array | null
): Uint8Array {
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  const crcs: number[] = [];
  let offset = 0;

  for (const entry of entries) {
    let flag = entry.flag;
    let method = entry.method;
    let crc = entry.crc >>> 0;
    let csize = entry.csize;
    let usize = entry.usize;
    let payload = entry.compressed;

    if (entry.u8Name === 'model.dat' && newModelDat !== null) {
      flag = 0;
      method = 8;
      payload = deflateSync(newModelDat, { level: 6 });
      crc = crc32Bytes(newModelDat);
      csize = payload.length;
      usize = newModelDat.length;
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

    crcs.push(crc);
    offset += 30 + entry.nameBytes.length + ZIP64_EXTRA.length + payload.length;
  }

  const centralBytes = concatBytes(centralParts);
  const endHeader = new Uint8Array(22);
  const ev = new DataView(endHeader.buffer);
  ev.setUint32(0, ZIP_END_SIG, true);
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, crcs.length, true);
  ev.setUint16(10, crcs.length, true);
  ev.setUint32(12, centralBytes.length >>> 0, true);
  ev.setUint32(16, offset >>> 0, true);
  ev.setUint16(20, 0, true);

  const patchedHeader = header.slice();
  try {
    const woff = headerWordOffset(patchedHeader);
    new DataView(patchedHeader.buffer, patchedHeader.byteOffset, patchedHeader.byteLength).setUint32(
      woff,
      vffIntegrityWordFromCrcs(crcs),
      true
    );
  } catch {
    // Header without integrity word slot: leave untouched.
  }

  return concatBytes([patchedHeader, ...localParts, centralBytes, endHeader]);
}

/**
 * Inspect and repair a damaged SketchUp 2021+ (VFF) `.skp` buffer without
 * modifying the input buffer.
 *
 * Works in both browsers and Node.js.
 */
export function repair(input: BinaryInput, options: RepairOptions = {}): RepairResult {
  const raw = toUint8ArrayView(input);
  const dryRun = Boolean(options.dryRun);
  const head = raw.subarray(0, Math.min(raw.length, 4096));
  const zipAt = findSubarray(head, ZIP_LOCAL);
  if (zipAt < 0 || findSubarray(head, VFF_TRAILER_PREFIX) < 0) {
    throw new Error('input is not a SketchUp 2021+ file; repair does not support older files yet');
  }
  const header = raw.subarray(0, zipAt);

  const fixes: string[] = [];
  const unrepaired: string[] = [];
  const notes: string[] = [];

  const { entries, lost, dirRebuilt } = loadArchive(raw, zipAt, unrepaired);
  const byName = new Map<string, VerifiedEntry>();
  for (const e of entries) byName.set(e.u8Name, e);

  const modelEntry = byName.get('model.dat');
  const hasModel = modelEntry !== undefined && modelEntry.plain !== null;
  const hasMeta = byName.has('meta/meta.dat');
  if (!hasModel) {
    unrepaired.push("essential entry 'model.dat' is missing or unreadable");
  }
  if (!hasMeta) {
    unrepaired.push("essential entry 'meta/meta.dat' is missing or unreadable");
  }

  const canWrite = hasModel && hasMeta;
  if (canWrite && dirRebuilt) {
    fixes.push(`rebuilt missing or damaged ZIP archive directory (${entries.length} intact entries)`);
  } else if (canWrite && lost > 0) {
    fixes.push(
      `omitted ${lost} damaged non-essential archive ${lost === 1 ? 'entry' : 'entries'} and rebuilt archive directory`
    );
  }

  if (canWrite) {
    let hasStyle = false;
    for (const name of byName.keys()) {
      if (name.startsWith('styles/') && name.endsWith('/style.xml')) {
        hasStyle = true;
        break;
      }
    }
    if (!hasStyle) {
      unrepaired.push('styles are missing from the archive (style synthesis not yet supported)');
    }
  }

  let newModelDat: Uint8Array | null = null;
  if (hasModel && modelEntry && modelEntry.plain) {
    const unrepBeforeMd = unrepaired.length;
    const repaired = repairModelDatContainers(modelEntry.plain, fixes, unrepaired);
    if (repaired.modified) {
      newModelDat = repaired.data;
    }
    if (unrepaired.length === unrepBeforeMd) {
      checkUnrepairedReferences(repaired.data, byName, unrepaired);
    }
  }

  if (canWrite) {
    try {
      const woff = headerWordOffset(header);
      const storedWord = new DataView(header.buffer, header.byteOffset, header.byteLength).getUint32(
        woff,
        true
      );
      const origCrcs = entries.map((e) => e.crc >>> 0);
      const expectedOrig = vffIntegrityWordFromCrcs(origCrcs);
      const finalCrcs = entries.map((e) =>
        e.u8Name === 'model.dat' && newModelDat !== null ? crc32Bytes(newModelDat) : e.crc >>> 0
      );
      const expectedFinal = vffIntegrityWordFromCrcs(finalCrcs);
      if (storedWord !== expectedOrig) {
        fixes.push(
          `recomputed VFF header integrity word (${hex32(storedWord)} -> ${hex32(expectedFinal)})`
        );
      } else if (expectedFinal !== storedWord) {
        notes.push(
          `updated VFF header integrity word (${hex32(storedWord)} -> ${hex32(expectedFinal)})`
        );
      }
    } catch {
      unrepaired.push('VFF file header has no integrity word slot');
    }
  }

  const shouldWrite = !dryRun && canWrite && (fixes.length > 0 || unrepaired.length === 0);
  const result: RepairResult = {
    data: null,
    written: false,
    repaired: fixes.length > 0,
    inputBytes: raw.length,
    outputBytes: null,
    entriesRecovered: entries.length,
    entriesLost: lost,
    fixes,
    unrepaired,
    notes,
  };

  if (!shouldWrite) {
    if (!dryRun && !canWrite) {
      notes.push('output file was not written because essential entries could not be recovered');
    } else if (!dryRun && unrepaired.length > 0) {
      notes.push('output file was not written because the detected damage cannot be repaired yet');
    }
    return result;
  }

  const outBytes = buildRepairedArchive(header, entries, newModelDat);
  result.data = outBytes;
  result.written = true;
  result.outputBytes = outBytes.length;
  return result;
}

/** Format a `RepairResult` or `RepairFileResult` as plain ASCII text (matching Python's CLI). */
export function formatRepairResult(
  result: Omit<RepairResult, 'data'>,
  labels: { inputPath?: string; outputPath?: string | null } = {}
): string {
  const fmt = (n: number | null) => (n === null ? '-' : formatBytes(n));
  const inputLabel = labels.inputPath ?? '<buffer>';
  const outputLabel = labels.outputPath ?? '<buffer>';
  const lines = [
    `Input:        ${inputLabel} (${fmt(result.inputBytes)})`,
    `Entries:      ${result.entriesRecovered.toLocaleString('en-US')} recovered, ${result.entriesLost.toLocaleString('en-US')} lost`,
    `Repaired:     ${result.repaired ? 'yes' : 'no'} (${result.fixes.length.toLocaleString('en-US')} fix(es))`,
  ];
  for (const f of result.fixes) {
    lines.push(`  + ${f}`);
  }
  if (result.unrepaired.length > 0) {
    lines.push(`Unrepaired:   ${result.unrepaired.length.toLocaleString('en-US')} issue(s)`);
    for (const u of result.unrepaired) {
      lines.push(`  ! ${u}`);
    }
  }
  if (result.written) {
    lines.push(`Output:       ${outputLabel} (${fmt(result.outputBytes)})`);
  } else if (labels.outputPath === null || labels.outputPath === undefined) {
    lines.push('Output:       not written (dry run)');
  } else {
    lines.push('Output:       not written');
  }
  for (const n of result.notes) {
    lines.push(`Note:         ${n}`);
  }
  return lines.join('\n');
}

/**
 * Node.js file-to-file helper matching Python's `openskp.repair(src, dst, dry_run=...)`.
 * Never modifies `srcPath`, refuses to overwrite `srcPath`, and writes atomically.
 */
export function repairFile(
  srcPath: string,
  dstPath: string | null = null,
  options: RepairOptions = {}
): RepairFileResult {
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
        // ignore
      }
    }
    if (same) {
      throw new Error(`Refusing to overwrite input file: ${dstPath} is the input ${srcPath}`);
    }
  }

  const raw = new Uint8Array(fs.readFileSync(srcPath));
  const res = repair(raw, { dryRun });
  if (!dryRun && dstPath !== null && res.written && res.data !== null) {
    const dir = path.dirname(dstPath);
    if (dir && !fs.existsSync(dir)) {
      fs.mkdirSync(dir, { recursive: true });
    }
    const tmpPath = `${dstPath}.repair-tmp`;
    try {
      fs.writeFileSync(tmpPath, res.data);
      fs.renameSync(tmpPath, dstPath);
    } catch (err) {
      try {
        if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
      } catch {
        // ignore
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
