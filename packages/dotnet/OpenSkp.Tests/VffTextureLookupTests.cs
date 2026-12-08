using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using Xunit;

namespace OpenSkp.Tests
{
    public sealed class VffTextureLookupTests
    {
        private static readonly byte[] ExpectedAlbedoPng =
        {
            137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 4,
            0, 0, 0, 2, 8, 6, 0, 0, 0, 127, 168, 125, 99, 0, 0, 0, 43, 73, 68, 65, 84,
            120, 156, 99, 188, 20, 239, 248, 255, 227, 183, 223, 12, 31, 127, 254, 102,
            208, 144, 22, 100, 96, 186, 251, 242, 51, 3, 23, 59, 11, 131, 178, 24, 47,
            195, 131, 151, 159, 24, 0, 29, 184, 14, 95, 70, 184, 40, 1, 0, 0, 0, 0, 73,
            69, 78, 68, 174, 66, 96, 130,
        };

        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static byte[] BuildSyntheticVff(IEnumerable<(string Name, byte[] Data)> entries)
        {
            using var zipMs = new MemoryStream();
            using (var zip = new ZipArchive(zipMs, ZipArchiveMode.Create, leaveOpen: true))
            {
                var modelEntry = zip.CreateEntry("model.dat", CompressionLevel.NoCompression);
                using (modelEntry.Open()) { }
                foreach (var (name, data) in entries)
                {
                    var e = zip.CreateEntry(name, CompressionLevel.NoCompression);
                    using var s = e.Open();
                    s.Write(data, 0, data.Length);
                }
            }
            byte[] zipBytes = zipMs.ToArray();
            byte[] res = new byte[32 + zipBytes.Length];
            res[0] = 0xFF;
            res[1] = 0xFE;
            res[2] = 0xFF;
            res[3] = 0x0E;
            Buffer.BlockCopy(zipBytes, 0, res, 32, zipBytes.Length);
            return res;
        }

        [Fact]
        public void WriterPbrSharedImageFixtureResolvesColourTextureInsteadOfPbrMaps()
        {
            string path = FixturePath("writer_pbr_shared_image_2025.skp");
            var model = SkpFile.Open(path);
            var byName = model.Materials.ToDictionary(m => m.Name);

            Assert.Equal(ExpectedAlbedoPng, byName["StoneBase"].Texture!.Data);
            Assert.Equal(ExpectedAlbedoPng, byName["StonePolishedPbr"].Texture!.Data);

            var scene = SkpFile.BuildScene(path);
            var sceneTex = new Dictionary<string, byte[]>();
            foreach (var rawMat in scene.GltfMaterials)
            {
                var dict = (IDictionary<string, object>)rawMat;
                var pbr = (IDictionary<string, object>)dict["pbrMetallicRoughness"];
                if (pbr.TryGetValue("baseColorTexture", out object? bctObj) && bctObj is IDictionary<string, object> bct)
                {
                    sceneTex[(string)dict["name"]] = scene.Textures[Convert.ToInt32(bct["index"])].Data;
                }
            }
            Assert.Equal(ExpectedAlbedoPng, sceneTex["StoneBase"]);
            Assert.Equal(ExpectedAlbedoPng, sceneTex["StonePolishedPbr"]);
        }

        [Fact]
        public void MatImagePathBeatsSiblingAndFallbackExcludesPbrMapsAndThumbnails()
        {
            byte[] sameColor = Encoding.UTF8.GetBytes("same_folder_color");
            byte[] sharedColor = Encoding.UTF8.GetBytes("other_folder_color");
            byte[] typoColor = Encoding.UTF8.GetBytes("typo_sibling_color");
            byte[] wrongBytes = Encoding.UTF8.GetBytes("wrong_pbr_or_thumb");

            byte[] sameXml = Encoding.UTF8.GetBytes(@"<?xml version=""1.0"" encoding=""UTF-8""?>
<materialDocument xmlns:mat=""http://sketchup.google.com/schemas/sketchup/1.0/material"">
  <mat:material name=""SameDotSlash"" type=""1"" colorRed=""10"" colorGreen=""20"" colorBlue=""30"" hasTexture=""1"">
    <mat:texture textureFilename=""orig.png"" xScale=""10"" yScale=""10"">
      <mat:images><mat:image id=""1"" path=""./actual.png"" file_name=""actual.png""/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>");

            byte[] otherXml = Encoding.UTF8.GetBytes(@"<?xml version=""1.0"" encoding=""UTF-8""?>
<materialDocument xmlns:mat=""http://sketchup.google.com/schemas/sketchup/1.0/material"">
  <mat:material name=""OtherShared"" type=""1"" colorRed=""40"" colorGreen=""50"" colorBlue=""60"" hasTexture=""1"">
    <mat:texture textureFilename=""shared.png"" xScale=""12"" yScale=""12"">
      <mat:images><mat:image id=""1"" path=""materials/SourceMat/SourceMat.png"" file_name=""SourceMat.png""/></mat:images>
    </mat:texture>
  </mat:material>
</materialDocument>");

            byte[] fallbackXml = Encoding.UTF8.GetBytes(@"<?xml version=""1.0"" encoding=""UTF-8""?>
<materialDocument xmlns:mat=""http://sketchup.google.com/schemas/sketchup/1.0/material"">
  <mat:material name=""FallbackSkipsPbr"" type=""1"" colorRed=""80"" colorGreen=""90"" colorBlue=""100"" hasTexture=""1"">
    <mat:texture textureFilename=""brick_safety.jpg"" xScale=""20"" yScale=""10""/>
    <mat:pbrMR xScale=""20"" yScale=""10"">
      <mat:metallic_texture id=""2"" path=""./01_metallic.png"" file_name=""01_metallic.png""/>
      <mat:roughness_texture id=""3"" path=""./02_roughness.png"" file_name=""02_roughness.png""/>
      <mat:normal_texture id=""4"" path=""./.png"" file_name="".png""/>
      <mat:occlusion_texture id=""5"" path=""./04_occlusion.png"" file_name=""04_occlusion.png""/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>");

            byte[] onlyPbrXml = Encoding.UTF8.GetBytes(@"<?xml version=""1.0"" encoding=""UTF-8""?>
<materialDocument xmlns:mat=""http://sketchup.google.com/schemas/sketchup/1.0/material"">
  <mat:material name=""OnlyPbrAndThumb"" type=""1"" colorRed=""80"" colorGreen=""80"" colorBlue=""80"" hasTexture=""1"">
    <mat:texture textureFilename=""missing.png"" xScale=""8"" yScale=""8""/>
    <mat:pbrMR xScale=""8"" yScale=""8"">
      <mat:normal_texture id=""2"" path=""./normal.png"" file_name=""normal.png""/>
    </mat:pbrMR>
  </mat:material>
</materialDocument>");

            byte[] skpBytes = BuildSyntheticVff(new[]
            {
                ("materials/SameDotSlash/00_wrong.png", wrongBytes),
                ("materials/SameDotSlash/actual.png", sameColor),
                ("materials/SameDotSlash/material.xml", sameXml),
                ("materials/SourceMat/SourceMat.png", sharedColor),
                ("materials/OtherShared/00_wrong.png", wrongBytes),
                ("materials/OtherShared/material.xml", otherXml),
                ("materials/FallbackSkipsPbr/Thumbnail.JPG", wrongBytes),
                ("materials/FallbackSkipsPbr/01_metallic.png", wrongBytes),
                ("materials/FallbackSkipsPbr/02_roughness.png", wrongBytes),
                ("materials/FallbackSkipsPbr/.png", wrongBytes),
                ("materials/FallbackSkipsPbr/04_occlusion.png", wrongBytes),
                ("materials/FallbackSkipsPbr/zz_brick_saftey.jpg", typoColor),
                ("materials/FallbackSkipsPbr/material.xml", fallbackXml),
                ("materials/OnlyPbrAndThumb/thumbnail.png", wrongBytes),
                ("materials/OnlyPbrAndThumb/normal.png", wrongBytes),
                ("materials/OnlyPbrAndThumb/material.xml", onlyPbrXml),
            });

            var model = SkpFile.Parse(skpBytes);
            var byName = model.Materials.ToDictionary(m => m.Name);

            Assert.Equal(sameColor, byName["SameDotSlash"].Texture!.Data);
            Assert.Equal(sharedColor, byName["OtherShared"].Texture!.Data);
            Assert.Equal(typoColor, byName["FallbackSkipsPbr"].Texture!.Data);
            Assert.Null(byName["OnlyPbrAndThumb"].Texture!.Data);
        }
    }
}
