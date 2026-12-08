using System;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class EdgeCastsShadowsTests
    {
        private static string Fixture(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static void AssertTwoCubeCastsShadows(string filename)
        {
            var model = SkpFile.Open(Fixture(filename));
            var qftDef = model.Definitions.Values.First(d => d.Name == "QFT_Quad_Cube");
            var softDef = model.Definitions.Values.First(d => d.Name == "SoftenSmooth_Cube");

            var qftEdges = qftDef.Edges.Values.ToList();
            var softEdges = softDef.Edges.Values.ToList();

            var qftDiags = qftEdges.Where(e => e.Soft && e.Smooth && !e.CastsShadows).ToList();
            var softDiags = softEdges.Where(e => e.Soft && e.Smooth && e.CastsShadows).ToList();

            Assert.Equal(6, qftDiags.Count);
            Assert.Equal(6, softDiags.Count);
            Assert.All(softEdges, e => Assert.True(e.CastsShadows));
        }

        [Fact]
        public void EdgeCastsShadowsVff2023()
        {
            AssertTwoCubeCastsShadows("openskptestcube_1_2023.skp");
        }

        [Fact]
        public void EdgeCastsShadowsClassic2020()
        {
            AssertTwoCubeCastsShadows("openskptestcube_1_2020.skp");
        }

        [Fact]
        public void EdgeCastsShadowsDefaultsTruePreV4()
        {
            var model = SkpFile.Open(Fixture("legacy_v3_textured.skp"));
            var allEdges = model.Root.Edges.Values
                .Concat(model.Definitions.Values.SelectMany(d => d.Edges.Values))
                .ToList();
            Assert.NotEmpty(allEdges);
            Assert.All(allEdges, e => Assert.True(e.CastsShadows));
        }

        [Fact]
        public void EdgeCastsShadowsDefaultsTrueOnWriterOutput()
        {
            var builder = SkpCreate.NewFile();
            builder.AddFace(new[]
            {
                (0.0, 0.0, 0.0),
                (10.0, 0.0, 0.0),
                (10.0, 10.0, 0.0),
                (0.0, 10.0, 0.0),
            });
            var model = SkpFile.Parse(builder.ToBytes());
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.All(model.Root.Edges.Values, e => Assert.True(e.CastsShadows));
        }
    }
}
