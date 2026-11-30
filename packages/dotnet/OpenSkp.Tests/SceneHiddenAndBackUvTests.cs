using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class SceneHiddenAndBackUvTests
    {
        private const double Inch = 0.0254;

        private static readonly byte[] Png1x1 =
        {
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48,
            0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00,
            0x00, 0x90, 0x77, 0x53, 0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78,
            0x9C, 0x63, 0x38, 0x91, 0x62, 0x04, 0x00, 0x03, 0x56, 0x01, 0x5F, 0xE8, 0x17, 0x84,
            0x52, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
        };

        private static double R4(double v) => Math.Round(v, 4, MidpointRounding.AwayFromZero);

        private static (double, double, double)[] Quad(double x0, double y0, double z0) => new[]
        {
            (x0, y0, z0),
            (x0 + 10.0, y0, z0),
            (x0 + 10.0, y0 + 10.0, z0),
            (x0, y0 + 10.0, z0),
        };

        private static Dictionary<int, int> BakedTrisByZ(Scene scene)
        {
            var res = new Dictionary<int, int>();
            foreach (var prim in scene.GlbPrimitives)
            {
                for (int t = 0; t < prim.Indices.Length / 3; t++)
                {
                    uint vi = prim.Indices[3 * t];
                    int z = (int)Math.Round(prim.Positions[3 * vi + 1] / Inch, MidpointRounding.AwayFromZero);
                    res[z] = res.TryGetValue(z, out int cur) ? cur + 1 : 1;
                }
            }
            return res;
        }

        private static (int FrontTris, int BackTris, int DsTris,
            Dictionary<(int X, int Y), (double U, double V)> FrontUvs,
            Dictionary<(int X, int Y), (double U, double V)> BackUvs)
            BakedTexturedAtZ(Scene scene, int zTarget)
        {
            var frontUvs = new Dictionary<(int, int), (double, double)>();
            var backUvs = new Dictionary<(int, int), (double, double)>();
            int frontTris = 0, backTris = 0, dsTris = 0;
            foreach (var prim in scene.GlbPrimitives)
            {
                var mat = (Dictionary<string, object>)scene.GltfMaterials[prim.MaterialIndex];
                string mname = mat.TryGetValue("name", out var nv) && nv is string s ? s : "";
                if (mname != "SignTex") continue;
                bool ds = mat.TryGetValue("doubleSided", out var dv) && dv is bool b && b;
                var backSet = new HashSet<uint>(prim.BackTriangles);
                for (int t = 0; t < prim.Indices.Length / 3; t++)
                {
                    uint vi0 = prim.Indices[3 * t];
                    int z = (int)Math.Round(prim.Positions[3 * vi0 + 1] / Inch, MidpointRounding.AwayFromZero);
                    if (z != zTarget) continue;
                    bool isBack = backSet.Contains((uint)t);
                    if (ds) dsTris++;
                    if (isBack) backTris++; else frontTris++;
                    var target = isBack ? backUvs : frontUvs;
                    for (int k = 0; k < 3; k++)
                    {
                        uint vi = prim.Indices[3 * t + k];
                        int x = (int)Math.Round(prim.Positions[3 * vi] / Inch, MidpointRounding.AwayFromZero);
                        int y = (int)Math.Round(-prim.Positions[3 * vi + 2] / Inch, MidpointRounding.AwayFromZero);
                        target[(x, y)] = (R4(prim.Uvs[2 * vi]), R4(prim.Uvs[2 * vi + 1]));
                    }
                }
            }
            return (frontTris, backTris, dsTris, frontUvs, backUvs);
        }

        private static (int FrontTris, int BackTris, int DsTris,
            Dictionary<(int X, int Y), (double U, double V)> FrontUvs,
            Dictionary<(int X, int Y), (double U, double V)> BackUvs)
            InstancedResourceUvs(InstancedScene instanced, string resId)
        {
            var res = instanced.MeshResources.First(r => r.Id == resId);
            var frontUvs = new Dictionary<(int, int), (double, double)>();
            var backUvs = new Dictionary<(int, int), (double, double)>();
            int frontTris = 0, backTris = 0, dsTris = 0;
            foreach (var prim in res.Primitives)
            {
                var mat = (Dictionary<string, object>)instanced.GltfMaterials[prim.MaterialIndex];
                bool ds = mat.TryGetValue("doubleSided", out var dv) && dv is bool b && b;
                var backSet = new HashSet<uint>(prim.BackTriangles);
                for (int t = 0; t < prim.Indices.Length / 3; t++)
                {
                    bool isBack = backSet.Contains((uint)t);
                    if (ds) dsTris++;
                    if (isBack) backTris++; else frontTris++;
                    var target = isBack ? backUvs : frontUvs;
                    for (int k = 0; k < 3; k++)
                    {
                        uint vi = prim.Indices[3 * t + k];
                        int x = (int)Math.Round(prim.Positions[3 * vi] / Inch, MidpointRounding.AwayFromZero);
                        int y = (int)Math.Round(-prim.Positions[3 * vi + 2] / Inch, MidpointRounding.AwayFromZero);
                        target[(x, y)] = (R4(prim.Uvs[2 * vi]), R4(prim.Uvs[2 * vi + 1]));
                    }
                }
            }
            return (frontTris, backTris, dsTris, frontUvs, backUvs);
        }

        private static byte[] BuildWriterModelBytes()
        {
            var tempPng = Path.Combine(Path.GetTempPath(), $"openskp_754_{Guid.NewGuid():N}.png");
            File.WriteAllBytes(tempPng, Png1x1);
            try
            {
                var b = SkpCreate.NewFile();
                int signTex = b.AddTextureMaterial("SignTex", tempPng, appliedHeight: 20.0, appliedWidth: 10.0, filename: "tex.png");

                ComponentDefinitionBuilder hiddenCompDef, leafDef, outerVisDef, outerHidDef, mixedDef, inhDef;
                using (hiddenCompDef = b.AddComponentDefinition("HiddenCompDef"))
                {
                    hiddenCompDef.AddFace(Quad(0, 0, 1));
                }
                using (var grp = b.AddGroup("HiddenGroup", translation: (60, 0, 39), hidden: true))
                {
                    grp.AddFace(Quad(0, 0, 1));
                }
                using (leafDef = b.AddComponentDefinition("NestedLeafDef"))
                {
                    leafDef.AddFace(Quad(0, 0, 1));
                }
                using (outerVisDef = b.AddComponentDefinition("OuterWithHiddenChildDef"))
                {
                    outerVisDef.AddInstance(leafDef, name: "InnerHiddenInst", hidden: true);
                }
                using (outerHidDef = b.AddComponentDefinition("OuterWithVisibleChildDef"))
                {
                    outerHidDef.AddInstance(leafDef, name: "InnerVisibleInst", hidden: false);
                }
                using (mixedDef = b.AddComponentDefinition("MixedFacesDef"))
                {
                    mixedDef.AddFace(Quad(0, 0, 1));
                    mixedDef.AddFace(Quad(0, 0, 6), hidden: true);
                }
                using (inhDef = b.AddComponentDefinition("InheritedBackDef"))
                {
                    inhDef.AddFace(
                        Quad(0, 0, 1),
                        material: signTex,
                        frontUv: new[]
                        {
                            new UvCorrespondence((0, 0, 1), (0.3, 0.4)),
                            new UvCorrespondence((10, 0, 1), (2.3, 0.4)),
                            new UvCorrespondence((0, 10, 1), (0.3, 1.9)),
                        });
                }

                b.AddFace(Quad(0, 0, 10));
                b.AddFace(Quad(20, 0, 20), hidden: true);
                b.AddInstance(hiddenCompDef, name: "HiddenCompInst", translation: (40, 0, 29), hidden: true);
                b.AddInstance(outerVisDef, name: "VisibleOuterInst", translation: (80, 0, 49), hidden: false);
                b.AddInstance(outerHidDef, name: "HiddenOuterInst", translation: (100, 0, 59), hidden: true);
                b.AddInstance(mixedDef, name: "MixedCopyA", translation: (120, 0, 69));
                b.AddInstance(mixedDef, name: "MixedCopyB", translation: (140, 0, 79));
                b.AddFace(
                    Quad(160, 0, 90),
                    material: signTex,
                    backMaterial: signTex,
                    frontUv: new[]
                    {
                        new UvCorrespondence((160, 0, 90), (0.0, 0.0)),
                        new UvCorrespondence((170, 0, 90), (1.0, 0.0)),
                        new UvCorrespondence((160, 10, 90), (0.0, 0.5)),
                    },
                    backUv: new[]
                    {
                        new UvCorrespondence((160, 0, 90), (0.25, 0.15)),
                        new UvCorrespondence((170, 0, 90), (2.25, 0.15)),
                        new UvCorrespondence((160, 10, 90), (0.25, 1.65)),
                    });
                var samePins = new[]
                {
                    new UvCorrespondence((180, 0, 100), (0.1, 0.2)),
                    new UvCorrespondence((190, 0, 100), (1.1, 0.2)),
                    new UvCorrespondence((180, 10, 100), (0.1, 1.2)),
                };
                b.AddFace(
                    Quad(180, 0, 100),
                    material: signTex,
                    backMaterial: signTex,
                    frontUv: samePins,
                    backUv: samePins);
                b.AddInstance(inhDef, name: "PaintedParentInst", translation: (200, 0, 109), material: signTex);

                return b.ToBytes();
            }
            finally
            {
                if (File.Exists(tempPng)) File.Delete(tempPng);
            }
        }

        private static void AssertGroundTruth(byte[] bytes)
        {
            var baked = SkpFile.BuildScene(bytes);
            Assert.Equal(
                new Dictionary<int, int>
                {
                    [10] = 4,
                    [70] = 4,
                    [80] = 4,
                    [90] = 4,
                    [100] = 2,
                    [110] = 4,
                },
                BakedTrisByZ(baked));
            var topBaked = baked.SceneHierarchy.Children.ToDictionary(n => n.Name);
            Assert.Equal(
                new[] { "MixedCopyA", "MixedCopyB", "PaintedParentInst", "VisibleOuterInst" },
                topBaked.Keys.OrderBy(k => k).ToArray());
            Assert.Empty(topBaked["VisibleOuterInst"].Children);

            var c6 = BakedTexturedAtZ(baked, 90);
            Assert.Equal((2, 2, 0), (c6.FrontTris, c6.BackTris, c6.DsTris));
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(160, 0)] = (0.0, 0.0),
                    [(170, 0)] = (1.0, 0.0),
                    [(170, 10)] = (1.0, 0.5),
                    [(160, 10)] = (0.0, 0.5),
                },
                c6.FrontUvs);
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(160, 0)] = (0.25, 0.15),
                    [(170, 0)] = (2.25, 0.15),
                    [(170, 10)] = (2.25, 1.65),
                    [(160, 10)] = (0.25, 1.65),
                },
                c6.BackUvs);

            var c7 = BakedTexturedAtZ(baked, 100);
            Assert.Equal((2, 0, 2), (c7.FrontTris, c7.BackTris, c7.DsTris));
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(180, 0)] = (0.1, 0.2),
                    [(190, 0)] = (1.1, 0.2),
                    [(190, 10)] = (1.1, 1.2),
                    [(180, 10)] = (0.1, 1.2),
                },
                c7.FrontUvs);
            Assert.Empty(c7.BackUvs);

            var c8 = BakedTexturedAtZ(baked, 110);
            Assert.Equal((2, 2, 0), (c8.FrontTris, c8.BackTris, c8.DsTris));
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(200, 0)] = (0.3, 0.4),
                    [(210, 0)] = (2.3, 0.4),
                    [(210, 10)] = (2.3, 1.9),
                    [(200, 10)] = (0.3, 1.9),
                },
                c8.FrontUvs);
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(200, 0)] = (0.0, 0.0),
                    [(210, 0)] = (1.0, 0.0),
                    [(210, 10)] = (1.0, 0.5),
                    [(200, 10)] = (0.0, 0.5),
                },
                c8.BackUvs);

            var bakedAll = SkpFile.BuildScene(bytes, new SkpParseOptions { IncludeHidden = true });
            Assert.Equal(
                new Dictionary<int, int>
                {
                    [10] = 4,
                    [20] = 4,
                    [30] = 4,
                    [40] = 4,
                    [50] = 4,
                    [60] = 4,
                    [70] = 4,
                    [75] = 4,
                    [80] = 4,
                    [85] = 4,
                    [90] = 4,
                    [100] = 2,
                    [110] = 4,
                },
                BakedTrisByZ(bakedAll));
            var topAll = bakedAll.SceneHierarchy.Children.ToDictionary(n => n.Name);
            Assert.True(topAll.ContainsKey("HiddenCompInst"));
            Assert.True(topAll.ContainsKey("HiddenGroup"));
            Assert.Equal(new[] { "InnerHiddenInst" }, topAll["VisibleOuterInst"].Children.Select(c => c.Name).ToArray());
            Assert.Equal(new[] { "InnerVisibleInst" }, topAll["HiddenOuterInst"].Children.Select(c => c.Name).ToArray());

            var inst = SkpFile.BuildInstancedScene(bytes);
            var topInst = inst.SceneHierarchy.Children.ToDictionary(n => n.Name);
            Assert.Equal(true, topInst["HiddenCompInst"].Hidden);
            Assert.Equal(true, topInst["HiddenGroup"].Hidden);
            Assert.Equal(false, topInst["VisibleOuterInst"].Hidden);
            Assert.Equal("InnerHiddenInst", topInst["VisibleOuterInst"].Children[0].Name);
            Assert.Equal(true, topInst["VisibleOuterInst"].Children[0].Hidden);
            Assert.Equal(true, topInst["HiddenOuterInst"].Hidden);
            Assert.Equal("InnerVisibleInst", topInst["HiddenOuterInst"].Children[0].Name);
            Assert.Equal(false, topInst["HiddenOuterInst"].Children[0].Hidden);

            Assert.Equal(topInst["MixedCopyA"].MeshResourceId, topInst["MixedCopyB"].MeshResourceId);
            var mixedRes = inst.MeshResources.First(r => r.Id == topInst["MixedCopyA"].MeshResourceId);
            Assert.Equal(4, mixedRes.Primitives.Sum(p => p.Indices.Length / 3));
            var rootRes = inst.MeshResources.First(r => r.Id == inst.SceneHierarchy.MeshResourceId);
            Assert.Equal(10, rootRes.Primitives.Sum(p => p.Indices.Length / 3));

            var ic8 = InstancedResourceUvs(inst, topInst["PaintedParentInst"].MeshResourceId!);
            Assert.Equal((2, 2, 0), (ic8.FrontTris, ic8.BackTris, ic8.DsTris));
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(0, 0)] = (0.3, 0.4),
                    [(10, 0)] = (2.3, 0.4),
                    [(10, 10)] = (2.3, 1.9),
                    [(0, 10)] = (0.3, 1.9),
                },
                ic8.FrontUvs);
            Assert.Equal(
                new Dictionary<(int, int), (double, double)>
                {
                    [(0, 0)] = (0.0, 0.0),
                    [(10, 0)] = (1.0, 0.0),
                    [(10, 10)] = (1.0, 0.5),
                    [(0, 10)] = (0.0, 0.5),
                },
                ic8.BackUvs);

            var instAll = SkpFile.BuildInstancedScene(bytes, new SkpParseOptions { IncludeHidden = true });
            var topInstAll = instAll.SceneHierarchy.Children.ToDictionary(n => n.Name);
            var mixedResAll = instAll.MeshResources.First(r => r.Id == topInstAll["MixedCopyA"].MeshResourceId);
            Assert.Equal(8, mixedResAll.Primitives.Sum(p => p.Indices.Length / 3));
            var rootResAll = instAll.MeshResources.First(r => r.Id == instAll.SceneHierarchy.MeshResourceId);
            Assert.Equal(14, rootResAll.Primitives.Sum(p => p.Indices.Length / 3));
        }

        [Theory]
        [InlineData("sdk_scene_hidden_back_uv_2017.skp")]
        [InlineData("sdk_scene_hidden_back_uv_2020.skp")]
        [InlineData("sdk_scene_hidden_back_uv_2021.skp")]
        public void SdkGroundTruthFixturesMatchSketchUp(string fixtureName)
        {
            var path = Path.Combine(AppContext.BaseDirectory, "fixtures", fixtureName);
            AssertGroundTruth(File.ReadAllBytes(path));
        }

        [Fact]
        public void ClassicWriterRoundtripMatchesGroundTruth()
        {
            AssertGroundTruth(BuildWriterModelBytes());
        }
    }
}
