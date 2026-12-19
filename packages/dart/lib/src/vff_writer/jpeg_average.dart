/// Pure-Dart PNG and 8-bit JPEG average RGB decoder for VFF textured materials.
///
/// Mirrors `openskp.create_vff._average_color` and TypeScript `jpeg-average.ts`:
/// - Decodes PNGs via `decodePngRgba` (with high-byte `v >> 8` handling for
///   16-bit non-interlaced greyscale PNGs matching `_average_pil_grey16_rgba`).
/// - Decodes 8-bit baseline (`SOF0`), extended (`SOF1`), and progressive
///   (`SOF2`) JPEGs using libjpeg's integer ISLOW 2D IDCT, triangle chroma
///   upsampling, and fixed-point YCbCr->RGB conversion.
/// - Enforces the `178,956,970`-pixel safety ceiling before buffer allocation
///   and falls back to `(128, 128, 128)` on unsupported or corrupt images.
library;

import 'dart:io';
import 'dart:typed_data';

import '../blank_document_vff.dart' show VffRgb;
import '../glb_textures.dart' show decodePngRgba;

const int _maxDecodeTexturePixels = 178956970;
const VffRgb _fallbackGrey = (128, 128, 128);

int _readU32BE(Uint8List buf, int off) =>
    ((buf[off] << 24) |
        (buf[off + 1] << 16) |
        (buf[off + 2] << 8) |
        buf[off + 3]) &
    0xFFFFFFFF;

int _paeth(int a, int b, int c) {
  final p = a + b - c;
  final pa = (p - a).abs();
  final pb = (p - b).abs();
  final pc = (p - c).abs();
  if (pa <= pb && pa <= pc) return a;
  if (pb <= pc) return b;
  return c;
}

VffRgb? _tryPngGrey16AverageRgb(Uint8List data) {
  if (data.length < 33) return null;
  if (_readU32BE(data, 8) != 13 || _readU32BE(data, 12) != 0x49484452) {
    return null;
  }
  final width = _readU32BE(data, 16);
  final height = _readU32BE(data, 20);
  final bitDepth = data[24];
  final colorType = data[25];
  final comp = data[26];
  final filt = data[27];
  final interlace = data[28];
  if (colorType != 0 ||
      bitDepth != 16 ||
      comp != 0 ||
      filt != 0 ||
      interlace != 0) {
    return null;
  }
  if (width <= 0 || height <= 0 || width * height > _maxDecodeTexturePixels) {
    return _fallbackGrey;
  }

  final idatBuilder = BytesBuilder(copy: false);
  var pos = 8;
  while (pos + 8 <= data.length) {
    final len = _readU32BE(data, pos);
    final type = _readU32BE(data, pos + 4);
    if (len > data.length - pos - 12) return null;
    if (type == 0x49444154 && len > 0) {
      idatBuilder.add(Uint8List.sublistView(data, pos + 8, pos + 8 + len));
    } else if (type == 0x49454E44) {
      break;
    }
    pos += 12 + len;
  }
  final idat = idatBuilder.takeBytes();
  if (idat.isEmpty) return null;

  final rowBytes = width * 2;
  final expected = height * (1 + rowBytes);
  final inflated = Uint8List.fromList(ZLibDecoder().convert(idat));
  if (inflated.length < expected) return null;

  var prevRow = Uint8List(rowBytes);
  var currRow = Uint8List(rowBytes);
  var cursor = 0;
  var sumG = 0;
  for (var y = 0; y < height; y++) {
    final filter = inflated[cursor++];
    final src = cursor;
    cursor += rowBytes;
    if (filter == 0) {
      currRow.setRange(0, rowBytes, inflated, src);
    } else if (filter == 1) {
      for (var i = 0; i < rowBytes; i++) {
        currRow[i] = (inflated[src + i] + (i >= 2 ? currRow[i - 2] : 0)) & 0xFF;
      }
    } else if (filter == 2) {
      for (var i = 0; i < rowBytes; i++) {
        currRow[i] = (inflated[src + i] + prevRow[i]) & 0xFF;
      }
    } else if (filter == 3) {
      for (var i = 0; i < rowBytes; i++) {
        final left = i >= 2 ? currRow[i - 2] : 0;
        currRow[i] = (inflated[src + i] + ((left + prevRow[i]) >>> 1)) & 0xFF;
      }
    } else if (filter == 4) {
      for (var i = 0; i < rowBytes; i++) {
        final left = i >= 2 ? currRow[i - 2] : 0;
        final upLeft = i >= 2 ? prevRow[i - 2] : 0;
        currRow[i] =
            (inflated[src + i] + _paeth(left, prevRow[i], upLeft)) & 0xFF;
      }
    } else {
      return null;
    }
    for (var x = 0; x < width; x++) {
      sumG += currRow[x * 2]; // high byte = value >> 8
    }
    final tmp = prevRow;
    prevRow = currRow;
    currRow = tmp;
  }
  final avg = sumG ~/ (width * height);
  return (avg, avg, avg);
}

// ── 8-bit Baseline / Extended / Progressive JPEG Average RGB Decoder ─────

final Int32List _zigzag = Int32List.fromList([
  0, 1, 8, 16, 9, 2, 3, 10,
  17, 24, 32, 25, 18, 11, 4, 5,
  12, 19, 26, 33, 40, 48, 41, 34,
  27, 20, 13, 6, 7, 14, 21, 28,
  35, 42, 49, 56, 57, 50, 43, 36,
  29, 22, 15, 23, 30, 37, 44, 51,
  58, 59, 52, 45, 38, 31, 39, 46,
  53, 60, 61, 54, 47, 55, 62, 63,
]);

class _HuffTable {
  final Int32List maxCode;
  final Int32List valOffset;
  final Uint8List vals;
  _HuffTable(this.maxCode, this.valOffset, this.vals);
}

class _JpegComponent {
  final int id;
  final int h;
  final int v;
  final int qId;
  int blocksX = 0;
  int blocksY = 0;
  Int32List coeffs = Int32List(0);
  Uint8List pixels = Uint8List(0);
  int dcPred = 0;

  _JpegComponent(this.id, this.h, this.v, this.qId);
}

class _ScanComponent {
  final _JpegComponent comp;
  final int dcId;
  final int acId;
  _ScanComponent(this.comp, this.dcId, this.acId);
}

_HuffTable _buildHuffTable(Uint8List counts, Uint8List vals) {
  final maxCode = Int32List(18)..fillRange(0, 18, -1);
  final valOffset = Int32List(18);
  var code = 0;
  var valIdx = 0;
  for (var len = 1; len <= 16; len++) {
    final cnt = counts[len - 1];
    if (cnt > 0) {
      valOffset[len] = valIdx - code;
      valIdx += cnt;
      code += cnt;
      maxCode[len] = code - 1;
    }
    code <<= 1;
  }
  return _HuffTable(maxCode, valOffset, vals);
}

/// libjpeg `jpeg_idct_islow` exact 13-bit fixed-point 8x8 IDCT.
void _idctIslow(
  Int32List coeffs,
  int coeffBase,
  Int32List qt,
  Uint8List out,
  int outStride,
  int outOffset,
) {
  final ws = Int32List(64);
  for (var col = 0; col < 8; col++) {
    final c0 = coeffs[coeffBase + col] * qt[col];
    final c1 = coeffs[coeffBase + 8 + col] * qt[8 + col];
    final c2 = coeffs[coeffBase + 16 + col] * qt[16 + col];
    final c3 = coeffs[coeffBase + 24 + col] * qt[24 + col];
    final c4 = coeffs[coeffBase + 32 + col] * qt[32 + col];
    final c5 = coeffs[coeffBase + 40 + col] * qt[40 + col];
    final c6 = coeffs[coeffBase + 48 + col] * qt[48 + col];
    final c7 = coeffs[coeffBase + 56 + col] * qt[56 + col];

    if ((c1 | c2 | c3 | c4 | c5 | c6 | c7) == 0) {
      final dc = c0 << 2;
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

    var z1 = (c2 + c6) * 4433;
    var tmp2 = z1 + c6 * -15137;
    var tmp3 = z1 + c2 * 6270;
    var tmp0 = (c0 + c4) << 13;
    var tmp1 = (c0 - c4) << 13;

    final tmp10 = tmp0 + tmp3;
    final tmp13 = tmp0 - tmp3;
    final tmp11 = tmp1 + tmp2;
    final tmp12 = tmp1 - tmp2;

    tmp0 = c7;
    tmp1 = c5;
    tmp2 = c3;
    tmp3 = c1;

    z1 = tmp0 + tmp3;
    final z2 = (tmp1 + tmp2) * -20995;
    var z3 = tmp0 + tmp2;
    var z4 = tmp1 + tmp3;
    final z5 = (z3 + z4) * 9633;

    tmp0 = tmp0 * 2446;
    tmp1 = tmp1 * 16819;
    tmp2 = tmp2 * 25172;
    tmp3 = tmp3 * 12299;
    z1 = z1 * -7373;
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

  final vals = Int32List(8);
  for (var row = 0; row < 8; row++) {
    final r = row * 8;
    final w0 = ws[r];
    final w1 = ws[r + 1];
    final w2 = ws[r + 2];
    final w3 = ws[r + 3];
    final w4 = ws[r + 4];
    final w5 = ws[r + 5];
    final w6 = ws[r + 6];
    final w7 = ws[r + 7];
    final dst = outOffset + row * outStride;

    if ((w1 | w2 | w3 | w4 | w5 | w6 | w7) == 0) {
      var dc = ((w0 + 16) >> 5) + 128;
      if (dc < 0) {
        dc = 0;
      } else if (dc > 255) {
        dc = 255;
      }
      for (var k = 0; k < 8; k++) {
        out[dst + k] = dc;
      }
      continue;
    }

    var z1 = (w2 + w6) * 4433;
    var tmp2 = z1 + w6 * -15137;
    var tmp3 = z1 + w2 * 6270;
    var tmp0 = (w0 + w4) << 13;
    var tmp1 = (w0 - w4) << 13;

    final tmp10 = tmp0 + tmp3;
    final tmp13 = tmp0 - tmp3;
    final tmp11 = tmp1 + tmp2;
    final tmp12 = tmp1 - tmp2;

    var z3 = w7 + w3;
    var z4 = w5 + w1;
    final z5 = (z3 + z4) * 9633;
    z1 = (w7 + w1) * -7373;
    final z2 = (w5 + w3) * -20995;
    z3 = z3 * -16069 + z5;
    z4 = z4 * -3196 + z5;

    tmp0 = w7 * 2446 + z1 + z3;
    tmp1 = w5 * 16819 + z2 + z4;
    tmp2 = w3 * 25172 + z2 + z3;
    tmp3 = w1 * 12299 + z1 + z4;

    vals[0] = tmp10 + tmp3;
    vals[1] = tmp11 + tmp2;
    vals[2] = tmp12 + tmp1;
    vals[3] = tmp13 + tmp0;
    vals[4] = tmp13 - tmp0;
    vals[5] = tmp12 - tmp1;
    vals[6] = tmp11 - tmp2;
    vals[7] = tmp10 - tmp3;

    for (var k = 0; k < 8; k++) {
      var sample = ((vals[k] + 131072) >> 18) + 128;
      if (sample < 0) {
        sample = 0;
      } else if (sample > 255) {
        sample = 255;
      }
      out[dst + k] = sample;
    }
  }
}

int _clampCoord(int v, int maxVal) => v < 0 ? 0 : (v > maxVal ? maxVal : v);

int _sampleComponent(
  _JpegComponent comp,
  int x,
  int y,
  int maxH,
  int maxV,
  int imgW,
  int imgH,
) {
  final stride = comp.blocksX * 8;
  final cw = (imgW * comp.h + maxH - 1) ~/ maxH;
  final ch = (imgH * comp.v + maxV - 1) ~/ maxV;
  if (comp.h == maxH && comp.v == maxV) {
    return comp.pixels[y * stride + x];
  }
  if (comp.h * 2 == maxH && comp.v == maxV) {
    final cx = x >> 1;
    final near = comp.pixels[y * stride + _clampCoord(cx, cw - 1)];
    final farIdx = (x & 1) == 0 ? cx - 1 : cx + 1;
    final far = comp.pixels[y * stride + _clampCoord(farIdx, cw - 1)];
    return (3 * near + far + 2) >> 2;
  }
  if (comp.h * 2 == maxH && comp.v * 2 == maxV) {
    final cx = x >> 1;
    final cy = y >> 1;
    final fx = _clampCoord((x & 1) == 0 ? cx - 1 : cx + 1, cw - 1);
    final fy = _clampCoord((y & 1) == 0 ? cy - 1 : cy + 1, ch - 1);
    final nx = _clampCoord(cx, cw - 1);
    final ny = _clampCoord(cy, ch - 1);
    final p00 = comp.pixels[ny * stride + nx];
    final p10 = comp.pixels[ny * stride + fx];
    final p01 = comp.pixels[fy * stride + nx];
    final p11 = comp.pixels[fy * stride + fx];
    final bias = ((x ^ y) & 1) == 0 ? 8 : 7;
    return (9 * p00 + 3 * p10 + 3 * p01 + p11 + bias) >> 4;
  }
  final sx = _clampCoord((x * comp.h) ~/ maxH, cw - 1);
  final sy = _clampCoord((y * comp.v) ~/ maxV, ch - 1);
  return comp.pixels[sy * stride + sx];
}

VffRgb _decodeJpegAverageRgb(Uint8List data) {
  final n = data.length;
  if (n < 4 || data[0] != 0xFF || data[1] != 0xD8) return _fallbackGrey;

  final qTables = List<Int32List?>.filled(4, null);
  final dcTables = List<_HuffTable?>.filled(4, null);
  final acTables = List<_HuffTable?>.filled(4, null);
  var width = 0;
  var height = 0;
  var progressive = false;
  var restartInterval = 0;
  int? adobeTransform;
  var hasJfif = false;
  final components = <_JpegComponent>[];
  var maxH = 1;
  var maxV = 1;
  var mcusX = 0;
  var mcusY = 0;

  var pos = 2;
  while (pos < n) {
    if (data[pos] != 0xFF) {
      pos++;
      continue;
    }
    while (pos < n && data[pos] == 0xFF) {
      pos++;
    }
    if (pos >= n) break;
    final marker = data[pos++];
    if (marker == 0xD9) break;
    if (marker == 0x00 ||
        marker == 0x01 ||
        (marker >= 0xD0 && marker <= 0xD8)) {
      continue;
    }
    if (pos + 2 > n) return _fallbackGrey;
    final segLen = (data[pos] << 8) | data[pos + 1];
    if (segLen < 2 || pos + segLen > n) return _fallbackGrey;
    final segStart = pos + 2;
    final segEnd = pos + segLen;

    if (marker == 0xE0 && segLen >= 7) {
      if (data[segStart] == 0x4A &&
          data[segStart + 1] == 0x46 &&
          data[segStart + 2] == 0x49 &&
          data[segStart + 3] == 0x46 &&
          data[segStart + 4] == 0x00) {
        hasJfif = true;
      }
    } else if (marker == 0xEE && segLen >= 14) {
      if (data[segStart] == 0x41 &&
          data[segStart + 1] == 0x64 &&
          data[segStart + 2] == 0x6F &&
          data[segStart + 3] == 0x62 &&
          data[segStart + 4] == 0x65) {
        adobeTransform = data[segStart + 11];
      }
    } else if (marker == 0xDB) {
      var p = segStart;
      while (p < segEnd) {
        final info = data[p++];
        final prec = info >>> 4;
        final id = info & 0x0F;
        if (id > 3) return _fallbackGrey;
        final qt = Int32List(64);
        if (prec == 0) {
          if (p + 64 > segEnd) return _fallbackGrey;
          for (var k = 0; k < 64; k++) {
            qt[_zigzag[k]] = data[p++];
          }
        } else if (prec == 1) {
          if (p + 128 > segEnd) return _fallbackGrey;
          for (var k = 0; k < 64; k++) {
            qt[_zigzag[k]] = (data[p] << 8) | data[p + 1];
            p += 2;
          }
        } else {
          return _fallbackGrey;
        }
        qTables[id] = qt;
      }
    } else if (marker == 0xC4) {
      var p = segStart;
      while (p < segEnd) {
        if (p + 17 > segEnd) return _fallbackGrey;
        final info = data[p++];
        final cls = info >>> 4;
        final id = info & 0x0F;
        if ((cls != 0 && cls != 1) || id > 3) return _fallbackGrey;
        final counts = Uint8List.sublistView(data, p, p + 16);
        p += 16;
        var total = 0;
        for (var i = 0; i < 16; i++) {
          total += counts[i];
        }
        if (p + total > segEnd) return _fallbackGrey;
        final vals = Uint8List.fromList(data.sublist(p, p + total));
        p += total;
        final table = _buildHuffTable(counts, vals);
        if (cls == 0) {
          dcTables[id] = table;
        } else {
          acTables[id] = table;
        }
      }
    } else if (marker == 0xDD) {
      if (segLen != 4) return _fallbackGrey;
      restartInterval = (data[segStart] << 8) | data[segStart + 1];
    } else if (marker == 0xC0 || marker == 0xC1 || marker == 0xC2) {
      if (segLen < 8) return _fallbackGrey;
      progressive = marker == 0xC2;
      final precision = data[segStart];
      if (precision != 8) return _fallbackGrey;
      height = (data[segStart + 1] << 8) | data[segStart + 2];
      width = (data[segStart + 3] << 8) | data[segStart + 4];
      final numComp = data[segStart + 5];
      if (width <= 0 ||
          height <= 0 ||
          width * height > _maxDecodeTexturePixels ||
          (numComp != 1 && numComp != 3) ||
          segLen != 8 + numComp * 3) {
        return _fallbackGrey;
      }
      components.clear();
      maxH = 1;
      maxV = 1;
      for (var i = 0; i < numComp; i++) {
        final cid = data[segStart + 6 + i * 3];
        final hv = data[segStart + 7 + i * 3];
        final qId = data[segStart + 8 + i * 3];
        final h = hv >>> 4;
        final v = hv & 0x0F;
        if (h < 1 || h > 4 || v < 1 || v > 4 || qId > 3) return _fallbackGrey;
        if (h > maxH) maxH = h;
        if (v > maxV) maxV = v;
        components.add(_JpegComponent(cid, h, v, qId));
      }
      mcusX = (width + maxH * 8 - 1) ~/ (maxH * 8);
      mcusY = (height + maxV * 8 - 1) ~/ (maxV * 8);
      for (final comp in components) {
        comp.blocksX = mcusX * comp.h;
        comp.blocksY = mcusY * comp.v;
        final totalBlocks = comp.blocksX * comp.blocksY;
        if (totalBlocks * 64 > _maxDecodeTexturePixels * 4) {
          return _fallbackGrey;
        }
        comp.coeffs = Int32List(totalBlocks * 64);
      }
    } else if (marker == 0xDA) {
      if (components.isEmpty || segLen < 6) return _fallbackGrey;
      final ns = data[segStart];
      if (ns < 1 || ns > components.length || segLen != 6 + ns * 2) {
        return _fallbackGrey;
      }
      final scanComps = <_ScanComponent>[];
      for (var i = 0; i < ns; i++) {
        final cs = data[segStart + 1 + i * 2];
        final tdta = data[segStart + 2 + i * 2];
        _JpegComponent? comp;
        for (final c in components) {
          if (c.id == cs) {
            comp = c;
            break;
          }
        }
        if (comp == null) return _fallbackGrey;
        scanComps.add(_ScanComponent(comp, tdta >>> 4, tdta & 0x0F));
      }
      final ss = data[segStart + 1 + ns * 2];
      final se = data[segStart + 2 + ns * 2];
      final ahal = data[segStart + 3 + ns * 2];
      final ah = ahal >>> 4;
      final al = ahal & 0x0F;

      var scanPos = segEnd;
      var bitBuf = 0;
      var bitCnt = 0;
      var hitMarker = false;
      var eobRun = 0;

      for (final sc in scanComps) {
        sc.comp.dcPred = 0;
      }

      int nextBit() {
        if (bitCnt == 0) {
          if (hitMarker || scanPos >= n) return 0;
          final b = data[scanPos++];
          if (b == 0xFF) {
            if (scanPos >= n) {
              hitMarker = true;
              return 0;
            }
            final b2 = data[scanPos];
            if (b2 == 0x00) {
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
      }

      int receiveBits(int count) {
        var v = 0;
        for (var i = 0; i < count; i++) {
          v = (v << 1) | nextBit();
        }
        return v;
      }

      int receiveExtend(int count) {
        if (count == 0) return 0;
        final v = receiveBits(count);
        return v < (1 << (count - 1)) ? v + ((-1) << count) + 1 : v;
      }

      int decodeHuff(_HuffTable? table) {
        if (table == null) throw const FormatException('missing Huffman table');
        var code = nextBit();
        var len = 1;
        while (len <= 16 && code > table.maxCode[len]) {
          code = (code << 1) | nextBit();
          len++;
        }
        if (len > 16) throw const FormatException('bad Huffman code');
        return table.vals[code + table.valOffset[len]];
      }

      void consumeRestartIfDue(int mcuCount) {
        if (restartInterval > 0 &&
            mcuCount > 0 &&
            mcuCount % restartInterval == 0) {
          bitBuf = 0;
          bitCnt = 0;
          hitMarker = false;
          eobRun = 0;
          for (final sc in scanComps) {
            sc.comp.dcPred = 0;
          }
          while (scanPos + 1 < n &&
              data[scanPos] == 0xFF &&
              data[scanPos + 1] == 0xFF) {
            scanPos++;
          }
          if (scanPos + 1 < n &&
              data[scanPos] == 0xFF &&
              data[scanPos + 1] >= 0xD0 &&
              data[scanPos + 1] <= 0xD7) {
            scanPos += 2;
          }
        }
      }

      void decodeBlock(_ScanComponent sc, int blockIdx) {
        final base = blockIdx * 64;
        final coeffs = sc.comp.coeffs;
        if (!progressive) {
          final t = decodeHuff(dcTables[sc.dcId]);
          final diff = receiveExtend(t);
          sc.comp.dcPred += diff;
          coeffs[base] = sc.comp.dcPred;
          var k = 1;
          while (k < 64) {
            final rs = decodeHuff(acTables[sc.acId]);
            final r = rs >>> 4;
            final s = rs & 0x0F;
            if (s == 0) {
              if (r == 15) {
                k += 16;
                continue;
              }
              break;
            }
            k += r;
            if (k >= 64) break;
            coeffs[base + _zigzag[k]] = receiveExtend(s);
            k++;
          }
        } else if (ss == 0) {
          if (ah == 0) {
            final t = decodeHuff(dcTables[sc.dcId]);
            final diff = receiveExtend(t);
            sc.comp.dcPred += diff;
            coeffs[base] = sc.comp.dcPred << al;
          } else if (nextBit() != 0) {
            coeffs[base] |= 1 << al;
          }
        } else if (ah == 0) {
          if (eobRun > 0) {
            eobRun--;
            return;
          }
          var k = ss;
          while (k <= se) {
            final rs = decodeHuff(acTables[sc.acId]);
            final r = rs >>> 4;
            final s = rs & 0x0F;
            if (s == 0) {
              if (r == 15) {
                k += 16;
                continue;
              }
              eobRun = (1 << r) + (r > 0 ? receiveBits(r) : 0) - 1;
              break;
            }
            k += r;
            if (k > se) break;
            coeffs[base + _zigzag[k]] = receiveExtend(s) << al;
            k++;
          }
        } else {
          final p1 = 1 << al;
          final m1 = (-1) << al;
          var k = ss;
          if (eobRun == 0) {
            while (k <= se) {
              final rs = decodeHuff(acTables[sc.acId]);
              var r = rs >>> 4;
              final s = rs & 0x0F;
              var newCoeff = 0;
              if (s != 0) {
                newCoeff = nextBit() != 0 ? p1 : m1;
              } else if (r != 15) {
                eobRun = (1 << r) + (r > 0 ? receiveBits(r) : 0);
                break;
              }
              while (k <= se) {
                final zIdx = base + _zigzag[k];
                if (coeffs[zIdx] != 0) {
                  if (nextBit() != 0 && (coeffs[zIdx] & p1) == 0) {
                    coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
                  }
                } else {
                  if (r == 0) break;
                  r--;
                }
                k++;
              }
              if (newCoeff != 0 && k <= se) {
                coeffs[base + _zigzag[k]] = newCoeff;
              }
              k++;
            }
          }
          if (eobRun > 0) {
            while (k <= se) {
              final zIdx = base + _zigzag[k];
              if (coeffs[zIdx] != 0 &&
                  nextBit() != 0 &&
                  (coeffs[zIdx] & p1) == 0) {
                coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
              }
              k++;
            }
            eobRun--;
          }
        }
      }

      try {
        if (ns == 1) {
          final sc = scanComps[0];
          final comp = sc.comp;
          final blocksW = (width * comp.h + maxH * 8 - 1) ~/ (maxH * 8);
          final blocksH = (height * comp.v + maxV * 8 - 1) ~/ (maxV * 8);
          var mcuIdx = 0;
          for (var by = 0; by < blocksH; by++) {
            for (var bx = 0; bx < blocksW; bx++) {
              consumeRestartIfDue(mcuIdx++);
              decodeBlock(sc, by * comp.blocksX + bx);
            }
          }
        } else {
          var mcuIdx = 0;
          for (var my = 0; my < mcusY; my++) {
            for (var mx = 0; mx < mcusX; mx++) {
              consumeRestartIfDue(mcuIdx++);
              for (final sc in scanComps) {
                final comp = sc.comp;
                for (var vy = 0; vy < comp.v; vy++) {
                  for (var hx = 0; hx < comp.h; hx++) {
                    final bx = mx * comp.h + hx;
                    final by = my * comp.v + vy;
                    decodeBlock(sc, by * comp.blocksX + bx);
                  }
                }
              }
            }
          }
        }
      } catch (_) {
        return _fallbackGrey;
      }
      pos = scanPos;
      continue;
    }

    pos = segEnd;
  }

  if (width <= 0 || height <= 0 || components.isEmpty) {
    return _fallbackGrey;
  }

  for (final comp in components) {
    final qt = qTables[comp.qId];
    if (qt == null) return _fallbackGrey;
    final stride = comp.blocksX * 8;
    comp.pixels = Uint8List(stride * comp.blocksY * 8);
    for (var by = 0; by < comp.blocksY; by++) {
      for (var bx = 0; bx < comp.blocksX; bx++) {
        final blockIdx = by * comp.blocksX + bx;
        _idctIslow(
          comp.coeffs,
          blockIdx * 64,
          qt,
          comp.pixels,
          stride,
          by * 8 * stride + bx * 8,
        );
      }
    }
  }

  final count = width * height;
  if (components.length == 1) {
    final c0 = components[0];
    final stride = c0.blocksX * 8;
    var sumG = 0;
    for (var y = 0; y < height; y++) {
      final row = y * stride;
      for (var x = 0; x < width; x++) {
        sumG += c0.pixels[row + x];
      }
    }
    final avg = sumG ~/ count;
    return (avg, avg, avg);
  }

  final isRgb = !hasJfif &&
      (adobeTransform == 0 ||
          (adobeTransform == null &&
              components[0].id == 0x52 &&
              components[1].id == 0x47 &&
              components[2].id == 0x42));

  var sumR = 0;
  var sumG = 0;
  var sumB = 0;
  for (var y = 0; y < height; y++) {
    for (var x = 0; x < width; x++) {
      final c0 = _sampleComponent(components[0], x, y, maxH, maxV, width, height);
      final c1 = _sampleComponent(components[1], x, y, maxH, maxV, width, height);
      final c2 = _sampleComponent(components[2], x, y, maxH, maxV, width, height);
      if (isRgb) {
        sumR += c0;
        sumG += c1;
        sumB += c2;
      } else {
        final cb = c1 - 128;
        final cr = c2 - 128;
        var r = c0 + ((91881 * cr + 32768) >> 16);
        var g = c0 - ((22554 * cb + 46802 * cr + 32768) >> 16);
        var b = c0 + ((116130 * cb + 32768) >> 16);
        if (r < 0) {
          r = 0;
        } else if (r > 255) {
          r = 255;
        }
        if (g < 0) {
          g = 0;
        } else if (g > 255) {
          g = 255;
        }
        if (b < 0) {
          b = 0;
        } else if (b > 255) {
          b = 255;
        }
        sumR += r;
        sumG += g;
        sumB += b;
      }
    }
  }
  return (sumR ~/ count, sumG ~/ count, sumB ~/ count);
}

/// Compute average RGB `(r, g, b)` of a PNG or JPEG image buffer, falling back
/// to `(128, 128, 128)` on corrupt or unsupported streams.
VffRgb averageTextureRgb(Uint8List imageBytes) {
  try {
    if (imageBytes.length >= 8 &&
        imageBytes[0] == 0x89 &&
        imageBytes[1] == 0x50 &&
        imageBytes[2] == 0x4E &&
        imageBytes[3] == 0x47) {
      final grey16 = _tryPngGrey16AverageRgb(imageBytes);
      if (grey16 != null) return grey16;
      final decoded = decodePngRgba(imageBytes);
      final count = decoded.width * decoded.height;
      final rgba = decoded.rgba;
      if (count <= 0 || rgba.length != count * 4) return _fallbackGrey;
      var sr = 0;
      var sg = 0;
      var sb = 0;
      for (var i = 0; i < rgba.length; i += 4) {
        sr += rgba[i];
        sg += rgba[i + 1];
        sb += rgba[i + 2];
      }
      return (sr ~/ count, sg ~/ count, sb ~/ count);
    }
    if (imageBytes.length >= 3 &&
        imageBytes[0] == 0xFF &&
        imageBytes[1] == 0xD8 &&
        imageBytes[2] == 0xFF) {
      return _decodeJpegAverageRgb(imageBytes);
    }
    return _fallbackGrey;
  } catch (_) {
    return _fallbackGrey;
  }
}
