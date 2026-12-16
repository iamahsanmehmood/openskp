using System;
using System.Collections.Generic;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Fragments.Tests
{
    public class PerMeshOriginFragmentsTests
    {
        private const double InchesPerMetre = 1.0 / 0.0254;

        private static void AddBoxFaces(
            Action<IReadOnlyList<(double X, double Y, double Z)>> addFace,
            double x0, double y0, double z0,
            double dx, double dy, double dz)
        {
            double x1 = x0 + dx, y1 = y0 + dy, z1 = z0 + dz;
            addFace(new[] { (x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0) });
            addFace(new[] { (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1) });
            addFace(new[] { (x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1) });
            addFace(new[] { (x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0) });
            addFace(new[] { (x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0) });
            addFace(new[] { (x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1) });
        }

        [Fact]
        public void Issue903FragmentsKeepsNestedInnerInPlaceUnderFarOuter()
        {
            var b = SkpCreate.NewVffFile();
            double farIn = 1000.0 * InchesPerMetre;
            double boxIn = 1.0 * InchesPerMetre;

            var inner = b.AddComponentDefinition("Inner");
            AddBoxFaces(pts => inner.AddFace(pts), 0, 0, 0, boxIn, boxIn, boxIn);
            inner.Close();

            var outer = b.AddComponentDefinition("Outer");
            AddBoxFaces(pts => outer.AddFace(pts), farIn, 0, 0, boxIn, boxIn, boxIn);
            outer.AddInstance(inner, name: "InnerInst", translation: (5.0 * InchesPerMetre, 0, 0));
            outer.Close();

            b.AddInstance(outer, name: "OuterInst");
            var scene = SkpFile.BuildInstancedScene(b.ToBytes());

            var fragBytes = FragmentsExport.ToFragments(scene);
            var rt = FragmentsExport.FromFragments(fragBytes);

            var resById = rt.MeshResources.ToDictionary(r => r.Id);
            var positionsByName = new Dictionary<string, (double MinX, double MaxX)>();
            void Walk(InstancedNode node)
            {
                if (node.MeshResourceId != null && resById.TryGetValue(node.MeshResourceId, out var res))
                {
                    double lo = double.PositiveInfinity, hi = double.NegativeInfinity;
                    var m = node.Matrix;
                    foreach (var p in res.Primitives)
                    {
                        for (int i = 0; i < p.Positions.Length; i += 3)
                        {
                            double wx = m[0] * p.Positions[i] + m[4] * p.Positions[i + 1] + m[8] * p.Positions[i + 2] + m[12];
                            if (wx < lo) lo = wx;
                            if (wx > hi) hi = wx;
                        }
                    }
                    positionsByName[node.Name] = (lo, hi);
                }
                foreach (var ch in node.Children) Walk(ch);
            }
            Walk(rt.SceneHierarchy);

            Assert.True(positionsByName.ContainsKey("OuterInst"));
            Assert.True(positionsByName.ContainsKey("InnerInst"));
            Assert.InRange(positionsByName["OuterInst"].MinX, 1000.0 - 1e-3, 1000.0 + 1e-3);
            Assert.InRange(positionsByName["OuterInst"].MaxX, 1001.0 - 1e-3, 1001.0 + 1e-3);
            Assert.InRange(positionsByName["InnerInst"].MinX, 5.0 - 1e-3, 5.0 + 1e-3);
            Assert.InRange(positionsByName["InnerInst"].MaxX, 6.0 - 1e-3, 6.0 + 1e-3);
        }
    }
}
