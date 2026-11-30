using System;
using System.IO;
using System.Linq;
using Xunit;

namespace OpenSkp.Tests
{
    public class TextLeadersTests
    {
        private static string FixturePath(string name)
        {
            string dir = AppContext.BaseDirectory;
            for (int i = 0; i < 6 && dir != null; i++)
            {
                string candidate = Path.Combine(dir, "fixtures", name);
                if (File.Exists(candidate)) return candidate;
                dir = Directory.GetParent(dir)?.FullName!;
            }
            throw new FileNotFoundException($"Fixture not found: {name}");
        }

        [Theory]
        [InlineData("sdk_text_leaders_2017.skp", false)]
        [InlineData("sdk_text_leaders_2021.skp", true)]
        public void SdkTextLeaderFixturesMatchSketchUpApi(string fixtureName, bool isVff)
        {
            var model = SkpFile.Open(FixturePath(fixtureName));
            Assert.Equal(
                new[] { "Free pushpin", "Free view", "Vertex pushpin", "Vertex view", "Hidden leader", "Screen note" },
                model.Root.Texts.Select(t => t.Text).ToArray());

            var byText = model.Root.Texts.ToDictionary(t => t.Text);

            var fp = byText["Free pushpin"];
            Assert.Equal((100.0, 50.0, 20.0), fp.Point);
            Assert.Equal((130.0, 60.0, 45.0), fp.Leader);
            Assert.Equal((130.0, 60.0, 45.0), fp.LabelPoint);
            Assert.Equal(2, fp.LeaderType);
            Assert.Equal(3, fp.ArrowType);

            var fv = byText["Free view"];
            Assert.Equal((30.0, -10.0, 5.0), fv.Point);
            Assert.Equal((25.0, 18.0, 0.0), fv.Leader);
            Assert.Equal((25.0, 18.0, 0.0), fv.LabelPoint);
            Assert.Equal(1, fv.LeaderType);
            Assert.Equal(1, fv.ArrowType);

            var vp = byText["Vertex pushpin"];
            Assert.Equal((20.0, 30.0, 0.0), vp.Point);
            Assert.Equal((-12.0, 15.0, 22.0), vp.Leader);
            Assert.Equal((-12.0, 15.0, 22.0), vp.LabelPoint);
            Assert.Equal(2, vp.LeaderType);
            Assert.Equal(4, vp.ArrowType);

            var vv = byText["Vertex view"];
            Assert.Equal((20.0, 0.0, 0.0), vv.Point);
            Assert.Equal((16.0, -9.0, 0.0), vv.Leader);
            Assert.Equal((16.0, -9.0, 0.0), vv.LabelPoint);
            Assert.Equal(1, vv.LeaderType);
            Assert.Equal(2, vv.ArrowType);

            var hid = byText["Hidden leader"];
            Assert.Equal((40.0, 15.0, 8.0), hid.Point);
            Assert.Equal((10.0, 20.0, 30.0), hid.Leader);
            Assert.Equal((10.0, 20.0, 30.0), hid.LabelPoint);
            Assert.Equal(0, hid.LeaderType);
            Assert.Equal(3, hid.ArrowType);

            var scr = byText["Screen note"];
            if (isVff)
                Assert.Null(scr.Point);
            else
                Assert.Equal((0.0, 0.0, 0.0), scr.Point);
            Assert.Equal((0.0, 0.0, 0.0), scr.Leader);
            Assert.Equal((0.0, 0.0, 0.0), scr.LabelPoint);
            Assert.Equal((0.25, 0.75), scr.ScreenPosition);
            Assert.Equal(0, scr.LeaderType);
            Assert.Equal(0, scr.ArrowType);
        }

        [Fact]
        public void WriterAndOpenExistingStoreLeaderVectorDirectly()
        {
            var builder = SkpCreate.NewFile();
            ComponentDefinitionBuilder sub;
            using (sub = builder.AddComponentDefinition("Sub"))
            {
                sub.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) });
                sub.AddText("comp_pin", (5.0, 6.0, 7.0), (-3.0, 4.0, 9.0));
            }
            builder.AddInstance(sub, translation: (50.0, 0.0, 0.0));
            builder.AddFace(new[] { (0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0) });
            builder.AddText("pin", (100.0, 50.0, 20.0), (130.0, 60.0, 45.0));
            builder.AddText("view", (30.0, -10.0, 5.0), (25.0, 18.0, 0.0), new TextOptions { LeaderType = 1, ArrowType = 1 });
            builder.AddText("hidden_disp", (40.0, 15.0, 8.0), (10.0, 20.0, 30.0), new TextOptions { DisplayLeader = false });
            builder.AddText("screen", (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), new TextOptions { ScreenPosition = (0.25, 0.75) });

            byte[] raw = builder.ToBytes();
            var model = SkpFile.Parse(raw);
            var byText = model.Root.Texts.ToDictionary(t => t.Text);

            Assert.Equal((100.0, 50.0, 20.0), byText["pin"].Point);
            Assert.Equal((130.0, 60.0, 45.0), byText["pin"].Leader);
            Assert.Equal((130.0, 60.0, 45.0), byText["pin"].LabelPoint);
            Assert.Equal((25.0, 18.0, 0.0), byText["view"].Leader);
            Assert.Equal(1, byText["view"].LeaderType);
            Assert.Equal((10.0, 20.0, 30.0), byText["hidden_disp"].Leader);
            Assert.False(byText["hidden_disp"].DisplayLeader);
            Assert.Equal((0.25, 0.75), byText["screen"].ScreenPosition);

            var subDef = model.Definitions.Values.Single(d => d.Name == "Sub");
            var compTxt = Assert.Single(subDef.Texts);
            Assert.Equal((5.0, 6.0, 7.0), compTxt.Point);
            Assert.Equal((-3.0, 4.0, 9.0), compTxt.Leader);

            string tmp = Path.Combine(Path.GetTempPath(), $"openskp_leader_{Guid.NewGuid():N}.skp");
            try
            {
                File.WriteAllBytes(tmp, raw);
                var edited = SkpEdit.OpenExisting(tmp);
                edited.Builder.AddText("after_edit", (100.0, 50.0, 20.0), (130.0, 60.0, 45.0));
                var editedModel = SkpFile.Parse(edited.Builder.ToBytes());
                var t = Assert.Single(editedModel.Root.Texts);
                Assert.Equal("after_edit", t.Text);
                Assert.Equal((100.0, 50.0, 20.0), t.Point);
                Assert.Equal((130.0, 60.0, 45.0), t.Leader);
                Assert.DoesNotContain("AddText", Codegen.ToCSharpCode(editedModel));
            }
            finally
            {
                if (File.Exists(tmp)) File.Delete(tmp);
            }
        }
    }
}
