using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class MaterialColorAlphaTests
    {
        private static string PythonFixture(string name) =>
            Path.GetFullPath(Path.Combine(
                AppContext.BaseDirectory, "..", "..", "..", "..", "..",
                "python", "tests", "fixtures", name));

        private static Dictionary<string, object> Pbr(Dictionary<string, object> mat) =>
            (Dictionary<string, object>)mat["pbrMetallicRoughness"];

        [Fact]
        public void ParseIgnoresClassicColorAlphaByte()
        {
            var model = SkpFile.Open(PythonFixture("material_color_alpha_without_opacity_flag.skp"));
            var byName = model.Materials.ToDictionary(m => m.Name);

            var alphaNoFlag = byName["AlphaNoFlag"];
            Assert.Equal((170, 205, 225, 255), (alphaNoFlag.Color.R, alphaNoFlag.Color.G, alphaNoFlag.Color.B, alphaNoFlag.Color.A));
            Assert.Equal(1.0, alphaNoFlag.Transparency, 9);

            var alphaFlagOffWithTrans = byName["AlphaFlagOffWithTrans"];
            Assert.Equal((220, 140, 80, 255), (alphaFlagOffWithTrans.Color.R, alphaFlagOffWithTrans.Color.G, alphaFlagOffWithTrans.Color.B, alphaFlagOffWithTrans.Color.A));
            Assert.Equal(1.0, alphaFlagOffWithTrans.Transparency, 9);

            var alphaWithFlag = byName["AlphaWithFlag"];
            Assert.Equal((60, 160, 120, 255), (alphaWithFlag.Color.R, alphaWithFlag.Color.G, alphaWithFlag.Color.B, alphaWithFlag.Color.A));
            Assert.Equal(0.5, alphaWithFlag.Transparency, 9);

            var normal = byName["NormalTranslucent"];
            Assert.Equal((40, 80, 200, 255), (normal.Color.R, normal.Color.G, normal.Color.B, normal.Color.A));
            Assert.Equal(0.4, normal.Transparency, 9);
        }

        [Fact]
        public void ScenesMatchSketchUpOpacityAndAlphaMode()
        {
            string path = PythonFixture("material_color_alpha_without_opacity_flag.skp");
            var sceneLists = new IEnumerable<object>[]
            {
                SkpFile.BuildScene(path).GltfMaterials.Cast<object>(),
                SkpFile.BuildInstancedScene(path).GltfMaterials.Cast<object>(),
            };

            foreach (var mats in sceneLists)
            {
                var byName = new Dictionary<string, Dictionary<string, object>>();
                foreach (var mObj in mats)
                {
                    var m = (Dictionary<string, object>)mObj;
                    if (m.TryGetValue("name", out var nObj) && nObj is string n && n.Length > 0)
                    {
                        byName[n] = m;
                    }
                }

                foreach (var opaqueName in new[] { "AlphaNoFlag", "AlphaFlagOffWithTrans" })
                {
                    var mat = byName[opaqueName];
                    var bcf = (double[])Pbr(mat)["baseColorFactor"];
                    Assert.Equal(1.0, bcf[3], 9);
                    Assert.False(mat.ContainsKey("alphaMode"));
                }

                var alphaWithFlag = byName["AlphaWithFlag"];
                Assert.Equal(0.5, ((double[])Pbr(alphaWithFlag)["baseColorFactor"])[3], 9);
                Assert.Equal("BLEND", alphaWithFlag["alphaMode"]);

                var normal = byName["NormalTranslucent"];
                Assert.Equal(0.4, ((double[])Pbr(normal)["baseColorFactor"])[3], 9);
                Assert.Equal("BLEND", normal["alphaMode"]);
            }
        }
    }
}
