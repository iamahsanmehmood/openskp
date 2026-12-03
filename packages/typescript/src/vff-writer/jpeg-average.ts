/**
 * Pure-TypeScript PNG and 8-bit JPEG average RGB decoder for VFF textured materials.
 *
 * Mirrors `openskp.create_vff._average_color`:
 * - Decodes PNGs via `decodePngRgba` (with high-byte `v >> 8` handling for
 *   16-bit greyscale PNGs matching `_average_pil_grey16_rgba`).
 * - Decodes 8-bit baseline (`SOF0`), extended (`SOF1`), and progressive (`SOF2`)
 *   JPEGs using libjpeg's integer ISLOW 2D IDCT, triangle chroma upsampling, and
 *   fixed-point YCbCr->RGB conversion.
 * - Enforces `MAX_DECODE_TEXTURE_PIXELS` (`178,956,970` pixels) before buffer
 *   allocation and falls back to `[128, 128, 128]` on unsupported/corrupt images.
 */
import { unzlibSync } from 'fflate';
import { MAX_DECODE_TEXTURE_PIXELS, decodePngRgba } from '../glb-textures';

const MAX_PIXELS_BIG = BigInt(MAX_DECODE_TEXTURE_PIXELS);

function readU32BE(buf: Uint8Array, off: number): number {
  return (((buf[off] << 24) | (buf[off + 1] << 16) | (buf[off + 2] << 8) | buf[off + 3]) >>> 0);
}

function paeth(a: number, b: number, c: number): number {
  const p = a + b - c;
  const pa = Math.abs(p - a);
  const pb = Math.abs(p - b);
  const pc = Math.abs(p - c);
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}

/**
 * Match `_average_pil_grey16_rgba` for 16-bit non-interlaced greyscale PNGs (`v >> 8`).
 */
function tryPngGrey16AverageRgb(data: Uint8Array): [number, number, number] | null {
  if (data.length < 33) return null;
  if (readU32BE(data, 8) !== 13 || readU32BE(data, 12) !== 0x49484452) return null;
  const width = readU32BE(data, 16);
  const height = readU32BE(data, 20);
  const bitDepth = data[24];
  const colorType = data[25];
  const comp = data[26];
  const filt = data[27];
  const interlace = data[28];
  if (colorType !== 0 || bitDepth !== 16 || comp !== 0 || filt !== 0 || interlace !== 0) {
    return null;
  }
  if (width <= 0 || height <= 0 || BigInt(width) * BigInt(height) > MAX_PIXELS_BIG) {
    return [128, 128, 128];
  }
  const idatParts: Uint8Array[] = [];
  let totalIdat = 0;
  let pos = 8;
  while (pos + 8 <= data.length) {
    const len = readU32BE(data, pos);
    const type = readU32BE(data, pos + 4);
    if (len > data.length - pos - 12) return null;
    if (type === 0x49444154 && len > 0) {
      idatParts.push(data.subarray(pos + 8, pos + 8 + len));
      totalIdat += len;
    } else if (type === 0x49454e44) {
      break;
    }
    pos += 12 + len;
  }
  if (totalIdat === 0) return null;
  const idat = new Uint8Array(totalIdat);
  let off = 0;
  for (const part of idatParts) {
    idat.set(part, off);
    off += part.length;
  }
  const rowBytes = width * 2;
  const expected = height * (1 + rowBytes);
  const inflated = unzlibSync(idat, { out: new Uint8Array(expected) });
  if (inflated.length < expected) return null;

  let prevRow = new Uint8Array(rowBytes);
  let currRow = new Uint8Array(rowBytes);
  let cursor = 0;
  let sumG = 0;
  for (let y = 0; y < height; y++) {
    const filter = inflated[cursor++];
    const src = cursor;
    cursor += rowBytes;
    if (filter === 0) {
      currRow.set(inflated.subarray(src, src + rowBytes));
    } else if (filter === 1) {
      for (let i = 0; i < rowBytes; i++) {
        currRow[i] = (inflated[src + i] + (i >= 2 ? currRow[i - 2] : 0)) & 0xff;
      }
    } else if (filter === 2) {
      for (let i = 0; i < rowBytes; i++) {
        currRow[i] = (inflated[src + i] + prevRow[i]) & 0xff;
      }
    } else if (filter === 3) {
      for (let i = 0; i < rowBytes; i++) {
        const left = i >= 2 ? currRow[i - 2] : 0;
        currRow[i] = (inflated[src + i] + ((left + prevRow[i]) >>> 1)) & 0xff;
      }
    } else if (filter === 4) {
      for (let i = 0; i < rowBytes; i++) {
        const left = i >= 2 ? currRow[i - 2] : 0;
        const upLeft = i >= 2 ? prevRow[i - 2] : 0;
        currRow[i] = (inflated[src + i] + paeth(left, prevRow[i], upLeft)) & 0xff;
      }
    } else {
      return null;
    }
    for (let x = 0; x < width; x++) {
      sumG += currRow[x * 2]; // high byte = value >> 8
    }
    const tmp = prevRow;
    prevRow = currRow;
    currRow = tmp;
  }
  const avg = Math.floor(sumG / (width * height));
  return [avg, avg, avg];
}

// -- Compact 8-bit Baseline/Extended/Progressive JPEG Average RGB Decoder --

const ZIGZAG = new Int32Array([
  0, 1, 8, 16, 9, 2, 3, 10,
  17, 24, 32, 25, 18, 11, 4, 5,
  12, 19, 26, 33, 40, 48, 41, 34,
  27, 20, 13, 6, 7, 14, 21, 28,
  35, 42, 49, 56, 57, 50, 43, 36,
  29, 22, 15, 23, 30, 37, 44, 51,
  58, 59, 52, 45, 38, 31, 39, 46,
  53, 60, 61, 54, 47, 55, 62, 63,
]);

interface HuffTable {
  maxCode: Int32Array;
  valOffset: Int32Array;
  vals: Uint8Array;
}

interface JpegComponent {
  id: number;
  h: number;
  v: number;
  qId: number;
  blocksX: number;
  blocksY: number;
  coeffs: Int32Array;
  pixels: Uint8Array;
  dcPred: number;
}

function buildHuffTable(counts: Uint8Array, vals: Uint8Array): HuffTable {
  const maxCode = new Int32Array(18).fill(-1);
  const valOffset = new Int32Array(18);
  let code = 0;
  let valIdx = 0;
  for (let len = 1; len <= 16; len++) {
    const cnt = counts[len - 1];
    if (cnt > 0) {
      valOffset[len] = valIdx - code;
      valIdx += cnt;
      code += cnt;
      maxCode[len] = code - 1;
    }
    code <<= 1;
  }
  return { maxCode, valOffset, vals };
}

/** libjpeg `jpeg_idct_islow` exact 13-bit fixed-point 8x8 IDCT. */
function idctIslow(coeffs: Int32Array, coeffBase: number, qt: Int32Array, out: Uint8Array, outStride: number, outOffset: number): void {
  const ws = new Int32Array(64);
  for (let col = 0; col < 8; col++) {
    const c0 = coeffs[coeffBase + col] * qt[col];
    const c1 = coeffs[coeffBase + 8 + col] * qt[8 + col];
    const c2 = coeffs[coeffBase + 16 + col] * qt[16 + col];
    const c3 = coeffs[coeffBase + 24 + col] * qt[24 + col];
    const c4 = coeffs[coeffBase + 32 + col] * qt[32 + col];
    const c5 = coeffs[coeffBase + 40 + col] * qt[40 + col];
    const c6 = coeffs[coeffBase + 48 + col] * qt[48 + col];
    const c7 = coeffs[coeffBase + 56 + col] * qt[56 + col];

    if ((c1 | c2 | c3 | c4 | c5 | c6 | c7) === 0) {
      const dc = c0 << 2;
      ws[col] = dc;
      ws[8 + col] = dc;
      ws[16 + col] = dc;
      ws[24 + col] = dc;
      ws[32 + col] = dc;
      ws[40 + col] = dc;
      ws[48 + col] = dc;
      ws[56 + col] = dc;
      continue;
    }

    let z1 = (c2 + c6) * 4433;
    let tmp2 = z1 + c6 * -15137;
    let tmp3 = z1 + c2 * 6270;
    let tmp0 = (c0 + c4) << 13;
    let tmp1 = (c0 - c4) << 13;

    const tmp10 = tmp0 + tmp3;
    const tmp13 = tmp0 - tmp3;
    const tmp11 = tmp1 + tmp2;
    const tmp12 = tmp1 - tmp2;

    tmp0 = c7;
    tmp1 = c5;
    tmp2 = c3;
    tmp3 = c1;

    z1 = tmp0 + tmp3;
    let z2 = tmp1 + tmp2;
    let z3 = tmp0 + tmp2;
    let z4 = tmp1 + tmp3;
    const z5 = (z3 + z4) * 9633;

    tmp0 = tmp0 * 2446;
    tmp1 = tmp1 * 16819;
    tmp2 = tmp2 * 25172;
    tmp3 = tmp3 * 12299;
    z1 = z1 * -7373;
    z2 = z2 * -20995;
    z3 = z3 * -16069 + z5;
    z4 = z4 * -3196 + z5;

    tmp0 += z1 + z3;
    tmp1 += z2 + z4;
    tmp2 += z2 + z3;
    tmp3 += z1 + z4;

    ws[col] = (tmp10 + tmp3 + 1024) >> 11;
    ws[56 + col] = (tmp10 - tmp3 + 1024) >> 11;
    ws[8 + col] = (tmp11 + tmp2 + 1024) >> 11;
    ws[48 + col] = (tmp11 - tmp2 + 1024) >> 11;
    ws[16 + col] = (tmp12 + tmp1 + 1024) >> 11;
    ws[40 + col] = (tmp12 - tmp1 + 1024) >> 11;
    ws[24 + col] = (tmp13 + tmp0 + 1024) >> 11;
    ws[32 + col] = (tmp13 - tmp0 + 1024) >> 11;
  }

  for (let row = 0; row < 8; row++) {
    const r = row * 8;
    const w0 = ws[r];
    const w1 = ws[r + 1];
    const w2 = ws[r + 2];
    const w3 = ws[r + 3];
    const w4 = ws[r + 4];
    const w5 = ws[r + 5];
    const w6 = ws[r + 6];
    const w7 = ws[r + 7];
    const dst = outOffset + row * outStride;

    if ((w1 | w2 | w3 | w4 | w5 | w6 | w7) === 0) {
      let dc = ((w0 + 16) >> 5) + 128;
      if (dc < 0) dc = 0;
      else if (dc > 255) dc = 255;
      for (let k = 0; k < 8; k++) out[dst + k] = dc;
      continue;
    }

    let z1 = (w2 + w6) * 4433;
    let tmp2 = z1 + w6 * -15137;
    let tmp3 = z1 + w2 * 6270;
    let tmp0 = (w0 + w4) << 13;
    let tmp1 = (w0 - w4) << 13;

    const tmp10 = tmp0 + tmp3;
    const tmp13 = tmp0 - tmp3;
    const tmp11 = tmp1 + tmp2;
    const tmp12 = tmp1 - tmp2;

    let z3 = w7 + w3;
    let z4 = w5 + w1;
    const z5 = (z3 + z4) * 9633;
    z1 = (w7 + w1) * -7373;
    const z2 = (w5 + w3) * -20995;
    z3 = z3 * -16069 + z5;
    z4 = z4 * -3196 + z5;

    tmp0 = w7 * 2446 + z1 + z3;
    tmp1 = w5 * 16819 + z2 + z4;
    tmp2 = w3 * 25172 + z2 + z3;
    tmp3 = w1 * 12299 + z1 + z4;

    const vals = [
      tmp10 + tmp3,
      tmp11 + tmp2,
      tmp12 + tmp1,
      tmp13 + tmp0,
      tmp13 - tmp0,
      tmp12 - tmp1,
      tmp11 - tmp2,
      tmp10 - tmp3,
    ];
    for (let k = 0; k < 8; k++) {
      let sample = ((vals[k] + 131072) >> 18) + 128;
      if (sample < 0) sample = 0;
      else if (sample > 255) sample = 255;
      out[dst + k] = sample;
    }
  }
}

function clampCoord(v: number, max: number): number {
  return v < 0 ? 0 : v > max ? max : v;
}

function sampleComponent(comp: JpegComponent, x: number, y: number, maxH: number, maxV: number, imgW: number, imgH: number): number {
  const stride = comp.blocksX * 8;
  const cw = Math.ceil((imgW * comp.h) / maxH);
  const ch = Math.ceil((imgH * comp.v) / maxV);
  if (comp.h === maxH && comp.v === maxV) {
    return comp.pixels[y * stride + x];
  }
  if (comp.h * 2 === maxH && comp.v === maxV) {
    const cx = x >> 1;
    const near = comp.pixels[y * stride + clampCoord(cx, cw - 1)];
    const farIdx = (x & 1) === 0 ? cx - 1 : cx + 1;
    const far = comp.pixels[y * stride + clampCoord(farIdx, cw - 1)];
    return (3 * near + far + 2) >> 2;
  }
  if (comp.h * 2 === maxH && comp.v * 2 === maxV) {
    const cx = x >> 1;
    const cy = y >> 1;
    const fx = clampCoord((x & 1) === 0 ? cx - 1 : cx + 1, cw - 1);
    const fy = clampCoord((y & 1) === 0 ? cy - 1 : cy + 1, ch - 1);
    const nx = clampCoord(cx, cw - 1);
    const ny = clampCoord(cy, ch - 1);
    const p00 = comp.pixels[ny * stride + nx];
    const p10 = comp.pixels[ny * stride + fx];
    const p01 = comp.pixels[fy * stride + nx];
    const p11 = comp.pixels[fy * stride + fx];
    const bias = ((x ^ y) & 1) === 0 ? 8 : 7;
    return (9 * p00 + 3 * p10 + 3 * p01 + p11 + bias) >> 4;
  }
  const sx = clampCoord(Math.floor((x * comp.h) / maxH), cw - 1);
  const sy = clampCoord(Math.floor((y * comp.v) / maxV), ch - 1);
  return comp.pixels[sy * stride + sx];
}

function decodeJpegAverageRgb(data: Uint8Array): [number, number, number] {
  const n = data.length;
  if (n < 4 || data[0] !== 0xff || data[1] !== 0xd8) return [128, 128, 128];

  const qTables: Array<Int32Array | null> = [null, null, null, null];
  const dcTables: Array<HuffTable | null> = [null, null, null, null];
  const acTables: Array<HuffTable | null> = [null, null, null, null];
  let width = 0;
  let height = 0;
  let progressive = false;
  let restartInterval = 0;
  let adobeTransform: number | null = null;
  let hasJfif = false;
  const components: JpegComponent[] = [];
  let maxH = 1;
  let maxV = 1;
  let mcusX = 0;
  let mcusY = 0;

  let pos = 2;
  while (pos < n) {
    if (data[pos] !== 0xff) {
      pos++;
      continue;
    }
    while (pos < n && data[pos] === 0xff) pos++;
    if (pos >= n) break;
    const marker = data[pos++];
    if (marker === 0xd9) break;
    if (marker === 0x00 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) continue;
    if (pos + 2 > n) return [128, 128, 128];
    const segLen = (data[pos] << 8) | data[pos + 1];
    if (segLen < 2 || pos + segLen > n) return [128, 128, 128];
    const segStart = pos + 2;
    const segEnd = pos + segLen;

    if (marker === 0xe0 && segLen >= 7) {
      if (
        data[segStart] === 0x4a &&
        data[segStart + 1] === 0x46 &&
        data[segStart + 2] === 0x49 &&
        data[segStart + 3] === 0x46 &&
        data[segStart + 4] === 0x00
      ) {
        hasJfif = true;
      }
    } else if (marker === 0xee && segLen >= 14) {
      if (
        data[segStart] === 0x41 &&
        data[segStart + 1] === 0x64 &&
        data[segStart + 2] === 0x6f &&
        data[segStart + 3] === 0x62 &&
        data[segStart + 4] === 0x65
      ) {
        adobeTransform = data[segStart + 11];
      }
    } else if (marker === 0xdb) {
      let p = segStart;
      while (p < segEnd) {
        const info = data[p++];
        const prec = info >>> 4;
        const id = info & 0x0f;
        if (id > 3) return [128, 128, 128];
        const qt = new Int32Array(64);
        if (prec === 0) {
          if (p + 64 > segEnd) return [128, 128, 128];
          for (let k = 0; k < 64; k++) qt[ZIGZAG[k]] = data[p++];
        } else if (prec === 1) {
          if (p + 128 > segEnd) return [128, 128, 128];
          for (let k = 0; k < 64; k++) {
            qt[ZIGZAG[k]] = (data[p] << 8) | data[p + 1];
            p += 2;
          }
        } else {
          return [128, 128, 128];
        }
        qTables[id] = qt;
      }
    } else if (marker === 0xc4) {
      let p = segStart;
      while (p < segEnd) {
        if (p + 17 > segEnd) return [128, 128, 128];
        const info = data[p++];
        const cls = info >>> 4;
        const id = info & 0x0f;
        if ((cls !== 0 && cls !== 1) || id > 3) return [128, 128, 128];
        const counts = data.subarray(p, p + 16);
        p += 16;
        let total = 0;
        for (let i = 0; i < 16; i++) total += counts[i];
        if (p + total > segEnd) return [128, 128, 128];
        const vals = data.slice(p, p + total);
        p += total;
        const table = buildHuffTable(counts, vals);
        if (cls === 0) dcTables[id] = table;
        else acTables[id] = table;
      }
    } else if (marker === 0xdd) {
      if (segLen !== 4) return [128, 128, 128];
      restartInterval = (data[segStart] << 8) | data[segStart + 1];
    } else if (marker === 0xc0 || marker === 0xc1 || marker === 0xc2) {
      if (segLen < 8) return [128, 128, 128];
      progressive = marker === 0xc2;
      const precision = data[segStart];
      if (precision !== 8) return [128, 128, 128];
      height = (data[segStart + 1] << 8) | data[segStart + 2];
      width = (data[segStart + 3] << 8) | data[segStart + 4];
      const numComp = data[segStart + 5];
      if (
        width <= 0 ||
        height <= 0 ||
        BigInt(width) * BigInt(height) > MAX_PIXELS_BIG ||
        (numComp !== 1 && numComp !== 3) ||
        segLen !== 8 + numComp * 3
      ) {
        return [128, 128, 128];
      }
      components.length = 0;
      maxH = 1;
      maxV = 1;
      for (let i = 0; i < numComp; i++) {
        const cid = data[segStart + 6 + i * 3];
        const hv = data[segStart + 7 + i * 3];
        const qId = data[segStart + 8 + i * 3];
        const h = hv >>> 4;
        const v = hv & 0x0f;
        if (h < 1 || h > 4 || v < 1 || v > 4 || qId > 3) return [128, 128, 128];
        if (h > maxH) maxH = h;
        if (v > maxV) maxV = v;
        components.push({
          id: cid,
          h,
          v,
          qId,
          blocksX: 0,
          blocksY: 0,
          coeffs: new Int32Array(0),
          pixels: new Uint8Array(0),
          dcPred: 0,
        });
      }
      mcusX = Math.ceil(width / (maxH * 8));
      mcusY = Math.ceil(height / (maxV * 8));
      for (const comp of components) {
        comp.blocksX = mcusX * comp.h;
        comp.blocksY = mcusY * comp.v;
        const totalBlocks = comp.blocksX * comp.blocksY;
        if (BigInt(totalBlocks) * 64n > MAX_PIXELS_BIG * 4n) return [128, 128, 128];
        comp.coeffs = new Int32Array(totalBlocks * 64);
      }
    } else if (marker === 0xda) {
      if (components.length === 0 || segLen < 6) return [128, 128, 128];
      const ns = data[segStart];
      if (ns < 1 || ns > components.length || segLen !== 6 + ns * 2) return [128, 128, 128];
      const scanComps: Array<{ comp: JpegComponent; dcId: number; acId: number }> = [];
      for (let i = 0; i < ns; i++) {
        const cs = data[segStart + 1 + i * 2];
        const tdta = data[segStart + 2 + i * 2];
        const comp = components.find((c) => c.id === cs);
        if (!comp) return [128, 128, 128];
        scanComps.push({ comp, dcId: tdta >>> 4, acId: tdta & 0x0f });
      }
      const ss = data[segStart + 1 + ns * 2];
      const se = data[segStart + 2 + ns * 2];
      const ahal = data[segStart + 3 + ns * 2];
      const ah = ahal >>> 4;
      const al = ahal & 0x0f;

      let scanPos = segEnd;
      let bitBuf = 0;
      let bitCnt = 0;
      let hitMarker = false;
      let eobRun = 0;

      const resetScanState = () => {
        bitBuf = 0;
        bitCnt = 0;
        hitMarker = false;
        eobRun = 0;
        for (const sc of scanComps) sc.comp.dcPred = 0;
      };
      resetScanState();

      const nextBit = (): number => {
        if (bitCnt === 0) {
          if (hitMarker || scanPos >= n) return 0;
          const b = data[scanPos++];
          if (b === 0xff) {
            if (scanPos >= n) {
              hitMarker = true;
              return 0;
            }
            const b2 = data[scanPos];
            if (b2 === 0x00) {
              scanPos++;
            } else {
              hitMarker = true;
              scanPos--;
              return 0;
            }
          }
          bitBuf = b;
          bitCnt = 8;
        }
        bitCnt--;
        return (bitBuf >>> bitCnt) & 1;
      };

      const receiveBits = (count: number): number => {
        let v = 0;
        for (let i = 0; i < count; i++) {
          v = (v << 1) | nextBit();
        }
        return v;
      };

      const receiveExtend = (count: number): number => {
        if (count === 0) return 0;
        const v = receiveBits(count);
        return v < 1 << (count - 1) ? v + (-1 << count) + 1 : v;
      };

      const decodeHuff = (table: HuffTable | null): number => {
        if (!table) throw new Error('missing Huffman table');
        let code = nextBit();
        let len = 1;
        while (len <= 16 && code > table.maxCode[len]) {
          code = (code << 1) | nextBit();
          len++;
        }
        if (len > 16) throw new Error('bad Huffman code');
        return table.vals[code + table.valOffset[len]];
      };

      const consumeRestartIfDue = (mcuCount: number) => {
        if (restartInterval > 0 && mcuCount > 0 && mcuCount % restartInterval === 0) {
          bitBuf = 0;
          bitCnt = 0;
          hitMarker = false;
          eobRun = 0;
          for (const sc of scanComps) sc.comp.dcPred = 0;
          while (scanPos + 1 < n && data[scanPos] === 0xff && data[scanPos + 1] === 0xff) {
            scanPos++;
          }
          if (
            scanPos + 1 < n &&
            data[scanPos] === 0xff &&
            data[scanPos + 1] >= 0xd0 &&
            data[scanPos + 1] <= 0xd7
          ) {
            scanPos += 2;
          }
        }
      };

      const decodeBlock = (sc: { comp: JpegComponent; dcId: number; acId: number }, blockIdx: number) => {
        const base = blockIdx * 64;
        const coeffs = sc.comp.coeffs;
        if (!progressive) {
          const t = decodeHuff(dcTables[sc.dcId]);
          const diff = receiveExtend(t);
          sc.comp.dcPred += diff;
          coeffs[base] = sc.comp.dcPred;
          let k = 1;
          while (k < 64) {
            const rs = decodeHuff(acTables[sc.acId]);
            const r = rs >>> 4;
            const s = rs & 0x0f;
            if (s === 0) {
              if (r === 15) {
                k += 16;
                continue;
              }
              break;
            }
            k += r;
            if (k >= 64) break;
            coeffs[base + ZIGZAG[k]] = receiveExtend(s);
            k++;
          }
        } else if (ss === 0) {
          if (ah === 0) {
            const t = decodeHuff(dcTables[sc.dcId]);
            const diff = receiveExtend(t);
            sc.comp.dcPred += diff;
            coeffs[base] = sc.comp.dcPred << al;
          } else if (nextBit() !== 0) {
            coeffs[base] |= 1 << al;
          }
        } else if (ah === 0) {
          if (eobRun > 0) {
            eobRun--;
            return;
          }
          let k = ss;
          while (k <= se) {
            const rs = decodeHuff(acTables[sc.acId]);
            const r = rs >>> 4;
            const s = rs & 0x0f;
            if (s === 0) {
              if (r === 15) {
                k += 16;
                continue;
              }
              eobRun = (1 << r) + (r > 0 ? receiveBits(r) : 0) - 1;
              break;
            }
            k += r;
            if (k > se) break;
            coeffs[base + ZIGZAG[k]] = receiveExtend(s) << al;
            k++;
          }
        } else {
          const p1 = 1 << al;
          const m1 = -1 << al;
          let k = ss;
          if (eobRun === 0) {
            while (k <= se) {
              const rs = decodeHuff(acTables[sc.acId]);
              let r = rs >>> 4;
              const s = rs & 0x0f;
              let newCoeff = 0;
              if (s !== 0) {
                newCoeff = nextBit() !== 0 ? p1 : m1;
              } else if (r !== 15) {
                eobRun = (1 << r) + (r > 0 ? receiveBits(r) : 0);
                break;
              }
              while (k <= se) {
                const zIdx = base + ZIGZAG[k];
                if (coeffs[zIdx] !== 0) {
                  if (nextBit() !== 0 && (coeffs[zIdx] & p1) === 0) {
                    coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
                  }
                } else {
                  if (r === 0) break;
                  r--;
                }
                k++;
              }
              if (newCoeff !== 0 && k <= se) {
                coeffs[base + ZIGZAG[k]] = newCoeff;
              }
              k++;
            }
          }
          if (eobRun > 0) {
            while (k <= se) {
              const zIdx = base + ZIGZAG[k];
              if (coeffs[zIdx] !== 0 && nextBit() !== 0 && (coeffs[zIdx] & p1) === 0) {
                coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
              }
              k++;
            }
            eobRun--;
          }
        }
      };

      try {
        if (ns === 1) {
          const sc = scanComps[0];
          const comp = sc.comp;
          const blocksW = Math.ceil(width / ((maxH / comp.h) * 8));
          const blocksH = Math.ceil(height / ((maxV / comp.v) * 8));
          let mcuIdx = 0;
          for (let by = 0; by < blocksH; by++) {
            for (let bx = 0; bx < blocksW; bx++) {
              consumeRestartIfDue(mcuIdx++);
              decodeBlock(sc, by * comp.blocksX + bx);
            }
          }
        } else {
          let mcuIdx = 0;
          for (let my = 0; my < mcusY; my++) {
            for (let mx = 0; mx < mcusX; mx++) {
              consumeRestartIfDue(mcuIdx++);
              for (const sc of scanComps) {
                const comp = sc.comp;
                for (let vy = 0; vy < comp.v; vy++) {
                  for (let hx = 0; hx < comp.h; hx++) {
                    const bx = mx * comp.h + hx;
                    const by = my * comp.v + vy;
                    decodeBlock(sc, by * comp.blocksX + bx);
                  }
                }
              }
            }
          }
        }
      } catch {
        return [128, 128, 128];
      }
      pos = scanPos;
      continue;
    }

    pos = segEnd;
  }

  if (width <= 0 || height <= 0 || components.length === 0) {
    return [128, 128, 128];
  }

  for (const comp of components) {
    const qt = qTables[comp.qId];
    if (!qt) return [128, 128, 128];
    const stride = comp.blocksX * 8;
    comp.pixels = new Uint8Array(stride * comp.blocksY * 8);
    for (let by = 0; by < comp.blocksY; by++) {
      for (let bx = 0; bx < comp.blocksX; bx++) {
        const blockIdx = by * comp.blocksX + bx;
        idctIslow(comp.coeffs, blockIdx * 64, qt, comp.pixels, stride, by * 8 * stride + bx * 8);
      }
    }
  }

  const count = width * height;
  if (components.length === 1) {
    const c0 = components[0];
    const stride = c0.blocksX * 8;
    let sumG = 0;
    for (let y = 0; y < height; y++) {
      const row = y * stride;
      for (let x = 0; x < width; x++) {
        sumG += c0.pixels[row + x];
      }
    }
    const avg = Math.floor(sumG / count);
    return [avg, avg, avg];
  }

  const isRgb =
    !hasJfif &&
    (adobeTransform === 0 ||
      (adobeTransform === null &&
        components[0].id === 0x52 &&
        components[1].id === 0x47 &&
        components[2].id === 0x42));

  let sumR = 0;
  let sumG = 0;
  let sumB = 0;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const c0 = sampleComponent(components[0], x, y, maxH, maxV, width, height);
      const c1 = sampleComponent(components[1], x, y, maxH, maxV, width, height);
      const c2 = sampleComponent(components[2], x, y, maxH, maxV, width, height);
      if (isRgb) {
        sumR += c0;
        sumG += c1;
        sumB += c2;
      } else {
        const cb = c1 - 128;
        const cr = c2 - 128;
        let r = c0 + ((91881 * cr + 32768) >> 16);
        let g = c0 - ((22554 * cb + 46802 * cr + 32768) >> 16);
        let b = c0 + ((116130 * cb + 32768) >> 16);
        if (r < 0) r = 0;
        else if (r > 255) r = 255;
        if (g < 0) g = 0;
        else if (g > 255) g = 255;
        if (b < 0) b = 0;
        else if (b > 255) b = 255;
        sumR += r;
        sumG += g;
        sumB += b;
      }
    }
  }
  return [Math.floor(sumR / count), Math.floor(sumG / count), Math.floor(sumB / count)];
}

/**
 * Compute average RGB `(r, g, b)` of a PNG or JPEG image buffer, falling back
 * to `[128, 128, 128]` on corrupt or unsupported streams.
 */
export function averageTextureRgb(imageBytes: Uint8Array): [number, number, number] {
  try {
    if (
      imageBytes.length >= 8 &&
      imageBytes[0] === 0x89 &&
      imageBytes[1] === 0x50 &&
      imageBytes[2] === 0x4e &&
      imageBytes[3] === 0x47
    ) {
      const grey16 = tryPngGrey16AverageRgb(imageBytes);
      if (grey16 !== null) return grey16;
      const { width, height, rgba } = decodePngRgba(imageBytes);
      const count = width * height;
      if (count <= 0 || rgba.length !== count * 4) return [128, 128, 128];
      let sr = 0;
      let sg = 0;
      let sb = 0;
      for (let i = 0; i < rgba.length; i += 4) {
        sr += rgba[i];
        sg += rgba[i + 1];
        sb += rgba[i + 2];
      }
      return [Math.floor(sr / count), Math.floor(sg / count), Math.floor(sb / count)];
    }
    if (imageBytes.length >= 3 && imageBytes[0] === 0xff && imageBytes[1] === 0xd8 && imageBytes[2] === 0xff) {
      return decodeJpegAverageRgb(imageBytes);
    }
    return [128, 128, 128];
  } catch {
    return [128, 128, 128];
  }
}
