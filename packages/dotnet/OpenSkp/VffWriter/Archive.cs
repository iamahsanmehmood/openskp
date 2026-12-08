using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using OpenSkp.VffWriter;

namespace OpenSkp
{
    /// <summary>One uncompressed archive entry in a VFF (SketchUp 2021+) <c>.skp</c> ZIP container.</summary>
    public sealed class VffZipEntry
    {
        /// <summary>UTF-8 archive entry path (for example <c>"model.dat"</c> or <c>"meta/meta.dat"</c>).</summary>
        public string Name { get; }

        /// <summary>Uncompressed payload bytes of the entry.</summary>
        public byte[] Data { get; }

        /// <summary>ZIP general-purpose bit flag (<c>0x0006</c> for <c>.dat</c>/<c>.xml</c>, <c>0x0000</c> for images).</summary>
        public ushort Flag { get; }

        /// <summary>ZIP internal file attributes (<c>1</c> for <c>.xml</c> entries with non-zero <see cref="Flag"/>, else <c>0</c>).</summary>
        public ushort InternalAttr { get; }

        /// <summary>Compression level implied by <see cref="Flag"/> (<c>0</c>, <c>1</c>, or <c>9</c>).</summary>
        public int Level => Flag == 0x0002 ? 9 : (Flag == 0x0000 ? 0 : 1);

        /// <summary>Initializes a VFF ZIP entry.</summary>
        public VffZipEntry(string name, byte[] data, ushort flag = 0x0006, ushort? internalAttr = null)
        {
            Name = name ?? throw new ArgumentNullException(nameof(name));
            Data = data ?? throw new ArgumentNullException(nameof(data));
            Flag = flag;
            InternalAttr = internalAttr ?? ((flag != 0 && name.EndsWith(".xml", StringComparison.Ordinal)) ? (ushort)1 : (ushort)0);
        }
    }
}

namespace OpenSkp.VffWriter
{
    /// <summary>
    /// The VFF container: embedded ZIP archive reader/writer and 13-byte header integrity word.
    /// Mirrors <c>openskp._vff_writer.archive</c>.
    /// </summary>
    internal static class VffArchive
    {
        public static readonly byte[] ZipLocal = { 0x50, 0x4B, 0x03, 0x04 };
        private const uint ZipLocalSig = 0x04034B50u;
        private const uint ZipCentralSig = 0x02014B50u;
        private const uint ZipEndSig = 0x06054B50u;

        private const int LocalHeaderSize = 30;
        private const int CentralHeaderSize = 46;
        private const int EndHeaderSize = 22;

        private const ushort VersionNeeded = 45;
        private const ushort CentralVersionNeeded = 20;
        private const ushort DosDate = 0x0020;

        private static readonly byte[] Zip64Extra =
        {
            0x01, 0x00, 0x10, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        };

        private static readonly byte[] VffTrailerPrefix = { 0x56, 0x46, 0x46, 0x08, 0x00, 0x01, 0x00 };

        private const uint Polynomial = 0xEDB88320u;
        private static readonly uint[] CrcTable = BuildCrcTable();

        private static uint[] BuildCrcTable()
        {
            var table = new uint[256];
            for (uint i = 0; i < 256; i++)
            {
                uint v = i;
                for (int b = 0; b < 8; b++)
                {
                    v = (v & 1u) != 0 ? ((v >> 1) ^ Polynomial) : (v >> 1);
                }
                table[i] = v;
            }
            return table;
        }

        public static int FindSubarray(byte[] haystack, byte[] needle, int fromIndex = 0)
        {
            int nLen = needle.Length;
            if (nLen == 0)
            {
                return fromIndex;
            }
            int limit = haystack.Length - nLen;
            int start = Math.Max(0, fromIndex);
            for (int i = start; i <= limit; i++)
            {
                bool match = true;
                for (int j = 0; j < nLen; j++)
                {
                    if (haystack[i + j] != needle[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match)
                {
                    return i;
                }
            }
            return -1;
        }

        public static uint Crc32Bytes(byte[] data, int offset, int length)
        {
            uint crc = 0xFFFFFFFFu;
            int end = offset + length;
            for (int i = offset; i < end; i++)
            {
                crc = (crc >> 8) ^ CrcTable[(crc ^ data[i]) & 0xFFu];
            }
            return crc ^ 0xFFFFFFFFu;
        }

        public static uint Crc32Bytes(byte[] data) => Crc32Bytes(data, 0, data.Length);

        /// <summary>Reflected CRC-32 register after <paramref name="data"/> with no pre- or post-inversion.</summary>
        public static uint CrcRegister(byte[] data, int offset, int length, uint start = 0u)
        {
            uint reg = start;
            int end = offset + length;
            for (int i = offset; i < end; i++)
            {
                reg = (reg >> 8) ^ CrcTable[(reg ^ data[i]) & 0xFFu];
            }
            return reg;
        }

        private static uint RewindRegisterBit(uint register, uint bit)
        {
            uint flag = (register >> 31) & 1u;
            uint xored = flag != 0 ? (register ^ Polynomial) : register;
            uint shifted = xored << 1;
            return shifted | (flag ^ (bit & 1u));
        }

        private static uint RewindRegisterByte(uint register, byte value)
        {
            uint reg = register;
            for (int shift = 7; shift >= 0; shift--)
            {
                reg = RewindRegisterBit(reg, (uint)((value >> shift) & 1));
            }
            return reg;
        }

        /// <summary><c>V(k)</c> for <c>k = ceil(entries / 2)</c> via reflected CRC-32 register bit-rewinding.</summary>
        public static uint HistoryConstant(int k)
        {
            if (k < 1)
            {
                throw new ArgumentOutOfRangeException(nameof(k), "k must be positive");
            }
            if (k == 1)
            {
                return 0xFFFFFFFFu;
            }
            uint value = 0u;
            int remaining = k - 2;
            while (remaining > 0)
            {
                value = RewindRegisterByte(
                    RewindRegisterByte(
                        RewindRegisterByte(RewindRegisterByte(value ^ 0xFFFFFFFFu, 0), 0),
                        0),
                    0);
                remaining -= 1;
            }
            return value;
        }

        private static uint MetaSlotValue(byte[] meta, int k)
        {
            return HistoryConstant(k) ^ CrcRegister(meta, meta.Length - 4, 4);
        }

        public static byte[] DeflateRaw(byte[] data, int level)
        {
            if (level == 0)
            {
                // RFC 1951 stored DEFLATE blocks (max 65535 bytes per block).
                int blockCount = data.Length == 0 ? 1 : (data.Length + 65534) / 65535;
                var output = new byte[data.Length + blockCount * 5];
                int inPos = 0;
                int outPos = 0;
                for (int b = 0; b < blockCount; b++)
                {
                    int remaining = data.Length - inPos;
                    int chunk = remaining > 65535 ? 65535 : remaining;
                    bool finalBlock = b == blockCount - 1;
                    output[outPos++] = finalBlock ? (byte)0x01 : (byte)0x00;
                    ushort len = (ushort)chunk;
                    ushort nlen = (ushort)~len;
                    output[outPos++] = (byte)(len & 0xFF);
                    output[outPos++] = (byte)((len >> 8) & 0xFF);
                    output[outPos++] = (byte)(nlen & 0xFF);
                    output[outPos++] = (byte)((nlen >> 8) & 0xFF);
                    if (chunk > 0)
                    {
                        Buffer.BlockCopy(data, inPos, output, outPos, chunk);
                        inPos += chunk;
                        outPos += chunk;
                    }
                }
                return output;
            }
            var compLevel = level == 9 ? CompressionLevel.Optimal : CompressionLevel.Fastest;
            using var ms = new MemoryStream();
            using (var ds = new DeflateStream(ms, compLevel, leaveOpen: true))
            {
                if (data.Length > 0)
                {
                    ds.Write(data, 0, data.Length);
                }
            }
            return ms.ToArray();
        }

        public static byte[] DecompressEntry(byte[] data, int offset, int length, ushort method)
        {
            if (method == 0)
            {
                var copy = new byte[length];
                if (length > 0)
                {
                    Buffer.BlockCopy(data, offset, copy, 0, length);
                }
                return copy;
            }
            if (method == 8)
            {
                using var input = new MemoryStream(data, offset, length, writable: false);
                using var ds = new DeflateStream(input, CompressionMode.Decompress);
                using var output = new MemoryStream();
                ds.CopyTo(output);
                return output.ToArray();
            }
            throw new InvalidOperationException($"unsupported ZIP compression method {method}");
        }

        public static List<VffZipEntry> ReadZip(byte[] data, int offset)
        {
            var entries = new List<VffZipEntry>();
            int pos = offset;
            while (pos + 4 <= data.Length
                && data[pos] == 0x50 && data[pos + 1] == 0x4B
                && data[pos + 2] == 0x03 && data[pos + 3] == 0x04)
            {
                if (pos + LocalHeaderSize > data.Length)
                {
                    throw new InvalidOperationException("truncated ZIP local header");
                }
                ushort flag = VffTlv.ReadU16Le(data, pos + 6);
                ushort method = VffTlv.ReadU16Le(data, pos + 8);
                uint crc = VffTlv.ReadU32Le(data, pos + 14);
                uint compressedSize = VffTlv.ReadU32Le(data, pos + 18);
                ushort nameLength = VffTlv.ReadU16Le(data, pos + 26);
                ushort extraLength = VffTlv.ReadU16Le(data, pos + 28);
                int nameStart = pos + LocalHeaderSize;
                if ((long)nameStart + nameLength > data.Length)
                {
                    throw new InvalidOperationException("truncated ZIP entry name");
                }
                string name = VffTlv.Utf8Decode(data, nameStart, nameLength, strict: true);
                long bodyStartLong = (long)nameStart + nameLength + extraLength;
                long bodyEndLong = bodyStartLong + compressedSize;
                if (bodyEndLong > data.Length)
                {
                    throw new InvalidOperationException($"truncated ZIP entry \"{name}\"");
                }
                byte[] body = DecompressEntry(data, (int)bodyStartLong, (int)compressedSize, method);
                if (Crc32Bytes(body) != crc)
                {
                    throw new InvalidOperationException($"CRC mismatch in ZIP entry \"{name}\"");
                }
                ushort internalAttr = (flag != 0 && name.EndsWith(".xml", StringComparison.Ordinal)) ? (ushort)1 : (ushort)0;
                entries.Add(new VffZipEntry(name, body, flag, internalAttr));
                pos = (int)bodyEndLong;
            }
            if (entries.Count == 0)
            {
                throw new InvalidOperationException("no ZIP archive found");
            }
            return entries;
        }

        public static byte[] BuildZip(IReadOnlyList<VffZipEntry> entries)
        {
            var localParts = new List<byte[]>(entries.Count * 4);
            var centralParts = new List<byte[]>(entries.Count * 2);
            long offset = 0;

            for (int i = 0; i < entries.Count; i++)
            {
                var entry = entries[i];
                byte[] nameBytes = VffTlv.Utf8Encode(entry.Name);
                byte[] compressed = DeflateRaw(entry.Data, entry.Level);
                uint crc = Crc32Bytes(entry.Data);

                var localHeader = new byte[LocalHeaderSize];
                VffTlv.WriteU32Le(localHeader, 0, ZipLocalSig);
                VffTlv.WriteU16Le(localHeader, 4, VersionNeeded);
                VffTlv.WriteU16Le(localHeader, 6, entry.Flag);
                VffTlv.WriteU16Le(localHeader, 8, 8);
                VffTlv.WriteU16Le(localHeader, 10, 0);
                VffTlv.WriteU16Le(localHeader, 12, DosDate);
                VffTlv.WriteU32Le(localHeader, 14, crc);
                VffTlv.WriteU32Le(localHeader, 18, (uint)compressed.Length);
                VffTlv.WriteU32Le(localHeader, 22, (uint)entry.Data.Length);
                VffTlv.WriteU16Le(localHeader, 26, (ushort)nameBytes.Length);
                VffTlv.WriteU16Le(localHeader, 28, (ushort)Zip64Extra.Length);

                localParts.Add(localHeader);
                localParts.Add(nameBytes);
                localParts.Add(Zip64Extra);
                localParts.Add(compressed);

                var centralHeader = new byte[CentralHeaderSize];
                VffTlv.WriteU32Le(centralHeader, 0, ZipCentralSig);
                VffTlv.WriteU16Le(centralHeader, 4, 0);
                VffTlv.WriteU16Le(centralHeader, 6, CentralVersionNeeded);
                VffTlv.WriteU16Le(centralHeader, 8, entry.Flag);
                VffTlv.WriteU16Le(centralHeader, 10, 8);
                VffTlv.WriteU16Le(centralHeader, 12, 0);
                VffTlv.WriteU16Le(centralHeader, 14, DosDate);
                VffTlv.WriteU32Le(centralHeader, 16, crc);
                VffTlv.WriteU32Le(centralHeader, 20, (uint)compressed.Length);
                VffTlv.WriteU32Le(centralHeader, 24, (uint)entry.Data.Length);
                VffTlv.WriteU16Le(centralHeader, 28, (ushort)nameBytes.Length);
                VffTlv.WriteU16Le(centralHeader, 30, 0);
                VffTlv.WriteU16Le(centralHeader, 32, 0);
                VffTlv.WriteU16Le(centralHeader, 34, 0);
                VffTlv.WriteU16Le(centralHeader, 36, entry.InternalAttr);
                VffTlv.WriteU32Le(centralHeader, 38, 0u);
                VffTlv.WriteU32Le(centralHeader, 42, (uint)offset);

                centralParts.Add(centralHeader);
                centralParts.Add(nameBytes);
                offset += LocalHeaderSize + nameBytes.Length + Zip64Extra.Length + compressed.Length;
            }

            byte[] centralBytes = VffTlv.ConcatBytes(centralParts);
            var endHeader = new byte[EndHeaderSize];
            VffTlv.WriteU32Le(endHeader, 0, ZipEndSig);
            VffTlv.WriteU16Le(endHeader, 4, 0);
            VffTlv.WriteU16Le(endHeader, 6, 0);
            VffTlv.WriteU16Le(endHeader, 8, (ushort)entries.Count);
            VffTlv.WriteU16Le(endHeader, 10, (ushort)entries.Count);
            VffTlv.WriteU32Le(endHeader, 12, (uint)centralBytes.Length);
            VffTlv.WriteU32Le(endHeader, 16, (uint)offset);
            VffTlv.WriteU16Le(endHeader, 20, 0);

            localParts.Add(centralBytes);
            localParts.Add(endHeader);
            return VffTlv.ConcatBytes(localParts);
        }

        public static uint IntegrityWord(IReadOnlyList<VffZipEntry> entries)
        {
            int metaIndex = -1;
            for (int i = 0; i < entries.Count; i++)
            {
                if (string.Equals(entries[i].Name, "meta/meta.dat", StringComparison.Ordinal))
                {
                    metaIndex = i;
                    break;
                }
            }
            if (metaIndex < 0)
            {
                throw new InvalidOperationException("archive has no meta/meta.dat");
            }
            byte[] meta = entries[metaIndex].Data;
            if (meta.Length < 4)
            {
                throw new InvalidOperationException("meta/meta.dat is shorter than 4 bytes");
            }
            int n = entries.Count;
            var words = new uint[n];
            for (int i = 0; i < n; i++)
            {
                uint crc = Crc32Bytes(entries[i].Data);
                words[i] = (i % 2 == 0) ? crc : unchecked(crc - 42u);
            }
            words[metaIndex] = MetaSlotValue(meta, (n + 1) / 2);

            var reordered = new uint[n];
            int wPos = 0;
            for (int i = 0; i < n; i += 2) reordered[wPos++] = words[i];
            for (int i = 1; i < n; i += 2) reordered[wPos++] = words[i];

            int prefixLen = meta.Length - 4;
            var combined = new byte[prefixLen + n * 4];
            if (prefixLen > 0)
            {
                Buffer.BlockCopy(meta, 0, combined, 0, prefixLen);
            }
            for (int i = 0; i < n; i++)
            {
                VffTlv.WriteU32Le(combined, prefixLen + i * 4, reordered[i]);
            }
            return Crc32Bytes(combined);
        }

        private static int HeaderWordOffset(byte[] data)
        {
            int start = FindSubarray(data, VffTrailerPrefix);
            if (start < 0 || start + 13 > data.Length)
            {
                throw new InvalidOperationException("not a VFF container (no 13-byte header)");
            }
            return start + 9;
        }

        public static uint StoredIntegrityWord(byte[] data)
        {
            int offset = HeaderWordOffset(data);
            return VffTlv.ReadU32Le(data, offset);
        }

        public static int HeaderOffset(byte[] data) => HeaderWordOffset(data) - 9;

        public static bool VerifyIntegrity(byte[] data)
        {
            int offset = FindSubarray(data, ZipLocal);
            if (offset < 0)
            {
                throw new InvalidOperationException("no embedded ZIP archive");
            }
            var entries = ReadZip(data, offset);
            return StoredIntegrityWord(data) == IntegrityWord(entries);
        }

        public static byte[] BuildSkp(byte[] header, IReadOnlyList<VffZipEntry> entries)
        {
            if (entries.Count == 0 || !string.Equals(entries[entries.Count - 1].Name, "model.dat", StringComparison.Ordinal))
            {
                throw new InvalidOperationException("model.dat must be the last archive entry");
            }
            uint word = IntegrityWord(entries);
            int offset = HeaderWordOffset(header);
            var patched = new byte[header.Length];
            Buffer.BlockCopy(header, 0, patched, 0, header.Length);
            VffTlv.WriteU32Le(patched, offset, word);
            return VffTlv.ConcatBytes(patched, BuildZip(entries));
        }

        public static List<VffZipEntry> EntriesOf(byte[] data)
        {
            int offset = FindSubarray(data, ZipLocal);
            if (offset < 0)
            {
                throw new InvalidOperationException("no embedded ZIP archive");
            }
            return ReadZip(data, offset);
        }
    }
}
