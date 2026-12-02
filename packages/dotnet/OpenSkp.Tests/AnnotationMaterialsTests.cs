using System;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    // The material painted on a text label or a dimension, which gives it its color in SketchUp.
    //
    // Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
    // 2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
    // the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
    // label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
    // SketchUp gives the label and the dimension that were not painted a material of their own,
    // named "*", with its default annotation color (63, 63, 63). No private content.
    public class AnnotationMaterialsTests
    {
        private static string Fixture(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static Material? ResolveMaterial(SkpModel model, long? id) =>
            id.HasValue ? model.Materials.FirstOrDefault(candidate => candidate.Id == id) : null;

        [Fact]
        public void ReadsTheMaterialOfLabelsAndDimensionsInBothFormats()
        {
            foreach (var name in new[] { "annotation_colors_2018.skp", "annotation_colors_2027.skp" })
            {
                var model = SkpFile.Open(Fixture(name));
                var root = model.Root;

                Assert.Equal(2, root.Texts.Count);
                Assert.Equal("red label", root.Texts[0].Text);
                var red = ResolveMaterial(model, root.Texts[0].MaterialId);
                Assert.NotNull(red);
                Assert.Same(red, model.MaterialsById[root.Texts[0].MaterialId!.Value]);
                Assert.Equal("Label Red", red!.Name);
                Assert.Equal((218, 0, 0, 255), red.Color);
                Assert.Equal("plain label", root.Texts[1].Text);
                var plain = ResolveMaterial(model, root.Texts[1].MaterialId);
                Assert.NotNull(plain);
                Assert.Same(plain, model.MaterialsById[root.Texts[1].MaterialId!.Value]);
                Assert.Equal("*", plain!.Name);
                Assert.Equal((63, 63, 63, 255), plain.Color);

                Assert.Equal(2, root.Dimensions.Count);
                var green = ResolveMaterial(model, root.Dimensions[0].MaterialId);
                Assert.NotNull(green);
                Assert.Same(green, model.MaterialsById[root.Dimensions[0].MaterialId!.Value]);
                Assert.Equal("Dimension Green", green!.Name);
                Assert.Equal((14, 137, 30, 255), green.Color);
                var unpainted = ResolveMaterial(model, root.Dimensions[1].MaterialId);
                Assert.NotNull(unpainted);
                Assert.Same(unpainted, model.MaterialsById[root.Dimensions[1].MaterialId!.Value]);
                Assert.Equal("*", unpainted!.Name);
                Assert.Equal((63, 63, 63, 255), unpainted.Color);

                if (model.Dimensions.Count > 0)
                {
                    Assert.Equal(2, model.Dimensions.Count);
                    Assert.Equal(root.Dimensions[0].MaterialId, model.Dimensions[0].MaterialId);
                    Assert.Equal(root.Dimensions[1].MaterialId, model.Dimensions[1].MaterialId);
                }
            }
        }

        [Fact]
        public void LeavesMaterialIdUnsetWhenUnpainted()
        {
            var builder = SkpCreate.NewFile();
            builder.AddText("Note", (0.0, 0.0, 0.0), (5.0, 5.0, 0.0));
            builder.AddDimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 3.0, 0.0));
            var model = SkpFile.Parse(builder.ToBytes());
            Assert.Single(model.Root.Texts);
            Assert.Null(model.Root.Texts[0].MaterialId);
            Assert.Single(model.Root.Dimensions);
            Assert.Null(model.Root.Dimensions[0].MaterialId);
        }
    }
}
