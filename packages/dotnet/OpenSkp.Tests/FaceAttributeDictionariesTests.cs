using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class FaceAttributeDictionariesTests
    {
        private static string PythonFixture(string name) =>
            Path.GetFullPath(Path.Combine(
                AppContext.BaseDirectory, "..", "..", "..", "..", "..",
                "python", "tests", "fixtures", name));

        [Fact]
        public void Vff2025FaceAttributeDictionaries()
        {
            var model = SkpFile.Open(PythonFixture("attribute_bool_time_2025.skp"));

            Assert.Single(model.Root.Faces);
            var face = model.Root.Faces.Values.Single();
            Assert.Equal(
                new[] { "stage3", "stage3_other" },
                face.AttributeDictionaries.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray());

            var stage3 = face.AttributeDictionaries["stage3"];
            Assert.Equal("hello", stage3["string"]);
            Assert.Equal(42, stage3["int"]);
            Assert.Equal(1.5, stage3["float"]);
            Assert.Equal(true, stage3["bool_true"]);
            Assert.Equal(false, stage3["bool_false"]);
            Assert.Null(stage3["nothing"]);
            Assert.Equal(60.0, stage3["length"]);
            Assert.Equal(new double[] { 1.0, 2.0, 3.0 }, Assert.IsType<double[]>(stage3["point"]));
            Assert.Equal(new double[] { 4.0, 5.0, 6.0 }, Assert.IsType<double[]>(stage3["vector"]));
            Assert.Equal(1700000000u, stage3["timestamp"]);

            var arr = Assert.IsType<List<object?>>(stage3["array"]);
            Assert.Equal(new object?[] { 1, "two", 3.5, true }, arr.ToArray());

            var nested = Assert.IsType<List<object?>>(stage3["nested"]);
            Assert.Equal(2, nested.Count);
            Assert.Equal(1, nested[0]);
            var inner = Assert.IsType<List<object?>>(nested[1]);
            Assert.Equal(2, inner[0]);
            Assert.Equal(new object?[] { 3, 4 }, Assert.IsType<List<object?>>(inner[1]).ToArray());

            Assert.Equal("value", face.AttributeDictionaries["stage3_other"]["key"]);

            foreach (var defn in model.Definitions.Values)
            {
                Assert.NotEmpty(defn.Faces);
                foreach (var defFace in defn.Faces.Values)
                {
                    Assert.Empty(defFace.AttributeDictionaries);
                }
            }
        }

        [Fact]
        public void VffFaceUvMultipleDictsEmptyDictAndComponentFace()
        {
            var model = SkpFile.Open(PythonFixture("face_attribute_dictionaries_vff.skp"));

            Assert.Equal(2, model.Root.Faces.Count);
            var attributed = model.Root.Faces.Values.Where(f => f.AttributeDictionaries.Count > 0).ToList();
            var plain = model.Root.Faces.Values.Where(f => f.AttributeDictionaries.Count == 0).ToList();
            Assert.Single(attributed);
            Assert.Single(plain);

            var uvFace = attributed[0];
            Assert.NotNull(uvFace.UvTransform);
            Assert.Equal(
                new[] { "empty_bag", "panel_info", "qa_notes" },
                uvFace.AttributeDictionaries.Keys.OrderBy(k => k, StringComparer.Ordinal).ToArray());

            var panelInfo = uvFace.AttributeDictionaries["panel_info"];
            Assert.Equal("P-101", panelInfo["code"]);
            Assert.Equal(7, panelInfo["count"]);
            Assert.Equal(0.75, panelInfo["ratio"]);
            Assert.Equal(true, panelInfo["flag"]);
            Assert.Equal(12.5, panelInfo["span"]);
            Assert.Equal(new double[] { 1.0, 2.0, 3.0 }, Assert.IsType<double[]>(panelInfo["origin"]));
            Assert.Equal(new double[] { 0.0, 0.0, 1.0 }, Assert.IsType<double[]>(panelInfo["axis"]));
            Assert.Equal(1700000100u, panelInfo["stamp"]);
            Assert.Equal(new object?[] { "a", 2, false }, Assert.IsType<List<object?>>(panelInfo["tags"]).ToArray());
            Assert.Null(panelInfo["empty_val"]);

            Assert.Equal("A", uvFace.AttributeDictionaries["qa_notes"]["grade"]);
            Assert.Empty(uvFace.AttributeDictionaries["empty_bag"]);

            var panelDef = model.Definitions.Values.Single(d => d.Name == "PanelDef");
            var compFace = Assert.Single(panelDef.Faces.Values);
            Assert.Single(compFace.AttributeDictionaries);
            Assert.Equal("front", compFace.AttributeDictionaries["comp_face"]["side"]);
            Assert.Equal(3, compFace.AttributeDictionaries["comp_face"]["index"]);
        }

        [Fact]
        public void ClassicFaceAttributeDictionariesRegression()
        {
            var model = SkpFile.Open(PythonFixture("legacy_attribute_dictionaries_2017.skp"));

            var sree = model.Definitions.Values.Single(d => d.Name == "Sree");
            Assert.Equal(110, sree.Faces.Count);
            var marked = sree.Faces.Values.Where(f => f.AttributeDictionaries.Count > 0).ToList();
            Assert.Equal(76, marked.Count);
            foreach (var f in marked)
            {
                Assert.Equal(new[] { "TT_Vertex2" }, f.AttributeDictionaries.Keys.ToArray());
                Assert.Equal(new[] { "uv_marker" }, f.AttributeDictionaries["TT_Vertex2"].Keys.ToArray());
            }

            var box = model.Definitions.Values.Single(d => d.Name == "dc_fixture_box");
            Assert.Equal(6, box.Faces.Count);
            Assert.All(box.Faces.Values, f => Assert.Empty(f.AttributeDictionaries));
        }
    }
}
