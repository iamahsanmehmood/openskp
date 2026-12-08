using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class LegacyDimensionGeometryTests
    {
        private static readonly (double X, double Y, double Z) KA = (1, 2, 3);
        private static readonly (double X, double Y, double Z) KB = (4, 6, 3);
        private static readonly (double X, double Y, double Z) KC = (11, 12, 13);
        private static readonly (double X, double Y, double Z) KD = (14, 16, 13);

        private static readonly byte[] VertexClass =
        {
            0xFF, 0xFF, 0, 0, 7, 0, (byte)'C', (byte)'V', (byte)'e', (byte)'r', (byte)'t', (byte)'e', (byte)'x'
        };

        private static byte[] U32(uint n) => BitConverter.GetBytes(n);

        private static byte[] Concat(params byte[][] parts)
        {
            int len = 0;
            foreach (var p in parts) len += p.Length;
            var res = new byte[len];
            int pos = 0;
            foreach (var p in parts)
            {
                Buffer.BlockCopy(p, 0, res, pos, p.Length);
                pos += p.Length;
            }
            return res;
        }

        private static byte[] F64s(params double[] vals)
        {
            var res = new byte[vals.Length * 8];
            for (int i = 0; i < vals.Length; i++)
                Buffer.BlockCopy(BitConverter.GetBytes(vals[i]), 0, res, i * 8, 8);
            return res;
        }

        private static byte[] Ref(uint slot, bool large = false) =>
            large
                ? Concat(new byte[] { 0xFF, 0x7F }, U32(slot))
                : new byte[] { (byte)(slot & 0xFF), (byte)((slot >> 8) & 0xFF) };

        private static byte[] PointBytes((double X, double Y, double Z) p) =>
            F64s(p.X, p.Y, p.Z);

        private static byte[] Connection((double X, double Y, double Z) p) =>
            Concat(U32(1), U32(4), PointBytes(p));

        private static int Locate(List<byte> bytes, byte[] needle)
        {
            for (int i = 0; i + needle.Length <= bytes.Count; i++)
            {
                bool match = true;
                for (int j = 0; j < needle.Length; j++)
                {
                    if (bytes[i + j] != needle[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match) return i;
            }
            throw new InvalidOperationException("dimension test record not found");
        }

        private static List<byte> Fixture()
        {
            var builder = SkpCreate.NewFile();
            builder.AddDimension(KA, KB, -2.0);
            builder.AddDimension(KC, KD, 3.0);
            builder.AddConstructionPoint((101, 102, 103));
            return builder.ToBytes().ToList();
        }

        private static uint FontSlot(List<byte> bytes)
        {
            int at = Locate(bytes, Connection(KC)) - 7;
            return (uint)(bytes[at] | (bytes[at + 1] << 8));
        }

        private static byte[] Vertex((double X, double Y, double Z) p, byte[] tag) =>
            Concat(tag, new byte[] { 0, 0, 0 }, PointBytes(p));

        private static void Attach(List<byte> bytes, (double X, double Y, double Z) original, byte[] obj)
        {
            int at = Locate(bytes, Connection(original));
            bytes[at] = 2;
            for (int i = at + 8; i < at + 32; i++) bytes[i] = 0;
            bytes.RemoveRange(at + 32, 2);
            bytes.InsertRange(at + 32, obj);
        }

        private static void ExpectPoint((double X, double Y, double Z)? actual, (double X, double Y, double Z) expected)
        {
            Assert.True(actual.HasValue);
            Assert.Equal(expected.X, actual!.Value.X, 9);
            Assert.Equal(expected.Y, actual.Value.Y, 9);
            Assert.Equal(expected.Z, actual.Value.Z, 9);
        }

        private static void ExpectTail(SkpModel model)
        {
            var cp = Assert.Single(model.Root.ConstructionPoints);
            Assert.Equal((101.0, 102.0, 103.0), cp.Position);
        }

        [Fact]
        public void FreeEndpointsAndFrameSurviveParsing()
        {
            var model = SkpFile.Parse(Fixture().ToArray());
            Assert.Equal(2, model.Root.Dimensions.Count);
            var first = model.Root.Dimensions[0];
            ExpectPoint(first.A, KA);
            ExpectPoint(first.B, KB);
            Assert.Equal(-2.0, first.Offset);
            ExpectPoint(first.PlaneX, (1, 0, 0));
            ExpectPoint(first.Normal, (0, 0, 1));
            Assert.Null(first.OffsetVector);
            ExpectPoint(model.Root.Dimensions[1].A, KC);
            ExpectPoint(model.Root.Dimensions[1].B, KD);
            ExpectTail(model);
        }

        [Theory]
        [InlineData(false)]
        [InlineData(true)]
        public void InlineVerticesAndLaterBackrefsKeepArchiveAligned(bool large)
        {
            var bytes = Fixture();
            uint font = FontSlot(bytes);
            Attach(bytes, KD, Ref(font + 3, large));
            Attach(bytes, KC, Ref(font + 2, large));
            Attach(bytes, KB, Vertex(KB, Ref((large ? 0x80000000u : 0x8000u) | (font + 1), large)));
            Attach(bytes, KA, Vertex(KA, VertexClass));
            var model = SkpFile.Parse(bytes.ToArray());
            Assert.Equal(2, model.Root.Dimensions.Count);
            foreach (var dim in model.Root.Dimensions)
            {
                ExpectPoint(dim.A, KA);
                ExpectPoint(dim.B, KB);
            }
            ExpectTail(model);
        }

        [Fact]
        public void ForwardVertexReferencesResolveAfterArchiveWalk()
        {
            var bytes = Fixture();
            uint font = FontSlot(bytes);
            Attach(bytes, KC, Vertex(KC, Ref(0x8000u | (font + 1))));
            Attach(bytes, KB, Vertex(KB, VertexClass));
            Attach(bytes, KA, Ref(font + 4, true));
            var model = SkpFile.Parse(bytes.ToArray());
            Assert.Equal(2, model.Root.Dimensions.Count);
            ExpectPoint(model.Root.Dimensions[0].A, KC);
            ExpectPoint(model.Root.Dimensions[0].B, KB);
            ExpectPoint(model.Root.Dimensions[1].A, KC);
            ExpectTail(model);
        }

        [Theory]
        [InlineData(1u, false)]
        [InlineData(1u, true)]
        [InlineData(2u, false)]
        [InlineData(2u, true)]
        [InlineData(3u, false)]
        [InlineData(3u, true)]
        public void PlaneAxesPreserveSignedOffsetWithReversedEndpoints(uint axis, bool reversed)
        {
            var builder = SkpCreate.NewFile();
            var p1 = reversed ? KB : KA;
            var p2 = reversed ? KA : KB;
            builder.AddDimension(p1, p2, -2.0);
            var bytes = builder.ToBytes().ToList();
            int at = Locate(bytes, Connection(p2)) + 32 + 2 + 10;
            var frame = Concat(F64s(0, -1, 0, 1, 0, 0), U32(axis));
            for (int i = 0; i < frame.Length; i++) bytes[at + i] = frame[i];
            var model = SkpFile.Parse(bytes.ToArray());
            var dim = Assert.Single(model.Root.Dimensions);
            ExpectPoint(dim.Normal, (0, -1, 0));
            ExpectPoint(dim.PlaneX, (1, 0, 0));
            if (axis == 1) ExpectPoint(dim.OffsetVector, (0, 0, -2));
            else if (axis == 2) ExpectPoint(dim.OffsetVector, (2, 0, 0));
            else Assert.Null(dim.OffsetVector);
        }

        [Fact]
        public void NestedPathsAreConsumedWithoutPublishingLocalCoordinates()
        {
            var bytes = Fixture();
            int at = Locate(bytes, Connection(KA)) + 32 + 2 + 2;
            bytes[at] = 1;
            bytes.InsertRange(at + 4, Ref(1234, true));
            var model = SkpFile.Parse(bytes.ToArray());
            Assert.Equal(2, model.Root.Dimensions.Count);
            Assert.Null(model.Root.Dimensions[0].A);
            ExpectPoint(model.Root.Dimensions[0].B, KB);
            ExpectPoint(model.Root.Dimensions[1].A, KC);
            ExpectTail(model);
        }

        [Fact]
        public void VectorOffsetsSurviveRootAndNestedRoundTrips()
        {
            var samples = new ((double X, double Y, double Z) A, (double X, double Y, double Z) B, (double X, double Y, double Z) Offset, (double X, double Y, double Z) Expected)[]
            {
                ((1, 2, 3), (11, 2, 3), (0, 0, 4), (0, 0, 4)),
                ((11, 2, 3), (1, 2, 3), (0, 0, -4), (0, 0, -4)),
                ((1, 2, 3), (1, 2, 13), (-4, 0, 0), (-4, 0, 0)),
                ((1, 2, 3), (4, 6, 8), (-4, 3, 0), (-4, 3, 0)),
                ((1, 2, 3), (11, 2, 3), (7, -4, 0), (0, -4, 0)),
                ((1, 2, 3), (1, 2, 13), (0, 0, 0), (0, 0, 0)),
                ((1, 2, 3), (11, 2, 3), (7, 0, 0), (0, 0, 0)),
                ((1, 2, 3), (4, 6, 8), (3, 4, 5), (0, 0, 0)),
                ((1, 2, 3), (11, 2, 3), (0, 0, 1e-12), (0, 0, 1e-12)),
            };
            var builder = SkpCreate.NewFile();
            ComponentDefinitionBuilder defn;
            using (defn = builder.AddComponentDefinition("Dimensions"))
            {
                foreach (var s in samples) defn.AddDimension(s.A, s.B, s.Offset);
            }
            builder.AddInstance(defn);
            foreach (var s in samples) builder.AddDimension(s.A, s.B, s.Offset);

            var model = SkpFile.Parse(builder.ToBytes());
            Assert.Equal(samples.Length, model.Root.Dimensions.Count);
            var defDims = Assert.Single(model.Definitions.Values).Dimensions;
            Assert.Equal(samples.Length, defDims.Count);
            foreach (var dims in new[] { model.Root.Dimensions, defDims })
            {
                for (int i = 0; i < samples.Length; i++)
                {
                    ExpectPoint(dims[i].A, samples[i].A);
                    ExpectPoint(dims[i].B, samples[i].B);
                    ExpectPoint(dims[i].OffsetVector, samples[i].Expected);
                }
            }
        }

        [Fact]
        public void InvalidVectorDimensionDoesNotCorruptFollowingRecords()
        {
            var builder = SkpCreate.NewFile();
            Assert.Throws<SkpWriteException>(() => builder.AddDimension(KA, KA));
            Assert.Throws<SkpWriteException>(() => builder.AddDimension((double.NaN, 0, 0), KB, (0, 0, 1)));
            builder.AddLayer("AfterRejected");
            ComponentDefinitionBuilder defn;
            using (defn = builder.AddComponentDefinition("Dimensions"))
            {
                foreach (double bad in new[] { double.PositiveInfinity, double.NaN })
                {
                    Assert.Throws<SkpWriteException>(() => defn.AddDimension(KA, KB, (bad, 0, 0)));
                    Assert.Throws<SkpWriteException>(() => builder.AddDimension((bad, 0, 0), KB, (0, 0, 1)));
                }
                Assert.Throws<SkpWriteException>(() => defn.AddDimension(KA, KA, (0, 0, 1)));
                defn.AddDimension(KA, KB, (0, 0, 2));
            }
            builder.AddInstance(defn);
            foreach (double bad in new[] { double.PositiveInfinity, double.NaN })
            {
                Assert.Throws<SkpWriteException>(() => builder.AddDimension((bad, 0, 0), KB, (0, 0, 1)));
            }
            builder.AddDimension(KA, KB, (0, 0, 3));

            var model = SkpFile.Parse(builder.ToBytes());
            Assert.Contains(model.Layers, l => l.Name == "AfterRejected");
            ExpectPoint(Assert.Single(model.Root.Dimensions).OffsetVector, (0, 0, 3));
            ExpectPoint(Assert.Single(Assert.Single(model.Definitions.Values).Dimensions).OffsetVector, (0, 0, 2));
        }

        private static void PatchAttached(
            List<byte> bytes,
            double markerX,
            uint connKind,
            (double X, double Y, double Z) parms,
            byte[] targetRef,
            params byte[][] pathRefs)
        {
            var needle = Concat(Connection((markerX, 0, 0)), new byte[] { 0, 0, 0, 0 }, U32(0), U32(0));
            int at = Locate(bytes, needle);
            var parts = new List<byte[]>
            {
                U32(connKind),
                U32(4),
                PointBytes(parms),
                targetRef,
                new byte[] { 0, 0 },
                U32((uint)pathRefs.Length),
            };
            parts.AddRange(pathRefs);
            parts.Add(U32(0));
            var repl = Concat(parts.ToArray());
            bytes.RemoveRange(at, needle.Length);
            bytes.InsertRange(at, repl);
        }

        [Fact]
        public void ComponentAttachedDimensionPathsResolveInOwnerSpace()
        {
            var b = SkpCreate.NewFile();
            ComponentDefinitionBuilder dLeft, dRight, dInner, dOuter, dMir;
            using (dLeft = b.AddComponentDefinition("LeftPost"))
            {
                dLeft.AddPolyline(new[] { (1.0, 2.0, 3.0), (11.0, 22.0, 33.0) });
            }
            using (dRight = b.AddComponentDefinition("RightPost"))
            {
                dRight.AddPolyline(new[] { (2.0, 4.0, 6.0), (7.0, 9.0, 11.0) });
            }
            using (dInner = b.AddComponentDefinition("InnerBlock"))
            {
                dInner.AddPolyline(new[] { (1.0, 1.0, 1.0), (5.0, 7.0, 9.0) });
            }
            using (dOuter = b.AddComponentDefinition("OuterFrame"))
            {
                dOuter.AddPolyline(new[] { (0.0, 0.0, 0.0), (20.0, 0.0, 0.0) });
                dOuter.AddInstance(
                    dInner,
                    name: "inner_inst",
                    translation: (10.0, 20.0, 5.0),
                    matrix3x3: new[] { 2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0 });
                dOuter.AddDimension((1001, 0, 0), (1002, 0, 0), 5.0, text: "outer_to_inner");
                dOuter.AddDimension((1003, 0, 0), (1004, 0, 0), 5.0, text: "outer_own_to_inner");
            }
            using (dMir = b.AddComponentDefinition("MirrorPlate"))
            {
                dMir.AddFace(new[] { (1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (11.0, 12.0, 3.0), (1.0, 12.0, 3.0) });
                dMir.AddConstructionPoint((4.0, 5.0, 6.0));
                dMir.AddConstructionLine((1.0, 2.0, 3.0), point2: (11.0, 2.0, 3.0));
            }
            double c30 = Math.Cos(Math.PI / 6.0);
            double s30 = Math.Sin(Math.PI / 6.0);
            using (var g = b.AddGroup(
                name: "PanelGroup",
                translation: (20.0, -30.0, 10.0),
                matrix3x3: new[] { c30, 0.0, s30, 0.0, 1.0, 0.0, -s30, 0.0, c30 }))
            {
                g.AddPolyline(new[] { (3.0, 4.0, 5.0), (13.0, 14.0, 15.0) });
            }

            b.AddInstance(dLeft, name: "left_inst", translation: (100.0, 200.0, 30.0), matrix3x3: new[] { 0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0 });
            b.AddInstance(dRight, name: "right_inst", translation: (300.0, -100.0, 40.0), matrix3x3: new[] { -1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0 });
            double c45 = Math.Cos(Math.PI / 4.0);
            double s45 = Math.Sin(Math.PI / 4.0);
            b.AddInstance(dOuter, name: "outer_inst", translation: (-50.0, 40.0, 15.0), matrix3x3: new[] { c45, -s45, 0.0, s45, c45, 0.0, 0.0, 0.0, 1.0 });
            b.AddInstance(dMir, name: "mirror_inst", translation: (50.0, -20.0, 5.0), matrix3x3: new[] { -2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.5 });
            b.AddInstance(dMir, name: "uscale_inst", translation: (10.0, 20.0, 30.0));

            foreach (var (label, x1, x2) in new (string, double, double)[]
            {
                ("root_component", 2001, 2002),
                ("root_nested_2lvl", 2003, 2004),
                ("root_group", 2005, 2006),
                ("root_mirrored_scaled", 2007, 2008),
                ("root_uniform_scale", 2009, 2010),
                ("root_two_components", 2011, 2012),
                ("root_mixed_free_comp", 2013, 2014),
                ("root_edge_mid_and_param", 2015, 2016),
                ("root_guide_and_face", 2017, 2018),
                ("root_bad_path", 2019, 2020),
            })
            {
                b.AddDimension((x1, 0, 0), (x2, 0, 0), 5.0, text: label);
            }
            b.AddConstructionPoint((101, 102, 103));

            var bytes = b.ToBytes().ToList();
            int xfAt = Locate(bytes, F64s(10.0, 20.0, 30.0, 1.0));
            var scaleBytes = F64s(2.5);
            for (int i = 0; i < 8; i++) bytes[xfAt + 24 + i] = scaleBytes[i];

            const uint eLeft = 16, vLeft1 = 18, vLeft2 = 19, vRight2 = 28, vIn1 = 35, vIn2 = 36, vOut2 = 44;
            const uint instInner = 46, vMir1 = 59, vMir2 = 60, vMir3 = 62, faceMir = 67, cpointMir = 76, clineMir = 78;
            const uint vGrp1 = 85, vGrp2 = 86, instGrp = 90, instLeft = 91, instRight = 93, instOuter = 95, instMirror = 97, instUscale = 99;

            PatchAttached(bytes, 1001, 2, (0, 0, 0), Ref(vIn1), Ref(instInner));
            PatchAttached(bytes, 1002, 2, (0, 0, 0), Ref(vIn2), Ref(instInner));
            PatchAttached(bytes, 1003, 2, (0, 0, 0), Ref(vOut2));
            PatchAttached(bytes, 1004, 2, (0, 0, 0), Ref(vIn2), Ref(instInner));

            PatchAttached(bytes, 2001, 2, (0, 0, 0), Ref(vLeft1), Ref(instLeft));
            PatchAttached(bytes, 2002, 2, (0, 0, 0), Ref(vLeft2), Ref(instLeft));
            PatchAttached(bytes, 2003, 2, (0, 0, 0), Ref(vIn1), Ref(instOuter), Ref(instInner));
            PatchAttached(bytes, 2004, 2, (0, 0, 0), Ref(vIn2), Ref(instOuter), Ref(instInner));
            PatchAttached(bytes, 2005, 2, (0, 0, 0), Ref(vGrp1), Ref(instGrp));
            PatchAttached(bytes, 2006, 2, (0, 0, 0), Ref(vGrp2), Ref(instGrp));
            PatchAttached(bytes, 2007, 2, (0, 0, 0), Ref(vMir1), Ref(instMirror));
            PatchAttached(bytes, 2008, 2, (0, 0, 0), Ref(vMir3), Ref(instMirror));
            PatchAttached(bytes, 2009, 2, (0, 0, 0), Ref(vMir1), Ref(instUscale));
            PatchAttached(bytes, 2010, 2, (0, 0, 0), Ref(vMir3), Ref(instUscale));
            PatchAttached(bytes, 2011, 2, (0, 0, 0), Ref(vLeft1), Ref(instLeft));
            PatchAttached(bytes, 2012, 2, (0, 0, 0), Ref(vRight2), Ref(instRight));
            PatchAttached(bytes, 2013, 1, (7, 8, 9), new byte[] { 0, 0 });
            PatchAttached(bytes, 2014, 2, (0, 0, 0), Ref(vLeft2), Ref(instLeft));
            PatchAttached(bytes, 2015, 4, (0, 0, 0), Ref(eLeft), Ref(instLeft));
            PatchAttached(bytes, 2016, 5, (0.25, 0, 0), Ref(eLeft), Ref(instLeft));
            PatchAttached(bytes, 2017, 3, (0, 0, 0), Ref(cpointMir), Ref(instUscale));
            PatchAttached(bytes, 2018, 7, (0.2, 0.7, 0), Ref(faceMir), Ref(instUscale));
            PatchAttached(bytes, 2019, 2, (0, 0, 0), Ref(vMir2), Ref(9999, true));
            PatchAttached(bytes, 2020, 6, (3, 0, 0), Ref(clineMir), Ref(instUscale));

            var model = SkpFile.Parse(bytes.ToArray());
            ExpectTail(model);
            var byText = model.Root.Dimensions.ToDictionary(d => d.Text);

            ExpectPoint(byText["root_component"].A, (98, 201, 33));
            ExpectPoint(byText["root_component"].B, (78, 211, 63));

            double s2 = Math.Sqrt(2.0) / 2.0;
            ExpectPoint(byText["root_nested_2lvl"].A, (-50 - 7 * s2, 40 + 31 * s2, 21));
            ExpectPoint(byText["root_nested_2lvl"].B, (-50 + 9 * s2, 40 + 31 * s2, 27));

            ExpectPoint(byText["root_group"].A, (20 + 3 * c30 + 5 * s30, -26, 10 - 3 * s30 + 5 * c30));
            ExpectPoint(byText["root_group"].B, (20 + 13 * c30 + 15 * s30, -16, 10 - 13 * s30 + 15 * c30));

            ExpectPoint(byText["root_mirrored_scaled"].A, (48, -14, 6.5));
            ExpectPoint(byText["root_mirrored_scaled"].B, (28, 16, 6.5));

            ExpectPoint(byText["root_uniform_scale"].A, (27.5, 55, 82.5));
            ExpectPoint(byText["root_uniform_scale"].B, (52.5, 80, 82.5));

            ExpectPoint(byText["root_two_components"].A, (98, 201, 33));
            ExpectPoint(byText["root_two_components"].B, (293, -109, 51));

            ExpectPoint(byText["root_mixed_free_comp"].A, (7, 8, 9));
            ExpectPoint(byText["root_mixed_free_comp"].B, (78, 211, 63));

            ExpectPoint(byText["root_edge_mid_and_param"].A, (88, 206, 48));
            ExpectPoint(byText["root_edge_mid_and_param"].B, (93, 203.5, 40.5));

            ExpectPoint(byText["root_guide_and_face"].A, (35, 62.5, 90));
            ExpectPoint(byText["root_guide_and_face"].B, (32.5, 72.5, 82.5));

            Assert.Null(byText["root_bad_path"].A);
            ExpectPoint(byText["root_bad_path"].B, (35, 55, 82.5));

            var outerDef = Assert.Single(model.Definitions.Values, d => d.Name == "OuterFrame");
            var outerByText = outerDef.Dimensions.ToDictionary(d => d.Text);
            ExpectPoint(outerByText["outer_to_inner"].A, (12, 19, 6));
            ExpectPoint(outerByText["outer_to_inner"].B, (20, 11, 12));
            ExpectPoint(outerByText["outer_own_to_inner"].A, (20, 0, 0));
            ExpectPoint(outerByText["outer_own_to_inner"].B, (20, 11, 12));
        }

        [Fact]
        public void CapillaQuirozClassicDimensionsAllResolve()
        {
            string fixture = Path.Combine(AppContext.BaseDirectory, "fixtures", "capilla_quiroz_v17.skp");
            var model = SkpFile.Parse(File.ReadAllBytes(fixture));
            Assert.Equal(28, model.Root.Dimensions.Count);
            Assert.Equal(0, model.Root.Dimensions.Count(d => !d.A.HasValue || !d.B.HasValue));
            var expectedMid = (-312.4080734876256, 19.749055477327147, 39.179562728371565);
            ExpectPoint(model.Root.Dimensions[12].B, expectedMid);
            ExpectPoint(model.Root.Dimensions[13].A, expectedMid);
        }
    }
}
