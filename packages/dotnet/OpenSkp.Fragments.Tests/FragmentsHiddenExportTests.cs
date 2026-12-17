using System;
using System.Collections.Generic;
using System.IO;
using Xunit;
using OpenSkp;

namespace OpenSkp.Fragments.Tests
{
    public class FragmentsHiddenExportTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static List<string> CollectNames(InstancedNode node)
        {
            var names = new List<string> { node.Name };
            foreach (var child in node.Children)
            {
                names.AddRange(CollectNames(child));
            }
            return names;
        }

        [Theory]
        [InlineData("instanced_hidden_vff.skp")]
        [InlineData("instanced_hidden_classic.skp")]
        public void FragmentsOmitsHiddenNodesByDefaultAndRestoresWithIncludeHidden(string fixture)
        {
            byte[] bytes = File.ReadAllBytes(FixturePath(fixture));
            var scene = SkpFile.BuildInstancedScene(bytes);

            var fragVis = FragmentsExport.FromFragments(FragmentsExport.ToFragments(scene, raw: true));
            var fragAll = FragmentsExport.FromFragments(FragmentsExport.ToFragments(scene, raw: true, includeHidden: true));

            var visNames = CollectNames(fragVis.SceneHierarchy);
            var allNames = CollectNames(fragAll.SceneHierarchy);

            Assert.Contains("VisibleComp", visNames);
            Assert.Contains("NestedVisible", visNames);
            Assert.DoesNotContain("HiddenComp", visNames);
            Assert.DoesNotContain("HiddenGroup", visNames);
            Assert.DoesNotContain("NestedHidden", visNames);
            Assert.DoesNotContain("NestedHiddenGroup", visNames);

            Assert.Contains("HiddenComp", allNames);
            Assert.Contains("HiddenGroup", allNames);
            Assert.Contains("NestedHidden", allNames);
            Assert.Contains("NestedHiddenGroup", allNames);
        }

        [Fact]
        public void FragmentsOmitsHiddenOnlyShellsAndMaterials()
        {
            var b = SkpCreate.NewVffFile();
            int visMat = b.AddMaterial("VisColor", (40, 180, 60));
            int hidMat = b.AddMaterial("HidColor", (220, 40, 40));

            var visDef = b.AddComponentDefinition("VisBox");
            visDef.AddFace(
                new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                material: visMat,
                backMaterial: visMat);
            visDef.Close();

            var hidDef = b.AddComponentDefinition("HidBox");
            hidDef.AddFace(
                new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                material: hidMat,
                backMaterial: hidMat);
            hidDef.Close();

            b.AddInstance(visDef, name: "VisInst");
            b.AddInstance(hidDef, name: "HidInst", translation: (30, 0, 0), hidden: true);

            var scene = SkpFile.BuildInstancedScene(b.ToBytes());
            var fragVis = FragmentsExport.FromFragments(FragmentsExport.ToFragments(scene, raw: true));
            var fragAll = FragmentsExport.FromFragments(FragmentsExport.ToFragments(scene, raw: true, includeHidden: true));

            Assert.Single(fragVis.MeshResources);
            Assert.Single(fragVis.GltfMaterials);
            Assert.Equal(2, fragAll.MeshResources.Count);
            Assert.Equal(2, fragAll.GltfMaterials.Count);
        }

        [Fact]
        public void FarLooseEdgesWithoutHiddenIsByteForByteIdentical()
        {
            byte[] bytes = File.ReadAllBytes(FixturePath("far_loose_edges_2017.skp"));
            var scene = SkpFile.BuildInstancedScene(bytes);

            var fragDefault = FragmentsExport.ToFragments(scene, raw: true);
            var fragInclude = FragmentsExport.ToFragments(scene, raw: true, includeHidden: true);

            Assert.Equal(fragInclude, fragDefault);
        }
    }
}
