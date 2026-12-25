using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    /// <summary>Coverage for OpenSkp.SkpEdit.OpenExisting, mirroring
    /// packages/python/tests/test_edit.py's own structure: a synthetic
    /// round-trip (build with Create.cs, reopen, compare structure) and an
    /// end-to-end run against the real-world fixture already used by
    /// LegacyTests.cs.</summary>
    public class EditTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        [Fact]
        public void RejectsNonLegacyOrMissingFile()
        {
            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            File.WriteAllBytes(path, new byte[] { 1, 2, 3, 4, 5, 6, 7, 8 });
            try
            {
                Assert.Throws<SkpWriteException>(() => SkpEdit.OpenExisting(path));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void SimpleFileRoundTripsThroughEdit()
        {
            var original = SkpCreate.NewFile();
            int red = original.AddMaterial("Red", (255, 0, 0, 255));
            int roof = original.AddLayer("Roof", (10, 20, 30));
            original.AddFace(
                new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) },
                material: red, layer: roof);

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                Assert.Empty(result.Warnings);
                Assert.True(result.Builder.MaterialsByName.ContainsKey("Red"));
                Assert.True(result.Builder.LayersByName.ContainsKey("Roof"));

                var reparsed = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Single(reparsed.Root.Faces);
                var face = reparsed.Root.Faces.Values.Single();
                Assert.Equal(4, face.Loops[0].Count);
                Assert.Single(reparsed.Materials);
                Assert.Equal("Red", reparsed.Materials[0].Name);
                Assert.Contains(reparsed.Layers, l => l.Name == "Roof");
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void DefinitionsAndInstancesRoundTripThroughEdit()
        {
            var original = SkpCreate.NewFile();
            ComponentDefinitionBuilder chair;
            using (chair = original.AddComponentDefinition("Chair"))
            {
                chair.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
            }
            original.AddInstance(chair, translation: (100, 0, 0));
            original.AddInstance(chair, translation: (200, 0, 0));

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                Assert.True(result.Definitions.ContainsKey("Chair"));

                var reparsed = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Single(reparsed.Definitions);
                Assert.Equal(2, reparsed.Root.Instances.Count);

                // The returned builder can place MORE instances of an
                // already-replayed definition.
                result.Builder.AddInstance(result.Definitions["Chair"], translation: (300, 0, 0));
                var reparsed2 = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Equal(3, reparsed2.Root.Instances.Count);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void GenuinelyEmptyInstanceNameIsPreservedNotReplaced()
        {
            // Found via cross-language analysis (2026-08-28): AddInstance's
            // own name-defaults-to-definition-name fallback and
            // ReplayInstance's own `IsNullOrEmpty(...) ? null : inst.Name`
            // both silently replaced a genuinely empty instance name with
            // its definition's name - a real difference, not cosmetic (a
            // later rename of the definition would no longer show
            // through). No dedicated regression test for this existed for
            // .NET specifically, unlike Python/TypeScript/Dart/C++.
            var original = SkpCreate.NewFile();
            ComponentDefinitionBuilder box;
            using (box = original.AddComponentDefinition("Box"))
            {
                box.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) });
            }
            original.AddInstance(box, name: "", translation: (0, 0, 0));

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var source = SkpFile.Parse(File.ReadAllBytes(path));
                Assert.Equal("", source.Root.Instances[0].Name);

                var result = SkpEdit.OpenExisting(path);
                var rebuilt = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Equal("", rebuilt.Root.Instances[0].Name);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void GenuinelyEmptyDefinitionNameIsPreservedNotReplaced()
        {
            // Found via cross-language analysis (2026-08-28), same bug
            // class as the empty instance name case above:
            // `IsNullOrEmpty(defn.Name) ? $"Definition{defId}" : defn.Name`
            // silently replaced a genuinely empty definition name with a
            // fabricated one. SketchUp Groups are internally just unnamed
            // component definitions (unlike Components, which SketchUp
            // auto-names), so an empty name is common in real files.
            var original = SkpCreate.NewFile();
            ComponentDefinitionBuilder box;
            using (box = original.AddComponentDefinition(""))
            {
                box.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) });
            }
            original.AddInstance(box, translation: (0, 0, 0));

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var source = SkpFile.Parse(File.ReadAllBytes(path));
                Assert.Equal("", source.Definitions.Values.First().Name);

                var result = SkpEdit.OpenExisting(path);
                var rebuilt = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Equal("", rebuilt.Definitions.Values.First().Name);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void NewMaterialAfterOpenExistingThrows()
        {
            var original = SkpCreate.NewFile();
            original.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) });
            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                // Root-level geometry replay always finalizes the
                // material/layer/definition sections, so a genuinely new
                // one can no longer be registered - matches edit.py's own
                // documented behavior.
                Assert.Throws<SkpWriteException>(() => result.Builder.AddMaterial("New", (1, 2, 3)));
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void HiddenAndMultiMaterialFaceRoundTripsThroughEdit()
        {
            var original = SkpCreate.NewFile();
            int red = original.AddMaterial("Red", (255, 0, 0));
            int blue = original.AddMaterial("Blue", (0, 0, 255));
            original.AddFace(
                new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) },
                material: red, backMaterial: blue, hidden: true);

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                var reparsed = SkpFile.Parse(result.Builder.ToBytes());
                var face = reparsed.Root.Faces.Values.Single();
                Assert.True(face.Hidden);
                Assert.NotNull(face.MaterialId);
                Assert.NotNull(face.BackMaterialId);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void ReplaysNestedAndRootConstructionGuides()
        {
            var original = SkpCreate.NewFile();
            ComponentDefinitionBuilder nested;
            using (nested = original.AddComponentDefinition("GuideOnly"))
            {
                nested.AddConstructionPoint((4, 5, 6));
                nested.AddConstructionLine((0, 0, 2), direction: (0, 1, 0));
                nested.AddConstructionLine((1, 1, 1), point2: (2, 2, 2));
            }
            original.AddInstance(nested);
            original.AddConstructionPoint((7, 8, 9));
            original.AddConstructionLine((0, 0, 0), point2: (10, 0, 0));

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                Assert.Empty(result.Warnings);
                Assert.True(result.Definitions.ContainsKey("GuideOnly"));

                var rebuilt = SkpFile.Parse(result.Builder.ToBytes());
                var rootCp = Assert.Single(rebuilt.Root.ConstructionPoints);
                Assert.Equal((7.0, 8.0, 9.0), rootCp.Position);
                var rootCl = Assert.Single(rebuilt.Root.ConstructionLines);
                Assert.Equal((10.0, 0.0, 0.0), rootCl.End!.Value);

                var group = Assert.Single(rebuilt.Definitions.Values, d => d.Name == "GuideOnly");
                var defCp = Assert.Single(group.ConstructionPoints);
                Assert.Equal((4.0, 5.0, 6.0), defCp.Position);
                Assert.Equal(2, group.ConstructionLines.Count);
                Assert.Null(group.ConstructionLines[0].Start);
                Assert.Null(group.ConstructionLines[0].End);
                Assert.Equal(1.0, group.ConstructionLines[1].Start!.Value.X, 6);
                Assert.Equal(2.0, group.ConstructionLines[1].End!.Value.X, 6);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void SkipsDefinitionsWhoseOnlyGuidesCannotBeReplayed()
        {
            var original = SkpCreate.NewFile();
            ComponentDefinitionBuilder half;
            using (half = original.AddComponentDefinition("Half"))
            {
                half.AddConstructionLine((0, 0, 0), point2: (12345, 0, 0));
            }
            ComponentDefinitionBuilder zero;
            using (zero = original.AddComponentDefinition("Zero"))
            {
                zero.AddConstructionLine((0, 0, 0), point2: (54321, 0, 0));
            }
            original.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0) });
            original.AddInstance(half);
            original.AddInstance(zero);

            byte[] raw = original.ToBytes();
            void PatchF64(double target, double replacement)
            {
                byte[] needle = BitConverter.GetBytes(target);
                byte[] repl = BitConverter.GetBytes(replacement);
                for (int i = 0; i + 8 <= raw.Length; i++)
                {
                    bool match = true;
                    for (int j = 0; j < 8; j++)
                    {
                        if (raw[i + j] != needle[j]) { match = false; break; }
                    }
                    if (match)
                    {
                        Buffer.BlockCopy(repl, 0, raw, i, 8);
                        return;
                    }
                }
                throw new InvalidOperationException($"f64 {target} not found");
            }
            PatchF64(12345.0, 1e30);
            PatchF64(54321.0, 0.0);

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            File.WriteAllBytes(path, raw);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                Assert.False(result.Definitions.ContainsKey("Half"));
                Assert.False(result.Definitions.ContainsKey("Zero"));
                Assert.Contains(result.Warnings, w => w.Contains("definition 'Half': skipped"));
                Assert.Contains(result.Warnings, w => w.Contains("definition 'Zero': skipped"));

                var rebuilt = SkpFile.Parse(result.Builder.ToBytes());
                Assert.Single(rebuilt.Root.Faces);
                Assert.Empty(rebuilt.Definitions);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void ReplaysGuideHiddenFlagAndLayer()
        {
            var original = SkpCreate.NewFile();
            int guides = original.AddLayer("Guides");
            ComponentDefinitionBuilder nested;
            using (nested = original.AddComponentDefinition("NestedGuides"))
            {
                nested.AddConstructionPoint((2, 3, 4), layer: guides, hidden: true);
                nested.AddConstructionLine((0, 0, 0), point2: (5, 0, 0), layer: guides, hidden: false);
            }
            original.AddInstance(nested);
            original.AddConstructionPoint((1, 2, 3), hidden: true);
            original.AddConstructionLine((0, 0, 0), point2: (12, 0, 0), layer: guides, hidden: true);

            string path = Path.Combine(Path.GetTempPath(), Guid.NewGuid() + ".skp");
            original.Save(path);
            try
            {
                var result = SkpEdit.OpenExisting(path);
                Assert.Empty(result.Warnings);
                var rebuilt = SkpFile.Parse(result.Builder.ToBytes());

                Assert.True(rebuilt.Root.ConstructionPoints[0].Hidden);
                Assert.Equal("", rebuilt.Root.ConstructionPoints[0].Layer);
                Assert.True(rebuilt.Root.ConstructionLines[0].Hidden);
                Assert.Equal("Guides", rebuilt.Root.ConstructionLines[0].Layer);

                var defn = Assert.Single(rebuilt.Definitions.Values, d => d.Name == "NestedGuides");
                Assert.Equal("Guides", defn.ConstructionPoints[0].Layer);
                Assert.True(defn.ConstructionPoints[0].Hidden);
                Assert.Equal("Guides", defn.ConstructionLines[0].Layer);
                Assert.False(defn.ConstructionLines[0].Hidden);
            }
            finally
            {
                File.Delete(path);
            }
        }

        [Fact]
        public void RealWorldFixtureOpensAndReplaysCleanly()
        {
            var result = SkpEdit.OpenExisting(FixturePath("capilla_quiroz_v17.skp"));

            // Every material/layer the source had is reachable without a
            // separate lookup.
            Assert.Equal(16, result.Builder.MaterialsByName.Count);
            Assert.True(result.Builder.LayersByName.ContainsKey("Layer0"));
            Assert.True(result.Definitions.ContainsKey("puerta"));
            Assert.True(result.Definitions.ContainsKey("grada"));

            var bytes = result.Builder.ToBytes();
            var reparsed = SkpFile.Parse(bytes);

            Assert.Equal(2, reparsed.Definitions.Count);
            Assert.Equal(3, reparsed.Root.Instances.Count); // 2x grada, 1x puerta
            Assert.Equal(16, reparsed.Materials.Count);

            var puerta = reparsed.Definitions.Values.Single(d => d.Name == "puerta");
            Assert.Equal(24, puerta.Faces.Count);

            var grada = reparsed.Definitions.Values.Single(d => d.Name == "grada");
            Assert.Equal(11, grada.Faces.Count);
        }

        [Fact]
        public void PreservesTextureFilenamesIncludingEmptyAndNeverEmbedsTempFolder()
        {
            string tempDir = Path.GetTempPath().TrimEnd('\\', '/');
            byte[] asciiNeedle = System.Text.Encoding.UTF8.GetBytes(tempDir);
            byte[] utf16Needle = System.Text.Encoding.Unicode.GetBytes(tempDir);

            static bool ContainsSubsequence(byte[] haystack, byte[] needle)
            {
                if (needle.Length == 0 || haystack.Length < needle.Length) return false;
                for (int i = 0; i <= haystack.Length - needle.Length; i++)
                {
                    bool match = true;
                    for (int j = 0; j < needle.Length; j++)
                    {
                        if (haystack[i + j] != needle[j]) { match = false; break; }
                    }
                    if (match) return true;
                }
                return false;
            }

            byte[] pngBytes = new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 1, 2, 3, 4 };
            var square = new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) };
            string pngPath = Path.Combine(Path.GetTempPath(), "openskp_667_" + Guid.NewGuid() + ".png");
            string srcPath = Path.Combine(Path.GetTempPath(), "openskp_667_src_" + Guid.NewGuid() + ".skp");
            File.WriteAllBytes(pngPath, pngBytes);
            try
            {
                var defBuilder = SkpCreate.NewFile();
                int defMat = defBuilder.AddTextureMaterial("DefaultMat", pngPath);
                defBuilder.AddFace(square, material: defMat);
                var defModel = SkpFile.Parse(defBuilder.ToBytes());
                Assert.Equal(Path.GetFileName(pngPath), defModel.Materials[0].Texture!.Filename);

                var srcBuilder = SkpCreate.NewFile();
                int m1 = srcBuilder.AddTextureMaterial("Concrete", pngPath, filename: "Polished Concrete Old.jpg");
                int m2 = srcBuilder.AddTextureMaterial("Nameless", pngPath, filename: "");
                srcBuilder.AddImage(pngPath, 20.0, 10.0, filename: "Poster.png");
                srcBuilder.AddFace(square, material: m1);
                srcBuilder.AddFace(new (double, double, double)[] { (200, 0, 0), (300, 0, 0), (300, 100, 0), (200, 100, 0) }, material: m2);
                srcBuilder.Save(srcPath);

                var orig = SkpFile.Parse(File.ReadAllBytes(srcPath));
                Assert.Equal("Poster.png", orig.Materials.Single(m => m.Name == "__openskp_image_2").Texture!.Filename);
                Assert.Equal("Nameless.png", orig.Materials.Single(m => m.Name == "Nameless").Texture!.Filename);

                var edited = SkpEdit.OpenExisting(srcPath);
                byte[] savedBytes = edited.Builder.ToBytes();
                Assert.False(ContainsSubsequence(savedBytes, asciiNeedle));
                Assert.False(ContainsSubsequence(savedBytes, utf16Needle));

                var rebuilt = SkpFile.Parse(savedBytes);
                Assert.Equal(
                    orig.Materials.ToDictionary(m => m.Name, m => m.Texture!.Filename),
                    rebuilt.Materials.ToDictionary(m => m.Name, m => m.Texture!.Filename));

                var capOrig = SkpFile.Open(FixturePath("capilla_quiroz_v17.skp"));
                var capEdited = SkpEdit.OpenExisting(FixturePath("capilla_quiroz_v17.skp"));
                byte[] capBytes = capEdited.Builder.ToBytes();
                Assert.False(ContainsSubsequence(capBytes, asciiNeedle));
                Assert.False(ContainsSubsequence(capBytes, utf16Needle));
                var capRebuilt = SkpFile.Parse(capBytes);
                Assert.Equal(
                    capOrig.Materials.Where(m => m.Texture != null).ToDictionary(m => m.Name, m => m.Texture!.Filename),
                    capRebuilt.Materials.Where(m => m.Texture != null).ToDictionary(m => m.Name, m => m.Texture!.Filename));
            }
            finally
            {
                if (File.Exists(pngPath)) File.Delete(pngPath);
                if (File.Exists(srcPath)) File.Delete(srcPath);
            }
        }

        [Fact]
        public void OpenExistingPreservesOpenedFileDefaults()
        {
            // 1. Real classic v17 fixture preserves its own face colours, Layer0 colour,
            // camera, geo-location, fonts, and style instead of OpenSKP's blank defaults.
            string capPath = FixturePath("capilla_quiroz_v17.skp");
            byte[] capRaw = File.ReadAllBytes(capPath);
            var capOrig = SkpFile.Parse(capRaw);
            var capOrigDef = BlankDocumentBuilder.ExtractClassicDefaults(capRaw, capOrig);

            var capEdited = SkpEdit.OpenExisting(capPath);
            byte[] capOut = capEdited.Builder.ToBytes();
            var capRebuilt = SkpFile.Parse(capOut);
            var capRebuiltDef = BlankDocumentBuilder.ExtractClassicDefaults(capOut, capRebuilt);

            Assert.Equal(capOrig.FaceFrontColor, capRebuilt.FaceFrontColor);
            Assert.Equal(capOrig.FaceBackColor, capRebuilt.FaceBackColor);
            Assert.Equal(capOrigDef.Layer0Color, capRebuiltDef.Layer0Color);
            Assert.Equal(capOrigDef.City, capRebuiltDef.City);
            Assert.Equal(capOrigDef.Country, capRebuiltDef.Country);
            Assert.Equal(capOrigDef.Latitude, capRebuiltDef.Latitude, 6);
            Assert.Equal(capOrigDef.Longitude, capRebuiltDef.Longitude, 6);
            Assert.Equal(capOrigDef.SavedStyleName, capRebuiltDef.SavedStyleName);
            Assert.Equal(capOrigDef.DimFontName, capRebuiltDef.DimFontName);
            Assert.Equal(capOrigDef.TextFontName, capRebuiltDef.TextFontName);
            Assert.Equal(capOrigDef.CameraEye.X, capRebuiltDef.CameraEye.X, 6);
            Assert.Equal(capOrigDef.CameraEye.Y, capRebuiltDef.CameraEye.Y, 6);
            Assert.Equal(capOrigDef.CameraEye.Z, capRebuiltDef.CameraEye.Z, 6);
            Assert.Equal(capOrigDef.CameraPerspective, capRebuiltDef.CameraPerspective);

            // 2. Synthetic classic file with custom non-OpenSKP defaults keeps them on reopen.
            var custom = new ClassicDefaults
            {
                City = "Zurich",
                Country = "Switzerland",
                Latitude = 47.3769,
                Longitude = 8.5417,
                TzOffset = 1.0,
                ShadowTime = 1700000000u,
                CameraEye = (42.0, -84.0, 63.0),
                CameraTarget = (1.0, 2.0, 3.0),
                CameraPerspective = false,
                CameraOrthoHeight = 88.0,
                Layer0Color = (33, 66, 99, 255),
                DimFontName = "Courier New",
                DimFontPointSize = 14u,
                TextFontName = "Georgia",
                TextFontPointSize = 11u,
                SavedStyleName = "Custom Blueprint",
                SavedStyleDescription = "Preserved across OpenExisting.",
                WorkingStyleName = "Custom Blueprint",
                WorkingStyleDescription = "Preserved across OpenExisting.",
            };
            custom.SavedStyleItems[2002] = BlankDocumentBuilder.PackAbgr(210, 220, 230, 255);
            custom.WorkingStyleItems[2002] = BlankDocumentBuilder.PackAbgr(210, 220, 230, 255);
            custom.SavedStyleItems[2003] = BlankDocumentBuilder.PackAbgr(40, 50, 60, 255);
            custom.WorkingStyleItems[2003] = BlankDocumentBuilder.PackAbgr(40, 50, 60, 255);

            var customBuilder = new SkpBuilder(BlankDocumentBuilder.BuildBlankV17(custom));
            customBuilder.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
            string tmpPath = Path.Combine(Path.GetTempPath(), "openskp_edit_defaults_" + Guid.NewGuid() + ".skp");
            File.WriteAllBytes(tmpPath, customBuilder.ToBytes());
            try
            {
                var reopened = SkpEdit.OpenExisting(tmpPath);
                byte[] outBytes = reopened.Builder.ToBytes();
                var outModel = SkpFile.Parse(outBytes);
                var outDef = BlankDocumentBuilder.ExtractClassicDefaults(outBytes, outModel);

                Assert.Equal((210, 220, 230), outModel.FaceFrontColor);
                Assert.Equal((40, 50, 60), outModel.FaceBackColor);
                Assert.Equal((byte)33, outDef.Layer0Color.R);
                Assert.Equal((byte)66, outDef.Layer0Color.G);
                Assert.Equal((byte)99, outDef.Layer0Color.B);
                Assert.Equal("Zurich", outDef.City);
                Assert.Equal("Switzerland", outDef.Country);
                Assert.Equal(47.3769, outDef.Latitude, 6);
                Assert.Equal(8.5417, outDef.Longitude, 6);
                Assert.Equal(1.0, outDef.TzOffset, 6);
                Assert.Equal(1700000000u, outDef.ShadowTime);
                Assert.Equal("Courier New", outDef.DimFontName);
                Assert.Equal(14u, outDef.DimFontPointSize);
                Assert.Equal("Georgia", outDef.TextFontName);
                Assert.Equal(11u, outDef.TextFontPointSize);
                Assert.Equal("Custom Blueprint", outDef.SavedStyleName);
                Assert.Equal("Preserved across OpenExisting.", outDef.SavedStyleDescription);
                Assert.False(outDef.CameraPerspective);
                Assert.Equal(88.0, outDef.CameraOrthoHeight, 6);
                Assert.Equal((42.0, -84.0, 63.0), outDef.CameraEye);
            }
            finally
            {
                if (File.Exists(tmpPath)) File.Delete(tmpPath);
            }
        }

        [Fact]
        public void PreservesPre2020DerivedUnitsOldVersionsDisplayShadowsGeoReferenceAndTiffTextures()
        {
            // 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
            var capOut = SkpEdit.OpenExisting(FixturePath("capilla_quiroz_v17.skp")).Builder.ToBytes();
            var capModel = SkpFile.Parse(capOut);
            var capDef = BlankDocumentBuilder.ExtractClassicDefaults(capOut, capModel);
            Assert.Equal(4, capDef.LengthUnit);
            Assert.Equal(4, capDef.AreaUnit);
            Assert.Equal(4, capDef.VolumeUnit);
            Assert.Equal(2, capDef.AreaPrecision);
            Assert.Equal(2, capDef.VolumePrecision);
            Assert.True(capDef.DisplayShadows);

            // 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and CRenderingOptions.
            var v3Out = SkpEdit.OpenExisting(FixturePath("legacy_v3_synthetic.skp")).Builder.ToBytes();
            var v3Model = SkpFile.Parse(v3Out);
            var v3Def = BlankDocumentBuilder.ExtractClassicDefaults(v3Out, v3Model);
            Assert.Equal(100.0, v3Def.CameraEye.X, 6);
            Assert.Equal(-100.0, v3Def.CameraEye.Y, 6);
            Assert.Equal(100.0, v3Def.CameraEye.Z, 6);
            Assert.False(v3Def.CameraPerspective);
            Assert.Equal("Style", v3Def.SavedStyleName);
            Assert.Equal("", v3Def.SavedStyleDescription);
            Assert.Equal("Boulder (CO)", v3Def.City);
            Assert.Equal("USA", v3Def.Country);
            Assert.Equal(1782048600u, v3Def.ShadowTime);
            Assert.Equal(4.0, v3Def.SavedStyleItems[1009], 6);
            Assert.Equal(5.0, v3Def.SavedStyleItems[1011], 6);
            Assert.Equal(1, v3Def.LengthFormat);
            Assert.Equal(4, v3Def.LengthPrecision);
            Assert.Equal(2, v3Def.AreaPrecision);
            Assert.Equal(2, v3Def.VolumePrecision);

            // 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
            foreach (string fname in new[] { "color_by_tag_v4.skp", "color_by_tag_v6.skp" })
            {
                var oldOut = SkpEdit.OpenExisting(FixturePath(fname)).Builder.ToBytes();
                var oldModel = SkpFile.Parse(oldOut);
                var oldDef = BlankDocumentBuilder.ExtractClassicDefaults(oldOut, oldModel);
                Assert.True(oldModel.ColorByTag);
                Assert.Equal("Style", oldDef.SavedStyleName);
                Assert.Equal("", oldDef.SavedStyleDescription);
                Assert.Equal(1, oldDef.LengthFormat);
                Assert.Equal(4, oldDef.LengthPrecision);
                Assert.Equal(2, oldDef.AreaPrecision);
                Assert.Equal(2, oldDef.VolumePrecision);
                Assert.Equal(1.5, oldDef.TransitionTime, 6);
                Assert.True(oldDef.LoopSlideshow);
                Assert.Equal(1.0, oldDef.SlideTime, 6);
                Assert.Equal(4.0, oldDef.SavedStyleItems[1009], 6);
                Assert.Equal(5.0, oldDef.SavedStyleItems[1011], 6);
            }

            // 2c, 3 & 4. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32),
            // non-style CRenderingOptions, and GeoReference dictionary.
            double savedFront = BlankDocumentBuilder.PackAbgr(212, 188, 140, 255);
            double workFront = BlankDocumentBuilder.PackAbgr(195, 175, 130, 255);
            double savedBg = BlankDocumentBuilder.PackAbgr(235, 240, 245, 255);
            var su8Defaults = new ClassicDefaults
            {
                SavedStyleName = "SU8 Architectural",
                SavedStyleDescription = "SketchUp 8 style with kind=5 colours.",
                WorkingStyleName = "SU8 Working",
                WorkingStyleDescription = "Modified SU8 working style.",
                DisplayShadows = true,
                DisplayFog = true,
                FogColor = (180, 190, 200, 255),
                FogUseBkColor = false,
                FogStartDist = 25.0,
                FogEndDist = 250.0,
                InactiveFade = 0.4,
                InstanceFade = 0.6,
                InactiveHidden = true,
                DisplayDims = false,
                ShowViewName = false,
            };
            su8Defaults.SavedStyleItems[1002] = 1.0;
            su8Defaults.SavedStyleItems[2001] = 2.0;
            su8Defaults.SavedStyleItems[2002] = savedFront;
            su8Defaults.SavedStyleItems[4000] = savedBg;
            su8Defaults.WorkingStyleItems[1002] = 1.0;
            su8Defaults.WorkingStyleItems[2001] = 2.0;
            su8Defaults.WorkingStyleItems[2002] = workFront;
            su8Defaults.WorkingStyleItems[4000] = savedBg;
            su8Defaults.GeoReferenceEntries.Add(("Latitude", 0x06, 37.7749));
            su8Defaults.GeoReferenceEntries.Add(("LocationSource", 0x0A, "Google Earth"));
            su8Defaults.GeoReferenceEntries.Add(("Longitude", 0x06, -122.4194));
            su8Defaults.GeoReferenceEntries.Add(("UsesGeoReferencing", 0x07, true));

            var su8Builder = new SkpBuilder(BlankDocumentBuilder.BuildBlankV17(su8Defaults));
            su8Builder.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) });
            byte[] rawSu8 = su8Builder.ToBytes();
            byte[] marker = { 0xFF, 0xFE, 0xFF, 0x00, 0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF };
            int[] colorPids = { 1014, 2002, 2003, 4000, 4001, 4003, 7000, 7001, 7002, 7003, 7004, 7005 };
            int sPos = 0, patched = 0;
            while (sPos + marker.Length <= rawSu8.Length)
            {
                int idx = -1;
                for (int i = sPos; i + marker.Length <= rawSu8.Length; i++)
                {
                    bool ok = true;
                    for (int j = 0; j < marker.Length; j++)
                    {
                        if (rawSu8[i + j] != marker[j]) { ok = false; break; }
                    }
                    if (ok) { idx = i; break; }
                }
                if (idx < 0) break;
                rawSu8[idx + 4] = 1; // fmt_ver = 1 (SketchUp 8)
                int p = idx + 8;
                for (int s = 0; s < 2; s++) p += 4 + rawSu8[p + 3] * 2;
                uint cnt = BitConverter.ToUInt32(rawSu8, p);
                p += 4;
                for (uint k = 0; k < cnt; k++)
                {
                    int pid = BitConverter.ToInt32(rawSu8, p);
                    uint valid = BitConverter.ToUInt32(rawSu8, p + 4);
                    p += 8;
                    if (valid == 0) continue;
                    uint kind = BitConverter.ToUInt32(rawSu8, p);
                    if (colorPids.Contains(pid) && kind == 4)
                    {
                        BitConverter.GetBytes(5u).CopyTo(rawSu8, p);
                    }
                    else if ((pid == 1002 || pid == 2001) && kind == 4)
                    {
                        BitConverter.GetBytes(3u).CopyTo(rawSu8, p);
                    }
                    p += 4 + (kind == 1 ? 1 : kind == 7 ? 8 : 4);
                }
                patched++;
                sPos = p;
            }
            Assert.Equal(2, patched);

            string su8Tmp = Path.Combine(Path.GetTempPath(), "openskp_su8_" + Guid.NewGuid() + ".skp");
            string leTif = Path.Combine(Path.GetTempPath(), "openskp_le_" + Guid.NewGuid() + ".tif");
            string beTif = Path.Combine(Path.GetTempPath(), "openskp_be_" + Guid.NewGuid() + ".tif");
            File.WriteAllBytes(su8Tmp, rawSu8);
            File.WriteAllBytes(leTif, new byte[] { 0x49, 0x49, 0x2A, 0x00, 8, 0, 0, 0, 0, 0, 0, 0 });
            File.WriteAllBytes(beTif, new byte[] { 0x4D, 0x4D, 0x00, 0x2A, 0, 0, 0, 8, 0, 0, 0, 0 });
            try
            {
                byte[] su8ReOut = SkpEdit.OpenExisting(su8Tmp).Builder.ToBytes();
                var su8Model = SkpFile.Parse(su8ReOut);
                var su8Def = BlankDocumentBuilder.ExtractClassicDefaults(su8ReOut, su8Model);
                Assert.Equal("SU8 Architectural", su8Def.SavedStyleName);
                Assert.Equal("SU8 Working", su8Def.WorkingStyleName);
                Assert.Equal(savedFront, su8Def.SavedStyleItems[2002]);
                Assert.Equal(workFront, su8Def.WorkingStyleItems[2002]);
                Assert.Equal(savedBg, su8Def.SavedStyleItems[4000]);
                Assert.Equal((195, 175, 130), su8Model.FaceFrontColor);
                Assert.True(su8Def.DisplayShadows);
                Assert.True(su8Def.DisplayFog);
                Assert.Equal(((byte)180, (byte)190, (byte)200, (byte)255), su8Def.FogColor);
                Assert.False(su8Def.FogUseBkColor);
                Assert.Equal(25.0, su8Def.FogStartDist, 6);
                Assert.Equal(250.0, su8Def.FogEndDist, 6);
                Assert.Equal(0.4, su8Def.InactiveFade, 6);
                Assert.Equal(0.6, su8Def.InstanceFade, 6);
                Assert.True(su8Def.InactiveHidden);
                Assert.False(su8Def.DisplayDims);
                Assert.False(su8Def.ShowViewName);
                var geoDict = su8Def.GeoReferenceEntries.ToDictionary(e => e.Key, e => e.Value);
                Assert.Equal(true, geoDict["UsesGeoReferencing"]);
                Assert.Equal("Google Earth", geoDict["LocationSource"]);
                Assert.Equal(37.7749, (double)geoDict["Latitude"], 6);

                // 5. TIFF texture carry-through on texture_tiff_2017.skp + LE/BE TIFF AddTextureMaterial.
                string tifFixture = FixturePath("texture_tiff_2017.skp");
                var tifOrig = SkpFile.Parse(File.ReadAllBytes(tifFixture));
                var tifRebuilt = SkpFile.Parse(SkpEdit.OpenExisting(tifFixture).Builder.ToBytes());
                Assert.Single(tifRebuilt.Materials);
                Assert.Equal("Tex_TIF", tifRebuilt.Materials[0].Name);
                Assert.Equal("C:/tx/tex.tif", tifRebuilt.Materials[0].Texture!.Filename);
                Assert.Equal(tifOrig.Materials[0].Texture!.Data, tifRebuilt.Materials[0].Texture!.Data);
                Assert.Equal(100.0, tifRebuilt.Materials[0].Texture!.Width, 6);
                Assert.Equal(100.0, tifRebuilt.Materials[0].Texture!.Height, 6);

                var tb = SkpCreate.NewFile();
                int mLe = tb.AddTextureMaterial("TiffLE", leTif, filename: "");
                int mBe = tb.AddTextureMaterial("TiffBE", beTif, filename: "custom_be.tiff");
                tb.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) }, material: mLe);
                tb.AddFace(new (double, double, double)[] { (20, 0, 0), (30, 0, 0), (30, 10, 0) }, material: mBe);
                var tbParsed = SkpFile.Parse(tb.ToBytes());
                var leTex = tbParsed.Materials.Single(m => m.Name == "TiffLE").Texture!;
                var beTex = tbParsed.Materials.Single(m => m.Name == "TiffBE").Texture!;
                Assert.Equal("TiffLE.tif", leTex.Filename);
                Assert.Equal(new byte[] { 0x49, 0x49, 0x2A, 0x00 }, leTex.Data!.Take(4).ToArray());
                Assert.Equal("custom_be.tiff", beTex.Filename);
                Assert.Equal(new byte[] { 0x4D, 0x4D, 0x00, 0x2A }, beTex.Data!.Take(4).ToArray());
            }
            finally
            {
                if (File.Exists(su8Tmp)) File.Delete(su8Tmp);
                if (File.Exists(leTif)) File.Delete(leTif);
                if (File.Exists(beTif)) File.Delete(beTif);
            }
        }

        [Fact]
        public void PreservesAllAttributeDictionariesTypedValuesAndOwnersAcrossOpenExisting()
        {
            static AttributeDict MakeAll13Dict(string dictName, string prefix) =>
                new AttributeDict(dictName, new[]
                {
                    new KeyValuePair<string, object>($"{prefix}_null", AttrNull.Instance),
                    new KeyValuePair<string, object>($"{prefix}_byte", new AttrByte(214)),
                    new KeyValuePair<string, object>($"{prefix}_short", new AttrShort(-12345)),
                    new KeyValuePair<string, object>($"{prefix}_int32", new AttrInt32(-987654)),
                    new KeyValuePair<string, object>($"{prefix}_float", new AttrFloat(3.25)),
                    new KeyValuePair<string, object>($"{prefix}_double_whole", new AttrDouble(25.0)),
                    new KeyValuePair<string, object>($"{prefix}_bool_t", new AttrBool(true)),
                    new KeyValuePair<string, object>($"{prefix}_bool_f", new AttrBool(false)),
                    new KeyValuePair<string, object>($"{prefix}_color", new AttrColor(17, 68, 136, 204)),
                    new KeyValuePair<string, object>($"{prefix}_time", new AttrTimestamp(1735689600u)),
                    new KeyValuePair<string, object>($"{prefix}_str", new AttrString("  alpha\tbeta  ")),
                    new KeyValuePair<string, object>($"{prefix}_empty_str", new AttrString("")),
                    new KeyValuePair<string, object>($"{prefix}_len", new AttrLength(42.5)),
                    new KeyValuePair<string, object>($"{prefix}_pt", new AttrPoint3d(1.5, -2.5, 3.75)),
                    new KeyValuePair<string, object>($"{prefix}_vec", new AttrVector3d(0.0, 1.0, -1.0)),
                    new KeyValuePair<string, object>($"{prefix}_arr", new AttrArray(new object[]
                    {
                        AttrNull.Instance,
                        new AttrByte(9),
                        new AttrShort(-7),
                        new AttrInt32(99),
                        new AttrFloat(0.5),
                        new AttrDouble(25.0),
                        new AttrBool(true),
                        new AttrColor(1, 2, 3, 4),
                        new AttrTimestamp(4000000000u),
                        new AttrString("nested"),
                        new AttrLength(12.0),
                        new AttrPoint3d(4.0, 5.0, 6.0),
                        new AttrVector3d(7.0, 8.0, 9.0),
                        new AttrArray(new object[] { new AttrString("inner"), new AttrInt32(7) }),
                        new AttrArray(Array.Empty<object>()),
                    })),
                });

            static void AssertDictListEqual(IReadOnlyList<AttributeDict> expected, IReadOnlyList<AttributeDict> actual)
            {
                Assert.Equal(expected.Count, actual.Count);
                for (int i = 0; i < expected.Count; i++)
                {
                    Assert.Equal(expected[i].DictName, actual[i].DictName);
                    var expEntries = expected[i].GetEntries().ToList();
                    var actEntries = actual[i].GetEntries().ToList();
                    Assert.Equal(expEntries.Count, actEntries.Count);
                    for (int j = 0; j < expEntries.Count; j++)
                    {
                        Assert.Equal(expEntries[j].Key, actEntries[j].Key);
                        Assert.Equal(expEntries[j].Value, actEntries[j].Value);
                    }
                }
            }

            var modelDicts = new[]
            {
                MakeAll13Dict("MadeUpStudio_ModelConfig", "mdl"),
                new AttributeDict("MadeUpStudio_SecondBag", new[]
                {
                    new KeyValuePair<string, object>("label", new AttrString("model-second")),
                    new KeyValuePair<string, object>("revision", new AttrInt32(7)),
                }),
                new AttributeDict("", new[]
                {
                    new KeyValuePair<string, object>("blank_dict_key", new AttrString("kept")),
                }),
                new AttributeDict("EmptyBag", Array.Empty<KeyValuePair<string, object>>()),
            };
            var layer0Dicts = new[]
            {
                new AttributeDict("MadeUpStudio_Layer0Meta", new[]
                {
                    new KeyValuePair<string, object>("origin_tag", new AttrBool(true)),
                    new KeyValuePair<string, object>("weight", new AttrLength(1.25)),
                }),
            };

            var defaults = new ClassicDefaults
            {
                ModelAttributeDicts = modelDicts.ToList(),
                Layer0AttributeDicts = layer0Dicts.ToList(),
            };
            var src = new SkpBuilder(BlankDocumentBuilder.BuildBlankV17(defaults));

            var matSolidDicts = new[] { MakeAll13Dict("MadeUpStudio_MatSolid", "ms") };
            var matTexDicts = new[]
            {
                new AttributeDict("MadeUpStudio_MatTex", new[]
                {
                    new KeyValuePair<string, object>("roughness", new AttrFloat(0.375)),
                    new KeyValuePair<string, object>("tint", new AttrColor(12, 34, 56, 255)),
                }),
            };
            string pngTmp = Path.Combine(Path.GetTempPath(), "openskp_attr_tex_" + Guid.NewGuid() + ".png");
            string srcTmp = Path.Combine(Path.GetTempPath(), "openskp_attr_src_" + Guid.NewGuid() + ".skp");
            File.WriteAllBytes(pngTmp, Convert.FromBase64String(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="));
            try
            {
                int mSolid = src.AddMaterial("PaintedCedar", (180, 90, 40, 255), attributeDicts: matSolidDicts);
                int mTex = src.AddTextureMaterial("TexturedSlate", pngTmp, appliedHeight: 12.0, appliedWidth: 24.0, filename: "slate.png", attributeDicts: matTexDicts);
                var customLayerDicts = new[] { MakeAll13Dict("MadeUpStudio_LayerCustom", "ly") };
                int lCustom = src.AddLayer("SyntheticFraming", (40, 120, 200), attributeDicts: customLayerDicts);

                var defDicts = new[] { MakeAll13Dict("MadeUpStudio_DefSpec", "df") };
                var defFaceDicts = new[]
                {
                    new AttributeDict("MadeUpStudio_DefFace", new[]
                    {
                        new KeyValuePair<string, object>("panel_index", new AttrShort(12)),
                        new KeyValuePair<string, object>("panel_span", new AttrLength(18.0)),
                    }),
                };
                ComponentDefinitionBuilder panelDef;
                using (panelDef = src.AddComponentDefinition("SyntheticPanel", attributeDicts: defDicts))
                {
                    panelDef.AddFace(
                        new (double, double, double)[] { (0, 0, 0), (18, 0, 0), (18, 12, 0), (0, 12, 0) },
                        material: mSolid,
                        attributeDicts: defFaceDicts);
                }

                var grpDicts = new[] { MakeAll13Dict("MadeUpStudio_GroupPlacement", "gp") };
                using (var grp = src.AddGroup("SyntheticCrate", translation: (40, 0, 0), layer: lCustom, attributeDicts: grpDicts))
                {
                    grp.AddFace(new (double, double, double)[] { (0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0) }, material: mTex);
                }

                var instDicts = new[] { MakeAll13Dict("MadeUpStudio_InstPlacement", "in") };
                src.AddInstance(panelDef, name: "PanelNorth", translation: (0, 30, 0), layer: lCustom, attributeDicts: instDicts);

                var rootFaceDicts = new[] { MakeAll13Dict("MadeUpStudio_RootFace", "rf") };
                src.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (24, 0, 0), (24, 24, 0), (0, 24, 0) },
                    material: mTex,
                    backMaterial: mSolid,
                    attributeDicts: rootFaceDicts);

                File.WriteAllBytes(srcTmp, src.ToBytes());

                var reopened = SkpEdit.OpenExisting(srcTmp);
                byte[] copyBytes = reopened.Builder.ToBytes();
                var copyModel = SkpFile.Parse(copyBytes);

                // 1. Model attribute dictionaries (all 13 typed-value kinds + "" name + 0-key EmptyBag).
                AssertDictListEqual(modelDicts, copyModel.TypedAttributeDictionaries);

                // 2. Layers: Layer0 not duplicated, and both Layer0 and custom layer keep their dictionaries.
                Assert.Equal(1, copyModel.Layers.Count(l => l.Name == "Layer0"));
                var copyLayer0 = copyModel.Layers.Single(l => l.Name == "Layer0");
                AssertDictListEqual(layer0Dicts, copyLayer0.TypedAttributeDictionaries);
                var copyCustomLayer = copyModel.Layers.Single(l => l.Name == "SyntheticFraming");
                AssertDictListEqual(customLayerDicts, copyCustomLayer.TypedAttributeDictionaries);

                // 3. Materials (solid and textured).
                var copySolid = copyModel.Materials.Single(m => m.Name == "PaintedCedar");
                AssertDictListEqual(matSolidDicts, copySolid.TypedAttributeDictionaries);
                var copyTex = copyModel.Materials.Single(m => m.Name == "TexturedSlate");
                AssertDictListEqual(matTexDicts, copyTex.TypedAttributeDictionaries);

                // 4. Component definition and its inner face.
                var copyPanelDef = copyModel.Definitions.Values.Single(d => d.Name == "SyntheticPanel");
                Assert.False(copyPanelDef.IsGroup);
                AssertDictListEqual(defDicts, copyPanelDef.TypedAttributeDictionaries);
                var copyDefFace = Assert.Single(copyPanelDef.Faces.Values);
                AssertDictListEqual(defFaceDicts, copyDefFace.TypedAttributeDictionaries);

                // 5. Group definition + CGroup placement vs CComponentInstance placement.
                var copyCrateInst = copyModel.Root.Instances.Single(i => i.Name == "SyntheticCrate");
                Assert.True(copyCrateInst.IsGroup);
                Assert.True(copyModel.Definitions[copyCrateInst.RefIdx!.Value].IsGroup);
                AssertDictListEqual(grpDicts, copyCrateInst.TypedAttributeDictionaries);

                var copyPanelInst = copyModel.Root.Instances.Single(i => i.Name == "PanelNorth");
                Assert.False(copyPanelInst.IsGroup);
                AssertDictListEqual(instDicts, copyPanelInst.TypedAttributeDictionaries);

                // 6. Root textured face keeps both UV mapping and all 13 typed attribute values.
                var copyRootFace = Assert.Single(copyModel.Root.Faces.Values);
                AssertDictListEqual(rootFaceDicts, copyRootFace.TypedAttributeDictionaries);
            }
            finally
            {
                if (File.Exists(pngTmp)) File.Delete(pngTmp);
                if (File.Exists(srcTmp)) File.Delete(srcTmp);
            }
        }
    }
}
