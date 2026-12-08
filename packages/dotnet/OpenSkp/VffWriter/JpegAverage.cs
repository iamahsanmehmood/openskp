using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;

namespace OpenSkp.VffWriter
{
    /// <summary>
    /// Pure-.NET PNG and 8-bit JPEG average RGB decoder for VFF textured materials.
    /// Mirrors <c>openskp.create_vff._average_color</c> and TypeScript's <c>averageTextureRgb</c>:
    /// decodes PNGs via <see cref="GlbTextures.DecodePngRgba"/> (plus 16-bit greyscale high-byte
    /// handling matching Pillow) and decodes 8-bit baseline (<c>SOF0</c>), extended (<c>SOF1</c>),
    /// and progressive (<c>SOF2</c>) JPEGs using libjpeg's integer ISLOW 2D IDCT, triangle chroma
    /// upsampling, and fixed-point YCbCr-to-RGB conversion.
    /// </summary>
    internal static class VffImageAverage
    {
        private static readonly int[] ZigZag =
        {
            0, 1, 8, 16, 9, 2, 3, 10,
            17, 24, 32, 25, 18, 11, 4, 5,
            12, 19, 26, 33, 40, 48, 41, 34,
            27, 20, 13, 6, 7, 14, 21, 28,
            35, 42, 49, 56, 57, 50, 43, 36,
            29, 22, 15, 23, 30, 37, 44, 51,
            58, 59, 52, 45, 38, 31, 39, 46,
            53, 60, 61, 54, 47, 55, 62, 63,
        };

        private static uint ReadU32Be(byte[] buf, int off)
        {
            return ((uint)buf[off] << 24)
                | ((uint)buf[off + 1] << 16)
                | ((uint)buf[off + 2] << 8)
                | buf[off + 3];
        }

        private static int Paeth(int a, int b, int c)
        {
            int p = a + b - c;
            int pa = Math.Abs(p - a);
            int pb = Math.Abs(p - b);
            int pc = Math.Abs(p - c);
            return pa <= pb && pa <= pc ? a : (pb <= pc ? b : c);
        }

        private static byte[]? UnzlibExact(byte[] zlibBytes, int expectedLength)
        {
            if (zlibBytes.Length < 6)
            {
                return null;
            }
            byte cmf = zlibBytes[0];
            byte flg = zlibBytes[1];
            if ((cmf & 0x0F) != 8 || (((cmf << 8) | flg) % 31) != 0)
            {
                return null;
            }
            int headerLen = (flg & 0x20) != 0 ? 6 : 2;
            if (zlibBytes.Length < headerLen + 4)
            {
                return null;
            }
            int rawLen = zlibBytes.Length - headerLen - 4;
            using var input = new MemoryStream(zlibBytes, headerLen, rawLen, writable: false);
            using var ds = new DeflateStream(input, CompressionMode.Decompress);
            var output = new byte[expectedLength];
            int filled = 0;
            while (filled < expectedLength)
            {
                int read = ds.Read(output, filled, expectedLength - filled);
                if (read <= 0)
                {
                    break;
                }
                filled += read;
            }
            return filled == expectedLength ? output : null;
        }

        private static (byte R, byte G, byte B)? TryPngGrey16AverageRgb(byte[] data)
        {
            if (data.Length < 33)
            {
                return null;
            }
            if (ReadU32Be(data, 8) != 13u || ReadU32Be(data, 12) != 0x49484452u)
            {
                return null;
            }
            uint widthU = ReadU32Be(data, 16);
            uint heightU = ReadU32Be(data, 20);
            byte bitDepth = data[24];
            byte colorType = data[25];
            byte comp = data[26];
            byte filt = data[27];
            byte interlace = data[28];
            if (colorType != 0 || bitDepth != 16 || comp != 0 || filt != 0 || interlace != 0)
            {
                return null;
            }
            if (widthU == 0 || heightU == 0 || (ulong)widthU * heightU > GlbTextures.MaxDecodeTexturePixels)
            {
                return (128, 128, 128);
            }
            int width = (int)widthU;
            int height = (int)heightU;

            var idatParts = new List<(int Off, int Len)>();
            long totalIdat = 0;
            int pos = 8;
            while (pos + 8 <= data.Length)
            {
                uint len = ReadU32Be(data, pos);
                uint type = ReadU32Be(data, pos + 4);
                if (len > (uint)(data.Length - pos - 12))
                {
                    return null;
                }
                if (type == 0x49444154u && len > 0)
                {
                    idatParts.Add((pos + 8, (int)len));
                    totalIdat += len;
                }
                else if (type == 0x49454E44u)
                {
                    break;
                }
                pos += 12 + (int)len;
            }
            if (totalIdat <= 0 || totalIdat > int.MaxValue)
            {
                return null;
            }

            var idat = new byte[(int)totalIdat];
            int off = 0;
            for (int i = 0; i < idatParts.Count; i++)
            {
                var part = idatParts[i];
                Buffer.BlockCopy(data, part.Off, idat, off, part.Len);
                off += part.Len;
            }

            int rowBytes = width * 2;
            long expectedLong = (long)height * (1 + rowBytes);
            if (expectedLong > int.MaxValue)
            {
                return (128, 128, 128);
            }
            byte[]? inflated = UnzlibExact(idat, (int)expectedLong);
            if (inflated == null)
            {
                return null;
            }

            var prevRow = new byte[rowBytes];
            var currRow = new byte[rowBytes];
            int cursor = 0;
            long sumG = 0;
            for (int y = 0; y < height; y++)
            {
                byte filter = inflated[cursor++];
                int src = cursor;
                cursor += rowBytes;
                if (filter == 0)
                {
                    Buffer.BlockCopy(inflated, src, currRow, 0, rowBytes);
                }
                else if (filter == 1)
                {
                    for (int i = 0; i < rowBytes; i++)
                    {
                        currRow[i] = (byte)((inflated[src + i] + (i >= 2 ? currRow[i - 2] : 0)) & 0xFF);
                    }
                }
                else if (filter == 2)
                {
                    for (int i = 0; i < rowBytes; i++)
                    {
                        currRow[i] = (byte)((inflated[src + i] + prevRow[i]) & 0xFF);
                    }
                }
                else if (filter == 3)
                {
                    for (int i = 0; i < rowBytes; i++)
                    {
                        int left = i >= 2 ? currRow[i - 2] : 0;
                        currRow[i] = (byte)((inflated[src + i] + ((left + prevRow[i]) >> 1)) & 0xFF);
                    }
                }
                else if (filter == 4)
                {
                    for (int i = 0; i < rowBytes; i++)
                    {
                        int left = i >= 2 ? currRow[i - 2] : 0;
                        int upLeft = i >= 2 ? prevRow[i - 2] : 0;
                        currRow[i] = (byte)((inflated[src + i] + Paeth(left, prevRow[i], upLeft)) & 0xFF);
                    }
                }
                else
                {
                    return null;
                }
                for (int x = 0; x < width; x++)
                {
                    sumG += currRow[x * 2]; // high byte = value >> 8
                }
                var tmp = prevRow;
                prevRow = currRow;
                currRow = tmp;
            }
            byte avg = (byte)(sumG / ((long)width * height));
            return (avg, avg, avg);
        }

        private sealed class HuffTable
        {
            public readonly int[] MaxCode;
            public readonly int[] ValOffset;
            public readonly byte[] Vals;

            public HuffTable(int[] maxCode, int[] valOffset, byte[] vals)
            {
                MaxCode = maxCode;
                ValOffset = valOffset;
                Vals = vals;
            }
        }

        private sealed class JpegComponent
        {
            public int Id;
            public int H;
            public int V;
            public int QId;
            public int BlocksX;
            public int BlocksY;
            public int[] Coeffs = Array.Empty<int>();
            public byte[] Pixels = Array.Empty<byte>();
            public int DcPred;
        }

        private static HuffTable BuildHuffTable(byte[] data, int countsOffset, byte[] vals)
        {
            var maxCode = new int[18];
            for (int i = 0; i < maxCode.Length; i++)
            {
                maxCode[i] = -1;
            }
            var valOffset = new int[18];
            int code = 0;
            int valIdx = 0;
            for (int len = 1; len <= 16; len++)
            {
                int cnt = data[countsOffset + len - 1];
                if (cnt > 0)
                {
                    valOffset[len] = valIdx - code;
                    valIdx += cnt;
                    code += cnt;
                    maxCode[len] = code - 1;
                }
                code <<= 1;
            }
            return new HuffTable(maxCode, valOffset, vals);
        }

        /// <summary>libjpeg <c>jpeg_idct_islow</c> exact 13-bit fixed-point 8x8 IDCT.</summary>
        private static void IdctIslow(int[] coeffs, int coeffBase, int[] qt, byte[] output, int outStride, int outOffset)
        {
            var ws = new int[64];
            for (int col = 0; col < 8; col++)
            {
                int c0 = coeffs[coeffBase + col] * qt[col];
                int c1 = coeffs[coeffBase + 8 + col] * qt[8 + col];
                int c2 = coeffs[coeffBase + 16 + col] * qt[16 + col];
                int c3 = coeffs[coeffBase + 24 + col] * qt[24 + col];
                int c4 = coeffs[coeffBase + 32 + col] * qt[32 + col];
                int c5 = coeffs[coeffBase + 40 + col] * qt[40 + col];
                int c6 = coeffs[coeffBase + 48 + col] * qt[48 + col];
                int c7 = coeffs[coeffBase + 56 + col] * qt[56 + col];

                if ((c1 | c2 | c3 | c4 | c5 | c6 | c7) == 0)
                {
                    int dc = c0 << 2;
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

                int z1 = (c2 + c6) * 4433;
                int tmp2 = z1 + c6 * -15137;
                int tmp3 = z1 + c2 * 6270;
                int tmp0 = (c0 + c4) << 13;
                int tmp1 = (c0 - c4) << 13;

                int tmp10 = tmp0 + tmp3;
                int tmp13 = tmp0 - tmp3;
                int tmp11 = tmp1 + tmp2;
                int tmp12 = tmp1 - tmp2;

                tmp0 = c7;
                tmp1 = c5;
                tmp2 = c3;
                tmp3 = c1;

                z1 = tmp0 + tmp3;
                int z2 = tmp1 + tmp2;
                int z3 = tmp0 + tmp2;
                int z4 = tmp1 + tmp3;
                int z5 = (z3 + z4) * 9633;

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

            var vals = new int[8];
            for (int row = 0; row < 8; row++)
            {
                int r = row * 8;
                int w0 = ws[r];
                int w1 = ws[r + 1];
                int w2 = ws[r + 2];
                int w3 = ws[r + 3];
                int w4 = ws[r + 4];
                int w5 = ws[r + 5];
                int w6 = ws[r + 6];
                int w7 = ws[r + 7];
                int dst = outOffset + row * outStride;

                if ((w1 | w2 | w3 | w4 | w5 | w6 | w7) == 0)
                {
                    int dc = ((w0 + 16) >> 5) + 128;
                    if (dc < 0) dc = 0;
                    else if (dc > 255) dc = 255;
                    byte bdc = (byte)dc;
                    for (int k = 0; k < 8; k++) output[dst + k] = bdc;
                    continue;
                }

                int z1 = (w2 + w6) * 4433;
                int tmp2 = z1 + w6 * -15137;
                int tmp3 = z1 + w2 * 6270;
                int tmp0 = (w0 + w4) << 13;
                int tmp1 = (w0 - w4) << 13;

                int tmp10 = tmp0 + tmp3;
                int tmp13 = tmp0 - tmp3;
                int tmp11 = tmp1 + tmp2;
                int tmp12 = tmp1 - tmp2;

                int z3 = w7 + w3;
                int z4 = w5 + w1;
                int z5 = (z3 + z4) * 9633;
                z1 = (w7 + w1) * -7373;
                int z2 = (w5 + w3) * -20995;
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

                for (int k = 0; k < 8; k++)
                {
                    int sample = ((vals[k] + 131072) >> 18) + 128;
                    if (sample < 0) sample = 0;
                    else if (sample > 255) sample = 255;
                    output[dst + k] = (byte)sample;
                }
            }
        }

        private static int ClampCoord(int v, int max) => v < 0 ? 0 : (v > max ? max : v);

        private static int SampleComponent(JpegComponent comp, int x, int y, int maxH, int maxV, int imgW, int imgH)
        {
            int stride = comp.BlocksX * 8;
            int cw = (imgW * comp.H + maxH - 1) / maxH;
            int ch = (imgH * comp.V + maxV - 1) / maxV;
            if (comp.H == maxH && comp.V == maxV)
            {
                return comp.Pixels[y * stride + x];
            }
            if (comp.H * 2 == maxH && comp.V == maxV)
            {
                int cx = x >> 1;
                int near = comp.Pixels[y * stride + ClampCoord(cx, cw - 1)];
                int farIdx = (x & 1) == 0 ? cx - 1 : cx + 1;
                int far = comp.Pixels[y * stride + ClampCoord(farIdx, cw - 1)];
                return (3 * near + far + 2) >> 2;
            }
            if (comp.H * 2 == maxH && comp.V * 2 == maxV)
            {
                int cx = x >> 1;
                int cy = y >> 1;
                int fx = ClampCoord((x & 1) == 0 ? cx - 1 : cx + 1, cw - 1);
                int fy = ClampCoord((y & 1) == 0 ? cy - 1 : cy + 1, ch - 1);
                int nx = ClampCoord(cx, cw - 1);
                int ny = ClampCoord(cy, ch - 1);
                int p00 = comp.Pixels[ny * stride + nx];
                int p10 = comp.Pixels[ny * stride + fx];
                int p01 = comp.Pixels[fy * stride + nx];
                int p11 = comp.Pixels[fy * stride + fx];
                int bias = ((x ^ y) & 1) == 0 ? 8 : 7;
                return (9 * p00 + 3 * p10 + 3 * p01 + p11 + bias) >> 4;
            }
            int sx = ClampCoord((x * comp.H) / maxH, cw - 1);
            int sy = ClampCoord((y * comp.V) / maxV, ch - 1);
            return comp.Pixels[sy * stride + sx];
        }

        private static (byte R, byte G, byte B) DecodeJpegAverageRgb(byte[] data)
        {
            int n = data.Length;
            if (n < 4 || data[0] != 0xFF || data[1] != 0xD8)
            {
                return (128, 128, 128);
            }

            var qTables = new int[4][];
            var dcTables = new HuffTable?[4];
            var acTables = new HuffTable?[4];
            int width = 0;
            int height = 0;
            bool progressive = false;
            int restartInterval = 0;
            int? adobeTransform = null;
            bool hasJfif = false;
            var components = new List<JpegComponent>();
            int maxH = 1;
            int maxV = 1;
            int mcusX = 0;
            int mcusY = 0;

            int pos = 2;
            while (pos < n)
            {
                if (data[pos] != 0xFF)
                {
                    pos++;
                    continue;
                }
                while (pos < n && data[pos] == 0xFF) pos++;
                if (pos >= n) break;
                byte marker = data[pos++];
                if (marker == 0xD9) break;
                if (marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD8)) continue;
                if (pos + 2 > n) return (128, 128, 128);
                int segLen = (data[pos] << 8) | data[pos + 1];
                if (segLen < 2 || pos + segLen > n) return (128, 128, 128);
                int segStart = pos + 2;
                int segEnd = pos + segLen;

                if (marker == 0xE0 && segLen >= 7)
                {
                    if (data[segStart] == 0x4A && data[segStart + 1] == 0x46
                        && data[segStart + 2] == 0x49 && data[segStart + 3] == 0x46
                        && data[segStart + 4] == 0x00)
                    {
                        hasJfif = true;
                    }
                }
                else if (marker == 0xEE && segLen >= 14)
                {
                    if (data[segStart] == 0x41 && data[segStart + 1] == 0x64
                        && data[segStart + 2] == 0x6F && data[segStart + 3] == 0x62
                        && data[segStart + 4] == 0x65)
                    {
                        adobeTransform = data[segStart + 11];
                    }
                }
                else if (marker == 0xDB)
                {
                    int p = segStart;
                    while (p < segEnd)
                    {
                        byte info = data[p++];
                        int prec = info >> 4;
                        int id = info & 0x0F;
                        if (id > 3) return (128, 128, 128);
                        var qt = new int[64];
                        if (prec == 0)
                        {
                            if (p + 64 > segEnd) return (128, 128, 128);
                            for (int k = 0; k < 64; k++) qt[ZigZag[k]] = data[p++];
                        }
                        else if (prec == 1)
                        {
                            if (p + 128 > segEnd) return (128, 128, 128);
                            for (int k = 0; k < 64; k++)
                            {
                                qt[ZigZag[k]] = (data[p] << 8) | data[p + 1];
                                p += 2;
                            }
                        }
                        else
                        {
                            return (128, 128, 128);
                        }
                        qTables[id] = qt;
                    }
                }
                else if (marker == 0xC4)
                {
                    int p = segStart;
                    while (p < segEnd)
                    {
                        if (p + 17 > segEnd) return (128, 128, 128);
                        byte info = data[p++];
                        int cls = info >> 4;
                        int id = info & 0x0F;
                        if ((cls != 0 && cls != 1) || id > 3) return (128, 128, 128);
                        int countsOff = p;
                        p += 16;
                        int total = 0;
                        for (int i = 0; i < 16; i++) total += data[countsOff + i];
                        if (p + total > segEnd) return (128, 128, 128);
                        var vals = new byte[total];
                        if (total > 0)
                        {
                            Buffer.BlockCopy(data, p, vals, 0, total);
                        }
                        p += total;
                        var table = BuildHuffTable(data, countsOff, vals);
                        if (cls == 0) dcTables[id] = table;
                        else acTables[id] = table;
                    }
                }
                else if (marker == 0xDD)
                {
                    if (segLen != 4) return (128, 128, 128);
                    restartInterval = (data[segStart] << 8) | data[segStart + 1];
                }
                else if (marker == 0xC0 || marker == 0xC1 || marker == 0xC2)
                {
                    if (segLen < 8) return (128, 128, 128);
                    progressive = marker == 0xC2;
                    byte precision = data[segStart];
                    if (precision != 8) return (128, 128, 128);
                    height = (data[segStart + 1] << 8) | data[segStart + 2];
                    width = (data[segStart + 3] << 8) | data[segStart + 4];
                    int numComp = data[segStart + 5];
                    if (width <= 0 || height <= 0
                        || (ulong)width * (ulong)height > GlbTextures.MaxDecodeTexturePixels
                        || (numComp != 1 && numComp != 3)
                        || segLen != 8 + numComp * 3)
                    {
                        return (128, 128, 128);
                    }
                    components.Clear();
                    maxH = 1;
                    maxV = 1;
                    for (int i = 0; i < numComp; i++)
                    {
                        int cid = data[segStart + 6 + i * 3];
                        int hv = data[segStart + 7 + i * 3];
                        int qId = data[segStart + 8 + i * 3];
                        int h = hv >> 4;
                        int v = hv & 0x0F;
                        if (h < 1 || h > 4 || v < 1 || v > 4 || qId > 3) return (128, 128, 128);
                        if (h > maxH) maxH = h;
                        if (v > maxV) maxV = v;
                        components.Add(new JpegComponent { Id = cid, H = h, V = v, QId = qId });
                    }
                    mcusX = (width + maxH * 8 - 1) / (maxH * 8);
                    mcusY = (height + maxV * 8 - 1) / (maxV * 8);
                    for (int i = 0; i < components.Count; i++)
                    {
                        var comp = components[i];
                        comp.BlocksX = mcusX * comp.H;
                        comp.BlocksY = mcusY * comp.V;
                        ulong totalBlocks = (ulong)comp.BlocksX * (ulong)comp.BlocksY;
                        if (totalBlocks * 64UL > GlbTextures.MaxDecodeTexturePixels * 4UL
                            || totalBlocks * 64UL > (ulong)int.MaxValue)
                        {
                            return (128, 128, 128);
                        }
                        comp.Coeffs = new int[(int)(totalBlocks * 64UL)];
                    }
                }
                else if (marker == 0xDA)
                {
                    if (components.Count == 0 || segLen < 6) return (128, 128, 128);
                    int ns = data[segStart];
                    if (ns < 1 || ns > components.Count || segLen != 6 + ns * 2) return (128, 128, 128);
                    var scanComps = new (JpegComponent Comp, int DcId, int AcId)[ns];
                    for (int i = 0; i < ns; i++)
                    {
                        int cs = data[segStart + 1 + i * 2];
                        int tdta = data[segStart + 2 + i * 2];
                        JpegComponent? comp = null;
                        for (int j = 0; j < components.Count; j++)
                        {
                            if (components[j].Id == cs)
                            {
                                comp = components[j];
                                break;
                            }
                        }
                        if (comp == null) return (128, 128, 128);
                        int dcId = tdta >> 4;
                        int acId = tdta & 0x0F;
                        if (dcId > 3 || acId > 3) return (128, 128, 128);
                        scanComps[i] = (comp, dcId, acId);
                    }
                    int ss = data[segStart + 1 + ns * 2];
                    int se = data[segStart + 2 + ns * 2];
                    int ahal = data[segStart + 3 + ns * 2];
                    int ah = ahal >> 4;
                    int al = ahal & 0x0F;

                    int scanPos = segEnd;
                    int bitBuf = 0;
                    int bitCnt = 0;
                    bool hitMarker = false;
                    int eobRun = 0;
                    for (int i = 0; i < scanComps.Length; i++) scanComps[i].Comp.DcPred = 0;

                    int NextBit()
                    {
                        if (bitCnt == 0)
                        {
                            if (hitMarker || scanPos >= n) return 0;
                            byte b = data[scanPos++];
                            if (b == 0xFF)
                            {
                                if (scanPos >= n)
                                {
                                    hitMarker = true;
                                    return 0;
                                }
                                byte b2 = data[scanPos];
                                if (b2 == 0x00)
                                {
                                    scanPos++;
                                }
                                else
                                {
                                    hitMarker = true;
                                    scanPos--;
                                    return 0;
                                }
                            }
                            bitBuf = b;
                            bitCnt = 8;
                        }
                        bitCnt--;
                        return (bitBuf >> bitCnt) & 1;
                    }

                    int ReceiveBits(int count)
                    {
                        int v = 0;
                        for (int i = 0; i < count; i++)
                        {
                            v = (v << 1) | NextBit();
                        }
                        return v;
                    }

                    int ReceiveExtend(int count)
                    {
                        if (count == 0) return 0;
                        int v = ReceiveBits(count);
                        return v < (1 << (count - 1)) ? v + (-1 << count) + 1 : v;
                    }

                    int DecodeHuff(HuffTable? table)
                    {
                        if (table == null) throw new InvalidOperationException("missing Huffman table");
                        int code = NextBit();
                        int len = 1;
                        while (len <= 16 && code > table.MaxCode[len])
                        {
                            code = (code << 1) | NextBit();
                            len++;
                        }
                        if (len > 16) throw new InvalidOperationException("bad Huffman code");
                        return table.Vals[code + table.ValOffset[len]];
                    }

                    void ConsumeRestartIfDue(int mcuCount)
                    {
                        if (restartInterval > 0 && mcuCount > 0 && mcuCount % restartInterval == 0)
                        {
                            bitBuf = 0;
                            bitCnt = 0;
                            hitMarker = false;
                            eobRun = 0;
                            for (int i = 0; i < scanComps.Length; i++) scanComps[i].Comp.DcPred = 0;
                            while (scanPos + 1 < n && data[scanPos] == 0xFF && data[scanPos + 1] == 0xFF)
                            {
                                scanPos++;
                            }
                            if (scanPos + 1 < n && data[scanPos] == 0xFF
                                && data[scanPos + 1] >= 0xD0 && data[scanPos + 1] <= 0xD7)
                            {
                                scanPos += 2;
                            }
                        }
                    }

                    void DecodeBlock((JpegComponent Comp, int DcId, int AcId) sc, int blockIdx)
                    {
                        int bOffset = blockIdx * 64;
                        int[] coeffs = sc.Comp.Coeffs;
                        if (!progressive)
                        {
                            int t = DecodeHuff(dcTables[sc.DcId]);
                            int diff = ReceiveExtend(t);
                            sc.Comp.DcPred += diff;
                            coeffs[bOffset] = sc.Comp.DcPred;
                            int k = 1;
                            while (k < 64)
                            {
                                int rs = DecodeHuff(acTables[sc.AcId]);
                                int r = rs >> 4;
                                int s = rs & 0x0F;
                                if (s == 0)
                                {
                                    if (r == 15)
                                    {
                                        k += 16;
                                        continue;
                                    }
                                    break;
                                }
                                k += r;
                                if (k >= 64) break;
                                coeffs[bOffset + ZigZag[k]] = ReceiveExtend(s);
                                k++;
                            }
                        }
                        else if (ss == 0)
                        {
                            if (ah == 0)
                            {
                                int t = DecodeHuff(dcTables[sc.DcId]);
                                int diff = ReceiveExtend(t);
                                sc.Comp.DcPred += diff;
                                coeffs[bOffset] = sc.Comp.DcPred << al;
                            }
                            else if (NextBit() != 0)
                            {
                                coeffs[bOffset] |= 1 << al;
                            }
                        }
                        else if (ah == 0)
                        {
                            if (eobRun > 0)
                            {
                                eobRun--;
                                return;
                            }
                            int k = ss;
                            while (k <= se)
                            {
                                int rs = DecodeHuff(acTables[sc.AcId]);
                                int r = rs >> 4;
                                int s = rs & 0x0F;
                                if (s == 0)
                                {
                                    if (r == 15)
                                    {
                                        k += 16;
                                        continue;
                                    }
                                    eobRun = (1 << r) + (r > 0 ? ReceiveBits(r) : 0) - 1;
                                    break;
                                }
                                k += r;
                                if (k > se) break;
                                coeffs[bOffset + ZigZag[k]] = ReceiveExtend(s) << al;
                                k++;
                            }
                        }
                        else
                        {
                            int p1 = 1 << al;
                            int m1 = -1 << al;
                            int k = ss;
                            if (eobRun == 0)
                            {
                                while (k <= se)
                                {
                                    int rs = DecodeHuff(acTables[sc.AcId]);
                                    int r = rs >> 4;
                                    int s = rs & 0x0F;
                                    int newCoeff = 0;
                                    if (s != 0)
                                    {
                                        newCoeff = NextBit() != 0 ? p1 : m1;
                                    }
                                    else if (r != 15)
                                    {
                                        eobRun = (1 << r) + (r > 0 ? ReceiveBits(r) : 0);
                                        break;
                                    }
                                    while (k <= se)
                                    {
                                        int zIdx = bOffset + ZigZag[k];
                                        if (coeffs[zIdx] != 0)
                                        {
                                            if (NextBit() != 0 && (coeffs[zIdx] & p1) == 0)
                                            {
                                                coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
                                            }
                                        }
                                        else
                                        {
                                            if (r == 0) break;
                                            r--;
                                        }
                                        k++;
                                    }
                                    if (newCoeff != 0 && k <= se)
                                    {
                                        coeffs[bOffset + ZigZag[k]] = newCoeff;
                                    }
                                    k++;
                                }
                            }
                            if (eobRun > 0)
                            {
                                while (k <= se)
                                {
                                    int zIdx = bOffset + ZigZag[k];
                                    if (coeffs[zIdx] != 0 && NextBit() != 0 && (coeffs[zIdx] & p1) == 0)
                                    {
                                        coeffs[zIdx] += coeffs[zIdx] >= 0 ? p1 : m1;
                                    }
                                    k++;
                                }
                                eobRun--;
                            }
                        }
                    }

                    try
                    {
                        if (ns == 1)
                        {
                            var sc = scanComps[0];
                            var comp = sc.Comp;
                            int blocksW = (int)Math.Ceiling(width / ((maxH / (double)comp.H) * 8.0));
                            int blocksH = (int)Math.Ceiling(height / ((maxV / (double)comp.V) * 8.0));
                            int mcuIdx = 0;
                            for (int by = 0; by < blocksH; by++)
                            {
                                for (int bx = 0; bx < blocksW; bx++)
                                {
                                    ConsumeRestartIfDue(mcuIdx++);
                                    DecodeBlock(sc, by * comp.BlocksX + bx);
                                }
                            }
                        }
                        else
                        {
                            int mcuIdx = 0;
                            for (int my = 0; my < mcusY; my++)
                            {
                                for (int mx = 0; mx < mcusX; mx++)
                                {
                                    ConsumeRestartIfDue(mcuIdx++);
                                    for (int si = 0; si < scanComps.Length; si++)
                                    {
                                        var sc = scanComps[si];
                                        var comp = sc.Comp;
                                        for (int vy = 0; vy < comp.V; vy++)
                                        {
                                            for (int hx = 0; hx < comp.H; hx++)
                                            {
                                                int bx = mx * comp.H + hx;
                                                int by = my * comp.V + vy;
                                                DecodeBlock(sc, by * comp.BlocksX + bx);
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    catch
                    {
                        return (128, 128, 128);
                    }
                    pos = scanPos;
                    continue;
                }

                pos = segEnd;
            }

            if (width <= 0 || height <= 0 || components.Count == 0)
            {
                return (128, 128, 128);
            }

            for (int ci = 0; ci < components.Count; ci++)
            {
                var comp = components[ci];
                int[]? qt = qTables[comp.QId];
                if (qt == null) return (128, 128, 128);
                int stride = comp.BlocksX * 8;
                comp.Pixels = new byte[stride * comp.BlocksY * 8];
                for (int by = 0; by < comp.BlocksY; by++)
                {
                    for (int bx = 0; bx < comp.BlocksX; bx++)
                    {
                        int blockIdx = by * comp.BlocksX + bx;
                        IdctIslow(comp.Coeffs, blockIdx * 64, qt, comp.Pixels, stride, by * 8 * stride + bx * 8);
                    }
                }
            }

            long count = (long)width * height;
            if (components.Count == 1)
            {
                var c0 = components[0];
                int stride = c0.BlocksX * 8;
                long sumG = 0;
                for (int y = 0; y < height; y++)
                {
                    int row = y * stride;
                    for (int x = 0; x < width; x++)
                    {
                        sumG += c0.Pixels[row + x];
                    }
                }
                byte avg = (byte)(sumG / count);
                return (avg, avg, avg);
            }

            bool isRgb = !hasJfif
                && (adobeTransform == 0
                    || (adobeTransform == null
                        && components[0].Id == 0x52
                        && components[1].Id == 0x47
                        && components[2].Id == 0x42));

            long sumR = 0;
            long sumG3 = 0;
            long sumB = 0;
            for (int y = 0; y < height; y++)
            {
                for (int x = 0; x < width; x++)
                {
                    int c0 = SampleComponent(components[0], x, y, maxH, maxV, width, height);
                    int c1 = SampleComponent(components[1], x, y, maxH, maxV, width, height);
                    int c2 = SampleComponent(components[2], x, y, maxH, maxV, width, height);
                    if (isRgb)
                    {
                        sumR += c0;
                        sumG3 += c1;
                        sumB += c2;
                    }
                    else
                    {
                        int cb = c1 - 128;
                        int cr = c2 - 128;
                        int r = c0 + ((91881 * cr + 32768) >> 16);
                        int g = c0 - ((22554 * cb + 46802 * cr + 32768) >> 16);
                        int b = c0 + ((116130 * cb + 32768) >> 16);
                        if (r < 0) r = 0;
                        else if (r > 255) r = 255;
                        if (g < 0) g = 0;
                        else if (g > 255) g = 255;
                        if (b < 0) b = 0;
                        else if (b > 255) b = 255;
                        sumR += r;
                        sumG3 += g;
                        sumB += b;
                    }
                }
            }
            return ((byte)(sumR / count), (byte)(sumG3 / count), (byte)(sumB / count));
        }

        /// <summary>
        /// Compute average RGB <c>(R, G, B)</c> of a PNG or JPEG image buffer, falling back
        /// to <c>(128, 128, 128)</c> on corrupt or unsupported streams.
        /// </summary>
        public static (byte R, byte G, byte B) AverageTextureRgb(byte[] imageBytes)
        {
            try
            {
                if (imageBytes.Length >= 8
                    && imageBytes[0] == 0x89 && imageBytes[1] == 0x50
                    && imageBytes[2] == 0x4E && imageBytes[3] == 0x47)
                {
                    var grey16 = TryPngGrey16AverageRgb(imageBytes);
                    if (grey16.HasValue)
                    {
                        return grey16.Value;
                    }
                    var (width, height, rgba) = GlbTextures.DecodePngRgba(imageBytes);
                    long count = (long)width * height;
                    if (count <= 0 || rgba.Length != count * 4)
                    {
                        return (128, 128, 128);
                    }
                    long sr = 0;
                    long sg = 0;
                    long sb = 0;
                    for (int i = 0; i < rgba.Length; i += 4)
                    {
                        sr += rgba[i];
                        sg += rgba[i + 1];
                        sb += rgba[i + 2];
                    }
                    return ((byte)(sr / count), (byte)(sg / count), (byte)(sb / count));
                }
                if (imageBytes.Length >= 3
                    && imageBytes[0] == 0xFF && imageBytes[1] == 0xD8 && imageBytes[2] == 0xFF)
                {
                    return DecodeJpegAverageRgb(imageBytes);
                }
                return (128, 128, 128);
            }
            catch
            {
                return (128, 128, 128);
            }
        }
    }
}
