using System;
using System.Collections.Generic;

namespace OpenSkp.VffWriter
{
    /// <summary>
    /// Per-face texture placement for the VFF writer.
    /// SketchUp stores a positioned texture as a projective 3x3 matrix in the face's
    /// attribute block (<c>0x05DD &gt; 0x36B1 &gt; 0x36B2 &gt; 0x2710 &gt; 0x2711</c> front /
    /// <c>0x2712</c> back -&gt; <c>0x2713 &gt; 0x2715</c>).
    /// </summary>
    internal static class VffUv
    {
        public static readonly double[] IdentityMatrix = { 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0 };

        public const int T_UV_ATTR = 0x05DD;
        public const int T_UV_LIST = 0x36B1;
        public const int T_UV_SET = 0x36B2;
        public const int T_UV_COORDS = 0x2710;
        public const int T_UV_EMPTY = 0x36B0;
        public const int T_UV_FRONT = 0x2711;
        public const int T_UV_BACK = 0x2712;
        public const int T_UV_SIDE = 0x2713;
        public const int T_UV_FLAGS = 0x2714;
        public const int T_UV_MATRIX = 0x2715;
        public const int T_UV_OFFSET = 0x2716;
        public const int T_UV_PINS = 0x2717;

        public static ((double X, double Y, double Z) Xr, (double X, double Y, double Z) Yr) FaceUvBasis(
            (double X, double Y, double Z) normal)
        {
            double nx = normal.X;
            double ny = normal.Y;
            double nz = normal.Z;
            double cx = -ny;
            double cy = nx;
            double length = Math.Sqrt(cx * cx + cy * cy);
            if (length < 1e-3)
            {
                return ((nz >= 0.0 ? 1.0 : -1.0, 0.0, 0.0), (0.0, 1.0, 0.0));
            }
            var xr = (X: cx / length, Y: cy / length, Z: 0.0);
            var yr = (
                X: ny * xr.Z - nz * xr.Y,
                Y: nz * xr.X - nx * xr.Z,
                Z: nx * xr.Y - ny * xr.X);
            return (xr, yr);
        }

        public static double[] Invert3(double[] matrix)
        {
            double a = matrix[0], b = matrix[1], c = matrix[2];
            double d = matrix[3], e = matrix[4], f = matrix[5];
            double g = matrix[6], h = matrix[7], i = matrix[8];
            double det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
            if (Math.Abs(det) < 1e-15)
            {
                throw new InvalidOperationException("texture placement is degenerate (singular matrix)");
            }
            return new[]
            {
                (e * i - f * h) / det + 0.0,
                (c * h - b * i) / det + 0.0,
                (b * f - c * e) / det + 0.0,
                (f * g - d * i) / det + 0.0,
                (a * i - c * g) / det + 0.0,
                (c * d - a * f) / det + 0.0,
                (d * h - e * g) / det + 0.0,
                (b * g - a * h) / det + 0.0,
                (a * e - b * d) / det + 0.0,
            };
        }

        private static (double A, double B, double C) SolveAffine(
            (double X, double Y)[] points,
            double[] values)
        {
            if (points.Length != 3 || values.Length != 3)
            {
                throw new InvalidOperationException("texture positioning needs exactly 3 (point, uv) pairs");
            }
            double x0 = points[0].X, y0 = points[0].Y;
            double x1 = points[1].X, y1 = points[1].Y;
            double x2 = points[2].X, y2 = points[2].Y;
            double det = x0 * (y1 - y2) - y0 * (x1 - x2) + (x1 * y2 - x2 * y1);
            if (Math.Abs(det) < 1e-15)
            {
                throw new InvalidOperationException("texture pins must not be collinear");
            }
            double v0 = values[0], v1 = values[1], v2 = values[2];
            double a = (v0 * (y1 - y2) - y0 * (v1 - v2) + (v1 * y2 - v2 * y1)) / det;
            double b = (x0 * (v1 - v2) - v0 * (x1 - x2) + (x1 * v2 - x2 * v1)) / det;
            double c = (x0 * (y1 * v2 - y2 * v1) - y0 * (x1 * v2 - x2 * v1) + v0 * (x1 * y2 - x2 * y1)) / det;
            return (a + 0.0, b + 0.0, c + 0.0);
        }

        public static double[] UvMatrixFromPins(
            IReadOnlyList<UvCorrespondence> pins,
            (double X, double Y, double Z) normal,
            double tileWidth,
            double tileHeight)
        {
            if (!VffTlv.IsFinite(tileWidth) || !VffTlv.IsFinite(tileHeight))
            {
                throw new InvalidOperationException("a textured material needs a finite applied size");
            }
            if (Math.Abs(tileWidth) < 1e-12 || Math.Abs(tileHeight) < 1e-12)
            {
                throw new InvalidOperationException("a textured material needs a non-zero applied size");
            }
            if (pins.Count != 3)
            {
                throw new InvalidOperationException("texture positioning needs exactly 3 (point, uv) pairs");
            }
            for (int idx = 0; idx < 3; idx++)
            {
                var p = pins[idx].Point;
                var uv = pins[idx].Uv;
                if (!VffTlv.IsFinite(p.X) || !VffTlv.IsFinite(p.Y) || !VffTlv.IsFinite(p.Z)
                    || !VffTlv.IsFinite(uv.U) || !VffTlv.IsFinite(uv.V))
                {
                    throw new InvalidOperationException("texture pins must contain only finite numbers");
                }
            }
            if (!VffTlv.IsFinite(normal.X) || !VffTlv.IsFinite(normal.Y) || !VffTlv.IsFinite(normal.Z))
            {
                throw new InvalidOperationException("face normal must contain only finite numbers");
            }
            var (xr, yr) = FaceUvBasis(normal);
            var planePoints = new (double X, double Y)[3];
            var qx = new double[3];
            var qy = new double[3];
            for (int idx = 0; idx < 3; idx++)
            {
                var pt = pins[idx].Point;
                double x = VffTlv.Sum3(pt.X * xr.X, pt.Y * xr.Y, pt.Z * xr.Z);
                double y = VffTlv.Sum3(pt.X * yr.X, pt.Y * yr.Y, pt.Z * yr.Z);
                planePoints[idx] = (x, y);
                qx[idx] = pins[idx].Uv.U * tileWidth;
                qy[idx] = pins[idx].Uv.V * tileHeight;
            }
            var (a, b, e) = SolveAffine(planePoints, qx);
            var (c, d, f) = SolveAffine(planePoints, qy);
            return Invert3(new[] { a, c, 0.0, b, d, 0.0, e, f, 1.0 });
        }

        private static VffRecord SideRecord(double[] matrix, bool positioned)
        {
            return new VffRecord(T_UV_SIDE, null, new List<VffRecord>
            {
                VffTlv.Record(T_UV_FLAGS, VffTlv.U32(positioned ? 1u : 0u)),
                VffTlv.Record(T_UV_MATRIX, VffTlv.F64s(matrix)),
                VffTlv.Record(T_UV_OFFSET, VffTlv.F64s(0.0, 0.0, 0.0)),
                VffTlv.Record(T_UV_PINS, Array.Empty<byte>()),
            });
        }

        public static VffRecord UvAttribute(double[]? front = null, double[]? back = null)
        {
            bool hasFront = front != null;
            bool hasBack = back != null;
            return new VffRecord(T_UV_COORDS, null, new List<VffRecord>
            {
                VffTlv.Record(T_UV_EMPTY, Array.Empty<byte>()),
                new VffRecord(T_UV_FRONT, null, new List<VffRecord>
                {
                    SideRecord(hasFront ? front! : IdentityMatrix, hasFront),
                }),
                new VffRecord(T_UV_BACK, null, new List<VffRecord>
                {
                    SideRecord(hasBack ? back! : IdentityMatrix, hasBack),
                }),
            });
        }
    }
}
