using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class MirroredComponentWindingTests
    {
        private const double InchesPerM = 1.0 / 0.0254;

        private static readonly byte[] Png2x2 = new byte[]
        {
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D,
            0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x02,
            0x08, 0x02, 0x00, 0x00, 0x00, 0xFD, 0xD4, 0x9A, 0x73, 0x00, 0x00, 0x00,
            0x14, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0xC0,
            0xC0, 0xC4, 0xC0, 0xC0, 0x00, 0x00, 0x00, 0x04, 0x1E, 0x00, 0x1D, 0x98,
            0x01, 0x9E, 0xBE, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE,
            0x42, 0x60, 0x82,
        };

        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static double SignedVolume(IEnumerable<((double X, double Y, double Z) V0, (double X, double Y, double Z) V1, (double X, double Y, double Z) V2)> triangles)
        {
            double total = 0.0;
            foreach (var (v0, v1, v2) in triangles)
            {
                double cx = v1.Y * v2.Z - v1.Z * v2.Y;
                double cy = v1.Z * v2.X - v1.X * v2.Z;
                double cz = v1.X * v2.Y - v1.Y * v2.X;
                total += v0.X * cx + v0.Y * cy + v0.Z * cz;
            }
            return total / 6.0;
        }

        private static (double X, double Y, double Z) GeomNormal(
            (double X, double Y, double Z) v0,
            (double X, double Y, double Z) v1,
            (double X, double Y, double Z) v2)
        {
            double e1x = v1.X - v0.X, e1y = v1.Y - v0.Y, e1z = v1.Z - v0.Z;
            double e2x = v2.X - v0.X, e2y = v2.Y - v0.Y, e2z = v2.Z - v0.Z;
            double nx = e1y * e2z - e1z * e2y;
            double ny = e1z * e2x - e1x * e2z;
            double nz = e1x * e2y - e1y * e2x;
            double len = Math.Sqrt(nx * nx + ny * ny + nz * nz);
            Assert.True(len > 1e-12);
            return (nx / len, ny / len, nz / len);
        }

        private static double Dot((double X, double Y, double Z) a, (double X, double Y, double Z) b) =>
            a.X * b.X + a.Y * b.Y + a.Z * b.Z;

        private static void AddBoxFaces(ComponentDefinitionBuilder defn, double s, int? material, int? backMaterial)
        {
            var faces = new[]
            {
                new (double, double, double)[] { (0, 0, s), (s, 0, s), (s, s, s), (0, s, s) },
                new (double, double, double)[] { (0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0) },
                new (double, double, double)[] { (s, 0, 0), (s, s, 0), (s, s, s), (s, 0, s) },
                new (double, double, double)[] { (0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0) },
                new (double, double, double)[] { (0, s, 0), (0, s, s), (s, s, s), (s, s, 0) },
                new (double, double, double)[] { (0, 0, 0), (s, 0, 0), (s, 0, s), (0, 0, s) },
            };
            foreach (var pts in faces)
            {
                defn.AddFace(pts, material: material, backMaterial: backMaterial);
            }
        }

        private static void AddSlopedWedgeFaces(ComponentDefinitionBuilder defn, double s, int? material, int? backMaterial)
        {
            var faces = new[]
            {
                new (double, double, double)[] { (0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0) },
                new (double, double, double)[] { (0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0) },
                new (double, double, double)[] { (0, 0, 0), (s, 0, 0), (0, 0, s) },
                new (double, double, double)[] { (0, s, 0), (0, s, s), (s, s, 0) },
                new (double, double, double)[] { (s, 0, 0), (s, s, 0), (0, s, s), (0, 0, s) },
            };
            foreach (var pts in faces)
            {
                defn.AddFace(pts, material: material, backMaterial: backMaterial);
            }
        }

        private static byte[] BuildSingleShapeSkp(
            double[]? matrix3x3 = null,
            double[]? parentMatrix3x3 = null,
            bool frontOnlyPaint = false,
            bool wedge = false)
        {
            var b = SkpCreate.NewFile();
            int red = b.AddMaterial("Red", (220, 45, 45));
            int? backMat = frontOnlyPaint ? (int?)null : red;
            ComponentDefinitionBuilder shape;
            using (shape = b.AddComponentDefinition("Shape"))
            {
                if (wedge) AddSlopedWedgeFaces(shape, 2.0 * InchesPerM, red, backMat);
                else AddBoxFaces(shape, 2.0 * InchesPerM, red, backMat);
            }

            if (parentMatrix3x3 != null)
            {
                ComponentDefinitionBuilder parent;
                using (parent = b.AddComponentDefinition("Parent"))
                {
                    parent.AddInstance(shape, name: "Child", matrix3x3: matrix3x3);
                }
                b.AddInstance(parent, name: "Outer", matrix3x3: parentMatrix3x3);
            }
            else
            {
                b.AddInstance(shape, name: "Item", matrix3x3: matrix3x3);
            }
            return b.ToBytes();
        }

        private static GlbPrimitive FrontRedPrim(Scene scene)
        {
            var matches = scene.GlbPrimitives.Where(p =>
            {
                var mat = (Dictionary<string, object>)scene.GltfMaterials[p.MaterialIndex];
                var pbr = (Dictionary<string, object>)mat["pbrMetallicRoughness"];
                var bcf = (double[])pbr["baseColorFactor"];
                return bcf[0] > 0.8 && bcf[1] < 0.3;
            }).ToList();
            Assert.Single(matches);
            return matches[0];
        }

        private static (List<((double, double, double), (double, double, double), (double, double, double))> Tris,
                        List<((double, double, double), (double, double, double), (double, double, double))> Norms)
            ExtractPrim(GlbPrimitive prim)
        {
            var pos = Scene.WorldPositions(prim);
            var tris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            var norms = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int t = 0; t < prim.Indices.Length; t += 3)
            {
                int i0 = (int)prim.Indices[t], i1 = (int)prim.Indices[t + 1], i2 = (int)prim.Indices[t + 2];
                tris.Add((
                    (pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2]),
                    (pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2]),
                    (pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2])));
                norms.Add((
                    (prim.Normals[i0 * 3], prim.Normals[i0 * 3 + 1], prim.Normals[i0 * 3 + 2]),
                    (prim.Normals[i1 * 3], prim.Normals[i1 * 3 + 1], prim.Normals[i1 * 3 + 2]),
                    (prim.Normals[i2 * 3], prim.Normals[i2 * 3 + 1], prim.Normals[i2 * 3 + 2])));
            }
            return (tris, norms);
        }

        public static IEnumerable<object?[]> BoxTransformCases()
        {
            yield return new object?[] { "plain", null, null, 8.0 };
            yield return new object?[] { "mirrored_x", new double[] { -1, 0, 0, 0, 1, 0, 0, 0, 1 }, null, 8.0 };
            yield return new object?[] { "mirrored_z", new double[] { 1, 0, 0, 0, 1, 0, 0, 0, -1 }, null, 8.0 };
            yield return new object?[] { "stretched", new double[] { 2, 0, 0, 0, 1, 0, 0, 0, 1 }, null, 16.0 };
            yield return new object?[] { "mirrored_and_stretched", new double[] { -2, 0, 0, 0, 1, 0, 0, 0, 1 }, null, 16.0 };
            yield return new object?[] { "mirrored_twice_through_parent", new double[] { 1, 0, 0, 0, -1, 0, 0, 0, 1 }, new double[] { -1, 0, 0, 0, 1, 0, 0, 0, 1 }, 8.0 };
            yield return new object?[] { "mirrored_once_through_parent", null, new double[] { -1, 0, 0, 0, 1, 0, 0, 0, 1 }, 8.0 };
        }

        [Theory]
        [MemberData(nameof(BoxTransformCases))]
        public void BakedBoxWindingAndNormalsAreOutward(string label, double[]? matrix3x3, double[]? parentMatrix3x3, double expectedVol)
        {
            var raw = BuildSingleShapeSkp(matrix3x3, parentMatrix3x3, frontOnlyPaint: true);
            var scene = SkpFile.BuildScene(raw);
            var (tris, norms) = ExtractPrim(FrontRedPrim(scene));

            double vol = SignedVolume(tris);
            Assert.True(Math.Abs(vol - expectedVol) < expectedVol * 1e-4, $"{label}: expected {expectedVol}, got {vol}");
            for (int i = 0; i < tris.Count; i++)
            {
                var gn = GeomNormal(tris[i].Item1, tris[i].Item2, tris[i].Item3);
                Assert.True(Dot(norms[i].Item1, gn) > 0.999, $"{label}: n0 mismatch");
                Assert.True(Dot(norms[i].Item2, gn) > 0.999, $"{label}: n1 mismatch");
                Assert.True(Dot(norms[i].Item3, gn) > 0.999, $"{label}: n2 mismatch");
            }
        }

        [Theory]
        [InlineData("stretched_wedge", 2.0)]
        [InlineData("mirrored_and_stretched_wedge", -2.0)]
        public void InverseTransposeNormalsOnSlopedWedge(string label, double sx)
        {
            var raw = BuildSingleShapeSkp(new double[] { sx, 0, 0, 0, 1, 0, 0, 0, 1 }, wedge: true);
            var scene = SkpFile.BuildScene(raw);
            var (tris, norms) = ExtractPrim(FrontRedPrim(scene));

            double vol = SignedVolume(tris);
            Assert.True(Math.Abs(vol - 8.0) < 1e-3, $"{label}: expected 8.0, got {vol}");
            for (int i = 0; i < tris.Count; i++)
            {
                var (v0, v1, v2) = tris[i];
                var gn = GeomNormal(v0, v1, v2);
                var e1 = (v1.Item1 - v0.Item1, v1.Item2 - v0.Item2, v1.Item3 - v0.Item3);
                var e2 = (v2.Item1 - v0.Item1, v2.Item2 - v0.Item2, v2.Item3 - v0.Item3);
                foreach (var vn in new[] { norms[i].Item1, norms[i].Item2, norms[i].Item3 })
                {
                    Assert.True(Dot(vn, gn) > 0.999, $"{label}: normal disagrees with geom");
                    Assert.True(Math.Abs(Dot(vn, e1)) < 1e-4, $"{label}: normal not orthogonal to e1");
                    Assert.True(Math.Abs(Dot(vn, e2)) < 1e-4, $"{label}: normal not orthogonal to e2");
                }
            }
        }

        [Fact]
        public void LooseEdgesUvsAndInstancedSceneRemainUnchanged()
        {
            var b = SkpCreate.NewFile();
            int texMat = b.AddTextureMaterialBytes("Check", Png2x2, appliedWidth: 10.0, appliedHeight: 10.0);
            double s = 2.0 * InchesPerM;
            ComponentDefinitionBuilder part;
            using (part = b.AddComponentDefinition("Part"))
            {
                part.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0) },
                    material: texMat,
                    backMaterial: texMat);
                part.AddPolyline(new (double, double, double)[] { (0, 0, s), (s, 0, s) });
            }
            b.AddInstance(part, name: "Plain", translation: (0, 0, 0));
            b.AddInstance(
                part,
                name: "Mirrored",
                translation: (5.0 * InchesPerM, 0, 0),
                matrix3x3: new double[] { -1, 0, 0, 0, 1, 0, 0, 0, 1 });
            var raw = b.ToBytes();

            var baked = SkpFile.BuildScene(raw);
            var plainPrim = baked.GlbPrimitives.Single(p => p.GeomName.Contains("Plain"));
            var mirrPrim = baked.GlbPrimitives.Single(p => p.GeomName.Contains("Mirrored"));
            Assert.Equal(plainPrim.Uvs.Length, mirrPrim.Uvs.Length);
            for (int i = 0; i < plainPrim.Uvs.Length; i++)
            {
                Assert.True(Math.Abs(plainPrim.Uvs[i] - mirrPrim.Uvs[i]) < 1e-6f);
            }

            Assert.Equal(2, baked.CurveSets.Count);
            var mirrCurve = baked.CurveSets.Single(c => c.Path.Contains("Mirrored"));
            var pts = mirrCurve.PointsM.OrderBy(p => p.X).ToList();
            Assert.Equal(2, pts.Count);
            Assert.True(Math.Abs(pts[0].X - 3.0) < 1e-4 && Math.Abs(pts[0].Y - 2.0) < 1e-4 && Math.Abs(pts[0].Z) < 1e-4);
            Assert.True(Math.Abs(pts[1].X - 5.0) < 1e-4 && Math.Abs(pts[1].Y - 2.0) < 1e-4 && Math.Abs(pts[1].Z) < 1e-4);

            var instanced = SkpFile.BuildInstancedScene(raw);
            Assert.Single(instanced.MeshResources);
            var localPrim = instanced.MeshResources[0].Primitives[0];
            Assert.Equal(plainPrim.Indices, localPrim.Indices);
            for (int i = 0; i < plainPrim.Normals.Length; i++)
            {
                Assert.True(Math.Abs(plainPrim.Normals[i] - localPrim.Normals[i]) < 1e-6f);
            }
            var mirrNode = instanced.SceneHierarchy.Children.Single(n => n.Name == "Mirrored");
            var m = mirrNode.Matrix;
            double det = m[0] * (m[5] * m[10] - m[6] * m[9])
                       - m[4] * (m[1] * m[10] - m[2] * m[9])
                       + m[8] * (m[1] * m[6] - m[2] * m[5]);
            Assert.True(Math.Abs(det - (-1.0)) < 1e-6);
        }

        [Fact]
        public void AllBakedExportersEmitOutwardFacesForMirroredBox()
        {
            var raw = BuildSingleShapeSkp(new double[] { -1, 0, 0, 0, 1, 0, 0, 0, 1 }, frontOnlyPaint: false);
            var scene = SkpFile.BuildScene(raw);
            var inv = CultureInfo.InvariantCulture;

            // 1. STL ASCII
            var stlAscii = StlExport.ToStlAscii(scene);
            var stlTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            var stlNorms = new List<(double, double, double)>();
            var cur = new List<(double, double, double)>();
            foreach (var rawLine in stlAscii.Split('\n'))
            {
                var s = rawLine.Trim();
                if (s.StartsWith("facet normal "))
                {
                    var p = s.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    stlNorms.Add((double.Parse(p[2], inv), double.Parse(p[3], inv), double.Parse(p[4], inv)));
                    cur.Clear();
                }
                else if (s.StartsWith("vertex "))
                {
                    var p = s.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    cur.Add((double.Parse(p[1], inv), double.Parse(p[2], inv), double.Parse(p[3], inv)));
                }
                else if (s == "endfacet")
                {
                    stlTris.Add((cur[0], cur[1], cur[2]));
                }
            }
            Assert.Equal(12, stlTris.Count);
            Assert.True(Math.Abs(SignedVolume(stlTris) - 8.0) < 1e-3);
            for (int i = 0; i < 12; i++)
            {
                Assert.True(Dot(stlNorms[i], GeomNormal(stlTris[i].Item1, stlTris[i].Item2, stlTris[i].Item3)) > 0.999);
            }

            // 2. STL Binary
            var stlBin = StlExport.ToStlBinary(scene);
            uint binCount = BitConverter.ToUInt32(stlBin, 80);
            Assert.Equal(12u, binCount);
            var binTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int i = 0; i < 12; i++)
            {
                int off = 84 + i * 50;
                (double, double, double) ReadVec(int o) =>
                    (BitConverter.ToSingle(stlBin, o), BitConverter.ToSingle(stlBin, o + 4), BitConverter.ToSingle(stlBin, o + 8));
                var fn = ReadVec(off);
                var tri = (ReadVec(off + 12), ReadVec(off + 24), ReadVec(off + 36));
                binTris.Add(tri);
                Assert.True(Dot(fn, GeomNormal(tri.Item1, tri.Item2, tri.Item3)) > 0.999);
            }
            Assert.True(Math.Abs(SignedVolume(binTris) - 8.0) < 1e-3);

            // 3. OBJ
            var objText = ObjExport.ToObj(scene);
            var objVerts = new List<(double, double, double)>();
            var objNorms = new List<(double, double, double)>();
            var objTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            foreach (var rawLine in objText.Split('\n'))
            {
                var s = rawLine.Trim();
                if (s.StartsWith("v "))
                {
                    var p = s.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    objVerts.Add((double.Parse(p[1], inv), double.Parse(p[2], inv), double.Parse(p[3], inv)));
                }
                else if (s.StartsWith("vn "))
                {
                    var p = s.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    objNorms.Add((double.Parse(p[1], inv), double.Parse(p[2], inv), double.Parse(p[3], inv)));
                }
                else if (s.StartsWith("f "))
                {
                    var p = s.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    int v0 = int.Parse(p[1].Split('/')[0], inv) - 1;
                    int v1 = int.Parse(p[2].Split('/')[0], inv) - 1;
                    int v2 = int.Parse(p[3].Split('/')[0], inv) - 1;
                    int n0 = int.Parse(p[1].Split('/')[2], inv) - 1;
                    int n1 = int.Parse(p[2].Split('/')[2], inv) - 1;
                    int n2 = int.Parse(p[3].Split('/')[2], inv) - 1;
                    var tri = (objVerts[v0], objVerts[v1], objVerts[v2]);
                    objTris.Add(tri);
                    var gn = GeomNormal(tri.Item1, tri.Item2, tri.Item3);
                    Assert.True(Dot(objNorms[n0], gn) > 0.999);
                    Assert.True(Dot(objNorms[n1], gn) > 0.999);
                    Assert.True(Dot(objNorms[n2], gn) > 0.999);
                }
            }
            Assert.Equal(12, objTris.Count);
            Assert.True(Math.Abs(SignedVolume(objTris) - 8.0) < 1e-3);

            // 4. PLY ASCII
            var plyAscii = PlyExport.ToPlyAscii(scene);
            int endHdr = plyAscii.IndexOf("end_header\n", StringComparison.Ordinal);
            var plyHdr = plyAscii.Substring(0, endHdr);
            int vCnt = int.Parse(Regex.Match(plyHdr, @"element vertex (\d+)").Groups[1].Value, inv);
            int fCnt = int.Parse(Regex.Match(plyHdr, @"element face (\d+)").Groups[1].Value, inv);
            var bodyLines = plyAscii.Substring(endHdr + "end_header\n".Length)
                .Split('\n', StringSplitOptions.RemoveEmptyEntries);
            var plyVerts = new List<(double, double, double)>();
            var plyNorms = new List<(double, double, double)>();
            for (int i = 0; i < vCnt; i++)
            {
                var p = bodyLines[i].Trim().Split(' ', StringSplitOptions.RemoveEmptyEntries);
                plyVerts.Add((double.Parse(p[0], inv), double.Parse(p[1], inv), double.Parse(p[2], inv)));
                plyNorms.Add((double.Parse(p[3], inv), double.Parse(p[4], inv), double.Parse(p[5], inv)));
            }
            var plyTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int i = 0; i < fCnt; i++)
            {
                var p = bodyLines[vCnt + i].Trim().Split(' ', StringSplitOptions.RemoveEmptyEntries);
                int i0 = int.Parse(p[1], inv), i1 = int.Parse(p[2], inv), i2 = int.Parse(p[3], inv);
                var tri = (plyVerts[i0], plyVerts[i1], plyVerts[i2]);
                plyTris.Add(tri);
                var gn = GeomNormal(tri.Item1, tri.Item2, tri.Item3);
                Assert.True(Dot(plyNorms[i0], gn) > 0.999);
                Assert.True(Dot(plyNorms[i1], gn) > 0.999);
                Assert.True(Dot(plyNorms[i2], gn) > 0.999);
            }
            Assert.Equal(12, plyTris.Count);
            Assert.True(Math.Abs(SignedVolume(plyTris) - 8.0) < 1e-3);

            // 5. PLY Binary
            var plyBin = PlyExport.ToPlyBinary(scene);
            var sepBytes = Encoding.ASCII.GetBytes("end_header\n");
            int sepPos = 0;
            for (int i = 0; i <= plyBin.Length - sepBytes.Length; i++)
            {
                bool match = true;
                for (int k = 0; k < sepBytes.Length; k++)
                {
                    if (plyBin[i + k] != sepBytes[k]) { match = false; break; }
                }
                if (match) { sepPos = i; break; }
            }
            var bHdr = Encoding.ASCII.GetString(plyBin, 0, sepPos);
            int bvCnt = int.Parse(Regex.Match(bHdr, @"element vertex (\d+)").Groups[1].Value, inv);
            int bfCnt = int.Parse(Regex.Match(bHdr, @"element face (\d+)").Groups[1].Value, inv);
            int offB = sepPos + sepBytes.Length;
            var bVerts = new List<(double, double, double)>();
            var bNorms = new List<(double, double, double)>();
            for (int i = 0; i < bvCnt; i++)
            {
                bVerts.Add((BitConverter.ToSingle(plyBin, offB), BitConverter.ToSingle(plyBin, offB + 4), BitConverter.ToSingle(plyBin, offB + 8)));
                bNorms.Add((BitConverter.ToSingle(plyBin, offB + 12), BitConverter.ToSingle(plyBin, offB + 16), BitConverter.ToSingle(plyBin, offB + 20)));
                offB += 36;
            }
            var bTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int i = 0; i < bfCnt; i++)
            {
                Assert.Equal(3, plyBin[offB]);
                int i0 = BitConverter.ToInt32(plyBin, offB + 1);
                int i1 = BitConverter.ToInt32(plyBin, offB + 5);
                int i2 = BitConverter.ToInt32(plyBin, offB + 9);
                offB += 13;
                var tri = (bVerts[i0], bVerts[i1], bVerts[i2]);
                bTris.Add(tri);
                var gn = GeomNormal(tri.Item1, tri.Item2, tri.Item3);
                Assert.True(Dot(bNorms[i0], gn) > 0.999);
                Assert.True(Dot(bNorms[i1], gn) > 0.999);
                Assert.True(Dot(bNorms[i2], gn) > 0.999);
            }
            Assert.Equal(12, bTris.Count);
            Assert.True(Math.Abs(SignedVolume(bTris) - 8.0) < 1e-3);

            // 6. GLB
            var glbBytes = GlbExport.ToGlb(scene);
            uint jsonLen = BitConverter.ToUInt32(glbBytes, 12);
            using var gltfDoc = JsonDocument.Parse(Encoding.UTF8.GetString(glbBytes, 20, (int)jsonLen));
            var root = gltfDoc.RootElement;
            int binStart = 20 + (int)jsonLen + 8;
            var primEl = root.GetProperty("meshes")[0].GetProperty("primitives")[0];
            List<(double, double, double)> ReadVec3Acc(int accIdx)
            {
                var acc = root.GetProperty("accessors")[accIdx];
                var bv = root.GetProperty("bufferViews")[acc.GetProperty("bufferView").GetInt32()];
                int start = binStart + (bv.TryGetProperty("byteOffset", out var bo) ? bo.GetInt32() : 0)
                                     + (acc.TryGetProperty("byteOffset", out var ao) ? ao.GetInt32() : 0);
                int count = acc.GetProperty("count").GetInt32();
                var list = new List<(double, double, double)>(count);
                for (int k = 0; k < count; k++)
                {
                    int p = start + k * 12;
                    list.Add((BitConverter.ToSingle(glbBytes, p), BitConverter.ToSingle(glbBytes, p + 4), BitConverter.ToSingle(glbBytes, p + 8)));
                }
                return list;
            }
            List<int> ReadIdxAcc(int accIdx)
            {
                var acc = root.GetProperty("accessors")[accIdx];
                var bv = root.GetProperty("bufferViews")[acc.GetProperty("bufferView").GetInt32()];
                int start = binStart + (bv.TryGetProperty("byteOffset", out var bo) ? bo.GetInt32() : 0)
                                     + (acc.TryGetProperty("byteOffset", out var ao) ? ao.GetInt32() : 0);
                int count = acc.GetProperty("count").GetInt32();
                int compType = acc.GetProperty("componentType").GetInt32();
                var list = new List<int>(count);
                for (int k = 0; k < count; k++)
                {
                    list.Add(compType == 5125 ? (int)BitConverter.ToUInt32(glbBytes, start + k * 4) : BitConverter.ToUInt16(glbBytes, start + k * 2));
                }
                return list;
            }
            var gPos = ReadVec3Acc(primEl.GetProperty("attributes").GetProperty("POSITION").GetInt32());
            var gNor = ReadVec3Acc(primEl.GetProperty("attributes").GetProperty("NORMAL").GetInt32());
            var gIdx = ReadIdxAcc(primEl.GetProperty("indices").GetInt32());
            var gTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int t = 0; t < gIdx.Count; t += 3)
            {
                int i0 = gIdx[t], i1 = gIdx[t + 1], i2 = gIdx[t + 2];
                var tri = (gPos[i0], gPos[i1], gPos[i2]);
                gTris.Add(tri);
                var gn = GeomNormal(tri.Item1, tri.Item2, tri.Item3);
                Assert.True(Dot(gNor[i0], gn) > 0.999);
                Assert.True(Dot(gNor[i1], gn) > 0.999);
                Assert.True(Dot(gNor[i2], gn) > 0.999);
            }
            Assert.Equal(12, gTris.Count);
            Assert.True(Math.Abs(SignedVolume(gTris) - 8.0) < 1e-3);

            // 7. DAE & 8. KMZ
            void CheckDaeXml(string xml)
            {
                XNamespace ns = "http://www.collada.org/2005/11/COLLADASchema";
                var xdoc = XDocument.Parse(xml);
                var arrays = xdoc.Descendants(ns + "float_array")
                    .ToDictionary(e => e.Attribute("id")!.Value, e => e.Value.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Select(s => double.Parse(s, inv)).ToArray());
                var posArr = arrays.First(kv => kv.Key.Contains("pos")).Value;
                var norArr = arrays.First(kv => kv.Key.Contains("nor")).Value;
                var triEl = xdoc.Descendants(ns + "triangles").First();
                int stride = triEl.Elements(ns + "input").Max(e => int.Parse(e.Attribute("offset")!.Value, inv)) + 1;
                var pVals = triEl.Element(ns + "p")!.Value.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Select(s => int.Parse(s, inv)).ToArray();
                var dTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
                for (int t = 0; t < pVals.Length; t += stride * 3)
                {
                    int i0 = pVals[t], i1 = pVals[t + stride], i2 = pVals[t + 2 * stride];
                    var v0 = (posArr[i0 * 3], posArr[i0 * 3 + 1], posArr[i0 * 3 + 2]);
                    var v1 = (posArr[i1 * 3], posArr[i1 * 3 + 1], posArr[i1 * 3 + 2]);
                    var v2 = (posArr[i2 * 3], posArr[i2 * 3 + 1], posArr[i2 * 3 + 2]);
                    dTris.Add((v0, v1, v2));
                    var gn = GeomNormal(v0, v1, v2);
                    foreach (int idx in new[] { i0, i1, i2 })
                    {
                        var vn = (norArr[idx * 3], norArr[idx * 3 + 1], norArr[idx * 3 + 2]);
                        Assert.True(Dot(vn, gn) > 0.999);
                    }
                }
                Assert.Equal(12, dTris.Count);
                Assert.True(Math.Abs(SignedVolume(dTris) - 8.0) < 1e-3);
            }
            CheckDaeXml(DaeExport.ToDae(scene).Xml);
            var kmzBytes = KmzExport.ToKmzBytes(raw, location: new GeoLocation(0.0, 0.0), scene: scene);
            using (var zip = new ZipArchive(new MemoryStream(kmzBytes), ZipArchiveMode.Read))
            using (var sr = new StreamReader(zip.GetEntry("models/model.dae")!.Open(), Encoding.UTF8))
            {
                CheckDaeXml(sr.ReadToEnd());
            }

            // 9. IFC4 & IFC2X3 (default millimetres: 8 m^3 = 8e9 mm^3)
            var ifc4 = IfcExport.ToIfc(scene, schema: "IFC4");
            var ptMatch = Regex.Match(ifc4, @"IFCCARTESIANPOINTLIST3D\(\((.+?)\)\);");
            Assert.True(ptMatch.Success);
            var ifcPts = Regex.Matches(ptMatch.Groups[1].Value, @"\(([^(),]+),([^(),]+),([^(),]+)\)")
                .Select(m => (double.Parse(m.Groups[1].Value, inv), double.Parse(m.Groups[2].Value, inv), double.Parse(m.Groups[3].Value, inv)))
                .ToList();
            var fsMatch = Regex.Match(ifc4, @"IFCTRIANGULATEDFACESET\(#\d+,\$,\.[TF]\.,\((.+?)\),\$\);");
            Assert.True(fsMatch.Success);
            var ifcTris = Regex.Matches(fsMatch.Groups[1].Value, @"\((\d+),(\d+),(\d+)\)")
                .Select(m => (ifcPts[int.Parse(m.Groups[1].Value, inv) - 1], ifcPts[int.Parse(m.Groups[2].Value, inv) - 1], ifcPts[int.Parse(m.Groups[3].Value, inv) - 1]))
                .ToList();
            Assert.Equal(12, ifcTris.Count);
            Assert.True(Math.Abs(SignedVolume(ifcTris) - 8.0e9) < 8.0e5);

            var ifc2x3 = IfcExport.ToIfc(scene, schema: "IFC2X3");
            var ptsById = Regex.Matches(ifc2x3, @"#(\d+)=IFCCARTESIANPOINT\(\(([^(),]+),([^(),]+),([^(),]+)\)\);")
                .ToDictionary(m => int.Parse(m.Groups[1].Value, inv), m => (double.Parse(m.Groups[2].Value, inv), double.Parse(m.Groups[3].Value, inv), double.Parse(m.Groups[4].Value, inv)));
            var ifc2x3Tris = Regex.Matches(ifc2x3, @"IFCPOLYLOOP\(\(#(\d+),#(\d+),#(\d+)\)\);")
                .Select(m => (ptsById[int.Parse(m.Groups[1].Value, inv)], ptsById[int.Parse(m.Groups[2].Value, inv)], ptsById[int.Parse(m.Groups[3].Value, inv)]))
                .ToList();
            Assert.Equal(12, ifc2x3Tris.Count);
            Assert.True(Math.Abs(SignedVolume(ifc2x3Tris) - 8.0e9) < 8.0e5);

            // 10. DXF (polyface & 3dface, default inches)
            double expectedCuIn = 8.0 * InchesPerM * InchesPerM * InchesPerM;
            var dxfPf = DxfExport.ToDxf(scene, mode: "polyface").Split('\n');
            var pfVerts = new List<(double, double, double)>();
            var pfTris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int i = 0; i < dxfPf.Length;)
            {
                var line = dxfPf[i].Trim();
                if (line == "AcDbPolyFaceMeshVertex")
                {
                    double vx = 0, vy = 0, vz = 0;
                    int j = i + 1;
                    while (j + 1 < dxfPf.Length && dxfPf[j].Trim() != "0")
                    {
                        var code = dxfPf[j].Trim();
                        var val = dxfPf[j + 1].Trim();
                        if (code == "10") vx = double.Parse(val, inv);
                        else if (code == "20") vy = double.Parse(val, inv);
                        else if (code == "30") vz = double.Parse(val, inv);
                        j += 2;
                    }
                    pfVerts.Add((vx, vy, vz));
                    i = j;
                }
                else if (line == "AcDbFaceRecord")
                {
                    int i0 = 0, i1 = 0, i2 = 0;
                    int j = i + 1;
                    while (j + 1 < dxfPf.Length && dxfPf[j].Trim() != "0")
                    {
                        var code = dxfPf[j].Trim();
                        var val = dxfPf[j + 1].Trim();
                        if (code == "71") i0 = int.Parse(val, inv) - 1;
                        else if (code == "72") i1 = int.Parse(val, inv) - 1;
                        else if (code == "73") i2 = int.Parse(val, inv) - 1;
                        j += 2;
                    }
                    pfTris.Add((pfVerts[i0], pfVerts[i1], pfVerts[i2]));
                    i = j;
                }
                else i++;
            }
            Assert.Equal(12, pfTris.Count);
            Assert.True(Math.Abs(SignedVolume(pfTris) - expectedCuIn) < expectedCuIn * 1e-4);

            var dxf3f = DxfExport.ToDxf(scene, mode: "3dface").Split('\n');
            var f3Tris = new List<((double, double, double), (double, double, double), (double, double, double))>();
            for (int i = 0; i < dxf3f.Length;)
            {
                if (dxf3f[i].Trim() == "AcDbFace")
                {
                    var coords = new Dictionary<string, double>();
                    int j = i + 1;
                    while (j + 1 < dxf3f.Length && dxf3f[j].Trim() != "0")
                    {
                        coords[dxf3f[j].Trim()] = double.Parse(dxf3f[j + 1].Trim(), inv);
                        j += 2;
                    }
                    f3Tris.Add(((coords["10"], coords["20"], coords["30"]), (coords["11"], coords["21"], coords["31"]), (coords["12"], coords["22"], coords["32"])));
                    i = j;
                }
                else i++;
            }
            Assert.Equal(12, f3Tris.Count);
            Assert.True(Math.Abs(SignedVolume(f3Tris) - expectedCuIn) < expectedCuIn * 1e-4);
        }

        [Theory]
        [InlineData("Untitled.skp", 5)]
        [InlineData("gondola_v20.skp", 120)]
        public void RealFixturesWindingMatchesVertexNormals(string fixtureName, int maxInverted)
        {
            var scene = SkpFile.BuildScene(FixturePath(fixtureName));
            int inverted = 0, total = 0;
            foreach (var prim in scene.GlbPrimitives)
            {
                var pos = Scene.WorldPositions(prim);
                for (int t = 0; t < prim.Indices.Length; t += 3)
                {
                    int i0 = (int)prim.Indices[t], i1 = (int)prim.Indices[t + 1], i2 = (int)prim.Indices[t + 2];
                    double e1x = pos[i1 * 3] - pos[i0 * 3], e1y = pos[i1 * 3 + 1] - pos[i0 * 3 + 1], e1z = pos[i1 * 3 + 2] - pos[i0 * 3 + 2];
                    double e2x = pos[i2 * 3] - pos[i0 * 3], e2y = pos[i2 * 3 + 1] - pos[i0 * 3 + 1], e2z = pos[i2 * 3 + 2] - pos[i0 * 3 + 2];
                    double cx = e1y * e2z - e1z * e2y, cy = e1z * e2x - e1x * e2z, cz = e1x * e2y - e1y * e2x;
                    if (cx * cx + cy * cy + cz * cz < 1e-18) continue;
                    total++;
                    double nx = prim.Normals[i0 * 3] + prim.Normals[i1 * 3] + prim.Normals[i2 * 3];
                    double ny = prim.Normals[i0 * 3 + 1] + prim.Normals[i1 * 3 + 1] + prim.Normals[i2 * 3 + 1];
                    double nz = prim.Normals[i0 * 3 + 2] + prim.Normals[i1 * 3 + 2] + prim.Normals[i2 * 3 + 2];
                    if (cx * nx + cy * ny + cz * nz < 0) inverted++;
                }
            }
            Assert.True(total > 0);
            Assert.True(inverted <= maxInverted, $"{fixtureName}: {inverted}/{total} inverted triangles");
        }
    }
}
