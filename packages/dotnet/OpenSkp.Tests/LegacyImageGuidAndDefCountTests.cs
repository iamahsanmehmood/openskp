using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class LegacyImageGuidAndDefCountTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static byte[] PatchDefCount(byte[] raw, uint delta = 1)
        {
            byte[] needle = Encoding.ASCII.GetBytes("CComponentDefinition");
            int idx = -1;
            for (int i = 0; i <= raw.Length - needle.Length; i++)
            {
                bool match = true;
                for (int j = 0; j < needle.Length; j++)
                {
                    if (raw[i + j] != needle[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match)
                {
                    idx = i;
                    break;
                }
            }
            Assert.True(idx >= 10);
            int declPos = idx - 6;
            Assert.Equal(0xFF, raw[declPos]);
            Assert.Equal(0xFF, raw[declPos + 1]);
            int cntPos = declPos - 4;
            var patched = (byte[])raw.Clone();
            uint oldCnt = BitConverter.ToUInt32(patched, cntPos);
            byte[] next = BitConverter.GetBytes(oldCnt + delta);
            Array.Copy(next, 0, patched, cntPos, 4);
            return patched;
        }

        [Fact]
        public void LegacyV8ImageWithoutGuidParsesAllTrailingRootEntities()
        {
            var model = SkpFile.Parse(File.ReadAllBytes(FixturePath("legacy_v8_image.skp")));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(2, model.Definitions.Count);
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(2, model.Root.Instances.Count);
            var box = model.Definitions.Values.Single(d => d.Name == "BoxA");
            Assert.Single(box.Faces);
            Assert.Equal(4, box.Edges.Count);
        }

        [Fact]
        public void LegacyV4ImageWithoutPathOrGuidParsesAllRootEntities()
        {
            var model = SkpFile.Parse(File.ReadAllBytes(FixturePath("legacy_v4_image.skp")));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(2, model.Definitions.Count);
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(2, model.Root.Instances.Count);
        }

        [Fact]
        public void DefinitionCountOneTooHighStopsBeforeRootEntityCount()
        {
            var b = SkpCreate.NewFile();
            var defs = new List<ComponentDefinitionBuilder>();
            foreach (string name in new[] { "DefA", "DefB", "DefC" })
            {
                using (var comp = b.AddComponentDefinition(name))
                {
                    comp.AddFace(new[] { (0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 0.0), (0.0, 5.0, 0.0) });
                    defs.Add(comp);
                }
            }
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) });
            for (int i = 0; i < defs.Count; i++)
            {
                b.AddInstance(defs[i], translation: (i * 20.0, 0.0, 0.0));
            }

            var model = SkpFile.Parse(PatchDefCount(b.ToBytes(), 1));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(
                new[] { "DefA", "DefB", "DefC" },
                model.Definitions.Values.Select(d => d.Name).OrderBy(n => n).ToArray());
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(3, model.Root.Instances.Count);
        }

        [Fact]
        public void LegacyV8ImageCombinedWithOverstatedDefinitionCountParsesCleanly()
        {
            byte[] raw = File.ReadAllBytes(FixturePath("legacy_v8_image.skp"));
            var model = SkpFile.Parse(PatchDefCount(raw, 1));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(2, model.Definitions.Count);
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(2, model.Root.Instances.Count);
        }
    }
}
