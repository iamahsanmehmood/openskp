using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Xml.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class DaeKmzExportTests
    {
        private static readonly XNamespace C = "http://www.collada.org/2005/11/COLLADASchema";
        private static readonly XNamespace K = "http://www.opengis.net/kml/2.2";

        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static int SceneTriangles(Scene scene) =>
            scene.GlbPrimitives.Sum(p => p.Indices.Length) / 3;

        [Fact]
        public void DaeIsWellFormedAndComplete()
        {
            Scene scene = SkpFile.BuildScene(FixturePath("instance_textured_paint_2021.skp"));
            DaeDocument doc = DaeExport.ToDae(scene);
            XDocument xdoc = XDocument.Parse(doc.Xml);
            XElement root = xdoc.Root!;

            Assert.Equal("1.4.1", (string?)root.Attribute("version"));
            Assert.Equal("Z_UP", root.Element(C + "asset")?.Element(C + "up_axis")?.Value);
            Assert.Equal("1", (string?)root.Element(C + "asset")?.Element(C + "unit")?.Attribute("meter"));

            int written = root.Descendants(C + "triangles")
                .Sum(t => int.Parse((string)t.Attribute("count")!, CultureInfo.InvariantCulture));
            Assert.Equal(doc.TriangleCount, written);
            Assert.Equal(SceneTriangles(scene), doc.TriangleCount);

            foreach (XElement geometry in root.Descendants(C + "geometry"))
            {
                int count = int.Parse(
                    (string)geometry.Descendants(C + "accessor").First().Attribute("count")!,
                    CultureInfo.InvariantCulture);
                int[] indices = geometry.Descendants(C + "p").First().Value
                    .Split(new[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)
                    .Select(s => int.Parse(s, CultureInfo.InvariantCulture))
                    .ToArray();
                Assert.NotEmpty(indices);
                Assert.True(indices.Max() < count);
            }

            var referenced = root.Descendants(C + "image")
                .Select(img => img.Element(C + "init_from")!.Value)
                .ToHashSet(StringComparer.Ordinal);
            Assert.Equal(doc.Textures.Keys.ToHashSet(StringComparer.Ordinal), referenced);
            Assert.NotEmpty(referenced);
            foreach (byte[] data in doc.Textures.Values)
            {
                bool isPng = data.Length >= 4 && data[0] == 0x89 && data[1] == 0x50 && data[2] == 0x4E && data[3] == 0x47;
                bool isJpeg = data.Length >= 3 && data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF;
                Assert.True(isPng || isJpeg);
            }
        }

        [Fact]
        public void DaeConvertsYUpToZUp()
        {
            Scene scene = SkpFile.BuildScene(FixturePath("instance_textured_paint_2021.skp"));
            DaeDocument doc = DaeExport.ToDae(scene);
            var ys = scene.GlbPrimitives.SelectMany(p => Enumerable.Range(0, p.Positions.Length / 3).Select(i => (double)p.Positions[3 * i + 1])).ToList();
            var zs = scene.GlbPrimitives.SelectMany(p => Enumerable.Range(0, p.Positions.Length / 3).Select(i => (double)p.Positions[3 * i + 2])).ToList();

            Assert.True(doc.Bounds.HasValue);
            var (lo, hi) = doc.Bounds!.Value;
            Assert.Equal(ys.Min(), lo.Z, 5);
            Assert.Equal(ys.Max(), hi.Z, 5);
            Assert.Equal(-zs.Max(), lo.Y, 5);
            Assert.Equal(-zs.Min(), hi.Y, 5);
        }

        [Fact]
        public void DaeIncludeFilterAndExportWritesTextures()
        {
            Scene scene = SkpFile.BuildScene(FixturePath("instance_textured_paint_2021.skp"));
            string first = scene.GlbPrimitives[0].GeomName;
            string tmpDir = Path.Combine(Path.GetTempPath(), "openskp_dae_" + Guid.NewGuid().ToString("N"));
            try
            {
                string outPath = Path.Combine(tmpDir, "out", "model.dae");
                DaeDocument doc = DaeExport.Export(scene, outPath, include: (prim, _) => prim.GeomName != first);
                Assert.Equal(SceneTriangles(scene) - scene.GlbPrimitives[0].Indices.Length / 3, doc.TriangleCount);
                Assert.Equal(doc.Xml, File.ReadAllText(outPath));
                foreach (string rel in doc.Textures.Keys)
                {
                    Assert.True(File.Exists(Path.Combine(tmpDir, "out", rel.Replace('/', Path.DirectorySeparatorChar))));
                }
            }
            finally
            {
                if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
            }
        }

        [Fact]
        public void DaeEscapesNamesAndOmitsEmptyLibraries()
        {
            Assert.Equal("a&lt;b&gt;&amp;&quot;c&quot;&#10;", DaeExport.XmlAttr("a<b>&\"c\"\n\x01"));
            Assert.Equal("_0037_SandyBrown_", DaeExport.NcName("[0037_SandyBrown]"));
            Assert.Equal("_01_Wall", DaeExport.NcName("01 Wall\x01"));
            Assert.Equal("SketchUp_model", DaeExport.NcName("SketchUp model"));

            Scene untextured = SkpFile.BuildScene(FixturePath("SU_File.skp"));
            XElement untexturedRoot = XDocument.Parse(DaeExport.ToDae(untextured).Xml).Root!;
            Assert.Equal("1970-01-01T00:00:00Z", untexturedRoot.Element(C + "asset")?.Element(C + "created")?.Value);
            Assert.Equal("1970-01-01T00:00:00Z", untexturedRoot.Element(C + "asset")?.Element(C + "modified")?.Value);
            Assert.Null(untexturedRoot.Element(C + "library_images"));

            DaeDocument emptyDoc = DaeExport.ToDae(new Scene());
            XElement emptyRoot = XDocument.Parse(emptyDoc.Xml).Root!;
            Assert.Equal(0, emptyDoc.TriangleCount);
            Assert.Null(emptyDoc.Bounds);
            Assert.Null(emptyRoot.Element(C + "library_geometries"));
            Assert.Null(emptyRoot.Element(C + "scene"));
        }

        [Fact]
        public void LocationRequiresUsesGeoReferencing()
        {
            SkpModel model = SkpFile.Open(FixturePath("SU_File.skp"));
            Assert.NotNull(model.AttributeDictionaries["GeoReference"]["Latitude"]);
            Assert.Null(KmzExport.LocationFromModel(model));
        }

        [Theory]
        [InlineData(true)]
        [InlineData(1)]
        [InlineData("true")]
        [InlineData("1")]
        public void LocationHeadingFromNorthAngle(object flag)
        {
            var attrs = new Dictionary<string, Dictionary<string, object?>>
            {
                ["GeoReference"] = new Dictionary<string, object?>
                {
                    ["UsesGeoReferencing"] = flag,
                    ["Latitude"] = 39.62,
                    ["Longitude"] = 118.17,
                    ["GeoReferenceNorthAngle"] = 359.25,
                },
            };
            GeoLocation? loc = KmzExport.LocationFromAttributes(attrs);
            Assert.NotNull(loc);
            Assert.Equal(39.62, loc!.Latitude, 6);
            Assert.Equal(118.17, loc.Longitude, 6);
            Assert.Equal(0.75, loc.Heading, 6);
        }

        [Fact]
        public void GeoLocationValidatesRange()
        {
            Assert.Throws<ArgumentOutOfRangeException>(() => new GeoLocation(91.0, 0.0));
            Assert.Throws<ArgumentOutOfRangeException>(() => new GeoLocation(0.0, 181.0));
        }

        [Fact]
        public void DefaultIncludeSkipsLocationGroundAndHiddenTags()
        {
            var scene = new Scene
            {
                LayerHidden = new Dictionary<string, bool>
                {
                    ["Layer0"] = false,
                    ["Hidden tag"] = true,
                },
            };
            var include = KmzExport.DefaultInclude(scene);
            var dummy = new GlbPrimitive();
            Assert.True(include(dummy, new MeshMetadata { Layer = "Layer0" }));
            Assert.True(include(dummy, null));
            foreach (string layer in new[]
            {
                "Location Terrain",
                "Location Snapshot",
                "Google Earth Terrain",
                "Google Earth Snapshot",
                "Hidden tag",
            })
            {
                Assert.False(include(dummy, new MeshMetadata { Layer = layer }));
            }
        }

        [Fact]
        public void KmzNeedsALocation()
        {
            var ex = Assert.Throws<InvalidOperationException>(
                () => KmzExport.ToKmzBytes(FixturePath("SU_File.skp")));
            Assert.Contains("not geo-located", ex.Message);
        }

        [Fact]
        public void KmzArchivePlacesTheModel()
        {
            var location = new GeoLocation(39.6243, 118.1117, heading: 0.75);
            string tmpDir = Path.Combine(Path.GetTempPath(), "openskp_kmz_" + Guid.NewGuid().ToString("N"));
            try
            {
                string outPath = Path.Combine(tmpDir, "model.kmz");
                KmzExport.Export(FixturePath("instance_textured_paint_2021.skp"), outPath, location: location);

                using ZipArchive archive = ZipFile.OpenRead(outPath);
                string[] names = archive.Entries.Select(e => e.FullName).ToArray();
                Assert.Equal("doc.kml", names[0]);

                using Stream kmlStream = archive.GetEntry("doc.kml")!.Open();
                XDocument kml = XDocument.Load(kmlStream);
                XElement model = kml.Descendants(K + "Model").First();
                Assert.Equal("models/model.dae", model.Element(K + "Link")?.Element(K + "href")?.Value);
                Assert.Equal("relativeToGround", model.Element(K + "altitudeMode")?.Value);
                Assert.Equal(
                    39.6243,
                    double.Parse(model.Element(K + "Location")!.Element(K + "latitude")!.Value, CultureInfo.InvariantCulture),
                    6);
                Assert.Equal(
                    118.1117,
                    double.Parse(model.Element(K + "Location")!.Element(K + "longitude")!.Value, CultureInfo.InvariantCulture),
                    6);
                Assert.Equal(
                    0.75,
                    double.Parse(model.Element(K + "Orientation")!.Element(K + "heading")!.Value, CultureInfo.InvariantCulture),
                    6);

                using Stream daeStream = archive.GetEntry("models/model.dae")!.Open();
                XDocument collada = XDocument.Load(daeStream);
                foreach (XElement img in collada.Descendants(C + "image"))
                {
                    string rel = img.Element(C + "init_from")!.Value;
                    Assert.Contains($"models/{rel}", names);
                }
            }
            finally
            {
                if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
            }
        }

        [Fact]
        public void KmzRejectsUnknownAltitudeMode()
        {
            Assert.Throws<ArgumentException>(
                () => KmzExport.ToKml("x", new GeoLocation(0, 0), "models/model.dae", altitudeMode: "onTheMoon"));
        }
    }
}
