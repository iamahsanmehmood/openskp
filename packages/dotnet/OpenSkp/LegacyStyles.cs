using System;
using System.Collections.Generic;
using System.Globalization;

namespace OpenSkp
{
    /// <summary>Classic (SketchUp 2020 and older) model styles (<c>CSkpStyle</c> objects in the file tail; #739).</summary>
    internal static class LegacyStyles
    {
        private const int GuidLen = 16;

        private static int PopCount8(byte b)
        {
            int x = b;
            x = x - ((x >> 1) & 0x55);
            x = (x & 0x33) + ((x >> 2) & 0x33);
            return (x + (x >> 4)) & 0x0F;
        }

        private static string SpellRyuGeneral(string rawDigits, int exp10, bool neg)
        {
            string digits = rawDigits.TrimEnd('0');
            if (digits.Length == 0) digits = "0";
            string sciMant = digits.Length == 1 ? digits : digits[0] + "." + digits.Substring(1);
            char expSign = exp10 >= 0 ? '+' : '-';
            string sci = $"{sciMant}e{expSign}{Math.Abs(exp10):D2}";
            string chosen = sci;
            if (exp10 >= -10 && exp10 <= 30)
            {
                int dlen = digits.Length;
                string fixedStr;
                if (exp10 >= dlen - 1)
                {
                    fixedStr = digits + new string('0', exp10 - dlen + 1);
                }
                else if (exp10 >= 0)
                {
                    int split = exp10 + 1;
                    fixedStr = digits.Substring(0, split) + "." + digits.Substring(split);
                }
                else
                {
                    fixedStr = "0." + new string('0', -exp10 - 1) + digits;
                }
                if (fixedStr.Length <= sci.Length) chosen = fixedStr;
            }
            return neg ? "-" + chosen : chosen;
        }

        private static string SpellF32(uint bits, float val)
        {
            bool neg = (bits >> 31) != 0;
            if (float.IsNaN(val)) return "nan";
            if (float.IsInfinity(val)) return neg ? "-inf" : "inf";
            float aval = Math.Abs(val);
            if (aval == 0f) return neg ? "-0" : "0";
            for (int prec = 1; prec <= 9; prec++)
            {
                string cand = aval.ToString("E" + (prec - 1), CultureInfo.InvariantCulture);
                if (float.TryParse(cand, NumberStyles.Float, CultureInfo.InvariantCulture, out float parsed) && parsed == aval)
                {
                    int eIdx = cand.IndexOf('E');
                    string mant = cand.Substring(0, eIdx).Replace(".", "");
                    int exp10 = int.Parse(cand.Substring(eIdx + 1), CultureInfo.InvariantCulture);
                    return SpellRyuGeneral(mant, exp10, neg);
                }
            }
            string fallback = aval.ToString("E8", CultureInfo.InvariantCulture);
            int feIdx = fallback.IndexOf('E');
            return SpellRyuGeneral(fallback.Substring(0, feIdx).Replace(".", ""), int.Parse(fallback.Substring(feIdx + 1), CultureInfo.InvariantCulture), neg);
        }

        private static string SpellF64(ulong bits, double val)
        {
            bool neg = (bits >> 63) != 0;
            if (double.IsNaN(val)) return "nan";
            if (double.IsInfinity(val)) return neg ? "-inf" : "inf";
            double aval = Math.Abs(val);
            if (aval == 0.0) return neg ? "-0" : "0";
            for (int prec = 1; prec <= 17; prec++)
            {
                string cand = aval.ToString("E" + (prec - 1), CultureInfo.InvariantCulture);
                if (double.TryParse(cand, NumberStyles.Float, CultureInfo.InvariantCulture, out double parsed) && parsed == aval)
                {
                    int eIdx = cand.IndexOf('E');
                    string mant = cand.Substring(0, eIdx).Replace(".", "");
                    int exp10 = int.Parse(cand.Substring(eIdx + 1), CultureInfo.InvariantCulture);
                    return SpellRyuGeneral(mant, exp10, neg);
                }
            }
            string fallback = aval.ToString("E16", CultureInfo.InvariantCulture);
            int feIdx = fallback.IndexOf('E');
            return SpellRyuGeneral(fallback.Substring(0, feIdx).Replace(".", ""), int.Parse(fallback.Substring(feIdx + 1), CultureInfo.InvariantCulture), neg);
        }

        private static string? ReadStyleValue(LR r, uint type)
        {
            switch (type)
            {
                case 1:
                    if (r.Pos + 1 > r.Data.Length) return null;
                    return r.U8() != 0 ? "1" : "0";
                case 3:
                    if (r.Pos + 2 > r.Data.Length) return null;
                    return r.I16().ToString(CultureInfo.InvariantCulture);
                case 4:
                case 5:
                    if (r.Pos + 4 > r.Data.Length) return null;
                    return r.I32().ToString(CultureInfo.InvariantCulture);
                case 6:
                    {
                        if (r.Pos + 4 > r.Data.Length) return null;
                        uint bits = Tlv.ReadU32(r.Data, r.Pos);
                        float val = r.F32();
                        return SpellF32(bits, val);
                    }
                case 7:
                    {
                        if (r.Pos + 8 > r.Data.Length) return null;
                        ulong lo = Tlv.ReadU32(r.Data, r.Pos);
                        ulong hi = Tlv.ReadU32(r.Data, r.Pos + 4);
                        ulong bits = lo | (hi << 32);
                        double val = r.F64();
                        return SpellF64(bits, val);
                    }
                default:
                    return null;
            }
        }

        private static bool StyleHeadPrecedes(byte[] data, int at)
        {
            const string kClass = "CSkpStyle";
            bool TagEndsAt(int q)
            {
                if (q < 2) return false;
                if ((data[q - 1] & 0x80) != 0) return data[q - 1] != 0xFF || data[q - 2] != 0xFF;
                return q >= kClass.Length && LegacyBytes.MatchesAscii(data, q - kClass.Length, kClass);
            }
            bool NullAttrsEndAt(int q) => q >= 2 && data[q - 1] == 0 && data[q - 2] == 0 && TagEndsAt(q - 2);

            if (at < GuidLen) return false;
            int guid = at - GuidLen;
            if (NullAttrsEndAt(guid)) return true;
            for (int k = 0; k <= 8 && guid >= k + 1; k++)
            {
                if (PopCount8(data[guid - k - 1]) == k && NullAttrsEndAt(guid - k - 1)) return true;
            }
            return false;
        }

        private static string? ReadStyleString(LR r)
        {
            int p = r.Pos;
            byte[] d = r.Data;
            if (p + 4 > d.Length || d[p] != 0xFF || d[p + 1] != 0xFE || d[p + 2] != 0xFF) return null;
            int chars = d[p + 3];
            int hdr = 4;
            if (chars == 255)
            {
                if (p + 6 > d.Length) return null;
                chars = Tlv.ReadU16(d, p + 4);
                hdr = 6;
            }
            if (chars > 4096 || p + hdr + chars * 2 > d.Length) return null;
            return r.Utf16();
        }

        private static (Geometry.RawStyle Style, int End)? ReadModelStyle(byte[] data, int at)
        {
            if (!StyleHeadPrecedes(data, at)) return null;
            try
            {
                var r = new LR(data, at);
                if (ReadStyleString(r) == null) return null;
                if (r.Pos + 4 > data.Length) return null;
                r.U32();
                string? name = ReadStyleString(r);
                if (name == null) return null;
                string? description = ReadStyleString(r);
                if (description == null) return null;
                if (r.Pos + 4 > data.Length) return null;
                uint count = r.U32();
                if (count < 8 || count > 512) return null;
                var style = new Geometry.RawStyle
                {
                    Name = name,
                    Description = description,
                };
                uint lastId = 0;
                for (uint i = 0; i < count; i++)
                {
                    if (r.Pos + 8 > data.Length) return null;
                    uint id = r.U32();
                    uint values = r.U32();
                    if (id < 1000 || id > 0xFFFF || id <= lastId || values > 4) return null;
                    lastId = id;
                    for (uint j = 0; j < values; j++)
                    {
                        if (r.Pos + 4 > data.Length) return null;
                        uint type = r.U32();
                        int valueAt = r.Pos;
                        string? value = ReadStyleValue(r, type);
                        if (value == null) return null;
                        if (j > 0) continue;
                        if ((id == 2002 || id == 2003) && (type == 4 || type == 5))
                        {
                            uint n = Tlv.ReadU32(data, valueAt);
                            var c = ((int)(n & 0xFF), (int)((n >> 8) & 0xFF), (int)((n >> 16) & 0xFF));
                            if (id == 2002) style.FrontColor = c;
                            else style.BackColor = c;
                        }
                        style.Items[(int)id] = new StyleItem { Type = (int)type, Value = value };
                    }
                }
                return (style, r.Pos);
            }
            catch (Exception e) when (!(e is OutOfMemoryException))
            {
                return null;
            }
        }

        private static bool ItemsEqual(Dictionary<int, StyleItem> a, Dictionary<int, StyleItem> b)
        {
            if (a.Count != b.Count) return false;
            foreach (var kv in a)
            {
                if (!b.TryGetValue(kv.Key, out var bv)) return false;
                if (kv.Value.Type != bv.Type || kv.Value.Value != bv.Value) return false;
            }
            return true;
        }

        private static bool GuidEquals(byte[] a, byte[] b)
        {
            for (int i = 0; i < GuidLen; i++)
            {
                if (a[i] != b[i]) return false;
            }
            return true;
        }

        public static List<Geometry.RawStyle> ReadModelStyles(byte[] data, int tail)
        {
            var styles = new List<Geometry.RawStyle>();
            var guids = new List<byte[]>();
            for (int i = Math.Max(tail, GuidLen); i + 3 <= data.Length;)
            {
                (Geometry.RawStyle Style, int End)? hit = null;
                if (data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF)
                {
                    hit = ReadModelStyle(data, i);
                }
                if (hit == null)
                {
                    i++;
                    continue;
                }
                var guid = new byte[GuidLen];
                Array.Copy(data, i - GuidLen, guid, 0, GuidLen);
                guids.Add(guid);
                styles.Add(hit.Value.Style);
                i = hit.Value.End;
            }
            if (styles.Count < 2)
            {
                if (styles.Count > 0) styles[0].Active = true;
                return styles;
            }
            int copy = styles.Count - 1;
            styles[copy].WorkingCopy = true;
            int current = copy;
            for (int i = 0; i < copy && current == copy; i++)
            {
                if (GuidEquals(guids[i], guids[copy])) current = i;
            }
            for (int i = 0; i < copy && current == copy; i++)
            {
                if (styles[i].Name == styles[copy].Name) current = i;
            }
            if (current == copy && copy == 1) current = 0;
            if (current == copy) return styles;
            styles[current].Active = true;
            styles[current].Modified = !ItemsEqual(styles[current].Items, styles[copy].Items);
            return styles;
        }
    }
}
