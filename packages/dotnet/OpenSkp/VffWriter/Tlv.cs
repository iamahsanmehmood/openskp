using System;
using System.Collections.Generic;
using System.Text;

namespace OpenSkp.VffWriter
{
    /// <summary>
    /// Minimal record-tree node for the SketchUp VFF <c>model.dat</c> format.
    /// Every VFF record is <c>&lt;tag:u16le&gt;&lt;length:u32le&gt;&lt;payload&gt;</c>.
    /// A container's payload is an exact tiling of child records; unknown tags stay
    /// opaque bytes so existing template records survive a round trip byte-for-byte.
    /// </summary>
    internal sealed class VffRecord
    {
        public ushort Tag { get; }
        public byte[] Payload { get; set; }
        public List<VffRecord>? Children { get; set; }

        public VffRecord(int tag, byte[]? payload = null, List<VffRecord>? children = null)
        {
            if (tag < 0 || tag > 0xFFFF)
            {
                throw new ArgumentOutOfRangeException(nameof(tag), $"record tag out of range: {tag}");
            }
            Tag = (ushort)tag;
            if (children != null)
            {
                Payload = Array.Empty<byte>();
                Children = children;
            }
            else
            {
                Payload = payload ?? Array.Empty<byte>();
                Children = null;
            }
        }

        public bool IsContainer => Children != null;

        private long EncodedByteLength()
        {
            if (Children == null)
            {
                return 6L + Payload.Length;
            }
            long bodyLen = 0;
            for (int i = 0; i < Children.Count; i++)
            {
                bodyLen += Children[i].EncodedByteLength();
            }
            if (bodyLen > 0xFFFFFFFFL)
            {
                throw new InvalidOperationException("TLV record payload exceeds 4 GiB");
            }
            return 6L + bodyLen;
        }

        private int WriteInto(byte[] dst, int offset)
        {
            if (Children == null)
            {
                int len = Payload.Length;
                VffTlv.WriteU16Le(dst, offset, Tag);
                VffTlv.WriteU32Le(dst, offset + 2, (uint)len);
                if (len > 0)
                {
                    Buffer.BlockCopy(Payload, 0, dst, offset + 6, len);
                }
                return offset + 6 + len;
            }
            int start = offset;
            int cursor = offset + 6;
            for (int i = 0; i < Children.Count; i++)
            {
                cursor = Children[i].WriteInto(dst, cursor);
            }
            int bodyLen = cursor - (start + 6);
            VffTlv.WriteU16Le(dst, start, Tag);
            VffTlv.WriteU32Le(dst, start + 2, (uint)bodyLen);
            return cursor;
        }

        public byte[] Value()
        {
            if (Children == null)
            {
                return Payload;
            }
            return VffTlv.EncodeRecords(Children);
        }

        public byte[] Encode()
        {
            long total = EncodedByteLength();
            if (total > int.MaxValue)
            {
                throw new InvalidOperationException("TLV record exceeds maximum array length");
            }
            var output = new byte[(int)total];
            WriteInto(output, 0);
            return output;
        }

        public VffRecord? Child(int tag)
        {
            if (Children == null)
            {
                return null;
            }
            for (int i = 0; i < Children.Count; i++)
            {
                if (Children[i].Tag == tag)
                {
                    return Children[i];
                }
            }
            return null;
        }

        public List<VffRecord> ChildrenWith(int tag)
        {
            var result = new List<VffRecord>();
            if (Children == null)
            {
                return result;
            }
            for (int i = 0; i < Children.Count; i++)
            {
                if (Children[i].Tag == tag)
                {
                    result.Add(Children[i]);
                }
            }
            return result;
        }
    }

    internal static class VffTlv
    {
        private static readonly UTF8Encoding Utf8Strict = new UTF8Encoding(false, true);
        private static readonly UTF8Encoding Utf8Lenient = new UTF8Encoding(false, false);

        public static byte[] Utf8Encode(string text)
        {
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= text.Length || !char.IsLowSurrogate(text[i + 1]))
                    {
                        throw new ArgumentException("string contains an unpaired UTF-16 surrogate", nameof(text));
                    }
                    i++;
                }
                else if (char.IsLowSurrogate(ch))
                {
                    throw new ArgumentException("string contains an unpaired UTF-16 surrogate", nameof(text));
                }
            }
            return Utf8Strict.GetBytes(text);
        }

        public static string Utf8Decode(byte[] bytes, bool strict = false)
        {
            return (strict ? Utf8Strict : Utf8Lenient).GetString(bytes);
        }

        public static string Utf8Decode(byte[] bytes, int index, int count, bool strict = false)
        {
            return (strict ? Utf8Strict : Utf8Lenient).GetString(bytes, index, count);
        }

        public static byte[] ConcatBytes(IReadOnlyList<byte[]> parts)
        {
            if (parts.Count == 0)
            {
                return Array.Empty<byte>();
            }
            if (parts.Count == 1)
            {
                return parts[0];
            }
            int total = 0;
            for (int i = 0; i < parts.Count; i++)
            {
                total += parts[i].Length;
            }
            var output = new byte[total];
            int offset = 0;
            for (int i = 0; i < parts.Count; i++)
            {
                byte[] part = parts[i];
                if (part.Length > 0)
                {
                    Buffer.BlockCopy(part, 0, output, offset, part.Length);
                    offset += part.Length;
                }
            }
            return output;
        }

        public static byte[] ConcatBytes(params byte[][] parts) => ConcatBytes((IReadOnlyList<byte[]>)parts);

        public static ushort ReadU16Le(byte[] data, int offset)
        {
            return (ushort)(data[offset] | (data[offset + 1] << 8));
        }

        public static uint ReadU32Le(byte[] data, int offset)
        {
            return (uint)(data[offset]
                | (data[offset + 1] << 8)
                | (data[offset + 2] << 16)
                | (data[offset + 3] << 24));
        }

        public static double ReadF64Le(byte[] data, int offset)
        {
            long bits = 0;
            for (int i = 0; i < 8; i++)
            {
                bits |= (long)data[offset + i] << (8 * i);
            }
            return BitConverter.Int64BitsToDouble(bits);
        }

        public static void WriteU16Le(byte[] dst, int offset, ushort value)
        {
            dst[offset] = (byte)(value & 0xFF);
            dst[offset + 1] = (byte)((value >> 8) & 0xFF);
        }

        public static void WriteU32Le(byte[] dst, int offset, uint value)
        {
            dst[offset] = (byte)(value & 0xFF);
            dst[offset + 1] = (byte)((value >> 8) & 0xFF);
            dst[offset + 2] = (byte)((value >> 16) & 0xFF);
            dst[offset + 3] = (byte)((value >> 24) & 0xFF);
        }

        public static void WriteU32Be(byte[] dst, int offset, uint value)
        {
            dst[offset] = (byte)((value >> 24) & 0xFF);
            dst[offset + 1] = (byte)((value >> 16) & 0xFF);
            dst[offset + 2] = (byte)((value >> 8) & 0xFF);
            dst[offset + 3] = (byte)(value & 0xFF);
        }

        public static void WriteI32Le(byte[] dst, int offset, int value) => WriteU32Le(dst, offset, unchecked((uint)value));

        public static void WriteU64Le(byte[] dst, int offset, ulong value)
        {
            for (int i = 0; i < 8; i++)
            {
                dst[offset + i] = (byte)((value >> (8 * i)) & 0xFF);
            }
        }

        public static void WriteF64Le(byte[] dst, int offset, double value)
        {
            long bits = BitConverter.DoubleToInt64Bits(value);
            for (int i = 0; i < 8; i++)
            {
                dst[offset + i] = (byte)((bits >> (8 * i)) & 0xFF);
            }
        }

        public static VffRecord Record(int tag, byte[]? payload = null) => new VffRecord(tag, payload ?? Array.Empty<byte>());

        public static byte[] U8(int value) => new[] { (byte)(value & 0xFF) };

        public static byte[] U16(int value)
        {
            var output = new byte[2];
            WriteU16Le(output, 0, (ushort)(value & 0xFFFF));
            return output;
        }

        public static byte[] U32(uint value)
        {
            var output = new byte[4];
            WriteU32Le(output, 0, value);
            return output;
        }

        public static byte[] U32(int value) => U32(unchecked((uint)value));

        public static byte[] I32(int value)
        {
            var output = new byte[4];
            WriteI32Le(output, 0, value);
            return output;
        }

        public static byte[] U64(ulong value)
        {
            var output = new byte[8];
            WriteU64Le(output, 0, value);
            return output;
        }

        public static byte[] F32(float value)
        {
            var bytes = BitConverter.GetBytes(value);
            if (!BitConverter.IsLittleEndian)
            {
                Array.Reverse(bytes);
            }
            return bytes;
        }

        public static byte[] F64s(params double[] values)
        {
            var output = new byte[values.Length * 8];
            for (int i = 0; i < values.Length; i++)
            {
                WriteF64Le(output, i * 8, values[i]);
            }
            return output;
        }

        public static byte[] F64s(IReadOnlyList<double> values)
        {
            var output = new byte[values.Count * 8];
            for (int i = 0; i < values.Count; i++)
            {
                WriteF64Le(output, i * 8, values[i]);
            }
            return output;
        }

        public static byte[] Varint(long value)
        {
            if (value < 0)
            {
                throw new ArgumentOutOfRangeException(nameof(value), "ids are unsigned");
            }
            if (value == 0)
            {
                return new byte[] { 0 };
            }
            var bytes = new List<byte>(8);
            ulong rem = (ulong)value;
            while (rem > 0)
            {
                bytes.Add((byte)(rem & 0xFF));
                rem >>= 8;
            }
            return bytes.ToArray();
        }

        public static int ReadVarint(byte[] payload)
        {
            ulong acc = 0;
            for (int i = payload.Length - 1; i >= 0; i--)
            {
                acc = (acc << 8) | payload[i];
            }
            return checked((int)acc);
        }

        public static byte[] IdList(IEnumerable<int> ids)
        {
            var parts = new List<byte[]>();
            foreach (int id in ids)
            {
                byte[] encoded = Varint(id);
                var entry = new byte[1 + encoded.Length];
                entry[0] = (byte)encoded.Length;
                Buffer.BlockCopy(encoded, 0, entry, 1, encoded.Length);
                parts.Add(entry);
            }
            return ConcatBytes(parts);
        }

        private static List<VffRecord>? TryParse(
            byte[] data,
            int start,
            int end,
            HashSet<int> containers,
            int depth)
        {
            if (depth > 64)
            {
                return null;
            }
            var records = new List<VffRecord>();
            int pos = start;
            while (pos < end)
            {
                if (end - pos < 6)
                {
                    return null;
                }
                ushort tag = ReadU16Le(data, pos);
                uint size = ReadU32Le(data, pos + 2);
                int bodyStart = pos + 6;
                long bodyEndLong = bodyStart + (long)size;
                if (bodyEndLong > end)
                {
                    return null;
                }
                int bodyEnd = (int)bodyEndLong;
                List<VffRecord>? children = null;
                if (size > 0 && containers.Contains(tag))
                {
                    children = TryParse(data, bodyStart, bodyEnd, containers, depth + 1);
                }
                if (children == null)
                {
                    var slice = new byte[size];
                    if (size > 0)
                    {
                        Buffer.BlockCopy(data, bodyStart, slice, 0, (int)size);
                    }
                    records.Add(new VffRecord(tag, slice));
                }
                else
                {
                    records.Add(new VffRecord(tag, null, children));
                }
                pos = bodyEnd;
            }
            return records;
        }

        public static List<VffRecord> ParseRecords(
            byte[] data,
            IEnumerable<int>? containers = null,
            bool strict = true)
        {
            var containerSet = containers is HashSet<int> hs
                ? hs
                : (containers != null ? new HashSet<int>(containers) : new HashSet<int>());
            var records = TryParse(data, 0, data.Length, containerSet, 0);
            if (records == null)
            {
                if (strict)
                {
                    throw new InvalidOperationException("data does not decode as VFF records");
                }
                var copy = new byte[data.Length];
                Buffer.BlockCopy(data, 0, copy, 0, data.Length);
                return new List<VffRecord> { new VffRecord(0, copy) };
            }
            return records;
        }

        public static byte[] EncodeRecords(IReadOnlyList<VffRecord> records)
        {
            var parts = new byte[records.Count][];
            for (int i = 0; i < records.Count; i++)
            {
                parts[i] = records[i].Encode();
            }
            return ConcatBytes(parts);
        }

        public static (double X, double Y, double Z) NewellNormal(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            double nx = 0.0;
            double ny = 0.0;
            double nz = 0.0;
            int count = points.Count;
            for (int i = 0; i < count; i++)
            {
                var p1 = points[i];
                var p2 = points[(i + 1) % count];
                nx += (p1.Y - p2.Y) * (p1.Z + p2.Z);
                ny += (p1.Z - p2.Z) * (p1.X + p2.X);
                nz += (p1.X - p2.X) * (p1.Y + p2.Y);
            }
            return (nx, ny, nz);
        }

        private const double SplitF64 = 134217729.0; // 2^27 + 1 for Veltkamp-Dekker float64 splitting

        private static (double Sum, double Err) TwoSum(double a, double b)
        {
            double s = a + b;
            double v = s - a;
            return (s, (a - (s - v)) + (b - v));
        }

        private static (double Prod, double Err) TwoProd(double a, double b)
        {
            double p = a * b;
            double ca = SplitF64 * a;
            double ah = ca - (ca - a);
            double al = a - ah;
            double cb = SplitF64 * b;
            double bh = cb - (cb - b);
            double bl = b - bh;
            return (p, (((ah * bh - p) + ah * bl) + al * bh) + al * bl);
        }

        public static bool IsFinite(double value) => !double.IsNaN(value) && !double.IsInfinity(value);

        /// <summary>Neumaier compensated 3-term float64 sum (matches Python 3.12+ <c>sum((a, b, c))</c>).</summary>
        public static double Sum3(double a, double b, double c)
        {
            if (!IsFinite(a) || !IsFinite(b) || !IsFinite(c))
            {
                return a + b + c;
            }
            double s = a;
            double cs = 0.0;
            double t = s + b;
            cs += Math.Abs(s) >= Math.Abs(b) ? (s - t) + b : (b - t) + s;
            s = t;
            t = s + c;
            cs += Math.Abs(s) >= Math.Abs(c) ? (s - t) + c : (c - t) + s;
            s = t;
            return s + cs;
        }

        private static double Pow2Int(int exp)
        {
            // Exact binary power of 2 for -1022 <= exp <= 1023.
            long bits = (long)(exp + 1023) << 52;
            return BitConverter.Int64BitsToDouble(bits);
        }

        private static int BinaryExponent(double positiveFinite)
        {
            ulong bits = (ulong)BitConverter.DoubleToInt64Bits(positiveFinite);
            int rawExp = (int)((bits >> 52) & 0x7FFUL);
            if (rawExp > 0)
            {
                return rawExp - 1023;
            }
            // Subnormal: scale up by 2^54 and adjust.
            double scaled = positiveFinite * Pow2Int(54);
            ulong sbits = (ulong)BitConverter.DoubleToInt64Bits(scaled);
            int sExp = (int)((sbits >> 52) & 0x7FFUL);
            return (sExp - 1023) - 54;
        }

        /// <summary>Compensated 3D Euclidean norm (matches Python <c>math.hypot(x, y, z)</c> to 0.5 ULP).</summary>
        public static double Hypot3(double x, double y, double z)
        {
            if (double.IsInfinity(x) || double.IsInfinity(y) || double.IsInfinity(z))
            {
                return double.PositiveInfinity;
            }
            if (double.IsNaN(x) || double.IsNaN(y) || double.IsNaN(z))
            {
                return double.NaN;
            }
            double ax = Math.Abs(x);
            double ay = Math.Abs(y);
            double az = Math.Abs(z);
            double max = Math.Max(ax, Math.Max(ay, az));
            if (max == 0.0)
            {
                return 0.0;
            }
            int exp = BinaryExponent(max);
            if (exp < -1022) exp = -1022;
            if (exp > 1022) exp = 1022;
            double scale = Pow2Int(-exp);
            double sx = ax * scale;
            double sy = ay * scale;
            double sz = az * scale;
            var (p1, e1) = TwoProd(sx, sx);
            var (p2, e2) = TwoProd(sy, sy);
            var (p3, e3) = TwoProd(sz, sz);
            var (s1, se1) = TwoSum(p1, p2);
            var (s2, se2) = TwoSum(s1, p3);
            double lo = e1 + e2 + e3 + se1 + se2;
            double hi = Math.Sqrt(s2);
            var (h2, he2) = TwoProd(hi, hi);
            double rem = s2 - h2 - he2 + lo;
            return (hi + rem / (2.0 * hi)) * Pow2Int(exp);
        }

        public static (double X, double Y, double Z) UnitNormal((double X, double Y, double Z) normal)
        {
            double length = Math.Sqrt(Sum3(normal.X * normal.X, normal.Y * normal.Y, normal.Z * normal.Z));
            if (length == 0.0)
            {
                throw new InvalidOperationException("degenerate polygon: zero-area normal");
            }
            return (normal.X / length, normal.Y / length, normal.Z / length);
        }
    }
}
