using System.Collections.Generic;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    /// <summary>
    /// Direct tests of Triangulator/Earcut against known shapes where a
    /// naive fan triangulation (this project's earlier approach) gives the
    /// wrong answer: a concave outline, and a polygon with a hole. Earcut
    /// (ported from the same library the TypeScript port already depends
    /// on) must handle both correctly.
    /// </summary>
    public class TriangulatorTests
    {
        private static double PolygonArea2D(List<(double X, double Y)> pts)
        {
            double sum = 0;
            for (int i = 0; i < pts.Count; i++)
            {
                var (x1, y1) = pts[i];
                var (x2, y2) = pts[(i + 1) % pts.Count];
                sum += x1 * y2 - x2 * y1;
            }
            return System.Math.Abs(sum) / 2.0;
        }

        private static double TrianglesArea(
            List<long[]> triangles, Dictionary<long, (double X, double Y, double Z)> vertices)
        {
            double total = 0;
            foreach (var tri in triangles)
            {
                var a = vertices[tri[0]];
                var b = vertices[tri[1]];
                var c = vertices[tri[2]];
                // 2D area (all z=0 in these tests) via cross product.
                double area = 0.5 * System.Math.Abs((b.X - a.X) * (c.Y - a.Y) - (c.X - a.X) * (b.Y - a.Y));
                total += area;
            }
            return total;
        }

        [Fact]
        public void ConcaveLShapeCoversExactAreaWithNoOverlap()
        {
            // An L-shaped hexagon (concave at one corner):
            // (0,0) (4,0) (4,2) (2,2) (2,4) (0,4) - area = 4*4 - 2*2 = 12.
            var vertices = new Dictionary<long, (double X, double Y, double Z)>
            {
                [0] = (0, 0, 0),
                [1] = (4, 0, 0),
                [2] = (4, 2, 0),
                [3] = (2, 2, 0),
                [4] = (2, 4, 0),
                [5] = (0, 4, 0),
            };
            var loops = new List<List<long>> { new List<long> { 0, 1, 2, 3, 4, 5 } };

            var triangles = Triangulator.TriangulateFace3D(vertices, loops, (0, 0, 1));

            Assert.Equal(4, triangles.Count); // n-2 triangles for a 6-gon
            double area = TrianglesArea(triangles, vertices);
            Assert.Equal(12.0, area, 6);

            // Every triangle must be non-degenerate and use only known vertices.
            foreach (var tri in triangles)
            {
                Assert.Equal(3, tri.Distinct().Count());
                foreach (var v in tri) Assert.True(vertices.ContainsKey(v));
            }
        }

        [Fact]
        public void ConcaveQuadSplitsAlongInsideDiagonal()
        {
            // A dart of area 4 whose reflex corner is vertex 1: the 0-2
            // diagonal runs outside it.
            var vertices = new Dictionary<long, (double X, double Y, double Z)>
            {
                [0] = (4, 0, 0),
                [1] = (1, 1, 0),
                [2] = (0, 4, 0),
                [3] = (0, 0, 0),
            };
            var loops = new List<List<long>> { new List<long> { 0, 1, 2, 3 } };

            var triangles = Triangulator.TriangulateFace3D(vertices, loops, (0, 0, 1));

            Assert.Equal(2, triangles.Count);
            Assert.Equal(4.0, TrianglesArea(triangles, vertices), 6);
        }

        [Fact]
        public void SquareWithHoleExcludesHoleArea()
        {
            // Outer 10x10 square (0..10), inner 2x2 hole square (4..6) - area
            // must be 100 - 4 = 96, and no triangle may cover the hole's
            // interior (a fan-triangulation ignoring the hole would instead
            // cover the full 100).
            var vertices = new Dictionary<long, (double X, double Y, double Z)>
            {
                [0] = (0, 0, 0),
                [1] = (10, 0, 0),
                [2] = (10, 10, 0),
                [3] = (0, 10, 0),
                [10] = (4, 4, 0),
                [11] = (6, 4, 0),
                [12] = (6, 6, 0),
                [13] = (4, 6, 0),
            };
            var loops = new List<List<long>>
            {
                new List<long> { 0, 1, 2, 3 },
                new List<long> { 10, 11, 12, 13 },
            };

            var triangles = Triangulator.TriangulateFace3D(vertices, loops, (0, 0, 1));

            Assert.NotEmpty(triangles);
            double area = TrianglesArea(triangles, vertices);
            Assert.Equal(96.0, area, 6);

            // The hole's own vertices may appear (they bound the ring), but
            // no triangle may be entirely inside the hole (its centroid
            // must never land strictly inside the 4..6 square).
            foreach (var tri in triangles)
            {
                double cx = (vertices[tri[0]].X + vertices[tri[1]].X + vertices[tri[2]].X) / 3.0;
                double cy = (vertices[tri[0]].Y + vertices[tri[1]].Y + vertices[tri[2]].Y) / 3.0;
                bool centroidInHole = cx > 4 && cx < 6 && cy > 4 && cy < 6;
                Assert.False(centroidInHole);
            }
        }

        [Fact]
        public void ConcaveAndMultiHoleFacesCoverExactArea()
        {
            const double sqInPerSqM = 1.0 / (0.0254 * 0.0254);
            double s2 = 1.0 / System.Math.Sqrt(2.0);
            double s6 = 1.0 / System.Math.Sqrt(6.0);
            (double, double, double) Tilted(double x, double y) =>
                (150.0 + x * s2 + y * s6, 150.0 - x * s2 + y * s6, 30.0 - 2.0 * y * s6);

            var cases = new (string Name, (double, double, double)[] Outer, (double, double, double)[][] Holes, int ExpectedTris, double ExpectedArea)[]
            {
                (
                    "L_shape",
                    new[] { (0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 10.0, 0.0), (10.0, 10.0, 0.0), (10.0, 20.0, 0.0), (0.0, 20.0, 0.0) },
                    System.Array.Empty<(double, double, double)[]>(),
                    4,
                    300.0
                ),
                (
                    "U_shape",
                    new[] { (0.0, 0.0, 0.0), (30.0, 0.0, 0.0), (30.0, 20.0, 0.0), (23.0, 20.0, 0.0), (23.0, 5.0, 0.0), (7.0, 5.0, 0.0), (7.0, 20.0, 0.0), (0.0, 20.0, 0.0) },
                    System.Array.Empty<(double, double, double)[]>(),
                    6,
                    360.0
                ),
                (
                    "Comb_5tooth",
                    new[]
                    {
                        (0.0, 0.0, 0.0), (54.0, 0.0, 0.0), (54.0, 20.0, 0.0), (48.0, 20.0, 0.0), (48.0, 6.0, 0.0),
                        (42.0, 6.0, 0.0), (42.0, 20.0, 0.0), (36.0, 20.0, 0.0), (36.0, 6.0, 0.0), (30.0, 6.0, 0.0),
                        (30.0, 20.0, 0.0), (24.0, 20.0, 0.0), (24.0, 6.0, 0.0), (18.0, 6.0, 0.0), (18.0, 20.0, 0.0),
                        (12.0, 20.0, 0.0), (12.0, 6.0, 0.0), (6.0, 6.0, 0.0), (6.0, 20.0, 0.0), (0.0, 20.0, 0.0),
                    },
                    System.Array.Empty<(double, double, double)[]>(),
                    18,
                    744.0
                ),
                (
                    "Rect_3holes",
                    new[] { (0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 60.0, 0.0), (0.0, 60.0, 0.0) },
                    new[]
                    {
                        new[] { (8.0, 8.0, 0.0), (28.0, 8.0, 0.0), (28.0, 23.0, 0.0), (8.0, 23.0, 0.0) },
                        new[] { (40.0, 12.0, 0.0), (58.0, 12.0, 0.0), (58.0, 32.0, 0.0), (40.0, 32.0, 0.0) },
                        new[] { (72.0, 38.0, 0.0), (87.0, 38.0, 0.0), (87.0, 50.0, 0.0), (72.0, 50.0, 0.0) },
                    },
                    20,
                    5160.0
                ),
                (
                    "L_3holes",
                    new[] { (0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 50.0, 0.0), (50.0, 50.0, 0.0), (50.0, 100.0, 0.0), (0.0, 100.0, 0.0) },
                    new[]
                    {
                        new[] { (10.0, 10.0, 0.0), (20.0, 10.0, 0.0), (20.0, 20.0, 0.0), (10.0, 20.0, 0.0) },
                        new[] { (65.0, 15.0, 0.0), (77.0, 15.0, 0.0), (77.0, 23.0, 0.0), (65.0, 23.0, 0.0) },
                        new[] { (15.0, 65.0, 0.0), (25.0, 65.0, 0.0), (25.0, 77.0, 0.0), (15.0, 77.0, 0.0) },
                    },
                    22,
                    7184.0
                ),
                (
                    "U_3holes",
                    new[] { (0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 80.0, 0.0), (70.0, 80.0, 0.0), (70.0, 30.0, 0.0), (30.0, 30.0, 0.0), (30.0, 80.0, 0.0), (0.0, 80.0, 0.0) },
                    new[]
                    {
                        new[] { (10.0, 45.0, 0.0), (20.0, 45.0, 0.0), (20.0, 65.0, 0.0), (10.0, 65.0, 0.0) },
                        new[] { (40.0, 10.0, 0.0), (60.0, 10.0, 0.0), (60.0, 20.0, 0.0), (40.0, 20.0, 0.0) },
                        new[] { (80.0, 45.0, 0.0), (90.0, 45.0, 0.0), (90.0, 65.0, 0.0), (80.0, 65.0, 0.0) },
                    },
                    24,
                    5400.0
                ),
                (
                    "Tilted_U_hole",
                    new[] { Tilted(0, 0), Tilted(40, 0), Tilted(40, 30), Tilted(28, 30), Tilted(28, 12), Tilted(12, 12), Tilted(12, 30), Tilted(0, 30) },
                    new[] { new[] { Tilted(4, 3), Tilted(10, 3), Tilted(10, 9), Tilted(4, 9) } },
                    12,
                    876.0
                ),
            };

            foreach (var c in cases)
            {
                var builder = SkpCreate.NewFile();
                builder.AddFace(c.Outer, holes: c.Holes.Length > 0 ? c.Holes : null);
                var scene = SkpFile.BuildScene(builder.ToBytes());

                int tris = 0;
                double areaM2 = 0.0;
                foreach (var prim in scene.SurfacePrimitives)
                {
                    tris += prim.Indices.Length / 3;
                    for (int t = 0; t < prim.Indices.Length; t += 3)
                    {
                        int ia = (int)prim.Indices[t] * 3;
                        int ib = (int)prim.Indices[t + 1] * 3;
                        int ic = (int)prim.Indices[t + 2] * 3;
                        double ux = prim.Positions[ib] - prim.Positions[ia];
                        double uy = prim.Positions[ib + 1] - prim.Positions[ia + 1];
                        double uz = prim.Positions[ib + 2] - prim.Positions[ia + 2];
                        double vx = prim.Positions[ic] - prim.Positions[ia];
                        double vy = prim.Positions[ic + 1] - prim.Positions[ia + 1];
                        double vz = prim.Positions[ic + 2] - prim.Positions[ia + 2];
                        double cx = uy * vz - uz * vy;
                        double cy = uz * vx - ux * vz;
                        double cz = ux * vy - uy * vx;
                        areaM2 += 0.5 * System.Math.Sqrt(cx * cx + cy * cy + cz * cz);
                    }
                }

                Assert.Equal(c.ExpectedTris, tris);
                double areaIn2 = areaM2 * sqInPerSqM;
                Assert.True(
                    System.Math.Abs(areaIn2 - c.ExpectedArea) < 1e-2,
                    $"{c.Name}: area {areaIn2} != expected {c.ExpectedArea}");
            }
        }
    }
}
