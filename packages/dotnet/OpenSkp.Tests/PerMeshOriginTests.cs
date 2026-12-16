using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Xunit;

namespace OpenSkp.Tests
{
    public class PerMeshOriginTests
    {
        private const double InchesPerMetre = 1.0 / 0.0254;
        private const double BoxWIn = 10.0; // 254 mm
        private const double BoxDIn = 20.0; // 508 mm
        private const double BoxHIn = 10.0; // 254 mm
        private const double FarM = 3_000_000.0; // 3,000 km

        private static void AddBoxFaces(
            Action<IReadOnlyList<(double X, double Y, double Z)>> addFace,
            double x0, double y0, double z0,
            double dx, double dy, double dz)
        {
            double x1 = x0 + dx, y1 = y0 + dy, z1 = z0 + dz;
            addFace(new[] { (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0) });
            addFace(new[] { (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1) });
            addFace(new[] { (x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1) });
            addFace(new[] { (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0) });
            addFace(new[] { (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0) });
            addFace(new[] { (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1) });
        }

        private static byte[] MakeBoxSkp(double offsetXMetres, bool asComponent = true)
        {
            var b = SkpCreate.NewVffFile();
            double offIn = offsetXMetres * InchesPerMetre;
            if (asComponent)
            {
                var def = b.AddComponentDefinition("Box");
                AddBoxFaces(pts => def.AddFace(pts), 0, 0, 0, BoxWIn, BoxDIn, BoxHIn);
                def.Close();
                b.AddInstance(def, name: "Box1", translation: (offIn, 0, 0));
            }
            else
            {
                AddBoxFaces(pts => b.AddFace(pts), offIn, 0, 0, BoxWIn, BoxDIn, BoxHIn);
            }
            return b.ToBytes();
        }

        private static (JsonDocument Doc, byte[] Bin) ParseGlb(byte[] glb)
        {
            uint magic = BitConverter.ToUInt32(glb, 0);
            Assert.Equal(0x46546C67u, magic);
            int jsonLen = BitConverter.ToInt32(glb, 12);
            string jsonStr = Encoding.UTF8.GetString(glb, 20, jsonLen);
            int binStart = 20 + jsonLen;
            int binLen = BitConverter.ToInt32(glb, binStart);
            var bin = new byte[binLen];
            Buffer.BlockCopy(glb, binStart + 8, bin, 0, binLen);
            return (JsonDocument.Parse(jsonStr), bin);
        }

        private static double[] Mul4(double[] a, double[] b)
        {
            var outM = new double[16];
            for (int col = 0; col < 4; col++)
            {
                for (int row = 0; row < 4; row++)
                {
                    double s = 0;
                    for (int k = 0; k < 4; k++) s += a[k * 4 + row] * b[col * 4 + k];
                    outM[col * 4 + row] = s;
                }
            }
            return outM;
        }

        private static (double X, double Y, double Z) TransformPt(double[] m, double x, double y, double z) =>
            (
                m[0] * x + m[4] * y + m[8] * z + m[12],
                m[1] * x + m[5] * y + m[9] * z + m[13],
                m[2] * x + m[6] * y + m[10] * z + m[14]
            );

        private static (double[] Min, double[] Max) WorldBoundsOfGlb(byte[] glb)
        {
            var (doc, bin) = ParseGlb(glb);
            using (doc)
            {
                var root = doc.RootElement;
                var nodes = root.GetProperty("nodes");
                var meshes = root.GetProperty("meshes");
                var accessors = root.GetProperty("accessors");
                var bufferViews = root.GetProperty("bufferViews");
                var sceneNodes = root.GetProperty("scenes")[0].GetProperty("nodes");

                var min = new[] { double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity };
                var max = new[] { double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity };

                double[] NodeMatrix(JsonElement node)
                {
                    if (node.TryGetProperty("matrix", out var matEl))
                    {
                        var m = new double[16];
                        int idx = 0;
                        foreach (var el in matEl.EnumerateArray()) m[idx++] = el.GetDouble();
                        return m;
                    }
                    var t = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
                    if (node.TryGetProperty("translation", out var trEl))
                    {
                        int idx = 0;
                        foreach (var el in trEl.EnumerateArray()) t[12 + idx++] = el.GetDouble();
                    }
                    return t;
                }

                void Walk(int nodeIdx, double[] parent)
                {
                    var node = nodes[nodeIdx];
                    var world = Mul4(parent, NodeMatrix(node));
                    if (node.TryGetProperty("mesh", out var meshIdxEl))
                    {
                        var mesh = meshes[meshIdxEl.GetInt32()];
                        foreach (var prim in mesh.GetProperty("primitives").EnumerateArray())
                        {
                            int posAccIdx = prim.GetProperty("attributes").GetProperty("POSITION").GetInt32();
                            var acc = accessors[posAccIdx];
                            var bv = bufferViews[acc.GetProperty("bufferView").GetInt32()];
                            int offset = (bv.TryGetProperty("byteOffset", out var bvo) ? bvo.GetInt32() : 0)
                                       + (acc.TryGetProperty("byteOffset", out var ao) ? ao.GetInt32() : 0);
                            int count = acc.GetProperty("count").GetInt32();
                            for (int i = 0; i < count; i++)
                            {
                                float x = BitConverter.ToSingle(bin, offset + i * 12);
                                float y = BitConverter.ToSingle(bin, offset + i * 12 + 4);
                                float z = BitConverter.ToSingle(bin, offset + i * 12 + 8);
                                var (wx, wy, wz) = TransformPt(world, x, y, z);
                                if (wx < min[0]) min[0] = wx; if (wx > max[0]) max[0] = wx;
                                if (wy < min[1]) min[1] = wy; if (wy > max[1]) max[1] = wy;
                                if (wz < min[2]) min[2] = wz; if (wz > max[2]) max[2] = wz;
                            }
                        }
                    }
                    if (node.TryGetProperty("children", out var childrenEl))
                    {
                        foreach (var ch in childrenEl.EnumerateArray()) Walk(ch.GetInt32(), world);
                    }
                }

                var identity = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
                foreach (var n in sceneNodes.EnumerateArray()) Walk(n.GetInt32(), identity);
                return (min, max);
            }
        }

        private static Dictionary<string, (double[] Min, double[] Max)> InstancedWorldBoundsByNodeName(InstancedScene scene)
        {
            var resById = scene.MeshResources.ToDictionary(r => r.Id);
            var outMap = new Dictionary<string, (double[] Min, double[] Max)>();

            void Walk(InstancedNode node, double[] parent)
            {
                var world = Mul4(parent, node.Matrix);
                if (node.MeshResourceId != null && resById.TryGetValue(node.MeshResourceId, out var res))
                {
                    var min = new[] { double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity };
                    var max = new[] { double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity };
                    foreach (var prim in res.Primitives)
                    {
                        for (int i = 0; i < prim.Positions.Length; i += 3)
                        {
                            var (wx, wy, wz) = TransformPt(world, prim.Positions[i], prim.Positions[i + 1], prim.Positions[i + 2]);
                            if (wx < min[0]) min[0] = wx; if (wx > max[0]) max[0] = wx;
                            if (wy < min[1]) min[1] = wy; if (wy > max[1]) max[1] = wy;
                            if (wz < min[2]) min[2] = wz; if (wz > max[2]) max[2] = wz;
                        }
                    }
                    outMap[node.Name] = (min, max);
                }
                foreach (var ch in node.Children) Walk(ch, world);
            }

            var identity = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
            Walk(scene.SceneHierarchy, identity);
            return outMap;
        }

        private static Dictionary<string, (double[] Min, double[] Max)> GlbBoundsByNodeName(byte[] glb)
        {
            var (doc, bin) = ParseGlb(glb);
            using (doc)
            {
                var root = doc.RootElement;
                var nodes = root.GetProperty("nodes");
                var meshes = root.GetProperty("meshes");
                var accessors = root.GetProperty("accessors");
                var bufferViews = root.GetProperty("bufferViews");
                var sceneNodes = root.GetProperty("scenes")[0].GetProperty("nodes");
                var outMap = new Dictionary<string, (double[] Min, double[] Max)>();

                double[] NodeMatrix(JsonElement node)
                {
                    if (node.TryGetProperty("matrix", out var matEl))
                    {
                        var m = new double[16];
                        int idx = 0;
                        foreach (var el in matEl.EnumerateArray()) m[idx++] = el.GetDouble();
                        return m;
                    }
                    var t = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
                    if (node.TryGetProperty("translation", out var trEl))
                    {
                        int idx = 0;
                        foreach (var el in trEl.EnumerateArray()) t[12 + idx++] = el.GetDouble();
                    }
                    return t;
                }

                void Walk(int nodeIdx, double[] parent)
                {
                    var node = nodes[nodeIdx];
                    var world = Mul4(parent, NodeMatrix(node));
                    if (node.TryGetProperty("mesh", out var meshIdxEl))
                    {
                        var mesh = meshes[meshIdxEl.GetInt32()];
                        var min = new[] { double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity };
                        var max = new[] { double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity };
                        foreach (var prim in mesh.GetProperty("primitives").EnumerateArray())
                        {
                            int posAccIdx = prim.GetProperty("attributes").GetProperty("POSITION").GetInt32();
                            var acc = accessors[posAccIdx];
                            var bv = bufferViews[acc.GetProperty("bufferView").GetInt32()];
                            int offset = (bv.TryGetProperty("byteOffset", out var bvo) ? bvo.GetInt32() : 0)
                                       + (acc.TryGetProperty("byteOffset", out var ao) ? ao.GetInt32() : 0);
                            int count = acc.GetProperty("count").GetInt32();
                            for (int i = 0; i < count; i++)
                            {
                                float x = BitConverter.ToSingle(bin, offset + i * 12);
                                float y = BitConverter.ToSingle(bin, offset + i * 12 + 4);
                                float z = BitConverter.ToSingle(bin, offset + i * 12 + 8);
                                var (wx, wy, wz) = TransformPt(world, x, y, z);
                                if (wx < min[0]) min[0] = wx; if (wx > max[0]) max[0] = wx;
                                if (wy < min[1]) min[1] = wy; if (wy > max[1]) max[1] = wy;
                                if (wz < min[2]) min[2] = wz; if (wz > max[2]) max[2] = wz;
                            }
                        }
                        string name = node.TryGetProperty("name", out var nEl) ? (nEl.GetString() ?? "") : "";
                        outMap[name] = (min, max);
                    }
                    if (node.TryGetProperty("children", out var childrenEl))
                    {
                        foreach (var ch in childrenEl.EnumerateArray()) Walk(ch.GetInt32(), world);
                    }
                }

                var identity = new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 };
                foreach (var n in sceneNodes.EnumerateArray()) Walk(n.GetInt32(), identity);
                return outMap;
            }
        }

        [Fact]
        public void NearOriginBoxKeepsZeroOriginAndUntranslatedGlbNode()
        {
            var skp = MakeBoxSkp(0.0);
            var scene = SkpFile.BuildScene(skp);
            Assert.NotEmpty(scene.SurfacePrimitives);
            foreach (var prim in scene.GlbPrimitives)
            {
                Assert.Equal((0.0, 0.0, 0.0), prim.Origin);
                Assert.Equal((0.0, 0.0, 0.0), scene.MeshIndex[prim.GeomName].Origin);
            }

            var glb = GlbExport.ToGlb(scene);
            var (doc, _) = ParseGlb(glb);
            using (doc)
            {
                var nodes = doc.RootElement.GetProperty("nodes");
                Assert.Equal(1, nodes.GetArrayLength());
                Assert.False(nodes[0].TryGetProperty("translation", out _));
            }
        }

        [Fact]
        public void FarBakedBoxPreservesMillimetreDimensionsAndOrigin()
        {
            var skp = MakeBoxSkp(FarM);
            var scene = SkpFile.BuildScene(skp);
            Assert.NotEmpty(scene.SurfacePrimitives);

            double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
            double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
            double minZ = double.PositiveInfinity, maxZ = double.NegativeInfinity;

            foreach (var prim in scene.SurfacePrimitives)
            {
                Assert.Equal((FarM, 0.0, 0.0), prim.Origin);
                Assert.Equal(prim.Origin, scene.MeshIndex[prim.GeomName].Origin);
                var world = Scene.WorldPositions(prim);
                for (int i = 0; i < world.Length; i += 3)
                {
                    if (world[i] < minX) minX = world[i];
                    if (world[i] > maxX) maxX = world[i];
                    if (world[i + 1] < minY) minY = world[i + 1];
                    if (world[i + 1] > maxY) maxY = world[i + 1];
                    if (world[i + 2] < minZ) minZ = world[i + 2];
                    if (world[i + 2] > maxZ) maxZ = world[i + 2];
                }
            }

            Assert.InRange(minX, FarM - 1e-5, FarM + 1e-5);
            Assert.InRange(maxX - minX, 0.254 - 1e-5, 0.254 + 1e-5);
            Assert.InRange(maxY - minY, 0.254 - 1e-5, 0.254 + 1e-5);
            Assert.InRange(maxZ - minZ, 0.508 - 1e-5, 0.508 + 1e-5);

            var glb = GlbExport.ToGlb(scene);
            var (doc, _) = ParseGlb(glb);
            using (doc)
            {
                var node = doc.RootElement.GetProperty("nodes")[0];
                var tr = node.GetProperty("translation");
                Assert.Equal(FarM, tr[0].GetDouble(), 6);
                Assert.Equal(0.0, tr[1].GetDouble(), 6);
                Assert.Equal(0.0, tr[2].GetDouble(), 6);
            }
            var (gMin, gMax) = WorldBoundsOfGlb(glb);
            Assert.InRange(gMin[0], FarM - 1e-5, FarM + 1e-5);
            Assert.InRange(gMax[0] - gMin[0], 0.254 - 1e-5, 0.254 + 1e-5);
            Assert.InRange(gMax[1] - gMin[1], 0.254 - 1e-5, 0.254 + 1e-5);
            Assert.InRange(gMax[2] - gMin[2], 0.508 - 1e-5, 0.508 + 1e-5);
        }

        [Fact]
        public void AllBakedExportersAddPerMeshOriginBackAt3000Km()
        {
            var skp = MakeBoxSkp(FarM);
            var scene = SkpFile.BuildScene(skp);

            void AssertSpan(IEnumerable<double> xs)
            {
                var list = xs.ToList();
                Assert.NotEmpty(list);
                double lo = list.Min();
                double hi = list.Max();
                Assert.InRange(lo, FarM - 1e-4, FarM + 1e-4);
                Assert.InRange(hi - lo, 0.254 - 1e-4, 0.254 + 1e-4);
            }

            // OBJ
            string obj = ObjExport.ToObj(scene);
            AssertSpan(obj.Split('\n')
                .Where(l => l.StartsWith("v ", StringComparison.Ordinal))
                .Select(l => double.Parse(l.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1], CultureInfo.InvariantCulture)));

            // ASCII STL
            string stl = StlExport.ToStlAscii(scene, 1.0f);
            AssertSpan(stl.Split('\n')
                .Select(l => l.Trim())
                .Where(l => l.StartsWith("vertex ", StringComparison.Ordinal))
                .Select(l => double.Parse(l.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1], CultureInfo.InvariantCulture)));

            // ASCII PLY
            string ply = PlyExport.ToPlyAscii(scene);
            var plyLines = ply.Split('\n');
            int endHdr = Array.IndexOf(plyLines, "end_header");
            var plyXs = new List<double>();
            for (int i = endHdr + 1; i < plyLines.Length; i++)
            {
                var parts = plyLines[i].Trim().Split(' ', StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length == 12) plyXs.Add(double.Parse(parts[0], CultureInfo.InvariantCulture));
            }
            AssertSpan(plyXs);

            // DAE
            string dae = DaeExport.ToDae(scene).Xml;
            var daeMatch = Regex.Match(dae, @"<float_array[^>]*-position-array[^>]*>([^<]+)</float_array>");
            Assert.True(daeMatch.Success);
            var daeNums = daeMatch.Groups[1].Value.Split(new[] { ' ', '\n', '\r', '\t' }, StringSplitOptions.RemoveEmptyEntries)
                .Select(s => double.Parse(s, CultureInfo.InvariantCulture)).ToArray();
            var daeXs = new List<double>();
            for (int i = 0; i < daeNums.Length; i += 3) daeXs.Add(daeNums[i]);
            AssertSpan(daeXs);

            // DXF (metres)
            string dxf = DxfExport.ToDxf(scene, scale: 1.0);
            var dxfLines = dxf.Split('\n').Select(l => l.Trim()).ToArray();
            int entStart = Array.IndexOf(dxfLines, "ENTITIES");
            Assert.True(entStart >= 0);
            var dxfXs = new List<double>();
            for (int i = entStart; i < dxfLines.Length - 1; i++)
            {
                if (dxfLines[i] == "10" && double.TryParse(dxfLines[i + 1], NumberStyles.Float, CultureInfo.InvariantCulture, out double v) && Math.Abs(v) > 1000.0)
                {
                    dxfXs.Add(v);
                }
            }
            AssertSpan(dxfXs);

            // IFC4
            string ifc = IfcExport.ToIfc(scene, scale: 1.0);
            var ifcMatch = Regex.Match(ifc, @"IFCCARTESIANPOINTLIST3D\(\((.+)\)\);");
            Assert.True(ifcMatch.Success);
            var ifcXs = Regex.Matches(ifcMatch.Groups[1].Value, @"\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\)")
                .Cast<Match>()
                .Select(m => double.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture));
            AssertSpan(ifcXs);
        }

        [Fact]
        public void InstancedSceneFarDefinitionPreservesMillimetresAndBounds()
        {
            var b = SkpCreate.NewVffFile();
            double offIn = FarM * InchesPerMetre;
            var def = b.AddComponentDefinition("FarBox");
            AddBoxFaces(pts => def.AddFace(pts), offIn, 0, 0, BoxWIn, BoxDIn, BoxHIn);
            def.Close();
            b.AddInstance(def, name: "FarBox1");

            var inst = SkpFile.BuildInstancedScene(b.ToBytes());
            Assert.Single(inst.MeshResources);
            Assert.Equal((FarM, 0.0, 0.0), inst.MeshResources[0].Origin);
            Assert.Equal((FarM, 0.0, 0.0), inst.SceneHierarchy.Children[0].MeshOrigin);

            Assert.NotNull(inst.Bounds);
            Assert.InRange(inst.Bounds!.Min.X, FarM - 1e-4, FarM + 1e-4);
            Assert.InRange(inst.Bounds.Size.X, 0.254 - 1e-4, 0.254 + 1e-4);
            Assert.InRange(inst.Bounds.Size.Y, 0.254 - 1e-4, 0.254 + 1e-4);
            Assert.InRange(inst.Bounds.Size.Z, 0.508 - 1e-4, 0.508 + 1e-4);
        }

        [Fact]
        public void Issue903NestedComponentUnderFarDefinitionStaysInPlace()
        {
            var b = SkpCreate.NewVffFile();
            double farIn = 1000.0 * InchesPerMetre;
            double boxIn = 1.0 * InchesPerMetre;

            var inner = b.AddComponentDefinition("Inner");
            AddBoxFaces(pts => inner.AddFace(pts), 0, 0, 0, boxIn, boxIn, boxIn);
            inner.Close();

            var outer = b.AddComponentDefinition("Outer");
            AddBoxFaces(pts => outer.AddFace(pts), farIn, 0, 0, boxIn, boxIn, boxIn);
            outer.AddInstance(inner, name: "InnerInst", translation: (5.0 * InchesPerMetre, 0, 0));
            outer.Close();

            b.AddInstance(outer, name: "OuterInst");
            var bytes = b.ToBytes();

            var inst = SkpFile.BuildInstancedScene(bytes);
            var byName = InstancedWorldBoundsByNodeName(inst);
            Assert.InRange(byName["OuterInst"].Min[0], 1000.0 - 1e-4, 1000.0 + 1e-4);
            Assert.InRange(byName["OuterInst"].Max[0], 1001.0 - 1e-4, 1001.0 + 1e-4);
            Assert.InRange(byName["InnerInst"].Min[0], 5.0 - 1e-4, 5.0 + 1e-4);
            Assert.InRange(byName["InnerInst"].Max[0], 6.0 - 1e-4, 6.0 + 1e-4);

            Assert.NotNull(inst.Bounds);
            Assert.InRange(inst.Bounds!.Min.X, 5.0 - 1e-4, 5.0 + 1e-4);
            Assert.InRange(inst.Bounds.Max.X, 1001.0 - 1e-4, 1001.0 + 1e-4);

            var glb = InstancedGlbExport.ToInstancedGlb(inst);
            var glbByName = GlbBoundsByNodeName(glb);
            Assert.InRange(glbByName["OuterInst"].Min[0], 1000.0 - 1e-4, 1000.0 + 1e-4);
            Assert.InRange(glbByName["InnerInst"].Min[0], 5.0 - 1e-4, 5.0 + 1e-4);
            Assert.InRange(glbByName["InnerInst"].Max[0], 6.0 - 1e-4, 6.0 + 1e-4);
        }

        [Fact]
        public void RootFarLooseGeometryDoesNotShiftRootChildInstances()
        {
            var b = SkpCreate.NewVffFile();
            double farIn = 1000.0 * InchesPerMetre;
            double boxIn = 1.0 * InchesPerMetre;

            AddBoxFaces(pts => b.AddFace(pts), farIn, 0, 0, boxIn, boxIn, boxIn);
            var childDef = b.AddComponentDefinition("NearChild");
            AddBoxFaces(pts => childDef.AddFace(pts), 0, 0, 0, boxIn, boxIn, boxIn);
            childDef.Close();
            b.AddInstance(childDef, name: "NearChildInst", translation: (5.0 * InchesPerMetre, 0, 0));

            var inst = SkpFile.BuildInstancedScene(b.ToBytes());
            Assert.Equal((1000.0, 0.0, 0.0), inst.SceneHierarchy.MeshOrigin);
            var byName = InstancedWorldBoundsByNodeName(inst);
            Assert.InRange(byName["ROOT"].Min[0], 1000.0 - 1e-4, 1000.0 + 1e-4);
            Assert.InRange(byName["NearChildInst"].Min[0], 5.0 - 1e-4, 5.0 + 1e-4);
            Assert.InRange(byName["NearChildInst"].Max[0], 6.0 - 1e-4, 6.0 + 1e-4);

            var glb = InstancedGlbExport.ToInstancedGlb(inst);
            var glbByName = GlbBoundsByNodeName(glb);
            Assert.InRange(glbByName["ROOT"].Min[0], 1000.0 - 1e-4, 1000.0 + 1e-4);
            Assert.InRange(glbByName["NearChildInst"].Min[0], 5.0 - 1e-4, 5.0 + 1e-4);
        }

        [Fact]
        public void TwoLevelNestedFarDefinitionsStayInPlace()
        {
            var b = SkpCreate.NewVffFile();
            double boxIn = 1.0 * InchesPerMetre;

            var inner = b.AddComponentDefinition("InnerFar");
            AddBoxFaces(pts => inner.AddFace(pts), 200.0 * InchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
            inner.Close();

            var outer = b.AddComponentDefinition("OuterFar");
            AddBoxFaces(pts => outer.AddFace(pts), 1000.0 * InchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
            outer.AddInstance(inner, name: "InnerFarInst", translation: (5.0 * InchesPerMetre, 0, 0));
            outer.Close();

            b.AddInstance(outer, name: "OuterFarInst", translation: (10.0 * InchesPerMetre, 0, 0));

            var inst = SkpFile.BuildInstancedScene(b.ToBytes());
            var byName = InstancedWorldBoundsByNodeName(inst);
            Assert.InRange(byName["OuterFarInst"].Min[0], 1010.0 - 1e-4, 1010.0 + 1e-4);
            Assert.InRange(byName["InnerFarInst"].Min[0], 215.0 - 1e-4, 215.0 + 1e-4);
            Assert.InRange(byName["InnerFarInst"].Max[0], 216.0 - 1e-4, 216.0 + 1e-4);
        }

        [Fact]
        public void RotatedAndScaledFarDefinitionKeepsNestedChildAlignedWithBakedScene()
        {
            var b = SkpCreate.NewVffFile();
            double boxIn = 1.0 * InchesPerMetre;

            var inner = b.AddComponentDefinition("Inner");
            AddBoxFaces(pts => inner.AddFace(pts), 0, 0, 0, boxIn, boxIn, boxIn);
            inner.Close();

            var outer = b.AddComponentDefinition("Outer");
            AddBoxFaces(pts => outer.AddFace(pts), 1000.0 * InchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
            outer.AddInstance(inner, name: "InnerInst", translation: (5.0 * InchesPerMetre, 0, 0));
            outer.Close();

            // 90 deg around Z with scale 2x (SketchUp Z-up: (x, y, z) -> (-2y, 2x, 2z))
            var m3x3 = new double[] { 0, -2, 0, 2, 0, 0, 0, 0, 2 };
            b.AddInstance(outer, name: "OuterInst", translation: (10.0 * InchesPerMetre, 0, 0), matrix3x3: m3x3);
            var bytes = b.ToBytes();

            var baked = SkpFile.BuildScene(bytes);
            var inst = SkpFile.BuildInstancedScene(bytes);

            var bakedMin = new[] { double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity };
            var bakedMax = new[] { double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity };
            foreach (var prim in baked.SurfacePrimitives)
            {
                var wp = Scene.WorldPositions(prim);
                for (int i = 0; i < wp.Length; i += 3)
                {
                    if (wp[i] < bakedMin[0]) bakedMin[0] = wp[i]; if (wp[i] > bakedMax[0]) bakedMax[0] = wp[i];
                    if (wp[i + 1] < bakedMin[1]) bakedMin[1] = wp[i + 1]; if (wp[i + 1] > bakedMax[1]) bakedMax[1] = wp[i + 1];
                    if (wp[i + 2] < bakedMin[2]) bakedMin[2] = wp[i + 2]; if (wp[i + 2] > bakedMax[2]) bakedMax[2] = wp[i + 2];
                }
            }

            Assert.NotNull(inst.Bounds);
            Assert.InRange(inst.Bounds!.Min.X, bakedMin[0] - 1e-3, bakedMin[0] + 1e-3);
            Assert.InRange(inst.Bounds.Min.Y, bakedMin[1] - 1e-3, bakedMin[1] + 1e-3);
            Assert.InRange(inst.Bounds.Min.Z, bakedMin[2] - 1e-3, bakedMin[2] + 1e-3);
            Assert.InRange(inst.Bounds.Max.X, bakedMax[0] - 1e-3, bakedMax[0] + 1e-3);
            Assert.InRange(inst.Bounds.Max.Y, bakedMax[1] - 1e-3, bakedMax[1] + 1e-3);
            Assert.InRange(inst.Bounds.Max.Z, bakedMax[2] - 1e-3, bakedMax[2] + 1e-3);
        }

        [Fact]
        public void LooseEdgesOfFarDefinitionsAreWhereTheBakedScenePutsThem()
        {
            // The same face, polyline and arc 1 km from the origin of a turned component and
            // 2 km out in the model itself, plus a component with loose edges only.
            var bytes = File.ReadAllBytes(
                Path.Combine(AppContext.BaseDirectory, "fixtures", "far_loose_edges_2017.skp"));
            var baked = SkpFile.BuildScene(bytes);
            var scene = SkpFile.BuildInstancedScene(bytes);
            var resources = scene.CurveResources.ToDictionary(r => r.Id);

            var runs = new List<List<(double X, double Y, double Z)>>();
            var arcs = new List<List<(double X, double Y, double Z)>>();
            void Walk(InstancedNode node, double[] parent)
            {
                var world = Mul4(parent, node.Matrix);
                List<(double X, double Y, double Z)> Place(List<(double X, double Y, double Z)> points) =>
                    points.Select(p => TransformPt(world, p.X, p.Y, p.Z)).ToList();
                if (node.CurveResourceId != null)
                {
                    var resource = resources[node.CurveResourceId];
                    Assert.Equal(node.MeshOrigin, resource.Origin);
                    foreach (var curve in resource.Curves)
                    {
                        runs.Add(Place(curve.PointsM));
                        if (curve.Arc != null) arcs.Add(Place(curve.Arc.Points));
                    }
                }
                foreach (var child in node.Children) Walk(child, world);
            }
            Walk(scene.SceneHierarchy, new double[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1 });

            Assert.Equal((5, 2), (runs.Count, arcs.Count));
            void Same(
                List<List<(double X, double Y, double Z)>> got, IEnumerable<List<(double X, double Y, double Z)>> want)
            {
                var g = got.OrderBy(p => p[0].X).ThenBy(p => p[0].Y).ToList();
                var w = want.OrderBy(p => p[0].X).ThenBy(p => p[0].Y).ToList();
                Assert.Equal(w.Select(p => p.Count), g.Select(p => p.Count));
                for (int i = 0; i < g.Count; i++)
                {
                    for (int j = 0; j < g[i].Count; j++)
                    {
                        Assert.InRange(g[i][j].X, w[i][j].X - 2e-6, w[i][j].X + 2e-6);
                        Assert.InRange(g[i][j].Y, w[i][j].Y - 2e-6, w[i][j].Y + 2e-6);
                        Assert.InRange(g[i][j].Z, w[i][j].Z - 2e-6, w[i][j].Z + 2e-6);
                    }
                }
            }
            Same(runs, baked.CurveSets.Select(c => c.PointsM));
            Same(arcs, baked.CurveSets.Where(c => c.Arc != null).Select(c => c.Arc!.Points));

            double OriginX(string name) => scene.CurveResources.First(r => r.DefinitionName == name).Origin.X;
            Assert.Equal(0.0, OriginX("Lines only"));
            Assert.InRange(OriginX("Far part"), 999.0, 1001.0);
            Assert.InRange(OriginX("ROOT_MODEL"), 1999.0, 2001.0);
        }
    }
}
