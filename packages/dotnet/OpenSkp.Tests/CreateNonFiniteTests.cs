using System;
using System.Collections.Generic;
using System.IO;
using OpenSkp;
using Xunit;

namespace OpenSkp.Tests
{
    public class CreateNonFiniteTests
    {
        private static readonly (double, double, double)[] Square =
        {
            (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)
        };

        private const string GuidStr = "00000000-0000-4000-8000-000000000844";

        private static readonly double[] BadValues =
        {
            double.NaN, double.PositiveInfinity, double.NegativeInfinity
        };

        // 1x1 PNG, enough for the writer's magic-byte check
        private static readonly byte[] Png =
        {
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
            0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
            0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0x00,
            0x00, 0x03, 0x01, 0x01, 0x00, 0xC9, 0xFE, 0x92, 0xEF, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,
            0x44, 0xAE, 0x42, 0x60, 0x82
        };

        private static List<(string Label, Action<SkpBuilder> RootCall, Action<ComponentDefinitionBuilder> DefCall)> GeometryCalls(double bad)
        {
            var face3 = new (double, double, double)[] { (0, 0, 0), (bad, 0, 0), (1, 1, 0) };
            var face4 = new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, bad, 0), (0, 10, 0) };
            var hole = new IReadOnlyList<(double, double, double)>[]
            {
                new (double, double, double)[] { (2, 2, 0), (4, 2, bad), (4, 4, 0) }
            };
            var poly = new (double, double, double)[] { (0, 0, 0), (0, bad, 0) };
            return new List<(string, Action<SkpBuilder>, Action<ComponentDefinitionBuilder>)>
            {
                ("face point", b => b.AddFace(face3), d => d.AddFace(face3)),
                ("face point, 4 points", b => b.AddFace(face4), d => d.AddFace(face4)),
                ("face point, autoTriangulate", b => b.AddFace(face3, autoTriangulate: true), d => d.AddFace(face3, autoTriangulate: true)),
                ("hole point", b => b.AddFace(Square, holes: hole), d => d.AddFace(Square, holes: hole)),
                ("polyline point", b => b.AddPolyline(poly), d => d.AddPolyline(poly)),
                ("circle center", b => b.AddCircle((bad, 0, 0), (0, 0, 1), 5), d => d.AddCircle((bad, 0, 0), (0, 0, 1), 5)),
                ("circle normal", b => b.AddCircle((0, 0, 0), (0, bad, 1), 5), d => d.AddCircle((0, 0, 0), (0, bad, 1), 5)),
                ("circle radius", b => b.AddCircle((0, 0, 0), (0, 0, 1), bad), d => d.AddCircle((0, 0, 0), (0, 0, 1), bad)),
                ("arc center", b => b.AddArc((0, 0, bad), (0, 0, 1), 5, 0, 1), d => d.AddArc((0, 0, bad), (0, 0, 1), 5, 0, 1)),
                ("arc normal", b => b.AddArc((0, 0, 0), (bad, 0, 1), 5, 0, 1), d => d.AddArc((0, 0, 0), (bad, 0, 1), 5, 0, 1)),
                ("arc radius", b => b.AddArc((0, 0, 0), (0, 0, 1), bad, 0, 1), d => d.AddArc((0, 0, 0), (0, 0, 1), bad, 0, 1)),
                ("arc startAngle", b => b.AddArc((0, 0, 0), (0, 0, 1), 5, bad, 1), d => d.AddArc((0, 0, 0), (0, 0, 1), 5, bad, 1)),
                ("arc endAngle", b => b.AddArc((0, 0, 0), (0, 0, 1), 5, 0, bad), d => d.AddArc((0, 0, 0), (0, 0, 1), 5, 0, bad)),
            };
        }

        [Fact]
        public void CreateRejectsNonFiniteGeometry()
        {
            foreach (double bad in BadValues)
            {
                foreach (var (label, rootCall, defCall) in GeometryCalls(bad))
                {
                    string expected = label.EndsWith("radius") && bad < 0 ? "positive" : "finite";

                    var exRoot = Assert.Throws<SkpWriteException>(() => rootCall(SkpCreate.NewFile()));
                    Assert.Contains(expected, exRoot.Message);

                    var builder = SkpCreate.NewFile();
                    using (var part = builder.AddComponentDefinition("Part"))
                    {
                        part.AddFace(Square);
                        var exDef = Assert.Throws<SkpWriteException>(() => defCall(part));
                        Assert.Contains(expected, exDef.Message);
                    }
                }
            }
        }

        [Fact]
        public void CreateRejectsNonFinitePlacements()
        {
            string tempImg = Path.Combine(Path.GetTempPath(), $"openskp_nf_{Guid.NewGuid():N}.png");
            File.WriteAllBytes(tempImg, Png);
            try
            {
                foreach (double bad in BadValues)
                {
                    var cases = new (
                        (double, double, double) Translation,
                        double[]? Matrix3x3,
                        ((double, double, double), double)? Rotation)[]
                    {
                        ((bad, 0, 0), null, null),
                        ((0, 0, 0), new[] { 1.0, 0, 0, 0, bad, 0, 0, 0, 1.0 }, null),
                        ((0, 0, 0), null, ((0, bad, 1), 0.5)),
                        ((0, 0, 0), null, ((0, 0, 1), bad)),
                    };

                    foreach (var (tr, m3, rot) in cases)
                    {
                        (SkpBuilder, ComponentDefinitionBuilder) WithPart()
                        {
                            var b = SkpCreate.NewFile();
                            ComponentDefinitionBuilder p;
                            using (p = b.AddComponentDefinition("Part")) p.AddFace(Square);
                            return (b, p);
                        }

                        {
                            var (b, p) = WithPart();
                            var ex = Assert.Throws<SkpWriteException>(() => b.AddInstance(p, translation: tr, matrix3x3: m3, rotation: rot));
                            Assert.Contains("finite", ex.Message);
                        }
                        {
                            var (b, p) = WithPart();
                            var ex = Assert.Throws<SkpWriteException>(() => b.AddGroupInstance(p, translation: tr, matrix3x3: m3, rotation: rot));
                            Assert.Contains("finite", ex.Message);
                        }
                        {
                            var (b, p) = WithPart();
                            using (var asm = b.AddComponentDefinition("Assembly"))
                            {
                                asm.AddFace(Square);
                                var ex = Assert.Throws<SkpWriteException>(() =>
                                    asm.AddInstance(p, translation: tr, matrix3x3: m3, rotation: rot));
                                Assert.Contains("finite", ex.Message);
                            }
                        }
                        {
                            var (b, p) = WithPart();
                            using (var asm = b.AddComponentDefinition("Assembly"))
                            {
                                asm.AddFace(Square);
                                var ex = Assert.Throws<SkpWriteException>(() =>
                                    asm.AddGroupInstance(p, translation: tr, matrix3x3: m3, rotation: rot));
                                Assert.Contains("finite", ex.Message);
                            }
                        }
                        {
                            var ex = Assert.Throws<SkpWriteException>(() =>
                            {
                                using var g = SkpCreate.NewFile().AddGroup("Table", translation: tr, matrix3x3: m3, rotation: rot);
                                g.AddFace(Square);
                            });
                            Assert.Contains("finite", ex.Message);
                        }
                        {
                            var ex = Assert.Throws<SkpWriteException>(() =>
                                SkpCreate.NewFile().AddImage(tempImg, 10.0, 10.0, translation: tr, matrix3x3: m3, rotation: rot));
                            Assert.Contains("finite", ex.Message);
                        }
                    }
                }
            }
            finally
            {
                if (File.Exists(tempImg)) File.Delete(tempImg);
            }
        }

        [Fact]
        public void ClassicAndVffWritersRejectNonFiniteMaterialOpacity()
        {
            foreach (double bad in BadValues)
            {
                var ex1 = Assert.Throws<SkpWriteException>(() =>
                    SkpCreate.NewFile().AddMaterial("Red", (255, 0, 0, 255), opacity: bad));
                Assert.Contains("opacity must be finite", ex1.Message);

                var ex2 = Assert.Throws<SkpWriteException>(() =>
                    SkpCreate.NewFile().AddTextureMaterialBytes("Tex", Png, opacity: bad));
                Assert.Contains("opacity must be finite", ex2.Message);

                var ex3 = Assert.Throws<SkpWriteException>(() =>
                    SkpCreate.NewVffFile().AddMaterial("Red", (255, 0, 0, 255), opacity: bad));
                Assert.Contains("opacity must be finite", ex3.Message);

                var ex4 = Assert.Throws<SkpWriteException>(() =>
                    SkpCreate.NewVffFile().AddTextureMaterialBytes("Tex", Png, opacity: bad));
                Assert.Contains("opacity must be finite", ex4.Message);
            }
        }

        [Fact]
        public void RejectedCallsLeaveBuilderUsable()
        {
            double nan = double.NaN;
            var builder = SkpCreate.NewFile();
            builder.SetGuid(GuidStr);
            int red = builder.AddMaterial("Red", (255, 0, 0, 255), opacity: 0.5);
            Assert.Throws<SkpWriteException>(() => builder.AddMaterial("Bad", (0, 255, 0, 255), opacity: nan));
            builder.AddFace(Square, material: red);
            foreach (var (_, rootCall, _) in GeometryCalls(nan))
            {
                Assert.Throws<SkpWriteException>(() => rootCall(builder));
            }

            var reference = SkpCreate.NewFile();
            reference.SetGuid(GuidStr);
            int refRed = reference.AddMaterial("Red", (255, 0, 0, 255), opacity: 0.5);
            reference.AddFace(Square, material: refRed);
            Assert.Equal(reference.ToBytes(), builder.ToBytes());
        }
    }
}
