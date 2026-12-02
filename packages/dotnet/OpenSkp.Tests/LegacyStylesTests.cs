using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class LegacyStylesTests
    {
        private static string Fixture(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static Style? Displayed(SkpModel model) =>
            model.Styles.FirstOrDefault(s => s.WorkingCopy);

        [Fact]
        public void ReadsMaterialTransparencyOfAClassicFile()
        {
            foreach (var year in new[] { "2017", "2020" })
            {
                foreach (var on in new[] { false, true })
                {
                    string name = $"style_transparency_{(on ? "on" : "off")}_{year}.skp";
                    var model = SkpFile.Open(Fixture(name));

                    Assert.Equal(2, model.Styles.Count);
                    Assert.Equal("[Simple Style]", model.Styles[0].Name);
                    Assert.True(model.Styles[0].Active);
                    Assert.False(model.Styles[0].WorkingCopy);
                    Assert.False(model.Styles[0].Modified);
                    Assert.False(model.Styles[1].Active);
                    Assert.True(model.Styles[1].WorkingCopy);

                    var style = Displayed(model);
                    Assert.NotNull(style);
                    Assert.True(style!.Items.ContainsKey(2005));
                    Assert.Equal(1, style.Items[2005].Type);
                    Assert.Equal(on ? "1" : "0", style.Items[2005].Value);
                }
            }
        }

        [Fact]
        public void SpellsOptionValuesLikeAStyleXml()
        {
            var model = SkpFile.Open(Fixture("style_transparency_on_2020.skp"));
            Assert.NotEmpty(model.Styles);
            var style = model.Styles[0];
            Assert.Equal("[Default face colors. Blue sky and gray background color.]", style.Description);
            Assert.Equal((255, 255, 255), style.FrontColor);
            Assert.Equal((162, 183, 198), style.BackColor);
            Assert.Equal(4, style.Items[1007].Type);
            Assert.Equal("2", style.Items[1007].Value);
            Assert.Equal("-3754078", style.Items[2003].Value);
            Assert.Equal(7, style.Items[2008].Type);
            Assert.Equal("0.65", style.Items[2008].Value);
            Assert.False(style.Items.ContainsKey(5001));
        }

        [Fact]
        public void AgreesWithTheCurrentFormat()
        {
            foreach (var on in new[] { false, true })
            {
                string name = on ? "style_transparency_on_2021.skp" : "style_transparency_off_2021.skp";
                var model = SkpFile.Open(Fixture(name));
                var style = Displayed(model);
                Assert.NotNull(style);
                Assert.Equal(1, style!.Items[2005].Type);
                Assert.Equal(on ? "1" : "0", style.Items[2005].Value);
            }
        }

        [Fact]
        public void FindsAStyleStoredInAScene()
        {
            var model = SkpFile.Open(Fixture("gondola_v20.skp"));
            Assert.Equal(2, model.Styles.Count);
            Assert.Equal("[Architectural Design Style]", model.Styles[0].Name);
            Assert.True(model.Styles[0].Active);
            Assert.True(model.Styles[1].WorkingCopy);
            Assert.Equal("1", model.Styles[1].Items[2005].Value);
        }

        [Fact]
        public void ReadsStylesOfOlderVersions()
        {
            foreach (var name in new[]
            {
                "nesting_v6.skp",
                "nesting_2013.skp",
                "capilla_quiroz_v17.skp",
                "zero_material_custom_layer_v18.skp",
                "legacy_v2019_synthetic.skp",
            })
            {
                var model = SkpFile.Open(Fixture(name));
                Assert.Equal(2, model.Styles.Count);
                Assert.True(model.Styles[0].Active);
                Assert.True(model.Styles[1].WorkingCopy);
                Assert.True(model.Styles[1].Items.ContainsKey(2005));
            }
        }

        [Fact]
        public void IgnoresStyleLikeBytesOutsideAStyleObject()
        {
            var data = File.ReadAllBytes(Fixture("style_transparency_off_2017.skp")).ToList();
            byte[] emptyString = { 0xFF, 0xFE, 0xFF, 0x00 };
            var fake = Enumerable.Repeat((byte)0x41, 16).ToList();
            for (int i = 0; i < 3; i++)
            {
                fake.AddRange(emptyString);
                if (i == 0) fake.AddRange(new byte[] { 3, 0, 0, 0 });
            }
            fake.AddRange(new byte[] { 8, 0, 0, 0 });
            for (byte id = 0; id < 8; id++)
            {
                fake.AddRange(new byte[] { id, 0x10, 0, 0, 0, 0, 0, 0 });
            }
            data.AddRange(fake);

            var model = SkpFile.Parse(data.ToArray());
            Assert.Equal(2, model.Styles.Count);
            Assert.True(model.Styles[1].WorkingCopy);
            Assert.Equal("0", model.Styles[1].Items[2005].Value);
        }

        [Fact]
        public void ScansATailOfOversizedStringHeadersQuickly()
        {
            var orig = File.ReadAllBytes(Fixture("style_transparency_off_2017.skp"));
            byte[] header =
            {
                0x80, 0x00, 0x00, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41,
                0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0xFF,
                0xFE, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x10, 0x00,
            };
            var combined = new byte[orig.Length + header.Length * 40000];
            Buffer.BlockCopy(orig, 0, combined, 0, orig.Length);
            for (int i = 0; i < 40000; i++)
            {
                Buffer.BlockCopy(header, 0, combined, orig.Length + i * header.Length, header.Length);
            }

            var model = SkpFile.Parse(combined);
            Assert.Equal(2, model.Styles.Count);
        }

        [Fact]
        public void LeavesStylesEmptyWithoutAny()
        {
            var model = SkpFile.Open(Fixture("legacy_v5_synthetic.skp"));
            Assert.Empty(model.Styles);
        }
    }
}
