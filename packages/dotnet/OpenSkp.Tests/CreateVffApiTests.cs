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
    }
}
