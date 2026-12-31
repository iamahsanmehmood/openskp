using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Xunit;

namespace OpenSkp.Tests
{
    public class CreateVffApiTests
    {
        private static readonly string[] SharedBuilderMethods =
        {
            "AddMaterial",
            "AddLayer",
            "AddTextureMaterial",
            "AddTextureMaterialBytes",
            "AddFace",
            "AddCircle",
            "AddArc",
            "AddPolyline",
            "AddComponentDefinition",
            "AddInstance",
            "AddGroupInstance",
            "AddGroup",
            "AddText",
            "AddDimension",
            "AddConstructionLine",
            "AddConstructionPoint",
            "AddSectionPlane",
            "SetGuid",
            "SetDocumentOptions",
            "Save",
            "ToBytes",
        };

        private static readonly string[] SharedDefinitionMethods =
        {
            "AddFace",
            "AddCircle",
            "AddArc",
            "AddPolyline",
            "AddInstance",
            "AddGroupInstance",
            "AddText",
            "AddDimension",
            "AddConstructionLine",
            "AddConstructionPoint",
            "AddSectionPlane",
        };

        [Fact]
        public void SharedMethodsExistOnBothClassicAndVffBuilders()
        {
            var classicMethods = new HashSet<string>(
                typeof(SkpBuilder).GetMethods(BindingFlags.Public | BindingFlags.Instance).Select(m => m.Name),
                StringComparer.Ordinal);
            var vffMethods = new HashSet<string>(
                typeof(VffBuilder).GetMethods(BindingFlags.Public | BindingFlags.Instance).Select(m => m.Name),
                StringComparer.Ordinal);

            foreach (string name in SharedBuilderMethods)
            {
                Assert.Contains(name, classicMethods);
                Assert.Contains(name, vffMethods);
            }

            var classicDefMethods = new HashSet<string>(
                typeof(ComponentDefinitionBuilder).GetMethods(BindingFlags.Public | BindingFlags.Instance).Select(m => m.Name),
                StringComparer.Ordinal);
            var vffDefMethods = new HashSet<string>(
                typeof(VffComponentDefinitionBuilder).GetMethods(BindingFlags.Public | BindingFlags.Instance).Select(m => m.Name),
                StringComparer.Ordinal);
            var vffGrpMethods = new HashSet<string>(
                typeof(VffGroupBuilder).GetMethods(BindingFlags.Public | BindingFlags.Instance).Select(m => m.Name),
                StringComparer.Ordinal);

            foreach (string name in SharedDefinitionMethods)
            {
                Assert.Contains(name, classicDefMethods);
                Assert.Contains(name, vffDefMethods);
                Assert.Contains(name, vffGrpMethods);
            }
        }

        private static SkpModel BuildSameSceneClassic()
        {
            var b = SkpCreate.NewFile();
            int red = b.AddMaterial("Red", (200, 30, 30));
            int tag = b.AddLayer("Walls", (10, 20, 30));

            ComponentDefinitionBuilder post;
            using (post = b.AddComponentDefinition("Post"))
            {
                post.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0) },
                    material: red);
            }

            using (var grp = b.AddGroup("Tray", translation: (0, 30, 0)))
            {
                grp.AddFace(new (double, double, double)[] { (0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0) });
            }

            b.AddFace(
                new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                material: red,
                layer: tag);
            b.AddCircle((20, 5, 0), (0, 0, 1), 3.0, numSegments: 8, material: red);
            b.AddArc((30, 5, 0), (0, 0, 1), 3.0, 0.0, Math.PI / 2.0, numSegments: 6);
            b.AddPolyline(new (double, double, double)[] { (0, 20, 0), (5, 20, 0), (5, 25, 0) }, layer: tag);
            b.AddInstance(post, translation: (15, 0, 0), name: "PostA");

            b.AddText("Origin", (0, 0, 0), (2, 2, 4), layer: tag);
            b.AddDimension((0, 0, 0), (10, 0, 0), (0, -3, 0), layer: tag, text: "10in");
            b.AddConstructionLine((0, 0, 0), point2: (0, 0, 10), layer: tag);
            b.AddConstructionPoint((5, 5, 5), layer: tag);
            b.AddSectionPlane((0, 0, 2), (0, 0, 1), layer: tag);
            return SkpFile.Parse(b.ToBytes());
        }

        private static SkpModel BuildSameSceneVff()
        {
            var b = SkpCreate.NewVffFile();
            int red = b.AddMaterial("Red", (200, 30, 30));
            int tag = b.AddLayer("Walls", (10, 20, 30));

            VffComponentDefinitionBuilder post;
            using (post = b.AddComponentDefinition("Post"))
            {
                post.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0) },
                    material: red);
            }

            b.AddFace(
                new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                material: red,
                layer: tag);
            b.AddCircle((20, 5, 0), (0, 0, 1), 3.0, numSegments: 8, material: red);
            b.AddArc((30, 5, 0), (0, 0, 1), 3.0, 0.0, Math.PI / 2.0, numSegments: 6);
            b.AddPolyline(new (double, double, double)[] { (0, 20, 0), (5, 20, 0), (5, 25, 0) }, layer: tag);
            b.AddInstance(post, translation: (15, 0, 0), name: "PostA");

            using (var grp = b.AddGroup("Tray", translation: (0, 30, 0)))
            {
                grp.AddFace(new (double, double, double)[] { (0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0) });
            }

            b.AddText("Origin", (0, 0, 0), (2, 2, 4), layer: tag);
            b.AddDimension((0, 0, 0), (10, 0, 0), (0, -3, 0), layer: tag, text: "10in");
            b.AddConstructionLine((0, 0, 0), point2: (0, 0, 10), layer: tag);
            b.AddConstructionPoint((5, 5, 5), layer: tag);
            b.AddSectionPlane((0, 0, 2), (0, 0, 1), layer: tag);
            return SkpFile.Parse(b.ToBytes());
        }

        [Fact]
        public void ClassicAndVffProduceSameParsedSceneSummary()
        {
            SkpModel classic = BuildSameSceneClassic();
            SkpModel vff = BuildSameSceneVff();

            Assert.Equal(classic.Materials.Select(m => m.Name), vff.Materials.Select(m => m.Name));
            Assert.Equal(classic.Layers.Select(l => l.Name), vff.Layers.Select(l => l.Name));
            Assert.Equal(classic.Root.Faces.Count, vff.Root.Faces.Count);
            Assert.Equal(classic.Root.Instances.Count, vff.Root.Instances.Count);
            Assert.Equal(classic.Definitions.Count, vff.Definitions.Count);
            Assert.Equal(
                classic.Definitions.Values.Select(d => (d.Name, d.IsGroup)).OrderBy(x => x.Name),
                vff.Definitions.Values.Select(d => (d.Name, d.IsGroup)).OrderBy(x => x.Name));
            Assert.Equal(classic.Root.Texts.Select(t => t.Text), vff.Root.Texts.Select(t => t.Text));
            Assert.Equal(classic.Root.Dimensions.Select(d => d.Text), vff.Root.Dimensions.Select(d => d.Text));
            Assert.Equal(classic.Root.ConstructionLines.Count, vff.Root.ConstructionLines.Count);
            Assert.Equal(classic.Root.ConstructionPoints.Count, vff.Root.ConstructionPoints.Count);
            Assert.Equal(classic.Root.SectionPlanes.Count, vff.Root.SectionPlanes.Count);
        }

        [Fact]
        public void SetGuidAndSetDocumentOptionsValidateAndRoundTrip()
        {
            var b = SkpCreate.NewVffFile();
            Assert.Throws<SkpWriteException>(() => b.SetGuid("not-a-guid"));
            Assert.Throws<SkpWriteException>(() => b.SetDocumentOptions(new DocumentOptions { LengthUnit = 2 }));
            Assert.Throws<SkpWriteException>(() => b.SetDocumentOptions(new DocumentOptions { LengthPrecision = 4 }));

            b.SetGuid("abcdef01-2345-4678-9abc-def012345678");
            b.SetDocumentOptions(new DocumentOptions { LengthUnit = 0, LengthPrecision = 3 });
            byte[] data = b.ToBytes();
            Assert.True(SkpCreate.CheckVffIntegrity(data));

            SkpModel model = SkpFile.Parse(data);
            Assert.Equal("Inches", model.Units);
        }

        [Fact]
        public void AnnotationAndSceneValidationThrowsSkpWriteException()
        {
            var b = SkpCreate.NewVffFile();
            Assert.Throws<SkpWriteException>(() => b.AddText("x", (double.NaN, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddText("x", (0, 0, 0), screenPosition: (-0.1, 0.5)));
            Assert.Throws<SkpWriteException>(() => b.AddText("x", (0, 0, 0), arrowType: 99));
            Assert.Throws<SkpWriteException>(() => b.AddDimension((0, 0, 0), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddDimension((0, 0, 0), (10, 0, 0), (double.NaN, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddConstructionLine((0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddConstructionLine((0, 0, 0), point2: (1, 0, 0), direction: (1, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddConstructionLine((0, 0, 0), point2: (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddConstructionLine((0, 0, 0), direction: (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddConstructionPoint((double.PositiveInfinity, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddSectionPlane((0, 0, 0), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.SetCamera((0, 0, 0), (0, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.SetCamera((10, 0, 0), (0, 0, 0), fov: 0));
            Assert.Throws<SkpWriteException>(() => b.SetCamera((10, 0, 0), (0, 0, 0), perspective: false, orthoHeight: 0));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (10, 0, 0), (0, 0, 0), up: (1, 0, 0)));
            Assert.Throws<SkpWriteException>(() => b.AddScene("S", (10, 0, 0), (0, 0, 0), hiddenLayers: new[] { 9999 }));
        }

        [Fact]
        public void CircleAndArcRejectNonPositiveRadiusInClassicAndVff()
        {
            foreach (double radius in new[] { -5.0, -0.001, 0.0, -0.0 })
            {
                var classic = SkpCreate.NewFile();
                using (var wheel = classic.AddComponentDefinition("Wheel"))
                {
                    var ex1 = Assert.Throws<SkpWriteException>(() => wheel.AddCircle((0, 0, 0), (0, 0, 1), radius));
                    Assert.Contains("a curve radius must be positive", ex1.Message);
                    var ex2 = Assert.Throws<SkpWriteException>(() => wheel.AddArc((0, 0, 0), (0, 0, 1), radius, 0.0, 1.0));
                    Assert.Contains("a curve radius must be positive", ex2.Message);
                    wheel.AddFace(new (double, double, double)[] { (0, 0, 0), (1, 0, 0), (1, 1, 0) });
                }
                var ex3 = Assert.Throws<SkpWriteException>(() => classic.AddCircle((0, 0, 0), (0, 0, 1), radius));
                Assert.Contains("a curve radius must be positive", ex3.Message);
                var ex4 = Assert.Throws<SkpWriteException>(() => classic.AddArc((0, 0, 0), (0, 0, 1), radius, 0.0, 1.0));
                Assert.Contains("a curve radius must be positive", ex4.Message);

                var vff = SkpCreate.NewVffFile();
                using (var wheel = vff.AddComponentDefinition("Wheel"))
                {
                    var ex5 = Assert.Throws<SkpWriteException>(() => wheel.AddCircle((0, 0, 0), (0, 0, 1), radius));
                    Assert.Contains("a curve radius must be positive", ex5.Message);
                    var ex6 = Assert.Throws<SkpWriteException>(() => wheel.AddArc((0, 0, 0), (0, 0, 1), radius, 0.0, 1.0));
                    Assert.Contains("a curve radius must be positive", ex6.Message);
                    var ex7 = Assert.Throws<SkpWriteException>(() => wheel.AddCircleCurve((0, 0, 0), (0, 0, 1), radius));
                    Assert.Contains("a curve radius must be positive", ex7.Message);
                }
                var ex8 = Assert.Throws<SkpWriteException>(() => vff.AddCircle((0, 0, 0), (0, 0, 1), radius));
                Assert.Contains("a curve radius must be positive", ex8.Message);
                var ex9 = Assert.Throws<SkpWriteException>(() => vff.AddArc((0, 0, 0), (0, 0, 1), radius, 0.0, 1.0));
                Assert.Contains("a curve radius must be positive", ex9.Message);
                var ex10 = Assert.Throws<SkpWriteException>(() => vff.AddCircleCurve((0, 0, 0), (0, 0, 1), radius));
                Assert.Contains("a curve radius must be positive", ex10.Message);
            }
        }

        [Fact]
        public void RejectedRadiusLeavesClassicAndVffBuildersUsable()
        {
            var classic = SkpCreate.NewFile();
            Assert.Throws<SkpWriteException>(() => classic.AddCircle((0, 0, 0), (0, 0, 1), -5.0));
            Assert.Throws<SkpWriteException>(() => classic.AddArc((0, 0, 0), (0, 0, 1), -5.0, 0.0, 1.0));
            classic.AddCircle((0, 0, 0), (0, 0, 1), 5.0);
            var classicModel = SkpFile.Parse(classic.ToBytes());
            Assert.Single(classicModel.Root.Faces);

            var vff = SkpCreate.NewVffFile();
            Assert.Throws<SkpWriteException>(() => vff.AddCircle((0, 0, 0), (0, 0, 1), -5.0));
            Assert.Throws<SkpWriteException>(() => vff.AddArc((0, 0, 0), (0, 0, 1), -5.0, 0.0, 1.0));
            vff.AddCircle((0, 0, 0), (0, 0, 1), 5.0);
            var vffModel = SkpFile.Parse(vff.ToBytes());
            Assert.Single(vffModel.Root.Faces);
        }

        [Fact]
        public void DimensionWithAScalarOffsetIsNotConstrainedToAnAxis()
        {
            // Constrained to its frame's X axis, the second one would measure 0.
            var spans = new (double, double, double)[] { (10, 0, 0), (0, 10, 0), (3, 4, 0) };

            var classic = SkpCreate.NewFile();
            using (var unit = classic.AddComponentDefinition("Unit"))
            {
                foreach (var end in spans) unit.AddDimension((0, 0, 0), end, 5.0);
            }
            foreach (var end in spans) classic.AddDimension((0, 0, 0), end, -2.0);
            classic.AddDimension((0, 0, 0), (10, 0, 0), (0, 5, 0));

            var vff = SkpCreate.NewVffFile();
            using (var unit = vff.AddComponentDefinition("Unit"))
            {
                foreach (var end in spans) unit.AddDimension((0, 0, 0), end, 5.0);
            }
            foreach (var end in spans) vff.AddDimension((0, 0, 0), end, -2.0);
            vff.AddDimension((0, 0, 0), (10, 0, 0), (0, 5, 0));

            foreach (byte[] data in new[] { classic.ToBytes(), vff.ToBytes() })
            {
                // The reader gives an offset vector only for a dimension constrained to an axis.
                var model = SkpFile.Parse(data);
                var unit = Assert.Single(model.Definitions.Values);
                Assert.Equal(3, unit.Dimensions.Count);
                Assert.All(unit.Dimensions, d => Assert.Null(d.OffsetVector));
                Assert.Equal(new[] { -2.0, -2.0, -2.0, 5.0 }, model.Root.Dimensions.Select(d => d.Offset));
                Assert.All(model.Root.Dimensions.Take(3), d => Assert.Null(d.OffsetVector));
                Assert.NotNull(model.Root.Dimensions[3].OffsetVector);
            }
        }
    }
}
