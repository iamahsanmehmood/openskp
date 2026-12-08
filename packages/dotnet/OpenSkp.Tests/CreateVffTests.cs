using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using OpenSkp.VffWriter;
using Xunit;

namespace OpenSkp.Tests
{
    public class CreateVffTests
    {
        private static readonly (double X, double Y, double Z)[] Square =
        {
            (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
        };

        private static string FindRepoRoot()
        {
            foreach (string start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            {
                var dir = new DirectoryInfo(start);
                while (dir != null)
                {
                    if (File.Exists(Path.Combine(dir.FullName, "docs", "BINARY_FORMAT.md")) &&
                        Directory.Exists(Path.Combine(dir.FullName, "packages", "python", "tests", "fixtures")))
                    {
                        return dir.FullName;
                    }
                    dir = dir.Parent;
                }
            }
            throw new DirectoryNotFoundException("Could not locate repository root.");
        }

        private static string PyFixturesDir => Path.Combine(FindRepoRoot(), "packages", "python", "tests", "fixtures");
        private static string WriterFixturesDir => Path.Combine(PyFixturesDir, "vff_writer");
        private static string DotnetFixturesDir => Path.Combine(FindRepoRoot(), "packages", "dotnet", "OpenSkp.Tests", "fixtures");

        private static List<VffZipEntry> EntriesOf(byte[] skpBytes)
        {
            int offset = FindPkOffset(skpBytes);
            Assert.True(offset >= 0, "Expected PK\\x03\\x04 ZIP header");
            return VffArchive.ReadZip(skpBytes, offset);
        }

        private static int FindPkOffset(byte[] data)
        {
            for (int i = 0; i <= data.Length - 4; i++)
            {
                if (data[i] == 0x50 && data[i + 1] == 0x4B && data[i + 2] == 0x03 && data[i + 3] == 0x04)
                {
                    return i;
                }
            }
            return -1;
        }

        private static VffRecord? FindFirstTag(VffRecord node, int tag)
        {
            if (node.Tag == tag)
            {
                return node;
            }
            if (node.Children != null)
            {
                foreach (VffRecord child in node.Children)
                {
                    VffRecord? found = FindFirstTag(child, tag);
                    if (found != null)
                    {
                        return found;
                    }
                }
            }
            return null;
        }

        private static byte[] Make16BitGreyscalePng(ushort sample)
        {
            byte[] Chunk(string type, byte[] body)
            {
                byte[] typeBytes = Encoding.ASCII.GetBytes(type);
                byte[] crcInput = new byte[4 + body.Length];
                Buffer.BlockCopy(typeBytes, 0, crcInput, 0, 4);
                Buffer.BlockCopy(body, 0, crcInput, 4, body.Length);
                uint crc = VffArchive.Crc32Bytes(crcInput);
                byte[] outBytes = new byte[12 + body.Length];
                VffTlv.WriteU32Be(outBytes, 0, (uint)body.Length);
                Buffer.BlockCopy(typeBytes, 0, outBytes, 4, 4);
                Buffer.BlockCopy(body, 0, outBytes, 8, body.Length);
                VffTlv.WriteU32Be(outBytes, 8 + body.Length, crc);
                return outBytes;
            }

            byte[] ihdr = new byte[13];
            VffTlv.WriteU32Be(ihdr, 0, 1);
            VffTlv.WriteU32Be(ihdr, 4, 1);
            ihdr[8] = 16; // bit depth 16
            ihdr[9] = 0;  // greyscale
            ihdr[10] = 0;
            ihdr[11] = 0;
            ihdr[12] = 0;

            byte[] rawScanline = { 0x00, (byte)(sample >> 8), (byte)(sample & 0xFF) };
            byte[] deflated;
            using (var ms = new MemoryStream())
            {
                using (var ds = new DeflateStream(ms, CompressionLevel.Optimal, leaveOpen: true))
                {
                    ds.Write(rawScanline, 0, rawScanline.Length);
                }
                deflated = ms.ToArray();
            }

            uint s1 = 1;
            uint s2 = 0;
            foreach (byte b in rawScanline)
            {
                s1 = (s1 + b) % 65521;
                s2 = (s2 + s1) % 65521;
            }
            uint adler = (s2 << 16) | s1;
            byte[] zlibStream = new byte[2 + deflated.Length + 4];
            zlibStream[0] = 0x78;
            zlibStream[1] = 0x9C;
            Buffer.BlockCopy(deflated, 0, zlibStream, 2, deflated.Length);
            VffTlv.WriteU32Be(zlibStream, 2 + deflated.Length, adler);

            byte[] sig = { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A };
            byte[] cIhdr = Chunk("IHDR", ihdr);
            byte[] cIdat = Chunk("IDAT", zlibStream);
            byte[] cIend = Chunk("IEND", Array.Empty<byte>());
            byte[] full = new byte[sig.Length + cIhdr.Length + cIdat.Length + cIend.Length];
            int pos = 0;
            Buffer.BlockCopy(sig, 0, full, pos, sig.Length);
            pos += sig.Length;
            Buffer.BlockCopy(cIhdr, 0, full, pos, cIhdr.Length);
            pos += cIhdr.Length;
            Buffer.BlockCopy(cIdat, 0, full, pos, cIdat.Length);
            pos += cIdat.Length;
            Buffer.BlockCopy(cIend, 0, full, pos, cIend.Length);
            return full;
        }

        [Fact]
        public void IntegrityWordMatchesGenuineSketchUp2025Fixtures()
        {
            foreach (int n in new[] { 0, 2, 4, 6, 8 })
            {
                byte[] data = File.ReadAllBytes(Path.Combine(WriterFixturesDir, $"genuine_count_{n}.skp"));
                Assert.True(SkpCreate.CheckVffIntegrity(data), $"genuine_count_{n}.skp integrity failed");
                Assert.Equal(SkpCreate.ReadStoredVffIntegrityWord(data), SkpCreate.ComputeVffIntegrityWord(data));
                Assert.True(VffBuilder.CheckIntegrity(data));
                Assert.Equal(VffBuilder.ReadStoredIntegrityWord(data), VffBuilder.ComputeIntegrityWord(data));
            }

            byte[] spike = File.ReadAllBytes(Path.Combine(WriterFixturesDir, "written_spike.skp"));
            Assert.True(SkpCreate.CheckVffIntegrity(spike));

            // Flipping one bit in the stored integrity word makes CheckVffIntegrity return false
            byte[] badHeaderWord = (byte[])spike.Clone();
            int pkOff = FindPkOffset(badHeaderWord);
            badHeaderWord[pkOff - 4] ^= 0x01;
            Assert.False(SkpCreate.CheckVffIntegrity(badHeaderWord));

            // Flipping a byte inside a ZIP entry fails ZIP CRC-32 validation cleanly with SkpWriteException
            byte[] tampered = (byte[])spike.Clone();
            tampered[pkOff + 100] ^= 0x01;
            Assert.Throws<SkpWriteException>(() => SkpCreate.CheckVffIntegrity(tampered));
        }

        [Fact]
        public void DamagedTemplatesRaiseSkpWriteException()
        {
            Assert.Throws<SkpWriteException>(() => SkpCreate.NewVffFile(Array.Empty<byte>()));
            Assert.Throws<SkpWriteException>(() => SkpCreate.NewVffFile(Encoding.ASCII.GetBytes("not a sketchup file at all")));
            Assert.Throws<SkpWriteException>(() => SkpCreate.NewVffFile(BlankDocumentBuilder.BuildBlankV17().Data));

            // Truncated VFF ZIP
            byte[] blank = BlankDocumentVffBuilder.BuildBlankVff().Data;
            byte[] truncated = blank.Take(120).ToArray();
            Assert.Throws<SkpWriteException>(() => SkpCreate.NewVffFile(truncated));
        }

        [Fact]
        public void BlankAndFreshModelGuidRoundTrip()
        {
            byte[] blankDocGuid = VffTlv.ParseRecords(
                BlankDocumentVffBuilder.BuildBlankVff().MetaDat,
                VffTemplate.MetaContainers)[0].Child(VffTemplate.T_META_GUID)!.Payload;

            byte[] a = SkpCreate.NewVffFile().ToBytes();
            byte[] b = SkpCreate.NewVffFile().ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(a));
            Assert.True(SkpCreate.CheckVffIntegrity(b));

            byte[] guidA = VffTlv.ParseRecords(
                EntriesOf(a).First(e => e.Name == "meta/meta.dat").Data,
                VffTemplate.MetaContainers)[0].Child(VffTemplate.T_META_GUID)!.Payload;
            byte[] guidB = VffTlv.ParseRecords(
                EntriesOf(b).First(e => e.Name == "meta/meta.dat").Data,
                VffTemplate.MetaContainers)[0].Child(VffTemplate.T_META_GUID)!.Payload;

            Assert.NotEqual(blankDocGuid, guidA);
            Assert.NotEqual(blankDocGuid, guidB);
            Assert.NotEqual(guidA, guidB);
            // RFC 4122 version 4 and variant bits in Windows mixed-endian layout:
            // byte 7 high nibble == 4, byte 8 high 2 bits == 0b10
            Assert.Equal(0x40, guidA[7] & 0xF0);
            Assert.Equal(0x80, guidA[8] & 0xC0);

            SkpModel parsed = SkpFile.Parse(a);
            Assert.Equal("{25.0.571}", parsed.Version);
            Assert.Empty(parsed.Root.Faces);
            Assert.Equal(0, parsed.UnreadRootEntities);
        }

        [Fact]
        public void FacesHolesEdgeFlagsAutoTriangulateAndHandleValidation()
        {
            var b = SkpCreate.NewVffFile();
            int red = b.AddMaterial("Red", (200, 40, 30));
            int blue = b.AddMaterial("Blue", (40, 80, 210), opacity: 0.5);
            int walls = b.AddLayer("Walls", (180, 60, 40));

            // Cross-builder and handle-kind validation
            Assert.Throws<SkpWriteException>(() => b.AddFace(Square, material: walls));
            Assert.Throws<SkpWriteException>(() => b.AddFace(Square, backMaterial: walls));
            Assert.Throws<SkpWriteException>(() => b.AddFace(Square, layer: red));
            var other = SkpCreate.NewVffFile();
            other.AddMaterial("Other1", (1, 1, 1));
            other.AddMaterial("Other2", (2, 2, 2));
            int foreignMat = other.AddMaterial("Foreign", (1, 2, 3));
            Assert.Throws<SkpWriteException>(() => b.AddFace(Square, material: foreignMat));

            // Non-coplanar rejected unless autoTriangulate=true
            var twisted = new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 4), (0, 10, 0) };
            Assert.Throws<SkpWriteException>(() => b.AddFace(twisted));
            b.AddFace(twisted, material: red, layer: walls, autoTriangulate: true, softEdges: true, smoothEdges: true);

            // Face with hole, back material, hidden edge flag
            b.AddFace(
                new (double, double, double)[] { (20, 0, 0), (50, 0, 0), (50, 30, 0), (20, 30, 0) },
                material: red,
                backMaterial: blue,
                layer: walls,
                holes: new[]
                {
                    new (double, double, double)[] { (28, 8, 0), (42, 8, 0), (42, 22, 0), (28, 22, 0) },
                },
                hiddenEdges: true);

            // Hidden face
            b.AddFace(
                new (double, double, double)[] { (60, 0, 0), (70, 0, 0), (70, 10, 0), (60, 10, 0) },
                layer: walls,
                hidden: true);

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);
            // 2 triangles from autoTriangulate + 1 holed face + 1 hidden face = 4
            Assert.Equal(4, model.Root.Faces.Count);
            Assert.Contains(model.Root.Faces.Values, f => f.Loops.Count == 2 && f.MaterialId != null && f.BackMaterialId != null);
            Assert.Contains(model.Root.Faces.Values, f => f.Hidden);
            Assert.Contains(model.Root.Edges.Values, e => e.Soft && e.Smooth);
            Assert.Contains(model.Root.Edges.Values, e => e.Hidden);
        }

        [Fact]
        public void MaterialRgbaAlphaSetsOpacityWhenOpacityNotExplicit()
        {
            var b = SkpCreate.NewVffFile();
            int halfAlpha = b.AddMaterial("HalfAlpha", (100, 150, 200, 128));
            int overrideAlpha = b.AddMaterial("OverrideAlpha", (100, 150, 200, 128), opacity: 0.9);
            int opaqueAlpha = b.AddMaterial("OpaqueAlpha", (100, 150, 200, 255));
            int zeroAlpha = b.AddMaterial("ZeroAlpha", (100, 150, 200, 0));

            Assert.Equal(halfAlpha, b.AddMaterial("HalfAlpha", (1, 1, 1)));
            b.AddFace(Square, material: halfAlpha, backMaterial: overrideAlpha);
            b.AddFace(new (double, double, double)[] { (20, 0, 0), (30, 0, 0), (30, 10, 0), (20, 10, 0) }, material: opaqueAlpha, backMaterial: zeroAlpha);

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);
            var byName = model.Materials.ToDictionary(m => m.Name);

            Assert.Equal(128.0 / 255.0, byName["HalfAlpha"].Transparency, 5);
            Assert.Equal(0.9, byName["OverrideAlpha"].Transparency, 5);
            Assert.Equal(1.0, byName["OpaqueAlpha"].Transparency, 5);
            Assert.Equal(0.0, byName["ZeroAlpha"].Transparency, 5);
        }

        [Fact]
        public void MaterialFolderNamesMatchSketchUp2025Fixture()
        {
            byte[] fixture = File.ReadAllBytes(Path.Combine(WriterFixturesDir, "material_folder_names_2025.skp"));
            var expectedFolders = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (VffZipEntry entry in EntriesOf(fixture))
            {
                if (entry.Name.StartsWith("materials/", StringComparison.Ordinal) &&
                    entry.Name.EndsWith("/material.xml", StringComparison.Ordinal))
                {
                    string folder = entry.Name.Substring("materials/".Length, entry.Name.Length - "materials/".Length - "/material.xml".Length);
                    string? rawName = Geometry.ExtractRawMaterialXmlName(Encoding.UTF8.GetString(entry.Data));
                    if (rawName != null && !folder.StartsWith("Layer_", StringComparison.Ordinal))
                    {
                        expectedFolders[rawName] = folder;
                    }
                }
            }
            Assert.NotEmpty(expectedFolders);

            var b = SkpCreate.NewVffFile();
            foreach (string rawName in expectedFolders.Keys)
            {
                b.AddMaterial(rawName, (120, 130, 140));
            }
            byte[] written = b.ToBytes();
            var actualFolders = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (VffZipEntry entry in EntriesOf(written))
            {
                if (entry.Name.StartsWith("materials/", StringComparison.Ordinal) &&
                    entry.Name.EndsWith("/material.xml", StringComparison.Ordinal))
                {
                    string folder = entry.Name.Substring("materials/".Length, entry.Name.Length - "materials/".Length - "/material.xml".Length);
                    string? rawName = Geometry.ExtractRawMaterialXmlName(Encoding.UTF8.GetString(entry.Data));
                    if (rawName != null && !folder.StartsWith("Layer_", StringComparison.Ordinal))
                    {
                        actualFolders[rawName] = folder;
                    }
                }
            }
            Assert.Equal(expectedFolders, actualFolders);
        }

        [Fact]
        public void ExistingTemplateMaterialLookupUsesXmlNameAndExtendsNestingTemplate()
        {
            // 1. Layer-named material template keeps Layer_ material distinct from user material
            string layerMatPath = Path.Combine(DotnetFixturesDir, "sdk_saved_layer_named_material_2021.skp");
            var b1 = SkpCreate.NewVffFile(layerMatPath);
            int m1 = b1.AddMaterial("ExtraMat", (10, 20, 30));
            b1.AddFace(Square, material: m1);
            byte[] d1 = b1.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(d1));
            Assert.Contains(SkpFile.Parse(d1).Materials, m => m.Name == "ExtraMat");

            // 2. Extending nesting_2021.skp preserves existing definitions and adds new ones
            string nestingPath = Path.Combine(DotnetFixturesDir, "nesting_2021.skp");
            SkpModel before = SkpFile.Parse(File.ReadAllBytes(nestingPath));
            var b2 = SkpCreate.NewVffFile(nestingPath);
            int accent = b2.AddMaterial("AddedTeal", (20, 155, 145));
            b2.AddFace(
                new (double, double, double)[] { (200, 0, 0), (220, 0, 0), (220, 20, 0), (200, 20, 0) },
                material: accent);
            byte[] d2 = b2.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(d2));
            SkpModel after = SkpFile.Parse(d2);
            Assert.Equal(before.Definitions.Count, after.Definitions.Count);
            Assert.Equal(before.Root.Faces.Count + 1, after.Root.Faces.Count);
            Assert.Contains(after.Materials, m => m.Name == "AddedTeal");
        }

        [Fact]
        public void SeededDefinitionGuidsAreDeterministicAcrossRuns()
        {
            byte[] Build(VffCreateOptions opts)
            {
                var b = SkpCreate.NewVffFile(opts);
                int mat = b.AddMaterial("SeedMat", (100, 150, 200));
                VffComponentDefinitionBuilder widget;
                using (widget = b.AddComponentDefinition("Widget"))
                {
                    widget.AddFace(Square, material: mat);
                }
                VffComponentDefinitionBuilder assembly;
                using (assembly = b.AddComponentDefinition("Assembly"))
                {
                    assembly.AddInstance(widget, translation: (0, 0, 0));
                    using (var grp = assembly.AddGroup("InnerGroup", translation: (0, 10, 0)))
                    {
                        grp.AddFace(Square, material: mat);
                    }
                }
                b.AddInstance(widget, translation: (20, 0, 0));
                b.AddInstance(assembly, translation: (40, 0, 0));
                return b.ToBytes();
            }

            var seedA = new VffCreateOptions { GuidSeed = 0x12345678, SaveTime = 1700000123L, DefinitionTime = 1700000456L };
            var seedB = new VffCreateOptions { GuidSeed = unchecked((int)0x87654321), SaveTime = 1700000123L, DefinitionTime = 1700000456L };
            byte[] run1 = Build(seedA);
            byte[] run2 = Build(seedA);
            byte[] runOther = Build(seedB);
            byte[] unseeded1 = Build(new VffCreateOptions());
            byte[] unseeded2 = Build(new VffCreateOptions());

            Assert.Equal(run1, run2);
            Assert.True(SkpCreate.CheckVffIntegrity(run1));

            Dictionary<string, string> GuidsOf(byte[] buf) =>
                SkpFile.Parse(buf).Definitions.Values.ToDictionary(d => d.Name, d => d.Guid);

            var g1 = GuidsOf(run1);
            var gOther = GuidsOf(runOther);
            var gu1 = GuidsOf(unseeded1);
            var gu2 = GuidsOf(unseeded2);
            Assert.NotEqual(g1["Widget"], gOther["Widget"]);
            Assert.NotEqual(g1["Assembly"], gOther["Assembly"]);
            Assert.NotEqual(gu1["Widget"], gu2["Widget"]);
        }

        [Fact]
        public void MaterialAttributeDictionariesWriteToMaterialXmlAndRoundTrip()
        {
            var b = SkpCreate.NewVffFile();
            int solid = b.AddMaterial(
                "AttrSolid",
                (210, 120, 60),
                attributeDicts: new[]
                {
                    new AttributeDict(
                        "all_types",
                        new Dictionary<string, object>
                        {
                            ["null_v"] = AttrNull.Instance,
                            ["bool_t"] = true,
                            ["bool_f"] = false,
                            ["int_v"] = -42,
                            ["dbl_v"] = 1.2345678901234567,
                            ["len_v"] = new AttrLength(48.25),
                            ["time_v"] = new AttrTimestamp(1700000500),
                            ["str_v"] = "before ]]> <mid> & \"quotes\" 'apos' caf\u00E9",
                            ["pt_v"] = new AttrPoint3d(1.5, -2.25, 3.75),
                            ["vec_v"] = new AttrVector3d(0.0, 1.0, -0.5),
                            ["arr_v"] = new object?[] { "x", 7, new object?[] { true, null, new AttrLength(2.5), new AttrPoint3d(1.0, 2.0, 3.0) } },
                            ["empty_arr"] = Array.Empty<object>(),
                        }),
                    new AttributeDict("dict<&>\"'name", new Dictionary<string, object> { ["key<&>\"'name"] = "ok" }),
                    new AttributeDict("empty_dict", new Dictionary<string, object>()),
                });
            int textured = b.AddTextureMaterial(
                "AttrTex",
                Path.Combine(WriterFixturesDir, "tex.png"),
                appliedWidth: 12.0,
                appliedHeight: 8.0,
                opacity: 1.0,
                attributes: new Dictionary<string, object> { ["grade"] = "A", ["tile_in"] = new AttrLength(12.0) },
                attributeDictName: "tex_meta");
            b.AddFace(Square, material: solid, backMaterial: textured);

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));

            var entries = EntriesOf(data).ToDictionary(e => e.Name, e => e.Data, StringComparer.Ordinal);
            string solidXml = Encoding.UTF8.GetString(entries["materials/AttrSolid/material.xml"]);
            string texXml = Encoding.UTF8.GetString(entries["materials/AttrTex/material.xml"]);
            Assert.Contains("xmlns:n0=\"http://sketchup.google.com/schemas/1.0/types\"", solidXml);
            Assert.Contains("<n0:AttributeDictionaries ", solidXml);
            Assert.Contains("]]]]><![CDATA[>", solidXml);
            Assert.Contains("<n0:AttributeDictionaries ", texXml);

            // Verify no 0x05DD attribute block inside model.dat 0x32C8 material records
            var containers = new HashSet<int>(VffTemplate.ModelContainers) { VffTemplate.T_MATERIAL, VffTemplate.T_ENTITY_BASE };
            VffRecord top = VffTlv.ParseRecords(entries["model.dat"], containers)[0];
            VffRecord matList = top.Child(VffTemplate.T_MATERIALS)!
                .Child(VffTemplate.T_MATERIAL_SECTION)!
                .Child(VffTemplate.T_MATERIAL_LIST)!;
            foreach (VffRecord mrec in matList.Children!)
            {
                VffRecord ebase = mrec.Child(VffTemplate.T_ENTITY_BASE)!;
                Assert.Null(ebase.Child(0x05DD));
            }

            // Verify .NET reader decodes every material XML dictionary and typed value
            SkpModel model = SkpFile.Parse(data);
            var byName = model.Materials.ToDictionary(m => m.Name);
            var attrSolid = byName["AttrSolid"].AttributeDictionaries;
            Assert.True(attrSolid.ContainsKey("all_types"));
            Assert.True(attrSolid.ContainsKey("dict<&>\"'name"));
            Assert.True(attrSolid.ContainsKey("empty_dict"));
            Assert.Empty(attrSolid["empty_dict"]);
            Assert.Equal("ok", attrSolid["dict<&>\"'name"]["key<&>\"'name"]);

            var all = attrSolid["all_types"];
            Assert.Null(all["null_v"]);
            Assert.Equal(true, all["bool_t"]);
            Assert.Equal(false, all["bool_f"]);
            Assert.Equal(-42, Convert.ToInt32(all["int_v"], CultureInfo.InvariantCulture));
            Assert.Equal(1.2345678901234567, Convert.ToDouble(all["dbl_v"], CultureInfo.InvariantCulture), 12);
            Assert.Equal(48.25, Convert.ToDouble(all["len_v"], CultureInfo.InvariantCulture), 12);
            Assert.Equal(1700000500L, Convert.ToInt64(all["time_v"], CultureInfo.InvariantCulture));
            Assert.Equal("before ]]> <mid> & \"quotes\" 'apos' caf\u00E9", all["str_v"]);
            Assert.Equal(new[] { 1.5, -2.25, 3.75 }, Assert.IsType<double[]>(all["pt_v"]));
            Assert.Equal(new[] { 0.0, 1.0, -0.5 }, Assert.IsType<double[]>(all["vec_v"]));

            var arr = Assert.IsType<List<object?>>(all["arr_v"]);
            Assert.Equal("x", arr[0]);
            Assert.Equal(7, Convert.ToInt32(arr[1], CultureInfo.InvariantCulture));
            var inner = Assert.IsType<List<object?>>(arr[2]);
            Assert.Equal(true, inner[0]);
            Assert.Null(inner[1]);
            Assert.Equal(2.5, Convert.ToDouble(inner[2], CultureInfo.InvariantCulture), 12);
            Assert.Equal(new[] { 1.0, 2.0, 3.0 }, Assert.IsType<double[]>(inner[3]));
            Assert.Empty(Assert.IsType<List<object?>>(all["empty_arr"]));

            var attrTex = byName["AttrTex"].AttributeDictionaries;
            Assert.Equal("A", attrTex["tex_meta"]["grade"]);
            Assert.Equal(12.0, Convert.ToDouble(attrTex["tex_meta"]["tile_in"], CultureInfo.InvariantCulture), 12);

            // Invalid material attributes fail cleanly without registering the material
            var bad = SkpCreate.NewVffFile();
            Assert.Throws<SkpWriteException>(() => bad.AddMaterial("BadFloat", (10, 20, 30), attributes: new Dictionary<string, object> { ["x"] = double.NaN }));
            Assert.Throws<SkpWriteException>(() => bad.AddMaterial("BadCtrl", (10, 20, 30), attributes: new Dictionary<string, object> { ["x"] = "bad\0char" }));
            Assert.False(bad.MaterialsByName.ContainsKey("BadFloat"));
            Assert.False(bad.MaterialsByName.ContainsKey("BadCtrl"));
        }

        [Fact]
        public void EntityAndModelAttributeDictionariesRoundTrip()
        {
            var b = SkpCreate.NewVffFile(new VffCreateOptions
            {
                AttributeDicts = new[]
                {
                    new AttributeDict(
                        "model_dict",
                        new Dictionary<string, object>
                        {
                            ["s"] = "hello",
                            ["i"] = 7,
                            ["d"] = 1.25,
                            ["b"] = true,
                            ["n"] = AttrNull.Instance,
                            ["l"] = new AttrLength(48.0),
                            ["p"] = new AttrPoint3d(1, 2, 3),
                            ["v"] = new AttrVector3d(0, 0, 1),
                            ["t"] = new AttrTimestamp(1700000500),
                            ["a"] = new object?[] { "x", 2, new object?[] { false, null } },
                        }),
                },
            });
            b.SetModelAttributes(new Dictionary<string, object> { ["author"] = "OpenSKP" }, "audit");
            int tag = b.AddLayer("Tagged", (10, 20, 30), attributes: new Dictionary<string, object> { ["discipline"] = "A-WALL" });
            b.AddFace(Square, layer: tag, attributes: new Dictionary<string, object> { ["panel"] = "P1" });

            VffComponentDefinitionBuilder attrComp;
            using (attrComp = b.AddComponentDefinition(
                "AttrComp",
                attributeDicts: new[]
                {
                    new AttributeDict("dynamic_attributes", new Dictionary<string, object> { ["lenx"] = new AttrLength(12.0) }),
                }))
            {
                attrComp.AddFace(Square);
            }
            b.AddInstance(
                attrComp,
                name: "Inst1",
                translation: (20, 0, 0),
                attributeDicts: new[]
                {
                    new AttributeDict("dynamic_attributes", new Dictionary<string, object> { ["lenx"] = new AttrLength(18.0), ["copies"] = 3 }),
                });
            using (var grp = b.AddGroup(
                "AttrGroup",
                translation: (40, 0, 0),
                attributes: new Dictionary<string, object> { ["bay"] = 2 }))
            {
                grp.AddFace(Square);
            }

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);

            Assert.Equal("hello", model.AttributeDictionaries["model_dict"]["s"]);
            Assert.Equal(7L, Convert.ToInt64(model.AttributeDictionaries["model_dict"]["i"], CultureInfo.InvariantCulture));
            Assert.Equal("OpenSKP", model.AttributeDictionaries["audit"]["author"]);
            // Verify layer attribute dictionary was written into the 0x3C8C layer entity base (0x05DD)
            byte[] modelDat = EntriesOf(data).First(e => e.Name == "model.dat").Data;
            var layerContainers = new HashSet<int>(VffTemplate.ModelContainers)
            {
                VffTemplate.T_LAYER, VffTemplate.T_ENTITY_BASE,
            };
            VffRecord layerList = VffTlv.ParseRecords(modelDat, layerContainers)[0]
                .Child(VffTemplate.T_LAYERS)!
                .Child(VffTemplate.T_LAYER_SECTION)!
                .Child(VffTemplate.T_LAYER_LIST)!;
            VffRecord taggedLayerRec = layerList.Children!
                .First(c => Encoding.UTF8.GetString(c.Child(VffTemplate.T_LAYER_NAME)!.Payload) == "Tagged");
            Assert.NotNull(taggedLayerRec.Child(VffTemplate.T_ENTITY_BASE)!.Child(0x05DD));
            Assert.Equal("P1", model.Root.Faces.Values.First().AttributeDictionaries["attributes"]["panel"]);
            var compDef = model.Definitions.Values.First(d => d.Name == "AttrComp");
            Assert.Equal(12.0, Convert.ToDouble(compDef.AttributeDictionaries["dynamic_attributes"]["lenx"], CultureInfo.InvariantCulture), 9);
            var inst = model.Root.Instances.First(i => i.Name == "Inst1");
            Assert.Equal(18.0, Convert.ToDouble(inst.AttributeDictionaries["dynamic_attributes"]["lenx"], CultureInfo.InvariantCulture), 9);
            var grpInst = model.Root.Instances.First(i => i.RefIdx.HasValue && model.Definitions[i.RefIdx.Value].IsGroup);
            Assert.Equal(2L, Convert.ToInt64(grpInst.AttributeDictionaries["attributes"]["bay"], CultureInfo.InvariantCulture));
        }

        [Fact]
        public void TexturesPngJpeg16BitAndPositionedUvsRoundTrip()
        {
            string pngPath = Path.Combine(WriterFixturesDir, "tex.png");
            byte[] jpgBytes = File.ReadAllBytes(Path.Combine(WriterFixturesDir, "tex.jpg"));
            byte[] grey16Bytes = Make16BitGreyscalePng(0x8000); // high byte = 128

            var b = SkpCreate.NewVffFile();
            int pngMat = b.AddTextureMaterial("PanelPNG", pngPath, appliedWidth: 12.0, appliedHeight: 8.0, opacity: 0.9, filename: "textures/panel.png");
            int jpgMat = b.AddTextureMaterialBytes(
                "StoneJPG",
                jpgBytes,
                new VffTextureMaterialOptions
                {
                    AppliedWidth = 16.0,
                    AppliedHeight = 10.0,
                    Filename = "textures/stone.jpg",
                    ImageName = "stone_tile.jpg",
                });
            int grey16Mat = b.AddTextureMaterialBytes(
                "Grey16",
                grey16Bytes,
                new VffTextureMaterialOptions
                {
                    AppliedWidth = 4.0,
                    AppliedHeight = 4.0,
                    Filename = "textures/grey16.png",
                });

            b.AddFace(
                new (double, double, double)[] { (0, 0, 0), (48, 0, 0), (48, 0, 36), (0, 0, 36) },
                material: pngMat,
                backMaterial: jpgMat,
                frontUv: new[]
                {
                    new UvCorrespondence((0, 0, 0), (0, 0)),
                    new UvCorrespondence((24, 0, 0), (2, 0)),
                    new UvCorrespondence((0, 0, 16), (0, 2)),
                },
                backUv: new[]
                {
                    new UvCorrespondence((0, 0, 0), (0, 0)),
                    new UvCorrespondence((16, 0, 0), (1, 0)),
                    new UvCorrespondence((0, 0, 10), (0, 1)),
                });
            b.AddFace(
                new (double, double, double)[] { (0, 10, 0), (10, 10, 0), (10, 20, 0), (0, 20, 0) },
                material: grey16Mat);

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);
            var byName = model.Materials.ToDictionary(m => m.Name);

            Assert.NotNull(byName["PanelPNG"].Texture);
            Assert.Equal(12.0, byName["PanelPNG"].Texture!.Width, 6);
            Assert.Equal(8.0, byName["PanelPNG"].Texture!.Height, 6);
            Assert.Equal(File.ReadAllBytes(pngPath), byName["PanelPNG"].Texture!.Data);

            Assert.NotNull(byName["StoneJPG"].Texture);
            Assert.Equal(jpgBytes, byName["StoneJPG"].Texture!.Data);
            Assert.Equal(16.0, byName["StoneJPG"].Texture!.Width, 6);

            // 16-bit greyscale 0x8000 averages to RGB (128, 128, 128)
            Assert.Equal((128, 128, 128, 255), byName["Grey16"].Color);

            Face uvFace = model.Root.Faces.Values.First(f => f.UvTransform != null);
            Assert.NotNull(uvFace.UvTransformBack);
            Assert.Equal(9, uvFace.UvTransform!.Length);
            Assert.Equal(9, uvFace.UvTransformBack!.Length);
        }

        [Fact]
        public void CurvesCirclesArcsPolylinesAndPartialRunSplittingRoundTrip()
        {
            var b = SkpCreate.NewVffFile();
            int mat = b.AddMaterial("Gold", (230, 185, 45));
            int tag = b.AddLayer("Curves", (25, 120, 200));

            b.AddCircle(
                (20, 20, 0),
                (0, 0, 1),
                14.0,
                numSegments: 7,
                material: mat,
                layer: tag,
                holes: new[] { new (double, double, double)[] { (16, 16, 0), (24, 16, 0), (24, 24, 0), (16, 24, 0) } });

            VffCurveHandle holeCurve = b.AddCircleCurve((60, 20, 0), (0, 0, 1), 5.0, numSegments: 7);
            Assert.Equal(7, holeCurve.Count);
            b.AddFace(
                new (double, double, double)[] { (48, 8, 0), (72, 8, 0), (72, 32, 0), (48, 32, 0) },
                material: mat,
                layer: tag,
                holes: new[] { holeCurve });

            b.AddArc((20, 55, 0), (0, 0, 1), 10.0, 0.0, Math.PI / 2.0, numSegments: 5, smoothEdges: true);
            b.AddPolyline(new (double, double, double)[] { (45, 50, 0), (55, 60, 4), (68, 52, 8), (78, 62, 12) }, layer: tag);
            b.AddPolyline(new (double, double, double)[] { (90, 45, 0), (104, 45, 0), (104, 59, 0), (90, 59, 0) }, closed: true, layer: tag);
            // Shares the (48,8,0)-(72,8,0) face edge and adds two fresh edges
            b.AddPolyline(new (double, double, double)[] { (48, 8, 0), (72, 8, 0), (84, 8, 0), (84, 20, 0) }, layer: tag);

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);
            Assert.Equal(3, model.Root.Arcs.Count);
            Assert.Equal(2, model.Root.Arcs.Values.Count(a => a.IsFullCircle));
            Assert.Contains(model.Root.Faces.Values, f => f.Loops.Count == 2);
        }

        [Fact]
        public void AnnotationsActiveSectionPlanesScenesCameraAndSketchUp2025LayoutParity()
        {
            var b = SkpCreate.NewVffFile();
            int dimTag = b.AddLayer("Dimensions", (200, 40, 40));
            int secTag = b.AddLayer("Sections", (40, 90, 200));
            int hideTag = b.AddLayer("HiddenInPlan", (120, 170, 60));

            b.AddFace(Square);
            b.AddText("North Corner", (0, 10, 0), (4, 4, 8), layer: dimTag);
            b.AddText("HUD Note", (0, 0, 0), screenPosition: (0.15, 0.85), displayLeader: false, layer: dimTag);
            b.AddDimension((0, 0, 0), (10, 0, 0), (0, -5, 0), layer: dimTag, text: "Wall A (10\")");
            b.AddDimension((10, 0, 0), (10, 10, 0), 4.0, layer: dimTag);
            b.AddConstructionLine((0, 5, 0), point2: (10, 5, 0), layer: dimTag);
            b.AddConstructionLine((5, 0, 0), direction: (0, 1, 0), layer: dimTag, hidden: true);
            b.AddConstructionPoint((5, 5, 3), layer: dimTag);
            b.AddSectionPlane((0, 0, 12), (0, 0, -1), name: "Plan Cut", symbol: "P1", layer: secTag);
            b.AddSectionPlane((5, 0, 0), (-1, 0, 0), name: "Active Cross", symbol: "S1", layer: secTag, active: true, locked: true);

            using (var grp = b.AddGroup("AnnotatedGroup", translation: (30, 0, 0)))
            {
                grp.AddText("Group text", (1, 2, 3), (4, 5, 6));
                grp.AddDimension((0, 0, 0), (4, 0, 0), text: "GrpDim");
                grp.AddConstructionLine((0, 0, 0), point2: (2, 2, 2));
                grp.AddConstructionPoint((3, 3, 3));
                grp.AddSectionPlane((0, 0, 2), (0, 0, 1), name: "Group section", symbol: "G1", layer: secTag, hidden: true);
            }

            b.SetCamera((100, -100, 80), (5, 5, 0), perspective: true, fov: 38.0);
            b.AddScene("Iso", (100, -100, 80), (5, 5, 0), perspective: true, fov: 40.0);
            b.AddScene("Plan", (5, 5, 100), (5, 5, 0), up: (0, 1, 0), perspective: false, orthoHeight: 80.0, hiddenLayers: new[] { hideTag });

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);

            // Root annotations
            Assert.Equal(2, model.Root.Texts.Count);
            Assert.Equal("North Corner", model.Root.Texts[0].Text);
            Assert.Equal("Dimensions", model.Root.Texts[0].Layer);
            Assert.Equal(2, model.Root.Dimensions.Count);
            Assert.Equal("Wall A (10\")", model.Root.Dimensions[0].Text);
            Assert.Equal("", model.Root.Dimensions[1].Text);
            Assert.Equal(2, model.Root.ConstructionLines.Count);
            Assert.Single(model.Root.ConstructionPoints);

            // Root VFF section planes decoded by .NET reader
            Assert.Equal(2, model.Root.SectionPlanes.Count);
            Assert.Equal("Plan Cut", model.Root.SectionPlanes[0].Name);
            Assert.Equal("P1", model.Root.SectionPlanes[0].Label);
            Assert.Equal("Sections", model.Root.SectionPlanes[0].Layer);
            Assert.Equal("Active Cross", model.Root.SectionPlanes[1].Name);
            Assert.Equal("S1", model.Root.SectionPlanes[1].Label);

            // Group annotations & section plane
            Definition grpDef = model.Definitions.Values.First(d => d.Name == "AnnotatedGroup");
            Assert.Single(grpDef.Texts);
            Assert.Equal("Group text", grpDef.Texts[0].Text);
            Assert.Single(grpDef.Dimensions);
            Assert.Equal("GrpDim", grpDef.Dimensions[0].Text);
            Assert.Single(grpDef.SectionPlanes);
            Assert.Equal("Group section", grpDef.SectionPlanes[0].Name);
            Assert.Equal("G1", grpDef.SectionPlanes[0].Label);
            Assert.True(grpDef.SectionPlanes[0].Hidden);
            Assert.Equal("Sections", grpDef.SectionPlanes[0].Layer);

            // Verify active section plane ID points to the second root section plane
            byte[] modelDat = EntriesOf(data).First(e => e.Name == "model.dat").Data;
            var activeContainers = new HashSet<int>(VffTemplate.ModelContainers)
            {
                VffTemplate.T_ENTITY_BASE, VffTemplate.T_DRAWING, VffTemplate.T_SECTION, VffTemplate.T_ACTIVE_SECTION,
            };
            VffRecord doc = VffTlv.ParseRecords(modelDat, activeContainers)[0];
            VffRecord rootContainer = FindFirstTag(doc, 0x1388)!;
            VffRecord sectionPool = rootContainer.Child(VffTemplate.T_SECTION_PLANES)!;
            var secIds = sectionPool.Children!
                .Select(sec => VffTlv.ReadVarint(FindFirstTag(sec, VffTemplate.T_ENTITY_BASE)!.Child(VffTemplate.T_ENTITY_ID)!.Payload))
                .ToList();
            VffRecord activeRec = rootContainer.Child(VffTemplate.T_ACTIVE_SECTION)!;
            Assert.Equal(secIds[1], VffTlv.ReadVarint(activeRec.Payload));

            // Scenes
            Assert.Equal(new[] { "Iso", "Plan" }, model.Pages.Select(p => p.Name).ToArray());
            Assert.False(model.Pages[0].Parallel);
            Assert.True(model.Pages[1].Parallel);
            Assert.Equal(80.0, model.Pages[1].OrthoHeight, 6);
            Assert.Equal(new[] { "HiddenInPlan" }, model.Pages[1].HiddenLayers.ToArray());

            // Child-tag layout parity with genuine SketchUp 2025 saves
            byte[] annFixture = File.ReadAllBytes(Path.Combine(WriterFixturesDir, "genuine_annotations_2025.skp"));
            byte[] sceneFixture = File.ReadAllBytes(Path.Combine(WriterFixturesDir, "genuine_scenes_2025.skp"));
            var parityBuilder = SkpCreate.NewVffFile();
            parityBuilder.AddText("Text", (0, 0, 0));
            parityBuilder.AddDimension((0, 0, 0), (10, 0, 0));
            parityBuilder.AddConstructionLine((0, 0, 0), point2: (1, 1, 1));
            parityBuilder.AddConstructionPoint((1, 2, 3));
            parityBuilder.AddSectionPlane((0, 0, 0), (0, 0, 1), name: "S", symbol: "S");
            parityBuilder.AddScene("Scene", (10, -10, 10), (0, 0, 0));
            byte[] parityBytes = parityBuilder.ToBytes();

            int[] FirstChildTags(byte[] skp, int targetTag)
            {
                byte[] md = EntriesOf(skp).First(e => e.Name == "model.dat").Data;
                var c = new HashSet<int>(VffTemplate.ModelContainers)
                {
                    0x55F0, 0x55F1, 0x55F4, 0x55F5, 0x5208, 0x5BCC, 0x59D8,
                    0x5BCD, 0x5BCE, 0x4269, 0x4268, 0x426C, 0x445C, 0x7148,
                    0x6F54, 0x34BC,
                };
                VffRecord found = FindFirstTag(VffTlv.ParseRecords(md, c)[0], targetTag)!;
                Assert.NotNull(found);
                return found.Children!.Select(ch => (int)ch.Tag).ToArray();
            }

            foreach (int tagId in new[] { 0x55F0, 0x5BCC, 0x4269, 0x426C, 0x445C })
            {
                Assert.Equal(FirstChildTags(annFixture, tagId), FirstChildTags(parityBytes, tagId));
            }
            Assert.Equal(FirstChildTags(sceneFixture, 0x7148), FirstChildTags(parityBytes, 0x7148));
        }

        [Fact]
        public void ComponentLifecycleFlagsThumbnailsAndNestedGroups()
        {
            var b = SkpCreate.NewVffFile();
            VffComponentDefinitionBuilder closedDef;
            using (closedDef = b.AddComponentDefinition("OpenDef"))
            {
                closedDef.AddFace(Square);
                // Cannot serialize while a definition is still open
                Assert.Throws<SkpWriteException>(() => b.ToBytes());
            }

            // Cannot add geometry to a closed definition
            Assert.Throws<SkpWriteException>(() => closedDef.AddFace(Square));

            const string explicitGuid = "22222222-3333-4444-8555-666666666666";
            VffComponentDefinitionBuilder billboardDef;
            using (billboardDef = b.AddComponentDefinition("Billboard", alwaysFacesCamera: true, shadowsFaceSun: true, guid: explicitGuid))
            {
                billboardDef.AddFace(Square);
            }
            b.AddInstance(billboardDef, name: "Tree1", translation: (20, 0, 0));

            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));
            SkpModel model = SkpFile.Parse(data);
            Definition billboard = model.Definitions.Values.First(d => d.Name == "Billboard");
            Assert.Equal(explicitGuid.Replace("-", ""), billboard.Guid);

            // Verify 275-byte 0x1585 definition thumbnail record inside model.dat (camera only, no 0x251E JPEG)
            byte[] modelDat = EntriesOf(data).First(e => e.Name == "model.dat").Data;
            var defContainers = new HashSet<int>(VffTemplate.ModelContainers)
            {
                VffTemplate.T_DEFINITION,
                VffTemplate.T_DEFINITION_THUMBNAIL,
                VffTemplate.T_THUMBNAIL,
            };
            VffRecord defList = VffTlv.ParseRecords(modelDat, defContainers)[0]
                .Child(VffTemplate.T_DEFINITIONS)!
                .Child(VffTemplate.T_DEFINITION_SECTION)!
                .Child(VffTemplate.T_DEFINITION_LIST)!;
            VffRecord billboardRec = defList.Children!
                .First(d => d.Tag == VffTemplate.T_DEFINITION &&
                            d.Child(VffTemplate.T_DEFINITION_NAME) != null &&
                            Encoding.UTF8.GetString(d.Child(VffTemplate.T_DEFINITION_NAME)!.Payload) == "Billboard");
            VffRecord thumbRec = billboardRec.Child(VffTemplate.T_DEFINITION_THUMBNAIL)!;
            Assert.NotNull(thumbRec);
            Assert.Equal(275, thumbRec.Value().Length);
            VffRecord innerThumb = thumbRec.Child(VffTemplate.T_THUMBNAIL)!;
            Assert.NotNull(innerThumb.Child(VffTemplate.T_THUMBNAIL_CAMERA));
            Assert.Null(innerThumb.Child(VffTemplate.T_THUMBNAIL_IMAGE));
        }

        [Fact]
        public void ExtremeFiniteCoordinatesAndUnicodeNamesRoundTrip()
        {
            var b1 = SkpCreate.NewVffFile();
            b1.AddConstructionLine((0, 0, 0), direction: (1e200, 0, 0));
            b1.AddConstructionLine((0, 0, 0), point2: (1e200, 0, 0));
            b1.AddSectionPlane((3, 4, 5), (1e200, 0, 0));
            b1.AddSectionPlane((3, 4, 5), (1e-200, 0, 0));
            SkpModel m1 = SkpFile.Parse(b1.ToBytes());
            foreach (ConstructionLine cl in m1.Root.ConstructionLines)
            {
                Assert.Equal(1.0, cl.Direction.X, 9);
                Assert.Equal(0.0, cl.Direction.Y, 9);
                Assert.Equal(0.0, cl.Direction.Z, 9);
            }
            foreach (SectionPlane sp in m1.Root.SectionPlanes)
            {
                Assert.Equal(1.0, sp.Plane[0], 9);
                Assert.True(!double.IsNaN(sp.Plane[3]) && !double.IsInfinity(sp.Plane[3]));
            }
            Assert.Throws<SkpWriteException>(() =>
                SkpCreate.NewVffFile().AddSectionPlane((1.7e308, 1.7e308, 1.7e308), (1, 1, 1)));

            var b2 = SkpCreate.NewVffFile();
            const string specialText = "Quoted \"label\" \u00FC \u6728\u6750\t\n";
            int specialTag = b2.AddLayer("Tag \"quoted\" / \u00FC \u6728\u6750");
            b2.AddText(specialText, (0, 0, 0), layer: specialTag);
            b2.AddScene("Special scene", (10, -10, 10), (0, 0, 0), hiddenLayers: new[] { specialTag });
            SkpModel m2 = SkpFile.Parse(b2.ToBytes());
            Assert.Equal(specialText, m2.Root.Texts[0].Text);
            Assert.Equal("Tag \"quoted\" / \u00FC \u6728\u6750", m2.Root.Texts[0].Layer);
            Assert.Equal(new[] { "Tag \"quoted\" / \u00FC \u6728\u6750" }, m2.Pages[0].HiddenLayers.ToArray());
        }

        [Fact]
        public void BinaryFormatSection7DocumentsEveryTagWrittenByVffWriter()
        {
            string repoRoot = FindRepoRoot();
            string vffSrc =
                File.ReadAllText(Path.Combine(repoRoot, "packages", "dotnet", "OpenSkp", "BlankDocumentVff.cs"), Encoding.UTF8) +
                File.ReadAllText(Path.Combine(repoRoot, "packages", "dotnet", "OpenSkp", "VffWriter", "Template.cs"), Encoding.UTF8) +
                File.ReadAllText(Path.Combine(repoRoot, "packages", "dotnet", "OpenSkp", "VffWriter", "Uv.cs"), Encoding.UTF8);

            var allowed = new HashSet<string>(StringComparer.Ordinal);
            foreach (Match m in Regex.Matches(vffSrc, @"\bT_[A-Z0-9_]+\s*=\s*0x([0-9A-Fa-f]+)"))
            {
                int val = Convert.ToInt32(m.Groups[1].Value, 16);
                string leHex = $"{val & 0xFF:X2}{(val >> 8) & 0xFF:X2}";
                allowed.Add(leHex);
            }

            string docPath = Path.Combine(repoRoot, "docs", "BINARY_FORMAT.md");
            string text = File.ReadAllText(docPath, Encoding.UTF8);
            int sec7 = text.IndexOf("## 7.", StringComparison.Ordinal);
            Assert.True(sec7 >= 0, "Expected '## 7.' section in docs/BINARY_FORMAT.md");
            string section7 = text.Substring(sec7);
            var docTags = new HashSet<string>(
                Regex.Matches(section7, @"`([0-9A-F]{4})`").Cast<Match>().Select(m => m.Groups[1].Value),
                StringComparer.Ordinal);
            Assert.NotEmpty(docTags);
            foreach (string tag in docTags)
            {
                Assert.Contains(tag, allowed);
            }
        }
    }
}
