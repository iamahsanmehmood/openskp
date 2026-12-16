using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class LegacyDefBackrefTests
    {
        private static string FixturePath(string name) =>
            Path.Combine(AppContext.BaseDirectory, "fixtures", name);

        private static byte[] RewriteBackrefAsBigRef(byte[] raw, bool highBit = false)
        {
            byte[] needle = new byte[6];
            Array.Copy(BitConverter.GetBytes((ushort)12), 0, needle, 0, 2);
            Array.Copy(BitConverter.GetBytes(105u), 0, needle, 2, 4);

            var hits = new List<int>();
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
                if (match) hits.Add(i);
            }
            Assert.Single(hits);
            int pos = hits[0];

            var patched = new byte[raw.Length + 4];
            Array.Copy(raw, 0, patched, 0, pos);
            Array.Copy(BitConverter.GetBytes((ushort)0x7FFF), 0, patched, pos, 2);
            uint big = highBit ? (0x80000000u | 12u) : 12u;
            Array.Copy(BitConverter.GetBytes(big), 0, patched, pos + 2, 4);
            Array.Copy(raw, pos + 2, patched, pos + 6, raw.Length - (pos + 2));
            return patched;
        }

        [Fact]
        public void TopLevelDefinitionU16BackrefParsesAllRootEntities()
        {
            var model = SkpFile.Parse(File.ReadAllBytes(FixturePath("legacy_v7_def_backref.skp")));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(
                new[] { "A", "B" },
                model.Definitions.Values.Select(d => d.Name).OrderBy(n => n).ToArray());
            foreach (var def in model.Definitions.Values)
            {
                Assert.Single(def.Faces);
                Assert.Equal(4, def.Edges.Count);
            }
            var defA = model.Definitions.Values.Single(d => d.Name == "A");
            var defB = model.Definitions.Values.Single(d => d.Name == "B");
            Assert.Single(defA.Instances);
            Assert.Empty(defB.Instances);
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(100, model.Root.Instances.Count);
        }

        [Fact]
        public void TopLevelDefinitionBigU32BackrefParsesAllRootEntities()
        {
            byte[] raw = File.ReadAllBytes(FixturePath("legacy_v7_def_backref.skp"));
            var model = SkpFile.Parse(RewriteBackrefAsBigRef(raw, highBit: false));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(
                new[] { "A", "B" },
                model.Definitions.Values.Select(d => d.Name).OrderBy(n => n).ToArray());
            foreach (var def in model.Definitions.Values)
            {
                Assert.Single(def.Faces);
                Assert.Equal(4, def.Edges.Count);
            }
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(100, model.Root.Instances.Count);
        }

        [Fact]
        public void TopLevelDefinitionBigClassRefNotAcceptedAsObjectBackref()
        {
            byte[] raw = File.ReadAllBytes(FixturePath("legacy_v7_def_backref.skp"));
            Assert.Throws<SkpParseException>(() =>
                SkpFile.Parse(RewriteBackrefAsBigRef(raw, highBit: true)));
        }

        [Fact]
        public void OverstatedDefinitionCountR12StillParsesAllRootEntities()
        {
            var model = SkpFile.Parse(File.ReadAllBytes(FixturePath("legacy_v7_def_overcount_r12.skp")));

            Assert.Equal(0, model.UnreadRootEntities);
            Assert.Equal(
                new[] { "A", "B" },
                model.Definitions.Values.Select(d => d.Name).OrderBy(n => n).ToArray());
            foreach (var def in model.Definitions.Values)
            {
                Assert.Single(def.Faces);
                Assert.Equal(4, def.Edges.Count);
            }
            Assert.Single(model.Root.Faces);
            Assert.Equal(4, model.Root.Edges.Count);
            Assert.Equal(12, model.Root.Instances.Count);
        }
    }
}
