using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.Json;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class InstancedHiddenExportTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static byte[] MakeSolidPng(byte r, byte g, byte b, int width = 2, int height = 2)
        {
            uint[] crcTable = new uint[256];
            for (uint n = 0; n < 256; n++)
            {
                uint c = n;
                for (int k = 0; k < 8; k++)
                {
                    c = (c & 1) != 0 ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
                }
                crcTable[n] = c;
            }

            uint Crc32(byte[] data, int offset, int count)
            {
                uint c = 0xFFFFFFFFu;
                for (int i = 0; i < count; i++)
                {
                    c = crcTable[(c ^ data[offset + i]) & 0xFF] ^ (c >> 8);
                }
                return c ^ 0xFFFFFFFFu;
            }

            void WriteBe32(Stream s, uint val)
            {
                s.WriteByte((byte)((val >> 24) & 0xFF));
                s.WriteByte((byte)((val >> 16) & 0xFF));
                s.WriteByte((byte)((val >> 8) & 0xFF));
                s.WriteByte((byte)(val & 0xFF));
            }

            void WriteChunk(Stream s, string tag, byte[] payload)
            {
                byte[] buf = new byte[4 + payload.Length];
                Encoding.ASCII.GetBytes(tag, 0, 4, buf, 0);
                Buffer.BlockCopy(payload, 0, buf, 4, payload.Length);
                WriteBe32(s, (uint)payload.Length);
                s.Write(buf, 0, buf.Length);
                WriteBe32(s, Crc32(buf, 0, buf.Length));
            }

            byte[] ihdr = new byte[13];
            ihdr[0] = (byte)((width >> 24) & 0xFF);
            ihdr[1] = (byte)((width >> 16) & 0xFF);
            ihdr[2] = (byte)((width >> 8) & 0xFF);
            ihdr[3] = (byte)(width & 0xFF);
            ihdr[4] = (byte)((height >> 24) & 0xFF);
            ihdr[5] = (byte)((height >> 16) & 0xFF);
            ihdr[6] = (byte)((height >> 8) & 0xFF);
            ihdr[7] = (byte)(height & 0xFF);
            ihdr[8] = 8;
            ihdr[9] = 2;

            byte[] raw = new byte[(1 + width * 3) * height];
            for (int y = 0; y < height; y++)
            {
                int rowOff = y * (1 + width * 3);
                raw[rowOff] = 0;
                for (int x = 0; x < width; x++)
                {
                    raw[rowOff + 1 + x * 3] = r;
                    raw[rowOff + 2 + x * 3] = g;
                    raw[rowOff + 3 + x * 3] = b;
                }
            }

            byte[] idat;
            using (var zms = new MemoryStream())
            {
                using (var z = new ZLibStream(zms, CompressionMode.Compress, leaveOpen: true))
                {
                    z.Write(raw, 0, raw.Length);
                }
                idat = zms.ToArray();
            }

            using var ms = new MemoryStream();
            ms.Write(new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A }, 0, 8);
            WriteChunk(ms, "IHDR", ihdr);
            WriteChunk(ms, "IDAT", idat);
            WriteChunk(ms, "IEND", Array.Empty<byte>());
            return ms.ToArray();
        }

        private static (JsonDocument Doc, byte[] Binary) ParseGlb(byte[] glb)
        {
            Assert.True(glb.Length >= 20);
            Assert.Equal("glTF", Encoding.ASCII.GetString(glb, 0, 4));
            Assert.Equal(2u, BitConverter.ToUInt32(glb, 4));
            Assert.Equal((uint)glb.Length, BitConverter.ToUInt32(glb, 8));
            int jsonLen = (int)BitConverter.ToUInt32(glb, 12);
            string jsonStr = Encoding.UTF8.GetString(glb, 20, jsonLen);
            var doc = JsonDocument.Parse(jsonStr);
            int binOff = 20 + jsonLen;
            byte[] bin = Array.Empty<byte>();
            if (binOff + 8 <= glb.Length)
            {
                int binLen = (int)BitConverter.ToUInt32(glb, binOff);
                bin = new byte[binLen];
                Buffer.BlockCopy(glb, binOff + 8, bin, 0, binLen);
            }
            return (doc, bin);
        }

        private static double[] Mat4Mul(double[] a, double[] b)
        {
            double[] r = new double[16];
            for (int col = 0; col < 4; col++)
            {
                for (int row = 0; row < 4; row++)
                {
                    double s = 0;
                    for (int k = 0; k < 4; k++)
                    {
                        s += a[k * 4 + row] * b[col * 4 + k];
                    }
                    r[col * 4 + row] = s;
                }
            }
            return r;
        }

        private static double[] NodeLocalMatrix(JsonElement node)
        {
            if (node.TryGetProperty("matrix", out var mProp))
            {
                double[] m = new double[16];
                int i = 0;
                foreach (var v in mProp.EnumerateArray())
                {
                    m[i++] = v.GetDouble();
                }
                return m;
            }
            double[] ident =
            {
                1, 0, 0, 0,
                0, 1, 0, 0,
                0, 0, 1, 0,
                0, 0, 0, 1,
            };
            if (node.TryGetProperty("translation", out var tProp))
            {
                int i = 0;
                foreach (var v in tProp.EnumerateArray())
                {
                    ident[12 + i++] = v.GetDouble();
                }
            }
            return ident;
        }

        private static List<double> ReadAccessor(JsonElement root, byte[] bin, int accIdx)
        {
            var acc = root.GetProperty("accessors")[accIdx];
            var bv = root.GetProperty("bufferViews")[acc.GetProperty("bufferView").GetInt32()];
            int baseOff = (bv.TryGetProperty("byteOffset", out var bvo) ? bvo.GetInt32() : 0)
                + (acc.TryGetProperty("byteOffset", out var ao) ? ao.GetInt32() : 0);
            int count = acc.GetProperty("count").GetInt32();
            int ctype = acc.GetProperty("componentType").GetInt32();
            string type = acc.GetProperty("type").GetString() ?? "SCALAR";
            int ncomp = type == "VEC3" ? 3 : type == "VEC2" ? 2 : 1;
            int compSize = ctype == 5123 ? 2 : 4;
            int stride = bv.TryGetProperty("byteStride", out var bs) ? bs.GetInt32() : compSize * ncomp;
            var values = new List<double>(count * ncomp);
            for (int i = 0; i < count; i++)
            {
                int off = baseOff + i * stride;
                for (int c = 0; c < ncomp; c++)
                {
                    if (ctype == 5126) values.Add(BitConverter.ToSingle(bin, off + c * 4));
                    else if (ctype == 5125) values.Add(BitConverter.ToUInt32(bin, off + c * 4));
                    else if (ctype == 5123) values.Add(BitConverter.ToUInt16(bin, off + c * 2));
                }
            }
            return values;
        }

        private static List<string> ExtractWorldTriangles(byte[] glb)
        {
            var (doc, bin) = ParseGlb(glb);
            using (doc)
            {
                var root = doc.RootElement;
                if (!root.TryGetProperty("scenes", out var scenes) || scenes.GetArrayLength() == 0)
                {
                    return new List<string>();
                }
                int sceneIdx = root.TryGetProperty("scene", out var si) ? si.GetInt32() : 0;
                var nodes = root.GetProperty("nodes");
                bool hasMeshes = root.TryGetProperty("meshes", out var meshes);
                var tris = new List<string>();
                double[] ident =
                {
                    1, 0, 0, 0,
                    0, 1, 0, 0,
                    0, 0, 1, 0,
                    0, 0, 0, 1,
                };

                static string Fmt(double v)
                {
                    double r = Math.Round(v, 4);
                    if (r == 0.0) r = 0.0;
                    return r.ToString("F4", CultureInfo.InvariantCulture);
                }

                void Walk(int nodeIdx, double[] parentM)
                {
                    var node = nodes[nodeIdx];
                    double[] world = Mat4Mul(parentM, NodeLocalMatrix(node));
                    if (hasMeshes && node.TryGetProperty("mesh", out var meshProp))
                    {
                        var mesh = meshes[meshProp.GetInt32()];
                        foreach (var prim in mesh.GetProperty("primitives").EnumerateArray())
                        {
                            var pos = ReadAccessor(root, bin, prim.GetProperty("attributes").GetProperty("POSITION").GetInt32());
                            List<int> idx;
                            if (prim.TryGetProperty("indices", out var idxProp))
                            {
                                idx = ReadAccessor(root, bin, idxProp.GetInt32()).Select(v => (int)v).ToList();
                            }
                            else
                            {
                                idx = Enumerable.Range(0, pos.Count / 3).ToList();
                            }
                            var wpts = new List<string>(pos.Count / 3);
                            for (int i = 0; i < pos.Count; i += 3)
                            {
                                double x = pos[i], y = pos[i + 1], z = pos[i + 2];
                                double wx = world[0] * x + world[4] * y + world[8] * z + world[12];
                                double wy = world[1] * x + world[5] * y + world[9] * z + world[13];
                                double wz = world[2] * x + world[6] * y + world[10] * z + world[14];
                                wpts.Add($"{Fmt(wx)},{Fmt(wy)},{Fmt(wz)}");
                            }
                            for (int i = 0; i + 2 < idx.Count; i += 3)
                            {
                                string a = wpts[idx[i]], b = wpts[idx[i + 1]], c = wpts[idx[i + 2]];
                                var rots = new[] { $"{a}|{b}|{c}", $"{b}|{c}|{a}", $"{c}|{a}|{b}" };
                                Array.Sort(rots, StringComparer.Ordinal);
                                tris.Add(rots[0]);
                            }
                        }
                    }
                    if (node.TryGetProperty("children", out var childrenProp))
                    {
                        foreach (var child in childrenProp.EnumerateArray())
                        {
                            Walk(child.GetInt32(), world);
                        }
                    }
                }

                if (scenes[sceneIdx].TryGetProperty("nodes", out var rootNodes))
                {
                    foreach (var rn in rootNodes.EnumerateArray())
                    {
                        Walk(rn.GetInt32(), ident);
                    }
                }
                tris.Sort(StringComparer.Ordinal);
                return tris;
            }
        }

        private static List<string> CollectNames(InstancedNode node)
        {
            var names = new List<string> { node.Name };
            foreach (var child in node.Children)
            {
                names.AddRange(CollectNames(child));
            }
            return names;
        }

        [Theory]
        [InlineData("instanced_hidden_vff.skp")]
        [InlineData("instanced_hidden_classic.skp")]
        public void InstancedGlbMatchesFlatGlbAndOmitsHiddenMeshes(string fixture)
        {
            byte[] bytes = File.ReadAllBytes(FixturePath(fixture));
            var flatGlb = GlbExport.ToGlb(SkpFile.BuildScene(bytes));
            var instScene = SkpFile.BuildInstancedScene(bytes);

            var sceneNames = CollectNames(instScene.SceneHierarchy);
            Assert.Contains("HiddenComp", sceneNames);
            Assert.Contains("HiddenGroup", sceneNames);
            Assert.Contains("NestedHidden", sceneNames);
            Assert.Contains("NestedHiddenGroup", sceneNames);

            var instGlb = InstancedGlbExport.ToInstancedGlb(instScene);
            var instAllGlb = InstancedGlbExport.ToInstancedGlb(instScene, new InstancedGlbOptions { IncludeHidden = true });

            var flatTris = ExtractWorldTriangles(flatGlb);
            var instTris = ExtractWorldTriangles(instGlb);
            var instAllTris = ExtractWorldTriangles(instAllGlb);

            Assert.Equal(12, flatTris.Count);
            Assert.Equal(flatTris, instTris);
            Assert.Equal(28, instAllTris.Count);

            var (visDoc, _) = ParseGlb(instGlb);
            var (allDoc, _) = ParseGlb(instAllGlb);
            using (visDoc)
            using (allDoc)
            {
                Assert.Equal(2, visDoc.RootElement.GetProperty("meshes").GetArrayLength());
                Assert.Equal(4, allDoc.RootElement.GetProperty("meshes").GetArrayLength());

                var visNodeNames = new List<string>();
                foreach (var n in visDoc.RootElement.GetProperty("nodes").EnumerateArray())
                {
                    if (n.TryGetProperty("name", out var np)) visNodeNames.Add(np.GetString() ?? "");
                    if (n.TryGetProperty("children", out var cp)) Assert.True(cp.GetArrayLength() > 0);
                }
                Assert.DoesNotContain("HiddenComp", visNodeNames);
                Assert.DoesNotContain("HiddenGroup", visNodeNames);
                Assert.DoesNotContain("NestedHidden", visNodeNames);
                Assert.DoesNotContain("NestedHiddenGroup", visNodeNames);
            }
        }

        [Fact]
        public void OmitsHiddenOnlyMeshesMaterialsAndTextures()
        {
            var b = new SkpBuilder();
            int visMat = b.AddTextureMaterialBytes("VisibleTex", MakeSolidPng(30, 180, 60), filename: "visible.png");
            int hidMat = b.AddTextureMaterialBytes("HiddenTex", MakeSolidPng(220, 40, 40), filename: "hidden.png");

            ComponentDefinitionBuilder visDef;
            using (visDef = b.AddComponentDefinition("VisBox"))
            {
                visDef.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                    material: visMat,
                    backMaterial: visMat);
            }
            ComponentDefinitionBuilder hidDef;
            using (hidDef = b.AddComponentDefinition("HidBox"))
            {
                hidDef.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                    material: hidMat,
                    backMaterial: hidMat);
            }
            b.AddInstance(visDef, name: "VisInst");
            b.AddInstance(hidDef, name: "HidInst", translation: (30, 0, 0), hidden: true);

            byte[] skpBytes = b.ToBytes();
            var instScene = SkpFile.BuildInstancedScene(skpBytes);

            var glbVis = InstancedGlbExport.ToInstancedGlb(instScene, new InstancedGlbOptions { Textures = true });
            var glbAll = InstancedGlbExport.ToInstancedGlb(instScene, new InstancedGlbOptions { Textures = true, IncludeHidden = true });
            var glbFlat = GlbExport.ToGlb(SkpFile.BuildScene(skpBytes), new GlbOptions { Textures = true });

            var (vDoc, _) = ParseGlb(glbVis);
            var (aDoc, _) = ParseGlb(glbAll);
            using (vDoc)
            using (aDoc)
            {
                Assert.Equal(1, vDoc.RootElement.GetProperty("meshes").GetArrayLength());
                Assert.Equal(2, aDoc.RootElement.GetProperty("meshes").GetArrayLength());
                Assert.Equal(1, vDoc.RootElement.GetProperty("materials").GetArrayLength());
                Assert.Equal(2, aDoc.RootElement.GetProperty("materials").GetArrayLength());
                Assert.Equal("VisibleTex", vDoc.RootElement.GetProperty("materials")[0].GetProperty("name").GetString());
                Assert.Equal(1, vDoc.RootElement.GetProperty("images").GetArrayLength());
                Assert.Equal(2, aDoc.RootElement.GetProperty("images").GetArrayLength());
            }

            Assert.Equal(ExtractWorldTriangles(glbFlat), ExtractWorldTriangles(glbVis));
        }

        [Fact]
        public void SwitchedOffTagStaysVisibleLikeFlatExport()
        {
            var b = new SkpBuilder();
            int offTag = b.AddLayer("OffTag", hidden: true);
            ComponentDefinitionBuilder tile;
            using (tile = b.AddComponentDefinition("Tile"))
            {
                tile.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) });
            }
            b.AddInstance(tile, name: "OnOffTag", layer: offTag);

            byte[] skpBytes = b.ToBytes();
            var flatTris = ExtractWorldTriangles(GlbExport.ToGlb(SkpFile.BuildScene(skpBytes)));
            var instTris = ExtractWorldTriangles(InstancedGlbExport.ToInstancedGlb(SkpFile.BuildInstancedScene(skpBytes)));

            Assert.NotEmpty(flatTris);
            Assert.Equal(flatTris, instTris);
        }

        [Fact]
        public void FarLooseEdgesWithoutHiddenIsByteForByteIdentical()
        {
            byte[] bytes = File.ReadAllBytes(FixturePath("far_loose_edges_2017.skp"));
            var instScene = SkpFile.BuildInstancedScene(bytes);

            var meshOriginByDef = new Dictionary<object, (double X, double Y, double Z)>();
            foreach (var r in instScene.MeshResources)
            {
                if (r.DefinitionId != null) meshOriginByDef[r.DefinitionId] = r.Origin;
            }
            foreach (var c in instScene.CurveResources)
            {
                if (c.DefinitionId != null && meshOriginByDef.TryGetValue(c.DefinitionId, out var expectedOrigin))
                {
                    Assert.Equal(expectedOrigin, c.Origin);
                }
            }

            var glbDefault = InstancedGlbExport.ToInstancedGlb(instScene);
            var glbInclude = InstancedGlbExport.ToInstancedGlb(instScene, new InstancedGlbOptions { IncludeHidden = true });
            var glbFlat = GlbExport.ToGlb(SkpFile.BuildScene(bytes));

            Assert.Equal(glbInclude, glbDefault);
            Assert.Equal(ExtractWorldTriangles(glbFlat), ExtractWorldTriangles(glbDefault));
        }
    }
}
