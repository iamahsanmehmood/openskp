using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using OpenSkp.VffWriter;
using Xunit;

namespace OpenSkp.Tests
{
    public class BlankDocumentVffTests
    {
        // Pinned SHA-256 digests matching Python's test_blank_document_vff.py and TypeScript's blank-document-vff.test.ts byte-for-byte.
        private const string ExpectedBlankVffCanonicalSha256 =
            "4b59a714e863714e5479c9d848cbfc7241f05814f5f6f20e259cfd4653393429";
        private const string ExpectedHeaderSha256 =
            "87cc740c7e54bb4991a97bb89c61d8454c158c5991e2e3a8e45d70cf868bcf10";
        private const string ExpectedMetaDatSha256 =
            "b3a7e8753545c35eaa53fd7d62f1272b41f78345bb1dcdec7eb97d6261dcb1c4";
        private const string ExpectedLayer0MaterialXmlSha256 =
            "cf284f189af03d937ac35d845c4e9560ccdb8417845ef70ac76f379026ad9a14";
        private const string ExpectedStyleXmlSha256 =
            "c296a302f6875fcbeb360511df1e7e89ae808af7401d83c5392cc123a281ab08";
        private const string ExpectedThumbnailPngSha256 =
            "482a18eb975091b28cb560e4db17862c876cc7234ae8b67d1600799b00277d97";
        private const string ExpectedModelDatSha256 =
            "d19d8734da4f9b8d2b40689aa1ad00b6b4d03b742926d931103628aefb291e56";

        private static readonly HashSet<string> OldTemplateDigests = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "795c5cb831a0474d633cf7db2022177678347e767e115bf5a4ee361167eb306c",
            "e045c77085990b26630f534b4cce87720dd75b24a95f6beed7476aa485f754b4",
            "07bed0ef57d1138a48c4af94a053c636a395bf1836a855bacc7c847286449bff",
            "31fe57e93a665dde711f14ea338d4dec6201b6694984bb488630e7084ffed3ac",
            "278b40862cfb556a6534900f9325f5fab7bc3f0b43c711ee8c66783c42039ca5",
        };

        private static readonly string[] OldTemplateGuids =
        {
            "ccc9e7ac-a198-46ae-b942-b609057c057e",
            "89cb0288-1dbb-432d-a638-fcd642799541",
        };

        private static readonly byte[] SkpMagic = BuildSkpMagic();
        private static readonly byte[] OldModelDatPrefix = ParseHex("f4019c14000063000400000000000000");

        private static byte[] BuildSkpMagic()
        {
            byte[] prefix = { 0xFF, 0xFE, 0xFF, 0x0E };
            byte[] title = Encoding.Unicode.GetBytes("SketchUp Model");
            byte[] result = new byte[prefix.Length + title.Length];
            Buffer.BlockCopy(prefix, 0, result, 0, prefix.Length);
            Buffer.BlockCopy(title, 0, result, prefix.Length, title.Length);
            return result;
        }

        private static uint ReadU32Be(byte[] data, int offset) =>
            ((uint)data[offset] << 24) |
            ((uint)data[offset + 1] << 16) |
            ((uint)data[offset + 2] << 8) |
            data[offset + 3];

        private static byte[] ParseHex(string hex)
        {
            byte[] bytes = new byte[hex.Length / 2];
            for (int i = 0; i < bytes.Length; i++)
            {
                bytes[i] = Convert.ToByte(hex.Substring(i * 2, 2), 16);
            }
            return bytes;
        }

        private static string Sha256Hex(byte[] data)
        {
            using var sha = SHA256.Create();
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
        }

        private static string FindOpenSkpSourceDir()
        {
            foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            {
                var dir = new DirectoryInfo(start);
                while (dir != null)
                {
                    var candidate = Path.Combine(dir.FullName, "OpenSkp", "OpenSkp.csproj");
                    if (File.Exists(candidate))
                    {
                        return Path.Combine(dir.FullName, "OpenSkp");
                    }
                    var sibling = Path.Combine(dir.FullName, "packages", "dotnet", "OpenSkp", "OpenSkp.csproj");
                    if (File.Exists(sibling))
                    {
                        return Path.Combine(dir.FullName, "packages", "dotnet", "OpenSkp");
                    }
                    dir = dir.Parent;
                }
            }
            throw new DirectoryNotFoundException("Could not locate packages/dotnet/OpenSkp source directory.");
        }

        private static bool ContainsSubsequence(byte[] haystack, byte[] needle)
        {
            if (needle.Length == 0 || haystack.Length < needle.Length)
            {
                return false;
            }
            for (int i = 0; i <= haystack.Length - needle.Length; i++)
            {
                if (haystack[i] != needle[0])
                {
                    continue;
                }
                bool match = true;
                for (int j = 1; j < needle.Length; j++)
                {
                    if (haystack[i + j] != needle[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match)
                {
                    return true;
                }
            }
            return false;
        }

        private static byte[] ExtractHexByteTokens(string text)
        {
            var bytes = new List<byte>();
            foreach (Match m in Regex.Matches(text, @"0[xX]([0-9a-fA-F]{2})\b"))
            {
                bytes.Add(Convert.ToByte(m.Groups[1].Value, 16));
            }
            return bytes.ToArray();
        }

        private static void AssertNoSkpOrVffTemplateBlobsInEntries(
            IReadOnlyList<(string RelPath, byte[] Raw)> entries,
            bool checkLongBlobs = true)
        {
            var skpFiles = entries
                .Where(e => e.RelPath.EndsWith(".skp", StringComparison.OrdinalIgnoreCase))
                .Select(e => e.RelPath)
                .ToList();
            if (skpFiles.Count > 0)
            {
                throw new InvalidOperationException("Unexpected .skp file(s): " + string.Join(", ", skpFiles));
            }

            var forbiddenPrefixes = new (string Label, byte[] Prefix)[]
            {
                ("VFF .skp header", SkpMagic),
                ("old blank_vff model.dat", OldModelDatPrefix),
            };
            var hexTokens = forbiddenPrefixes
                .Select(p => (p.Label, Token: BitConverter.ToString(p.Prefix).Replace("-", "").ToLowerInvariant()))
                .ToArray();
            var b64Tokens = forbiddenPrefixes
                .Select(p => (p.Label, Token: Convert.ToBase64String(p.Prefix).TrimEnd('=')))
                .ToArray();

            foreach (var (relPath, raw) in entries)
            {
                if (OldTemplateDigests.Contains(Sha256Hex(raw)))
                {
                    throw new InvalidOperationException($"{relPath} matches a removed blank_vff template digest");
                }
                foreach (var (label, pref) in forbiddenPrefixes)
                {
                    if (ContainsSubsequence(raw, pref))
                    {
                        throw new InvalidOperationException($"{relPath} embeds raw {label}");
                    }
                }

                string text = Encoding.UTF8.GetString(raw);
                string compact = Regex.Replace(text, @"[\s""']+", "");
                string lowerCompact = compact.ToLowerInvariant();
                foreach (var (label, htok) in hexTokens)
                {
                    if (lowerCompact.Contains(htok))
                    {
                        throw new InvalidOperationException($"{relPath} embeds hex {label}");
                    }
                }
                foreach (var (label, btok) in b64Tokens)
                {
                    if (compact.Contains(btok))
                    {
                        throw new InvalidOperationException($"{relPath} embeds base64 {label}");
                    }
                }
                if (checkLongBlobs)
                {
                    if (Regex.IsMatch(text, @"[0-9a-fA-F]{128,}"))
                    {
                        throw new InvalidOperationException($"{relPath} contains a long hex byte blob");
                    }
                    if (Regex.IsMatch(text, @"[A-Za-z0-9+/]{128,}={0,2}"))
                    {
                        throw new InvalidOperationException($"{relPath} contains a long base64 blob");
                    }
                }

                byte[] hexBytes = ExtractHexByteTokens(text);
                foreach (var (label, pref) in forbiddenPrefixes)
                {
                    byte[] pref16 = new byte[Math.Min(16, pref.Length)];
                    Buffer.BlockCopy(pref, 0, pref16, 0, pref16.Length);
                    if (ContainsSubsequence(hexBytes, pref16))
                    {
                        throw new InvalidOperationException($"{relPath} embeds 0x.. byte array from {label}");
                    }
                }

                foreach (Match decRun in Regex.Matches(text, @"(?:\b\d{1,3}\s*,\s*){15,}\b\d{1,3}\b"))
                {
                    var nums = decRun.Value
                        .Split(',')
                        .Select(tok => tok.Trim())
                        .Where(tok => Regex.IsMatch(tok, @"^\d+$"))
                        .Select(tok => (byte)(int.Parse(tok) & 0xFF))
                        .ToArray();
                    foreach (var (label, pref) in forbiddenPrefixes)
                    {
                        byte[] pref16 = new byte[Math.Min(16, pref.Length)];
                        Buffer.BlockCopy(pref, 0, pref16, 0, pref16.Length);
                        if (ContainsSubsequence(nums, pref16))
                        {
                            throw new InvalidOperationException($"{relPath} embeds decimal byte array from {label}");
                        }
                    }
                }

                string lowerText = text.ToLowerInvariant();
                foreach (string guid in OldTemplateGuids)
                {
                    if (lowerText.Contains(guid))
                    {
                        throw new InvalidOperationException($"{relPath} still references old template GUID {guid}");
                    }
                }
            }
        }

        private static void AssertNoSkpOrVffTemplateBlobsInDir(string srcRoot)
        {
            if (Directory.Exists(Path.Combine(srcRoot, "_scaffold")))
            {
                throw new InvalidOperationException("Unexpected _scaffold directory under source root");
            }
            var entries = Directory.EnumerateFiles(srcRoot, "*", SearchOption.AllDirectories)
                .Where(p =>
                {
                    string rel = Path.GetRelativePath(srcRoot, p);
                    string[] parts = rel.Split(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    return !parts.Contains("bin", StringComparer.OrdinalIgnoreCase) &&
                           !parts.Contains("obj", StringComparer.OrdinalIgnoreCase);
                })
                .OrderBy(p => p, StringComparer.Ordinal)
                .Select(full => (
                    RelPath: Path.GetRelativePath(srcRoot, full).Replace('\\', '/'),
                    Raw: File.ReadAllBytes(full)
                ))
                .ToList();
            AssertNoSkpOrVffTemplateBlobsInEntries(entries, checkLongBlobs: true);
        }

        [Fact]
        public void SourceTreeHasNoSkpOrVffTemplateBlobsAndMatchesPinnedSha256()
        {
            string srcDir = FindOpenSkpSourceDir();
            string fixturesDir = Path.GetFullPath(Path.Combine(srcDir, "..", "OpenSkp.Tests", "fixtures"));
            Assert.False(File.Exists(Path.Combine(fixturesDir, "blank_vff.skp")));
            AssertNoSkpOrVffTemplateBlobsInDir(srcDir);
            Assert.Empty(typeof(SkpCreate).Assembly.GetManifestResourceNames());

            var vffWriterPaths = new List<string>
            {
                Path.Combine(srcDir, "BlankDocumentVff.cs"),
                Path.Combine(srcDir, "CreateVff.cs"),
            };
            vffWriterPaths.AddRange(Directory.EnumerateFiles(Path.Combine(srcDir, "VffWriter"), "*.cs", SearchOption.AllDirectories));
            foreach (string modPath in vffWriterPaths)
            {
                string modText = File.ReadAllText(modPath, Encoding.UTF8);
                foreach (string forbidden in new[]
                {
                    "Boulder",
                    "[Simple Style]",
                    "C:/Temp/vff/blank.skp",
                    "SketchUp Client",
                })
                {
                    Assert.DoesNotContain(forbidden, modText, StringComparison.Ordinal);
                }
            }

            BlankDocumentVff doc = BlankDocumentVffBuilder.BuildBlankVff();
            Assert.True(VffArchive.VerifyIntegrity(doc.Data));
            Assert.True(SkpCreate.CheckVffIntegrity(doc.Data));
            Assert.Equal(69, doc.ZipOffset);
            Assert.Equal(56, doc.HeaderVffOffset);
            Assert.Equal(65, doc.IntegrityWordOffset);
            Assert.Equal(doc.Header, doc.Data.Take(69).ToArray());

            List<VffZipEntry> unzipped = VffArchive.ReadZip(doc.Data, doc.ZipOffset);
            using (var canonicalStream = new MemoryStream())
            {
                canonicalStream.Write(doc.Header, 0, doc.Header.Length);
                foreach (VffZipEntry entry in unzipped)
                {
                    byte[] nameBytes = Encoding.UTF8.GetBytes(entry.Name);
                    canonicalStream.Write(nameBytes, 0, nameBytes.Length);
                    canonicalStream.WriteByte(0x00);
                    byte[] metaHeader = new byte[6];
                    metaHeader[0] = (byte)(entry.Flag & 0xFF);
                    metaHeader[1] = (byte)((entry.Flag >> 8) & 0xFF);
                    uint len = (uint)entry.Data.Length;
                    metaHeader[2] = (byte)(len & 0xFF);
                    metaHeader[3] = (byte)((len >> 8) & 0xFF);
                    metaHeader[4] = (byte)((len >> 16) & 0xFF);
                    metaHeader[5] = (byte)((len >> 24) & 0xFF);
                    canonicalStream.Write(metaHeader, 0, 6);
                    canonicalStream.Write(entry.Data, 0, entry.Data.Length);
                }
                Assert.Equal(ExpectedBlankVffCanonicalSha256, Sha256Hex(canonicalStream.ToArray()));
            }

            Assert.Equal(69, doc.Header.Length);
            Assert.Equal(ExpectedHeaderSha256, Sha256Hex(doc.Header));
            Assert.Equal(311, doc.MetaDat.Length);
            Assert.Equal(ExpectedMetaDatSha256, Sha256Hex(doc.MetaDat));
            Assert.Equal(995, doc.Layer0MaterialXml.Length);
            Assert.Equal(ExpectedLayer0MaterialXmlSha256, Sha256Hex(doc.Layer0MaterialXml));
            Assert.Equal(5217, doc.StyleXml.Length);
            Assert.Equal(ExpectedStyleXmlSha256, Sha256Hex(doc.StyleXml));
            Assert.Equal(70, doc.ThumbnailPng.Length);
            Assert.Equal(ExpectedThumbnailPngSha256, Sha256Hex(doc.ThumbnailPng));
            Assert.Equal(4721, doc.ModelDat.Length);
            Assert.Equal(ExpectedModelDatSha256, Sha256Hex(doc.ModelDat));

            Assert.Equal(
                new[]
                {
                    "meta/model_thumbnail.png",
                    "meta/preview_thumbnail.png",
                    "meta/meta.dat",
                    "materials/Layer_Layer0/material.xml",
                    "styles/OpenSKP Default/style.xml",
                    "styles/OpenSKP Default_1/style.xml",
                    "model.dat",
                },
                unzipped.Select(e => e.Name).ToArray());

            var builtEntries = unzipped.ToDictionary(e => e.Name, e => e.Data, StringComparer.Ordinal);
            Assert.Equal(doc.MetaDat, builtEntries["meta/meta.dat"]);
            Assert.Equal(doc.Layer0MaterialXml, builtEntries["materials/Layer_Layer0/material.xml"]);
            Assert.Equal(doc.StyleXml, builtEntries["styles/OpenSKP Default/style.xml"]);
            Assert.Equal(doc.StyleXml, builtEntries["styles/OpenSKP Default_1/style.xml"]);
            Assert.Equal(doc.ModelDat, builtEntries["model.dat"]);
        }

        [Fact]
        public void NuGetPackageContainsNoSkpOrRawHexBase64Copy()
        {
            string srcDir = FindOpenSkpSourceDir();
            string csproj = Path.Combine(srcDir, "OpenSkp.csproj");

            // Locate the already-generated .nupkg from the active build configuration, or pack into a temp folder.
            string? nupkgPath = null;
            string? tempPackDir = null;
            try
            {
                string binDir = Path.Combine(srcDir, "bin");
                if (Directory.Exists(binDir))
                {
                    nupkgPath = Directory.EnumerateFiles(binDir, "OpenSkp.*.nupkg", SearchOption.AllDirectories)
                        .OrderByDescending(File.GetLastWriteTimeUtc)
                        .FirstOrDefault();
                }

                if (nupkgPath == null)
                {
                    tempPackDir = Path.Combine(Path.GetTempPath(), "openskp-nupkg-guard-" + Guid.NewGuid().ToString("N"));
                    Directory.CreateDirectory(tempPackDir);
                    var psi = new ProcessStartInfo("dotnet", $"pack \"{csproj}\" --configuration Release --no-build -o \"{tempPackDir}\"")
                    {
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                        UseShellExecute = false,
                    };
                    using var proc = Process.Start(psi);
                    Assert.NotNull(proc);
                    proc!.WaitForExit(60000);
                    Assert.Equal(0, proc.ExitCode);
                    nupkgPath = Directory.EnumerateFiles(tempPackDir, "OpenSkp.*.nupkg").FirstOrDefault();
                }

                Assert.NotNull(nupkgPath);
                Assert.True(File.Exists(nupkgPath), $"Expected built .nupkg at {nupkgPath}");

                var entries = new List<(string RelPath, byte[] Raw)>();
                using (var archive = ZipFile.OpenRead(nupkgPath!))
                {
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            continue;
                        }
                        using var s = entry.Open();
                        using var ms = new MemoryStream();
                        s.CopyTo(ms);
                        entries.Add((entry.FullName.Replace('\\', '/'), ms.ToArray()));
                    }
                }

                Assert.NotEmpty(entries);
                Assert.Contains(entries, e => e.RelPath.Equals("lib/netstandard2.0/OpenSkp.dll", StringComparison.OrdinalIgnoreCase));
                AssertNoSkpOrVffTemplateBlobsInEntries(entries, checkLongBlobs: false);

                string classicHex = BitConverter.ToString(SkpMagic).Replace("-", "").ToLowerInvariant();
                string classicB64 = Convert.ToBase64String(SkpMagic).TrimEnd('=');
                foreach (var (relPath, raw) in entries)
                {
                    Assert.False(relPath.EndsWith(".skp", StringComparison.OrdinalIgnoreCase));
                    Assert.False(ContainsSubsequence(raw, SkpMagic));
                    string compact = Regex.Replace(Encoding.UTF8.GetString(raw), @"[\s""']+", "");
                    Assert.DoesNotContain(classicHex, compact.ToLowerInvariant(), StringComparison.Ordinal);
                    Assert.DoesNotContain(classicB64, compact, StringComparison.Ordinal);
                }
            }
            finally
            {
                if (tempPackDir != null && Directory.Exists(tempPackDir))
                {
                    Directory.Delete(tempPackDir, recursive: true);
                }
            }
        }

        [Fact]
        public void PlainPngThumbnailHasValid70ByteStructureAndCrcs()
        {
            BlankDocumentVff doc = BlankDocumentVffBuilder.BuildBlankVff();
            var builtEntries = VffArchive.ReadZip(doc.Data, doc.ZipOffset)
                .ToDictionary(e => e.Name, e => e.Data, StringComparer.Ordinal);
            byte[] png = BlankDocumentVffBuilder.BuildPlainPng();
            Assert.Equal(png, doc.ThumbnailPng);

            foreach (string thumbName in new[] { "meta/model_thumbnail.png", "meta/preview_thumbnail.png" })
            {
                byte[] builtThumb = builtEntries[thumbName];
                Assert.Equal(png, builtThumb);
                Assert.DoesNotContain(Sha256Hex(builtThumb), OldTemplateDigests);
                Assert.Equal(70, builtThumb.Length);
                Assert.Equal(new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A }, builtThumb.Take(8).ToArray());

                int pos = 8;
                var chunks = new List<(string Type, byte[] Body)>();
                while (pos < builtThumb.Length)
                {
                    int clen = (int)ReadU32Be(builtThumb, pos);
                    byte[] ctype = new byte[4];
                    Buffer.BlockCopy(builtThumb, pos + 4, ctype, 0, 4);
                    byte[] cbody = new byte[clen];
                    Buffer.BlockCopy(builtThumb, pos + 8, cbody, 0, clen);
                    uint ccrc = ReadU32Be(builtThumb, pos + 8 + clen);
                    byte[] crcInput = new byte[4 + clen];
                    Buffer.BlockCopy(ctype, 0, crcInput, 0, 4);
                    Buffer.BlockCopy(cbody, 0, crcInput, 4, clen);
                    Assert.Equal(ccrc, VffArchive.Crc32Bytes(crcInput));
                    chunks.Add((Encoding.ASCII.GetString(ctype), cbody));
                    pos += 12 + clen;
                }

                Assert.Equal(new[] { "IHDR", "IDAT", "IEND" }, chunks.Select(c => c.Type).ToArray());
                byte[] ihdr = chunks[0].Body;
                Assert.Equal(1u, ReadU32Be(ihdr, 0));
                Assert.Equal(1u, ReadU32Be(ihdr, 4));
                Assert.Equal(new byte[] { 8, 6, 0, 0, 0 }, ihdr.Skip(8).Take(5).ToArray());

                // Decompress zlib stream (2-byte header + raw deflate + 4-byte Adler-32)
                byte[] idat = chunks[1].Body;
                using var compStream = new MemoryStream(idat, 2, idat.Length - 6);
                using var deflate = new DeflateStream(compStream, CompressionMode.Decompress);
                using var outStream = new MemoryStream();
                deflate.CopyTo(outStream);
                Assert.Equal(new byte[] { 0x00, 0xFF, 0xFF, 0xFF, 0x00 }, outStream.ToArray());
            }
        }

        [Fact]
        public void BlankVffReadsBackCleanlyWithSequentialIdsAndCleanMetaGuid()
        {
            BlankDocumentVff doc = BlankDocumentVffBuilder.BuildBlankVff();
            SkpModel model = SkpFile.Parse(doc.Data);
            Assert.Equal("{25.0.571}", model.Version);
            Assert.Equal("Inches", model.Units);
            Assert.Equal(new[] { "Layer0" }, model.Layers.Select(l => l.Name).ToArray());
            Assert.False(model.Layers[0].Hidden);
            Assert.Equal((120, 120, 120), (model.Layers[0].ColorR, model.Layers[0].ColorG, model.Layers[0].ColorB));
            Assert.Empty(model.Materials);
            Assert.Empty(model.Definitions);
            Assert.Empty(model.Root.Faces);
            Assert.Empty(model.Root.Edges);
            Assert.Empty(model.Root.Vertices);
            Assert.Empty(model.Root.Instances);
            Assert.Empty(model.Pages);
            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal((242, 242, 242), model.FaceFrontColor);
            Assert.Equal((148, 166, 184), model.FaceBackColor);
            Assert.False(model.ColorByTag);
            Assert.Equal(2, model.Styles.Count);
            Assert.Equal(new[] { "OpenSKP Default" }, model.Styles.Select(s => s.Name).Distinct().ToArray());
            Assert.Empty(model.AttributeDictionaries);

            Assert.Equal(17, doc.InitialNextId);
            Assert.Equal(1, doc.DefaultLayerId);
            Assert.Equal(2, doc.DefaultLayerMaterialId);
            Assert.Equal(3, doc.DefaultFontId);
            Assert.Equal(4, doc.DefaultStyleId);
            Assert.Equal(
                new[] { 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 },
                doc.LineStyleIds.Select(x => x.Id).ToArray());

            VffRecord metaRoot = VffTlv.ParseRecords(doc.MetaDat, VffTemplate.MetaContainers)[0];
            Assert.Equal(VffTemplate.T_META, metaRoot.Tag);
            byte[] guidPayload = metaRoot.Child(VffTemplate.T_META_GUID)!.Payload;
            Assert.Equal(16, guidPayload.Length);
            Assert.Equal("47a410a7-cea2-539e-8be9-a61d34f0bda9", new Guid(guidPayload).ToString());
        }

        [Fact]
        public void NegativeGuardDetectsEveryViolationClass()
        {
            string tmpBase = Path.Combine(Path.GetTempPath(), "openskp-vff-guard-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tmpBase);
            try
            {
                string clean = Path.Combine(tmpBase, "clean");
                Directory.CreateDirectory(clean);
                File.WriteAllText(Path.Combine(clean, "Ok.cs"), "namespace Clean { static class X { const int V = 1; } }\n");
                AssertNoSkpOrVffTemplateBlobsInDir(clean);

                // 1. Stray .skp file
                string caseSkp = Path.Combine(tmpBase, "case_skp");
                Directory.CreateDirectory(caseSkp);
                File.WriteAllBytes(Path.Combine(caseSkp, "stray.skp"), Encoding.ASCII.GetBytes("dummy"));
                var ex1 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseSkp));
                Assert.Contains("Unexpected .skp", ex1.Message);

                // 2. Raw model.dat prefix bytes
                string caseRaw = Path.Combine(tmpBase, "case_raw");
                Directory.CreateDirectory(caseRaw);
                byte[] rawBuf = new byte[OldModelDatPrefix.Length + 32];
                Buffer.BlockCopy(OldModelDatPrefix, 0, rawBuf, 0, OldModelDatPrefix.Length);
                File.WriteAllBytes(Path.Combine(caseRaw, "blob.bin"), rawBuf);
                var ex2 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseRaw));
                Assert.Contains("embeds raw old blank_vff model.dat", ex2.Message);

                // 3. Hex string of VFF .skp header
                string caseHex = Path.Combine(tmpBase, "case_hex");
                Directory.CreateDirectory(caseHex);
                File.WriteAllText(
                    Path.Combine(caseHex, "HexBlob.cs"),
                    $"const string Data = \"{BitConverter.ToString(SkpMagic).Replace("-", "").ToLowerInvariant()}\";\n");
                var ex3 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseHex));
                Assert.Contains("embeds hex VFF .skp header", ex3.Message);

                // 4. Base64 string of VFF .skp header
                string caseB64 = Path.Combine(tmpBase, "case_b64");
                Directory.CreateDirectory(caseB64);
                File.WriteAllText(
                    Path.Combine(caseB64, "B64Blob.cs"),
                    $"const string Data = \"{Convert.ToBase64String(SkpMagic)}\";\n");
                var ex4 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseB64));
                Assert.Contains("embeds base64 VFF .skp header", ex4.Message);

                // 5. 0x.. byte-literal array of old model.dat prefix
                string caseArr = Path.Combine(tmpBase, "case_arr");
                Directory.CreateDirectory(caseArr);
                string arrStr = string.Join(", ", OldModelDatPrefix.Select(b => $"0x{b:X2}"));
                File.WriteAllText(Path.Combine(caseArr, "ArrBlob.cs"), $"byte[] data = {{ {arrStr} }};\n");
                var ex5 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseArr));
                Assert.Contains("embeds 0x.. byte array from old blank_vff model.dat", ex5.Message);

                // 6. Decimal byte-literal array of VFF .skp header
                string caseDec = Path.Combine(tmpBase, "case_dec");
                Directory.CreateDirectory(caseDec);
                string decStr = string.Join(", ", SkpMagic.Select(b => b.ToString()));
                File.WriteAllText(Path.Combine(caseDec, "DecBlob.cs"), $"byte[] data = {{ {decStr} }};\n");
                var ex6 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseDec));
                Assert.Contains("embeds decimal byte array from VFF .skp header", ex6.Message);

                // 7. Old template GUID string
                string caseGuid = Path.Combine(tmpBase, "case_guid");
                Directory.CreateDirectory(caseGuid);
                File.WriteAllText(Path.Combine(caseGuid, "GuidBlob.cs"), $"const string G = \"{OldTemplateGuids[0]}\";\n");
                var ex7 = Assert.Throws<InvalidOperationException>(() => AssertNoSkpOrVffTemplateBlobsInDir(caseGuid));
                Assert.Contains("still references old template GUID", ex7.Message);
            }
            finally
            {
                if (Directory.Exists(tmpBase))
                {
                    Directory.Delete(tmpBase, recursive: true);
                }
            }
        }
    }
}
