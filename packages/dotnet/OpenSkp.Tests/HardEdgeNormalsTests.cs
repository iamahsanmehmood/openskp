using System;
using System.Collections.Generic;
using System.Linq;
using Xunit;
using OpenSkp;

namespace OpenSkp.Tests
{
    public class HardEdgeNormalsTests
    {
        private static readonly (float X, float Y, float Z)[] AxisNormals =
        {
            (1f, 0f, 0f),
            (-1f, 0f, 0f),
            (0f, 1f, 0f),
            (0f, -1f, 0f),
            (0f, 0f, 1f),
            (0f, 0f, -1f),
        };

        private static bool IsAxisNormal(float nx, float ny, float nz) =>
            AxisNormals.Any(a =>
                Math.Abs(nx - a.X) < 1e-5f &&
                Math.Abs(ny - a.Y) < 1e-5f &&
                Math.Abs(nz - a.Z) < 1e-5f);

        private static byte[] BuildPlainBoxBytes()
        {
            var b = SkpCreate.NewFile();
            int mat = b.AddMaterial("Box", (200, 200, 200, 255));
            b.AddFace(new[] { (0.0, 0.0, 0.0), (0.0, 10.0, 0.0), (10.0, 10.0, 0.0), (10.0, 0.0, 0.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 0.0, 10.0), (10.0, 0.0, 10.0), (10.0, 10.0, 10.0), (0.0, 10.0, 10.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 0.0, 10.0), (0.0, 0.0, 10.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 10.0, 0.0), (0.0, 10.0, 10.0), (10.0, 10.0, 10.0), (10.0, 10.0, 0.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 0.0, 0.0), (0.0, 0.0, 10.0), (0.0, 10.0, 10.0), (0.0, 10.0, 0.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (10.0, 10.0, 10.0), (10.0, 0.0, 10.0) }, material: mat, backMaterial: mat);
            return b.ToBytes();
        }

        private static byte[] BuildRightAngleTrianglesBytes()
        {
            var b = SkpCreate.NewFile();
            int mat = b.AddMaterial("Corner", (200, 200, 200, 255));
            // Face A in XY plane (+Z normal -> glTF +Y) and Face B in XZ plane (-Y normal -> glTF +Z).
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 0.0, 10.0) }, material: mat, backMaterial: mat);
            return b.ToBytes();
        }

        [Fact]
        public void PlainBoxAtOriginHas24VerticesWithFaceNormals()
        {
            var bytes = BuildPlainBoxBytes();

            var baked = SkpFile.BuildScene(bytes);
            Assert.Single(baked.GlbPrimitives);
            var bp = baked.GlbPrimitives[0];
            Assert.Equal(24, bp.Positions.Length / 3);
            for (int i = 0; i < bp.Normals.Length; i += 3)
            {
                Assert.True(IsAxisNormal(bp.Normals[i], bp.Normals[i + 1], bp.Normals[i + 2]));
            }

            var inst = SkpFile.BuildInstancedScene(bytes);
            Assert.Single(inst.MeshResources);
            Assert.Single(inst.MeshResources[0].Primitives);
            var ip = inst.MeshResources[0].Primitives[0];
            Assert.Equal(24, ip.Positions.Length / 3);
            for (int i = 0; i < ip.Normals.Length; i += 3)
            {
                Assert.True(IsAxisNormal(ip.Normals[i], ip.Normals[i + 1], ip.Normals[i + 2]));
            }
        }

        [Fact]
        public void TwoRightAngleTrianglesAtOriginSplitInto6Vertices()
        {
            var bytes = BuildRightAngleTrianglesBytes();

            void CheckPrimitive(float[] positions, float[] normals)
            {
                Assert.Equal(6, positions.Length / 3);
                var originNormals = new List<(float X, float Y, float Z)>();
                for (int i = 0; i < positions.Length; i += 3)
                {
                    if (Math.Abs(positions[i]) < 1e-6f &&
                        Math.Abs(positions[i + 1]) < 1e-6f &&
                        Math.Abs(positions[i + 2]) < 1e-6f)
                    {
                        originNormals.Add((normals[i], normals[i + 1], normals[i + 2]));
                    }
                }
                Assert.Equal(2, originNormals.Count);
                Assert.Contains(originNormals, n => Math.Abs(n.X) < 1e-5f && Math.Abs(n.Y - 1f) < 1e-5f && Math.Abs(n.Z) < 1e-5f);
                Assert.Contains(originNormals, n => Math.Abs(n.X) < 1e-5f && Math.Abs(n.Y) < 1e-5f && Math.Abs(n.Z - 1f) < 1e-5f);
            }

            var bp = SkpFile.BuildScene(bytes).GlbPrimitives[0];
            CheckPrimitive(bp.Positions, bp.Normals);

            var ip = SkpFile.BuildInstancedScene(bytes).MeshResources[0].Primitives[0];
            CheckPrimitive(ip.Positions, ip.Normals);
        }

        [Fact]
        public void CoplanarFacesStillShareVertices()
        {
            var b = SkpCreate.NewFile();
            int mat = b.AddMaterial("Flat", (200, 200, 200, 255));
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0) }, material: mat, backMaterial: mat);
            b.AddFace(new[] { (0.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0) }, material: mat, backMaterial: mat);
            var bytes = b.ToBytes();

            Assert.Equal(4, SkpFile.BuildScene(bytes).GlbPrimitives[0].Positions.Length / 3);
            Assert.Equal(4, SkpFile.BuildInstancedScene(bytes).MeshResources[0].Primitives[0].Positions.Length / 3);
        }
    }
}
