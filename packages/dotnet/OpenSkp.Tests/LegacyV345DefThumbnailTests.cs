using System;
using System.IO;
using System.Linq;
using System.Text;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class LegacyV345DefThumbnailTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static int FindAscii(byte[] data, string needle)
        {
            byte[] bytes = Encoding.ASCII.GetBytes(needle);
            for (int i = 0; i <= data.Length - bytes.Length; i++)
            {
                bool match = true;
                for (int j = 0; j < bytes.Length; j++)
                {
                    if (data[i + j] != bytes[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match) return i;
            }
            return -1;
        }

        [Theory]
        [InlineData("legacy_v3_def_thumbnail.skp", "{3.0.1}")]
        [InlineData("legacy_v4_def_thumbnail.skp", "{4.0.1}")]
        [InlineData("legacy_v5_def_thumbnail.skp", "{5.0.1}")]
        public void DefinitionThumbnailPreservesTrailingRootGeometry(string filename, string expectedVersion)
        {
            var bytes = File.ReadAllBytes(FixturePath(filename));
            var model = SkpFile.Parse(bytes);

            Assert.Equal(expectedVersion, model.Version);
            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Single(model.Definitions);
            var tile = model.Definitions.Values.Single();
            Assert.Equal("Tile", tile.Name);
            Assert.Single(tile.Faces);
            Assert.Equal(4, tile.Edges.Count);
            Assert.Equal(6, model.Root.Faces.Count);
            Assert.Equal(24, model.Root.Edges.Count);
            Assert.Equal(24, model.Root.Vertices.Count);
            Assert.Single(model.Root.Instances);

            var scene = SkpFile.BuildScene(bytes);
            Assert.Equal(0, scene.UnreadRootEntities);
            Assert.NotEmpty(scene.SurfacePrimitives);

            var instanced = SkpFile.BuildInstancedScene(bytes);
            Assert.Equal(0, instanced.UnreadRootEntities);
            Assert.NotEmpty(instanced.MeshResources);
        }

        [Fact]
        public void UnreadableFirstRootEntityThrowsInsteadOfReturningEmptyModel()
        {
            var builder = new SkpBuilder();
            builder.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) });
            var raw = builder.ToBytes();

            int idx = FindAscii(raw, "CEdge");
            Assert.True(idx >= 6);
            Assert.Equal(0xFF, raw[idx - 6]);
            Assert.Equal(0xFF, raw[idx - 5]);
            raw[idx - 6] = 0xFE;
            raw[idx - 5] = 0x7E;

            var ex = Assert.Throws<SkpParseException>(() => SkpFile.Parse(raw));
            Assert.Contains("root entity list unreadable", ex.Message);
            Assert.Throws<SkpParseException>(() => SkpFile.BuildScene(raw));
            Assert.Throws<SkpParseException>(() => SkpFile.BuildInstancedScene(raw));
        }
    }
}
