using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using OpenSkp.VffWriter;

namespace OpenSkp
{
    /// <summary>Options for creating or extending a SketchUp 2021+ VFF <c>.skp</c> file.</summary>
    public sealed class VffCreateOptions
    {
        /// <summary>Optional single model-level attribute dictionary entries.</summary>
        public IReadOnlyDictionary<string, object>? Attributes { get; set; }
        /// <summary>Dictionary name when <see cref="Attributes"/> is supplied.</summary>
        public string AttributeDictName { get; set; } = "attributes";
        /// <summary>Optional ordered list of model-level attribute dictionaries.</summary>
        public IReadOnlyList<AttributeDict>? AttributeDicts { get; set; }
        /// <summary>Deterministic PRNG seed for generated definition, instance, and model GUIDs.</summary>
        public int? GuidSeed { get; set; }
        /// <summary>Deterministic <c>u32</c> Unix timestamp for <c>meta/meta.dat</c> save history.</summary>
        public long? SaveTime { get; set; }
        /// <summary>Deterministic <c>u32</c> Unix timestamp for new component and group definitions.</summary>
        public long? DefinitionTime { get; set; }
        /// <summary>Explicit canonical UUID string (32 hex digits or 8-4-4-4-12) for <c>meta/meta.dat</c>.</summary>
        public string? ModelGuid { get; set; }
        /// <summary>Explicit 16-byte Windows-order GUID for <c>meta/meta.dat</c> (alternative to <see cref="ModelGuid"/>).</summary>
        public byte[]? ModelGuidBytes { get; set; }
    }

    /// <summary>Options for registering a VFF textured material.</summary>
    public sealed class VffTextureMaterialOptions
    {
        /// <summary>Applied tile width in inches (defaults to <c>1.0</c>).</summary>
        public double? AppliedWidth { get; set; }
        /// <summary>Applied tile height in inches (defaults to <c>1.0</c>).</summary>
        public double? AppliedHeight { get; set; }
        /// <summary>Material opacity in <c>[0.0, 1.0]</c>; <c>null</c> keeps fully opaque.</summary>
        public double? Opacity { get; set; }
        /// <summary>Path string stored in <c>material.xml</c>'s <c>textureFilename</c> attribute; <c>null</c> stores the image's file name without its folder.</summary>
        public string? Filename { get; set; }
        /// <summary>Archive entry basename inside <c>materials/&lt;folder&gt;/</c> (overrides derived basename).</summary>
        public string? ImageName { get; set; }
        /// <summary>Explicit <c>(R, G, B)</c> average colour override in <c>0..255</c>.</summary>
        public (int R, int G, int B)? AverageColor { get; set; }
        /// <summary>Optional single attribute dictionary entries written into <c>material.xml</c>.</summary>
        public IReadOnlyDictionary<string, object>? Attributes { get; set; }
        /// <summary>Dictionary name when <see cref="Attributes"/> is supplied.</summary>
        public string AttributeDictName { get; set; } = "attributes";
        /// <summary>Optional ordered list of attribute dictionaries written into <c>material.xml</c>.</summary>
        public IReadOnlyList<AttributeDict>? AttributeDicts { get; set; }
    }

    /// <summary>Drawing and naming properties for a VFF section plane.</summary>
    public sealed class VffSectionPlaneOptions
    {
        /// <summary>Optional section plane name.</summary>
        public string Name { get; set; } = "";
        /// <summary>Optional short symbol displayed on the section plane's corner markers.</summary>
        public string Symbol { get; set; } = "";
        /// <summary>Optional layer handle returned by <see cref="VffBuilder.AddLayer(string, ValueTuple{int, int, int, int}?, bool, IReadOnlyDictionary{string, object}?, string, IReadOnlyList{AttributeDict}?)"/>.</summary>
        public int? Layer { get; set; }
        /// <summary>Whether the section plane entity is hidden.</summary>
        public bool Hidden { get; set; }
        /// <summary>Whether the section plane entity is locked.</summary>
        public bool Locked { get; set; }
        /// <summary>Whether to mark this section plane active in the root model container.</summary>
        public bool Active { get; set; }
    }

    /// <summary>
    /// A curve handle returned by <see cref="VffBuilder.AddCircleCurve"/>.
    /// Implements <see cref="IReadOnlyList{T}"/> of 3D points so it can be passed directly in
    /// <see cref="VffBuilder.AddFace"/> or <see cref="VffBuilder.AddCircle"/> <c>holes</c> lists.
    /// </summary>
    public sealed class VffCurveHandle : IReadOnlyList<(double X, double Y, double Z)>
    {
        /// <summary>Ordered polygon vertices of the curve in owner-local inches.</summary>
        public IReadOnlyList<(double X, double Y, double Z)> Points { get; }
        /// <summary>Persistent entity ID of the curve (<c>0</c> if all segments reused existing edges).</summary>
        public int CurveId { get; }
        /// <summary>Persistent entity IDs of the curve's edges in order.</summary>
        public IReadOnlyList<int> EdgeIds { get; }

        /// <summary>Initializes a VFF curve handle.</summary>
        public VffCurveHandle(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int curveId,
            IReadOnlyList<int>? edgeIds = null)
        {
            Points = points ?? throw new ArgumentNullException(nameof(points));
            CurveId = curveId;
            EdgeIds = edgeIds ?? Array.Empty<int>();
        }

        /// <inheritdoc />
        public int Count => Points.Count;

        /// <inheritdoc />
        public (double X, double Y, double Z) this[int index] => Points[index];

        /// <inheritdoc />
        public IEnumerator<(double X, double Y, double Z)> GetEnumerator() => Points.GetEnumerator();

        IEnumerator IEnumerable.GetEnumerator() => Points.GetEnumerator();
    }

    public static partial class SkpCreate
    {
        /// <summary>
        /// Start building a new SketchUp 2021+ VFF <c>.skp</c> file from OpenSKP's code-built
        /// blank VFF document.
        /// </summary>
        public static VffBuilder NewVffFile(VffCreateOptions? options = null) => new VffBuilder(options);

        /// <summary>
        /// Start building a new SketchUp 2021+ VFF <c>.skp</c> file by extending an existing VFF
        /// <c>.skp</c> file on disk.
        /// </summary>
        public static VffBuilder NewVffFile(string templatePath, VffCreateOptions? options = null) =>
            new VffBuilder(templatePath, options);

        /// <summary>
        /// Start building a new SketchUp 2021+ VFF <c>.skp</c> file by extending existing VFF
        /// <c>.skp</c> bytes in memory.
        /// </summary>
        public static VffBuilder NewVffFile(byte[] templateBytes, VffCreateOptions? options = null) =>
            new VffBuilder(templateBytes, options);

        /// <summary>
        /// Start building a new SketchUp 2021+ VFF <c>.skp</c> file from a
        /// <see cref="BlankDocumentVff"/> instance.
        /// </summary>
        public static VffBuilder NewVffFile(BlankDocumentVff template, VffCreateOptions? options = null) =>
            new VffBuilder(template, options);

        /// <summary>Compute the 32-bit VFF integrity word implied by the embedded ZIP archive in <paramref name="data"/>.</summary>
        public static uint ComputeVffIntegrityWord(byte[] data) => VffBuilder.ComputeIntegrityWord(data);

        /// <summary>Read the 32-bit integrity word stored in <paramref name="data"/>'s 13-byte VFF header block.</summary>
        public static uint ReadStoredVffIntegrityWord(byte[] data) => VffBuilder.ReadStoredIntegrityWord(data);

        /// <summary>Return <c>true</c> when <paramref name="data"/>'s stored VFF header integrity word matches its ZIP archive.</summary>
        public static bool CheckVffIntegrity(byte[] data) => VffBuilder.CheckIntegrity(data);
    }

    internal static class VffCreateMath
    {
        internal const double ClineInfinite = 1e30;
        internal const double DefaultDimensionOffset = 10.0;

        internal static (byte R, byte G, byte B, byte A) ValidateRgba(
            (int R, int G, int B, int A) rgba,
            string fieldLabel = "rgba")
        {
            if (rgba.R < 0 || rgba.R > 255 || rgba.G < 0 || rgba.G > 255
                || rgba.B < 0 || rgba.B > 255 || rgba.A < 0 || rgba.A > 255)
            {
                throw new SkpWriteException($"{fieldLabel} must be 3 or 4 integers in 0-255");
            }
            return ((byte)rgba.R, (byte)rgba.G, (byte)rgba.B, (byte)rgba.A);
        }

        internal static string ImageExtension(byte[] image)
        {
            if (image.Length >= 8
                && image[0] == 0x89 && image[1] == 0x50 && image[2] == 0x4E && image[3] == 0x47
                && image[4] == 0x0D && image[5] == 0x0A && image[6] == 0x1A && image[7] == 0x0A)
            {
                return "png";
            }
            if (image.Length >= 3 && image[0] == 0xFF && image[1] == 0xD8 && image[2] == 0xFF)
            {
                return "jpg";
            }
            throw new SkpWriteException(
                "unrecognized image format - only PNG and JPEG textures are supported "
                + "(detected from the file's own magic bytes, not any extension)");
        }

        internal static string TextureEntryName(string rawName)
        {
            string name = rawName.Replace('/', '_').Replace('\\', '_').Replace('"', '_');
            if (name == "." || name == "..")
            {
                throw new SkpWriteException("a texture image name cannot be '.' or '..'");
            }
            for (int i = 0; i < name.Length; i++)
            {
                char ch = name[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= name.Length || !char.IsLowSurrogate(name[i + 1]))
                    {
                        throw new SkpWriteException(
                            $"texture file name contains a character a ZIP entry cannot hold: U+{(int)ch:X4}");
                    }
                    i++;
                    continue;
                }
                if (ch < 0x20 || char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException(
                        $"texture file name contains a character a ZIP entry cannot hold: U+{(int)ch:X4}");
                }
            }
            return name.Length > 0 ? name : "texture";
        }

        internal static string PathBasename(string filePath)
        {
            int slash = Math.Max(filePath.LastIndexOf('/'), filePath.LastIndexOf('\\'));
            return slash >= 0 ? filePath.Substring(slash + 1) : filePath;
        }

        private static readonly int[] WinGuidOrder = { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };

        internal static byte[] RandomUuidLeBytes()
        {
            var bytes = new byte[16];
            using (var rng = RandomNumberGenerator.Create())
            {
                rng.GetBytes(bytes);
            }
            bytes[6] = (byte)((bytes[6] & 0x0F) | 0x40);
            bytes[8] = (byte)((bytes[8] & 0x3F) | 0x80);
            var output = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                output[i] = bytes[WinGuidOrder[i]];
            }
            return output;
        }

        internal static byte[] ArchiveUuidBytes(string? value)
        {
            if (string.IsNullOrEmpty(value))
            {
                return RandomUuidLeBytes();
            }
            string v = value!;
            string hex;
            if (v.Length == 32)
            {
                hex = v;
            }
            else if (v.Length == 36 && v[8] == '-' && v[13] == '-' && v[18] == '-' && v[23] == '-')
            {
                hex = v.Substring(0, 8) + v.Substring(9, 4) + v.Substring(14, 4) + v.Substring(19, 4) + v.Substring(24, 12);
            }
            else
            {
                throw new SkpWriteException("GUID must contain 32 hex digits or use 8-4-4-4-12 notation");
            }
            var raw = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                if (!byte.TryParse(hex.Substring(i * 2, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out raw[i]))
                {
                    throw new SkpWriteException("GUID contains a non-hex digit");
                }
            }
            var output = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                output[i] = raw[WinGuidOrder[i]];
            }
            return output;
        }

        internal static IReadOnlyList<AttributeDict> ResolveAttributeDicts(
            IReadOnlyDictionary<string, object>? attributes,
            string attributeDictName,
            IReadOnlyList<AttributeDict>? attributeDicts)
        {
            bool hasAttributes = attributes != null && attributes.Count > 0;
            bool hasAttributeDicts = attributeDicts != null && attributeDicts.Count > 0;
            if (hasAttributes && hasAttributeDicts)
            {
                throw new SkpWriteException("pass either attributes/attributeDictName or attributeDicts, not both");
            }
            if (hasAttributes)
            {
                return new[] { new AttributeDict(attributeDictName, attributes!) };
            }
            if (hasAttributeDicts)
            {
                return attributeDicts!;
            }
            return Array.Empty<AttributeDict>();
        }

        internal static (double X, double Y, double Z) FinitePoint3((double X, double Y, double Z) pt, string caller)
        {
            if (!VffTlv.IsFinite(pt.X) || !VffTlv.IsFinite(pt.Y) || !VffTlv.IsFinite(pt.Z))
            {
                throw new SkpWriteException($"{caller}: coordinates must be finite");
            }
            return pt;
        }

        internal static List<(double X, double Y, double Z)> PointsList(
            IReadOnlyList<(double X, double Y, double Z)> points,
            string label)
        {
            if (points == null)
            {
                throw new SkpWriteException($"{label} points must not be null");
            }
            var output = new List<(double X, double Y, double Z)>(points.Count);
            for (int i = 0; i < points.Count; i++)
            {
                var pt = points[i];
                if (!VffTlv.IsFinite(pt.X) || !VffTlv.IsFinite(pt.Y) || !VffTlv.IsFinite(pt.Z))
                {
                    throw new SkpWriteException($"{label} point coordinate must be finite, got ({pt.X}, {pt.Y}, {pt.Z})");
                }
                output.Add(pt);
            }
            return output;
        }

        internal static (double X, double Y, double Z) NormalizedCurveVector((double X, double Y, double Z) pt)
        {
            double length = Math.Sqrt(VffTlv.Sum3(pt.X * pt.X, pt.Y * pt.Y, pt.Z * pt.Z));
            if (!VffTlv.IsFinite(length) || length < 1e-12)
            {
                throw new SkpWriteException("a curve normal must not be the zero vector");
            }
            return (pt.X / length, pt.Y / length, pt.Z / length);
        }

        internal static (double X, double Y, double Z) Cross3(
            (double X, double Y, double Z) a,
            (double X, double Y, double Z) b)
        {
            return (
                a.Y * b.Z - a.Z * b.Y,
                a.Z * b.X - a.X * b.Z,
                a.X * b.Y - a.Y * b.X);
        }

        internal static ((double X, double Y, double Z) U, (double X, double Y, double Z) W) CircleBasis(
            (double X, double Y, double Z) normal)
        {
            var seed = Math.Abs(normal.Z) < 0.9 ? (X: 0.0, Y: 0.0, Z: 1.0) : (X: 1.0, Y: 0.0, Z: 0.0);
            double dot = VffTlv.Sum3(seed.X * normal.X, seed.Y * normal.Y, seed.Z * normal.Z);
            var uRaw = (X: seed.X - dot * normal.X, Y: seed.Y - dot * normal.Y, Z: seed.Z - dot * normal.Z);
            double uLen = Math.Sqrt(VffTlv.Sum3(uRaw.X * uRaw.X, uRaw.Y * uRaw.Y, uRaw.Z * uRaw.Z));
            var u = (X: uRaw.X / uLen, Y: uRaw.Y / uLen, Z: uRaw.Z / uLen);
            var wRaw = Cross3(normal, u);
            double wLen = Math.Sqrt(VffTlv.Sum3(wRaw.X * wRaw.X, wRaw.Y * wRaw.Y, wRaw.Z * wRaw.Z));
            var w = (X: wRaw.X / wLen, Y: wRaw.Y / wLen, Z: wRaw.Z / wLen);
            return (u, w);
        }

        internal static List<(double X, double Y, double Z)> BuildCirclePoints(
            (double X, double Y, double Z) centre,
            int numSegments,
            double radius,
            (double X, double Y, double Z) u,
            (double X, double Y, double Z) w)
        {
            var pts = new List<(double X, double Y, double Z)>(numSegments);
            for (int i = 0; i < numSegments; i++)
            {
                double angle = (2.0 * Math.PI * i) / numSegments;
                double c = Math.Cos(angle);
                double s = Math.Sin(angle);
                pts.Add((
                    centre.X + radius * (c * u.X + s * w.X),
                    centre.Y + radius * (c * u.Y + s * w.Y),
                    centre.Z + radius * (c * u.Z + s * w.Z)));
            }
            return pts;
        }

        internal static List<(double X, double Y, double Z)> BuildArcPoints(
            (double X, double Y, double Z) centre,
            int numSegments,
            double radius,
            (double X, double Y, double Z) u,
            (double X, double Y, double Z) w,
            double startAngle,
            double endAngle)
        {
            var pts = new List<(double X, double Y, double Z)>(numSegments + 1);
            for (int i = 0; i <= numSegments; i++)
            {
                double angle = startAngle + ((endAngle - startAngle) * i) / numSegments;
                double c = Math.Cos(angle);
                double s = Math.Sin(angle);
                pts.Add((
                    centre.X + radius * (c * u.X + s * w.X),
                    centre.Y + radius * (c * u.Y + s * w.Y),
                    centre.Z + radius * (c * u.Z + s * w.Z)));
            }
            return pts;
        }

        internal static ((double X, double Y, double Z) Centre,
            (double X, double Y, double Z) UnitNormal,
            (double X, double Y, double Z) U,
            (double X, double Y, double Z) W,
            List<(double X, double Y, double Z)> Points)
            ComputeCurvePoints(
                (double X, double Y, double Z) center,
                (double X, double Y, double Z) normal,
                double radius,
                int numSegments,
                double? startAngle = null,
                double? endAngle = null)
        {
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            if (!VffTlv.IsFinite(center.X) || !VffTlv.IsFinite(center.Y) || !VffTlv.IsFinite(center.Z))
            {
                throw new SkpWriteException("a curve centre must contain only finite numbers");
            }
            if (!VffTlv.IsFinite(radius))
            {
                throw new SkpWriteException("a curve radius must be finite");
            }
            if (radius <= 0.0)
            {
                throw new SkpWriteException($"a curve radius must be positive, got {radius}");
            }
            var unitNormal = NormalizedCurveVector(normal);
            var (u, w) = CircleBasis(unitNormal);
            List<(double X, double Y, double Z)> points;
            if (!startAngle.HasValue || !endAngle.HasValue)
            {
                points = BuildCirclePoints(center, numSegments, radius, u, w);
            }
            else
            {
                if (!VffTlv.IsFinite(startAngle.Value) || !VffTlv.IsFinite(endAngle.Value))
                {
                    throw new SkpWriteException("arc angles must contain only finite numbers");
                }
                points = BuildArcPoints(center, numSegments, radius, u, w, startAngle.Value, endAngle.Value);
            }
            for (int i = 0; i < points.Count; i++)
            {
                var pt = points[i];
                if (!VffTlv.IsFinite(pt.X) || !VffTlv.IsFinite(pt.Y) || !VffTlv.IsFinite(pt.Z))
                {
                    throw new SkpWriteException(
                        "curve points overflowed to a non-finite coordinate; use a smaller centre, radius or angle");
                }
            }
            return (center, unitNormal, u, w, points);
        }

        internal static double[] BuildArcFrame(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            (double X, double Y, double Z) u,
            (double X, double Y, double Z) w,
            double startAngle,
            double endAngle)
        {
            double offset = -(normal.X * center.X + normal.Y * center.Y + normal.Z * center.Z);
            return new[]
            {
                center.X, center.Y, center.Z,
                normal.X, normal.Y, normal.Z,
                offset,
                radius * u.X, radius * u.Y, radius * u.Z,
                radius * w.X, radius * w.Y, radius * w.Z,
                radius,
                startAngle,
                endAngle,
            };
        }

        internal static (double Nx, double Ny, double Nz, double D) PlaneFromPolygon(
            IReadOnlyList<(double X, double Y, double Z)> points)
        {
            int n = points.Count;
            double nx = 0.0, ny = 0.0, nz = 0.0;
            for (int i = 0; i < n; i++)
            {
                var p0 = points[i];
                var p1 = points[(i + 1) % n];
                nx += (p0.Y - p1.Y) * (p0.Z + p1.Z);
                ny += (p0.Z - p1.Z) * (p0.X + p1.X);
                nz += (p0.X - p1.X) * (p0.Y + p1.Y);
            }
            double length = Math.Sqrt(nx * nx + ny * ny + nz * nz);
            if (length < 1e-9)
            {
                throw new SkpWriteException("face points are collinear or degenerate; cannot compute a plane");
            }
            nx /= length;
            ny /= length;
            nz /= length;
            double cx = 0.0, cy = 0.0, cz = 0.0;
            for (int i = 0; i < n; i++)
            {
                cx += points[i].X;
                cy += points[i].Y;
                cz += points[i].Z;
            }
            cx /= n;
            cy /= n;
            cz /= n;
            double d = nx * cx + ny * cy + nz * cz;
            double span = MaxSpan(points);
            double tol = Math.Max(span, 1.0) * 1e-6;
            for (int i = 0; i < n; i++)
            {
                var p = points[i];
                double dist = nx * p.X + ny * p.Y + nz * p.Z - d;
                if (Math.Abs(dist) > tol)
                {
                    throw new SkpWriteException(
                        $"face points are not coplanar (point ({p.X}, {p.Y}, {p.Z}) is {Math.Abs(dist)} units "
                        + "off the fitted plane) - openskp only supports planar faces");
                }
            }
            return (nx, ny, nz, d);
        }

        internal static bool IsCoplanar(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            int n = points.Count;
            double nx = 0.0, ny = 0.0, nz = 0.0;
            for (int i = 0; i < n; i++)
            {
                var p0 = points[i];
                var p1 = points[(i + 1) % n];
                nx += (p0.Y - p1.Y) * (p0.Z + p1.Z);
                ny += (p0.Z - p1.Z) * (p0.X + p1.X);
                nz += (p0.X - p1.X) * (p0.Y + p1.Y);
            }
            double length = Math.Sqrt(nx * nx + ny * ny + nz * nz);
            if (length < 1e-9)
            {
                throw new SkpWriteException("face points are collinear or degenerate; cannot compute a plane");
            }
            nx /= length;
            ny /= length;
            nz /= length;
            double cx = 0.0, cy = 0.0, cz = 0.0;
            for (int i = 0; i < n; i++)
            {
                cx += points[i].X;
                cy += points[i].Y;
                cz += points[i].Z;
            }
            cx /= n;
            cy /= n;
            cz /= n;
            double d = nx * cx + ny * cy + nz * cz;
            double span = MaxSpan(points);
            double tol = Math.Max(span, 1.0) * 1e-6;
            for (int i = 0; i < n; i++)
            {
                var p = points[i];
                if (Math.Abs(nx * p.X + ny * p.Y + nz * p.Z - d) > tol) return false;
            }
            return true;
        }

        internal static double MaxSpan(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
            double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
            double minZ = double.PositiveInfinity, maxZ = double.NegativeInfinity;
            for (int i = 0; i < points.Count; i++)
            {
                var p = points[i];
                if (p.X < minX) minX = p.X;
                if (p.X > maxX) maxX = p.X;
                if (p.Y < minY) minY = p.Y;
                if (p.Y > maxY) maxY = p.Y;
                if (p.Z < minZ) minZ = p.Z;
                if (p.Z > maxZ) maxZ = p.Z;
            }
            return Math.Max(maxX - minX, Math.Max(maxY - minY, maxZ - minZ));
        }

        internal static int EdgeFlags(bool hidden, bool soft, bool smooth) =>
            0x06 | (hidden ? 0x01 : 0) | (soft ? 0x08 : 0) | (smooth ? 0x10 : 0);

        internal static double[] RotationMatrix3x3((double X, double Y, double Z) axis, double angleRadians)
        {
            double length = Math.Sqrt(axis.X * axis.X + axis.Y * axis.Y + axis.Z * axis.Z);
            if (length < 1e-9)
            {
                throw new SkpWriteException("rotation axis must not be the zero vector");
            }
            double x = axis.X / length;
            double y = axis.Y / length;
            double z = axis.Z / length;
            double c = Math.Cos(angleRadians);
            double s = Math.Sin(angleRadians);
            double t = 1.0 - c;
            return new[]
            {
                t * x * x + c, t * x * y - s * z, t * x * z + s * y,
                t * x * y + s * z, t * y * y + c, t * y * z - s * x,
                t * x * z - s * y, t * y * z + s * x, t * z * z + c,
            };
        }

        internal static double[] Matrix13(
            (double X, double Y, double Z) translation,
            double[]? matrix3x3,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation)
        {
            if (matrix3x3 != null && rotation.HasValue)
            {
                throw new SkpWriteException(
                    "pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3");
            }
            double[] resolved;
            if (rotation.HasValue)
            {
                var (axis, angleRadians) = rotation.Value;
                if (!VffTlv.IsFinite(axis.X) || !VffTlv.IsFinite(axis.Y) || !VffTlv.IsFinite(axis.Z)
                    || !VffTlv.IsFinite(angleRadians))
                {
                    throw new SkpWriteException("rotation axis and angle must contain only finite numbers");
                }
                resolved = RotationMatrix3x3(axis, angleRadians);
            }
            else if (matrix3x3 == null)
            {
                resolved = new[] { 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0 };
            }
            else
            {
                if (matrix3x3.Length != 9)
                {
                    throw new SkpWriteException("matrix3x3 must be nine finite numbers");
                }
                for (int i = 0; i < 9; i++)
                {
                    if (!VffTlv.IsFinite(matrix3x3[i]))
                    {
                        throw new SkpWriteException("matrix3x3 must contain only finite numbers");
                    }
                }
                resolved = matrix3x3;
            }
            if (!VffTlv.IsFinite(translation.X) || !VffTlv.IsFinite(translation.Y) || !VffTlv.IsFinite(translation.Z))
            {
                throw new SkpWriteException("translation must contain only finite numbers");
            }
            return new[]
            {
                resolved[0], resolved[1], resolved[2],
                resolved[3], resolved[4], resolved[5],
                resolved[6], resolved[7], resolved[8],
                translation.X, translation.Y, translation.Z, 1.0,
            };
        }

        internal static void CheckNoUnpairedSurrogate(string text, string label)
        {
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= text.Length || !char.IsLowSurrogate(text[i + 1]))
                    {
                        throw new SkpWriteException($"{label} contains an unpaired UTF-16 surrogate");
                    }
                    i++;
                }
                else if (char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException($"{label} contains an unpaired UTF-16 surrogate");
                }
            }
        }

        internal static void ValidateSectionNames(string name, string symbol)
        {
            if (name == null) throw new SkpWriteException("addSectionPlane: name must be a string");
            if (symbol == null) throw new SkpWriteException("addSectionPlane: symbol must be a string");
            CheckNoUnpairedSurrogate(name, "addSectionPlane: name");
            CheckNoUnpairedSurrogate(symbol, "addSectionPlane: symbol");
        }

        internal static string ValidateDimensionText(string text)
        {
            if (text == null) throw new SkpWriteException("addDimension: text must be a string");
            CheckNoUnpairedSurrogate(text, "addDimension: text");
            return text;
        }

        internal static ((double X, double Y, double Z) Point,
            (double X, double Y, double Z) LabelPoint,
            (double X, double Y)? Screen,
            int LeaderType,
            int ArrowType,
            bool DisplayLeader)
            PrepareTextParams(
                string text,
                (double X, double Y, double Z) point,
                (double X, double Y, double Z) leader,
                int leaderType,
                int arrowType,
                (double X, double Y)? screenPosition,
                bool displayLeader)
        {
            if (text == null) throw new SkpWriteException("addText: text must be a string");
            CheckNoUnpairedSurrogate(text, "addText: text");
            var p = FinitePoint3(point, "addText");
            var lb = FinitePoint3(leader, "addText");
            if (leaderType < 0 || leaderType > 2 || arrowType < 0 || arrowType > 4)
            {
                throw new SkpWriteException("addText invalid leader or arrow type");
            }
            (double X, double Y)? screen = null;
            if (screenPosition.HasValue)
            {
                var sp = screenPosition.Value;
                if (!VffTlv.IsFinite(sp.X) || !VffTlv.IsFinite(sp.Y)
                    || sp.X < 0.0 || sp.X > 1.0 || sp.Y < 0.0 || sp.Y > 1.0)
                {
                    throw new SkpWriteException("addText screen position must be between zero and one");
                }
                screen = sp;
            }
            int effLeaderType = screenPosition.HasValue ? 0 : (leaderType == 0 ? 2 : leaderType);
            bool effDisplayLeader = displayLeader && (screenPosition.HasValue || leaderType != 0);
            return (p, lb, screen, effLeaderType, arrowType, effDisplayLeader);
        }

        internal static ((double X, double Y, double Z) A,
            (double X, double Y, double Z) B,
            (double X, double Y, double Z) Normal,
            (double X, double Y, double Z) XAxis,
            double Scalar,
            uint Axis)
            PrepareDimensionParams(
                (double X, double Y, double Z) p1,
                (double X, double Y, double Z) p2,
                double? offsetScalar,
                (double X, double Y, double Z)? offsetVector)
        {
            var k1 = FinitePoint3(p1, "addDimension");
            var k2 = FinitePoint3(p2, "addDimension");
            if (offsetVector.HasValue)
            {
                var ov = FinitePoint3(offsetVector.Value, "addDimension");
                if (k1.X == k2.X && k1.Y == k2.Y && k1.Z == k2.Z)
                {
                    throw new SkpWriteException("addDimension endpoints coincide");
                }
                double dx = k2.X - k1.X;
                double dy = k2.Y - k1.Y;
                double dz = k2.Z - k1.Z;
                double length = VffTlv.Hypot3(dx, dy, dz);
                if (!VffTlv.IsFinite(length) || length == 0.0)
                {
                    throw new SkpWriteException("addDimension segment length must be finite and nonzero");
                }
                var xaxis = (X: dx / length, Y: dy / length, Z: dz / length);
                double nx = xaxis.Y * ov.Z - xaxis.Z * ov.Y;
                double ny = xaxis.Z * ov.X - xaxis.X * ov.Z;
                double nz = xaxis.X * ov.Y - xaxis.Y * ov.X;
                double scalar = VffTlv.Hypot3(nx, ny, nz);
                if (!VffTlv.IsFinite(scalar))
                {
                    throw new SkpWriteException("addDimension offset must be finite");
                }
                (double X, double Y, double Z) normal;
                if (scalar > 0.0)
                {
                    normal = (nx / scalar, ny / scalar, nz / scalar);
                }
                else
                {
                    var seed = Math.Abs(xaxis.Z) < 0.9 ? (X: 0.0, Y: 0.0, Z: 1.0) : (X: 0.0, Y: 1.0, Z: 0.0);
                    double cx = xaxis.Y * seed.Z - xaxis.Z * seed.Y;
                    double cy = xaxis.Z * seed.X - xaxis.X * seed.Z;
                    double cz = xaxis.X * seed.Y - xaxis.Y * seed.X;
                    double clen = VffTlv.Hypot3(cx, cy, cz);
                    normal = (cx / clen, cy / clen, cz / clen);
                }
                return (k1, k2, normal, xaxis, scalar, 1u);
            }
            double s = offsetScalar ?? DefaultDimensionOffset;
            if (!VffTlv.IsFinite(s))
            {
                throw new SkpWriteException("addDimension coordinates must be finite");
            }
            if (k1.X == k2.X && k1.Y == k2.Y && k1.Z == k2.Z)
            {
                throw new SkpWriteException("addDimension endpoints coincide");
            }
            return (k1, k2, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), s, 0u);
        }

        internal static ((double X, double Y, double Z) Point,
            (double X, double Y, double Z) Direction,
            double StartParam,
            double EndParam)
            ResolveConstructionLineParams(
                (double X, double Y, double Z) point,
                (double X, double Y, double Z)? point2,
                (double X, double Y, double Z)? direction)
        {
            var p = FinitePoint3(point, "addConstructionLine");
            if (point2.HasValue == direction.HasValue)
            {
                throw new SkpWriteException("addConstructionLine: pass exactly one of point2 or direction");
            }
            if (point2.HasValue)
            {
                var p2 = FinitePoint3(point2.Value, "addConstructionLine");
                double dx = p2.X - p.X;
                double dy = p2.Y - p.Y;
                double dz = p2.Z - p.Z;
                double length = VffTlv.Hypot3(dx, dy, dz);
                if (!VffTlv.IsFinite(length) || length == 0.0)
                {
                    throw new SkpWriteException("addConstructionLine: point and point2 coincide");
                }
                return (p, (dx / length, dy / length, dz / length), 0.0, length);
            }
            var d = FinitePoint3(direction!.Value, "addConstructionLine");
            double dlen = VffTlv.Hypot3(d.X, d.Y, d.Z);
            if (!VffTlv.IsFinite(dlen) || dlen == 0.0)
            {
                throw new SkpWriteException("addConstructionLine: direction must be finite and nonzero");
            }
            return (p, (d.X / dlen, d.Y / dlen, d.Z / dlen), -ClineInfinite, ClineInfinite);
        }

        internal static (double X, double Y, double Z) DefaultUpClassic(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target)
        {
            double dx = target.X - eye.X;
            double dy = target.Y - eye.Y;
            double dz = target.Z - eye.Z;
            double n = Math.Sqrt(VffTlv.Sum3(dx * dx, dy * dy, dz * dz));
            if (n == 0.0)
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            double d0 = dx / n;
            double d1 = dy / n;
            double d2 = dz / n;
            double ux = -d2 * d0;
            double uy = -d2 * d1;
            double uz = 1.0 - d2 * d2;
            double un = Math.Sqrt(VffTlv.Sum3(ux * ux, uy * uy, uz * uz));
            if (un < 1e-9)
            {
                return (0.0, 1.0, 0.0);
            }
            return (ux / un, uy / un, uz / un);
        }
    }

    internal sealed class VffGroupPlacementSpec
    {
        public string Name = "";
        public (double X, double Y, double Z) Translation;
        public double[]? Matrix3x3;
        public ((double X, double Y, double Z) Axis, double AngleRadians)? Rotation;
        public int? Material;
        public int? Layer;
        public bool Hidden;
        public IReadOnlyList<AttributeDict> Attributes = Array.Empty<AttributeDict>();
    }

    /// <summary>
    /// A SketchUp 2021+ VFF component or group definition under construction.
    /// Use inside a <c>using</c> block or call <see cref="Close"/> explicitly before placing
    /// instances or saving the model.
    /// </summary>
    public class VffComponentDefinitionBuilder : IDisposable
    {
        /// <summary>Unique name of this definition.</summary>
        public string Name { get; }
        /// <summary>Definition kind (<c>0</c> = component, <c>1</c> = group).</summary>
        public int Kind { get; }

        internal readonly VffBuilder Builder;
        internal readonly VffEntityEditor Editor;
        private readonly VffEntityEditor? _owner;
        private readonly VffComponentDefinitionBuilder? _parent;
        internal readonly HashSet<VffComponentDefinitionBuilder> Children = new HashSet<VffComponentDefinitionBuilder>();
        private readonly VffGroupPlacementSpec? _placement;
        private readonly int _containerId;
        private bool _closed;
        private int? _placedInstanceId;
        private readonly bool _alwaysFacesCamera;
        private readonly bool _shadowsFaceSun;
        private readonly byte[]? _guid;

        internal VffComponentDefinitionBuilder(
            VffBuilder builder,
            string name,
            int kind = 0,
            VffEntityEditor? owner = null,
            VffGroupPlacementSpec? placement = null,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false,
            byte[]? guid = null,
            VffComponentDefinitionBuilder? parent = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            Builder = builder;
            Name = name;
            Kind = kind;
            _owner = owner;
            _parent = parent;
            _placement = placement;
            _alwaysFacesCamera = alwaysFacesCamera;
            _shadowsFaceSun = shadowsFaceSun;
            _guid = guid;

            builder.OpenDefinitions.Add(this);
            _parent?.Children.Add(this);
            _containerId = builder.Template.AllocId();
            Editor = new VffEntityEditor(builder.Template, container: null, containerId: _containerId, attributes: attributeDicts);
        }

        private void EnsureOpen()
        {
            if (_closed)
            {
                throw new SkpWriteException("this definition is already closed");
            }
        }

        internal bool IsClosed => _closed;

        /// <summary>Persistent entity ID of the closed definition's container (<c>0x1388</c>).</summary>
        public int Id
        {
            get
            {
                if (!_closed)
                {
                    throw new SkpWriteException("definition is still open");
                }
                return _containerId;
            }
        }

        /// <summary>Compatibility alias for <see cref="Id"/> matching classic <see cref="ComponentDefinitionBuilder.Slot"/>.</summary>
        public int Slot => Id;

        /// <summary>Entity ID of the group placement emitted when a <see cref="VffGroupBuilder"/> closes, or <c>null</c>.</summary>
        public int? InstanceId => _placedInstanceId;

        /// <summary>Whether this definition represents a group (<see cref="Kind"/> == <c>1</c>).</summary>
        public bool IsGroup => Kind == 1;

        /// <summary>Definition-local <c>[minX, minY, minZ, maxX, maxY, maxZ]</c> bounds accumulated so far, or <c>null</c>.</summary>
        public double[]? Bounds => Editor.Bounds;

        /// <summary>Add a planar polygonal face (optionally with holes, materials, UVs, and attributes) to this definition.</summary>
        public void AddFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material = null,
            int? layer = null,
            int? backMaterial = null,
            bool hidden = false,
            bool softEdges = false,
            bool smoothEdges = false,
            bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            bool autoTriangulate = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            EnsureOpen();
            Builder.AddFaceTo(
                Editor, points, material, layer, backMaterial, hidden,
                softEdges, smoothEdges, hiddenEdges, frontUv, backUv,
                attributes, attributeDictName, attributeDicts, autoTriangulate, holes);
        }

        /// <summary>Add a closed circular curve (edges only, no face) and return its <see cref="VffCurveHandle"/>.</summary>
        public VffCurveHandle AddCircleCurve(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments = 24,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false)
        {
            EnsureOpen();
            return Builder.WriteCircleCurve(
                Editor, center, normal, radius, numSegments,
                VffCreateMath.EdgeFlags(hiddenEdges, softEdges, smoothEdges));
        }

        /// <summary>Add a circular face backed by a true SketchUp <c>ArcCurve</c> to this definition.</summary>
        public void AddCircle(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments = 24,
            int? material = null,
            int? layer = null,
            int? backMaterial = null,
            bool hidden = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            EnsureOpen();
            Builder.AddCircleTo(
                Editor, center, normal, radius, numSegments,
                material, layer, backMaterial, hidden, frontUv, backUv,
                attributes, attributeDictName, attributeDicts, holes);
        }

        /// <summary>Add a partial open arc (<c>ArcCurve</c>, edges only) to this definition.</summary>
        public void AddArc(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            double startAngle,
            double endAngle,
            int numSegments = 24,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false)
        {
            EnsureOpen();
            Builder.AddArcTo(
                Editor, center, normal, radius, startAngle, endAngle, numSegments,
                hiddenEdges, softEdges, smoothEdges);
        }

        /// <summary>Add a freeform polyline curve (<c>Curve</c>, edges only) to this definition.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            bool closed = false,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false,
            int? layer = null)
        {
            EnsureOpen();
            Builder.AddPolylineTo(Editor, points, closed, hiddenEdges, softEdges, smoothEdges, layer);
        }

        /// <summary>Add a freeform polyline curve configured with <see cref="PolylineOptions"/> to this definition.</summary>
        public void AddPolyline(IReadOnlyList<(double X, double Y, double Z)> points, PolylineOptions options)
        {
            var opts = options ?? new PolylineOptions();
            AddPolyline(points, opts.Closed, opts.HiddenEdges, opts.SoftEdges, opts.SmoothEdges, opts.Layer);
        }

        /// <summary>Add a leader or screen text annotation to this definition.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? leader = null,
            int? layer = null,
            bool hidden = false,
            int leaderType = 2,
            int arrowType = 3,
            (double X, double Y)? screenPosition = null,
            bool displayLeader = true)
        {
            EnsureOpen();
            Builder.AddTextTo(
                Editor, text, point, leader ?? (15.0, 15.0, 15.0),
                layer, hidden, leaderType, arrowType, screenPosition, displayLeader);
        }

        /// <summary>Add a leader or screen text annotation configured with <see cref="TextOptions"/> to this definition.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            TextOptions options)
        {
            var opts = options ?? new TextOptions();
            AddText(text, point, leader, opts.Layer, opts.Hidden, opts.LeaderType, opts.ArrowType, opts.ScreenPosition, opts.DisplayLeader);
        }

        /// <summary>Add a free linear dimension with a scalar perpendicular <paramref name="offset"/> to this definition.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset = 10.0,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            EnsureOpen();
            Builder.AddDimensionTo(Editor, p1, p2, offset, null, layer, hidden, text);
        }

        /// <summary>Add a free linear dimension with a scalar <paramref name="offset"/> and <see cref="DimensionOptions"/> to this definition.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offset, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Add a free linear dimension with a 3D <paramref name="offsetVector"/> to this definition.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            EnsureOpen();
            Builder.AddDimensionTo(Editor, p1, p2, null, offsetVector, layer, hidden, text);
        }

        /// <summary>Add a free linear dimension with a 3D <paramref name="offsetVector"/> and <see cref="DimensionOptions"/> to this definition.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offsetVector, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Add a bounded (<paramref name="point2"/>) or unbounded (<paramref name="direction"/>) construction line to this definition.</summary>
        public void AddConstructionLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2 = null,
            (double X, double Y, double Z)? direction = null,
            int? layer = null,
            bool hidden = false)
        {
            EnsureOpen();
            Builder.AddConstructionLineTo(Editor, point, point2, direction, layer, hidden);
        }

        /// <summary>Add a construction point to this definition.</summary>
        public void AddConstructionPoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false)
        {
            EnsureOpen();
            Builder.AddConstructionPointTo(Editor, position, layer, hidden);
        }

        /// <summary>Add a section plane to this definition.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            string name = "",
            string symbol = "",
            int? layer = null,
            bool hidden = false,
            bool locked = false)
        {
            EnsureOpen();
            Builder.AddSectionPlaneTo(Editor, point, normal, name, symbol, layer, hidden, locked, active: false);
        }

        /// <summary>Add a section plane configured with <see cref="SectionPlaneOptions"/> to this definition.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            SectionPlaneOptions options)
        {
            var opts = options ?? new SectionPlaneOptions();
            AddSectionPlane(point, normal, "", "", opts.Layer, opts.Hidden, opts.Locked);
        }

        /// <summary>Place a nested component instance of an already-closed <paramref name="definition"/> inside this definition.</summary>
        public void AddInstance(
            VffComponentDefinitionBuilder definition,
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            EnsureOpen();
            if (ReferenceEquals(definition, this))
            {
                throw new SkpWriteException($"component definition \"{Name}\" cannot nest an instance of itself");
            }
            Builder.CheckPlacement(definition, translation, matrix3x3, rotation, material, layer);
            var resolvedAttrs = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            Editor.AddInstance(
                definition.Id,
                VffCreateMath.Matrix13(translation, matrix3x3, rotation),
                definition.Bounds,
                name ?? definition.Name,
                material,
                layer,
                hidden,
                resolvedAttrs);
        }

        /// <summary>Place a nested group instance of an already-closed <paramref name="definition"/> inside this definition.</summary>
        public void AddGroupInstance(
            VffComponentDefinitionBuilder definition,
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            EnsureOpen();
            if (ReferenceEquals(definition, this))
            {
                throw new SkpWriteException($"component definition \"{Name}\" cannot nest a group instance of itself");
            }
            Builder.CheckPlacement(definition, translation, matrix3x3, rotation, material, layer);
            var resolvedAttrs = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            Editor.AddGroup(
                definition.Id,
                VffCreateMath.Matrix13(translation, matrix3x3, rotation),
                definition.Bounds,
                name ?? definition.Name,
                material,
                layer,
                hidden,
                resolvedAttrs);
        }

        /// <summary>Start an inline nested group inside this definition; emits its placement when closed or disposed.</summary>
        public VffGroupBuilder AddGroup(
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            EnsureOpen();
            return Builder.StartGroupIn(
                Editor, this, name, translation, matrix3x3, rotation,
                material, layer, attributes, attributeDictName, hidden, attributeDicts);
        }

        /// <summary>Finalize this definition (and emit its group placement if this is a <see cref="VffGroupBuilder"/>).</summary>
        public VffComponentDefinitionBuilder Close()
        {
            if (!_closed)
            {
                if (Children.Count > 0)
                {
                    VffComponentDefinitionBuilder? child = null;
                    foreach (var c in Children)
                    {
                        child = c;
                        break;
                    }
                    throw new SkpWriteException(
                        $"component definition \"{Name}\" has an open group or definition "
                        + $"\"{child!.Name}\" - close it before closing \"{Name}\"");
                }
                if (_parent != null && _parent._closed)
                {
                    throw new SkpWriteException(
                        $"component definition \"{_parent.Name}\" is already closed - "
                        + $"cannot close \"{Name}\" after it");
                }
                Editor.FinalizeContainer();
                Builder.Template.AddDefinition(
                    Editor.Container,
                    Name,
                    _containerId,
                    Kind,
                    _guid,
                    _alwaysFacesCamera,
                    _shadowsFaceSun);
                _closed = true;
                Builder.OpenDefinitions.Remove(this);
                _parent?.Children.Remove(this);
                if (_placement != null && _owner != null)
                {
                    _placedInstanceId = _owner.AddGroup(
                        _containerId,
                        VffCreateMath.Matrix13(_placement.Translation, _placement.Matrix3x3, _placement.Rotation),
                        Bounds,
                        _placement.Name,
                        _placement.Material,
                        _placement.Layer,
                        _placement.Hidden,
                        _placement.Attributes);
                }
            }
            return this;
        }

        /// <inheritdoc />
        public void Dispose() => Close();
    }

    /// <summary>A VFF group definition (<see cref="VffComponentDefinitionBuilder.Kind"/> == <c>1</c>) whose placement is emitted automatically when closed or disposed.</summary>
    public sealed class VffGroupBuilder : VffComponentDefinitionBuilder
    {
        internal VffGroupBuilder(
            VffBuilder builder,
            string? name,
            VffEntityEditor owner,
            VffGroupPlacementSpec placement,
            VffComponentDefinitionBuilder? parent = null)
            : base(
                builder,
                FinalizeGroupName(builder, name, placement),
                kind: 1,
                owner: owner,
                placement: placement,
                parent: parent)
        {
        }

        private static string FinalizeGroupName(VffBuilder builder, string? name, VffGroupPlacementSpec placement)
        {
            string definitionName = builder.UniqueDefinitionName(string.IsNullOrEmpty(name) ? "Group" : name!);
            placement.Name = definitionName;
            return definitionName;
        }
    }

    /// <summary>
    /// Native SketchUp 2021+ VFF <c>.skp</c> file writer.
    /// Construct via <see cref="SkpCreate.NewVffFile(VffCreateOptions?)"/> or <c>new VffBuilder(...)</c>.
    /// </summary>
    public sealed class VffBuilder
    {
        internal readonly VffTemplate Template;
        internal readonly VffEntityEditor Root;
        internal readonly HashSet<VffComponentDefinitionBuilder> OpenDefinitions =
            new HashSet<VffComponentDefinitionBuilder>();
        private readonly HashSet<string> _definitionNames = new HashSet<string>(StringComparer.Ordinal);

        /// <summary>Every material registered so far (plus any materials in the template), keyed by material name.</summary>
        public Dictionary<string, int> MaterialsByName { get; }

        /// <summary>Every tag/layer registered so far (plus <c>Layer0</c> and any tags in the template), keyed by tag name.</summary>
        public Dictionary<string, int> LayersByName { get; }

        /// <summary>Start a new VFF builder from OpenSKP's code-built blank 2021+ VFF document.</summary>
        public VffBuilder(VffCreateOptions? options = null)
            : this(BlankDocumentVffBuilder.BuildBlankVff(), options)
        {
        }

        /// <summary>Start a new VFF builder from a <see cref="BlankDocumentVff"/> instance.</summary>
        public VffBuilder(BlankDocumentVff template, VffCreateOptions? options = null)
        {
            if (template == null) throw new SkpWriteException("VFF template must not be null");
            var internalOpts = BuildInternalOptions(options);
            try
            {
                Template = new VffTemplate(template, internalOpts);
                Root = new VffEntityEditor(Template, container: Template.RootContainer);
            }
            catch (SkpWriteException ex)
            {
                throw new SkpWriteException($"cannot use VFF template: {ex.Message}");
            }
            catch (Exception ex)
            {
                throw new SkpWriteException($"cannot use VFF template: {ex.Message}");
            }
            MaterialsByName = new Dictionary<string, int>(Template.Materials, StringComparer.Ordinal);
            LayersByName = new Dictionary<string, int>(Template.Layers, StringComparer.Ordinal);
            PopulateExistingDefinitions();
            ApplyInitialModelAttributes(options);
        }

        /// <summary>Start a new VFF builder extending existing VFF <c>.skp</c> bytes in memory.</summary>
        public VffBuilder(byte[] templateBytes, VffCreateOptions? options = null)
        {
            if (templateBytes == null) throw new SkpWriteException("VFF template bytes must not be null");
            var internalOpts = BuildInternalOptions(options);
            try
            {
                Template = new VffTemplate(templateBytes, internalOpts);
                Root = new VffEntityEditor(Template, container: Template.RootContainer);
            }
            catch (SkpWriteException ex)
            {
                throw new SkpWriteException($"cannot use VFF template: {ex.Message}");
            }
            catch (Exception ex)
            {
                throw new SkpWriteException($"cannot use VFF template: {ex.Message}");
            }
            MaterialsByName = new Dictionary<string, int>(Template.Materials, StringComparer.Ordinal);
            LayersByName = new Dictionary<string, int>(Template.Layers, StringComparer.Ordinal);
            PopulateExistingDefinitions();
            ApplyInitialModelAttributes(options);
        }

        /// <summary>Start a new VFF builder extending an existing VFF <c>.skp</c> file on disk.</summary>
        public VffBuilder(string templatePath, VffCreateOptions? options = null)
            : this(ReadTemplateFile(templatePath), options)
        {
        }

        private static byte[] ReadTemplateFile(string templatePath)
        {
            if (string.IsNullOrEmpty(templatePath))
            {
                throw new SkpWriteException("cannot read VFF template: path is empty");
            }
            try
            {
                return File.ReadAllBytes(templatePath);
            }
            catch (Exception ex)
            {
                throw new SkpWriteException($"cannot read VFF template \"{templatePath}\": {ex.Message}");
            }
        }

        private static VffTemplateInternalOptions BuildInternalOptions(VffCreateOptions? options)
        {
            var internalOpts = new VffTemplateInternalOptions();
            if (options == null) return internalOpts;
            internalOpts.GuidSeed = options.GuidSeed;
            internalOpts.SaveTime = options.SaveTime;
            internalOpts.DefinitionTime = options.DefinitionTime;
            if (options.ModelGuid != null && options.ModelGuidBytes != null)
            {
                throw new SkpWriteException("pass at most one of ModelGuid or ModelGuidBytes");
            }
            if (options.ModelGuid != null)
            {
                internalOpts.ModelGuid = VffCreateMath.ArchiveUuidBytes(options.ModelGuid);
            }
            else if (options.ModelGuidBytes != null)
            {
                if (options.ModelGuidBytes.Length != 16)
                {
                    throw new SkpWriteException("ModelGuidBytes must contain exactly 16 bytes");
                }
                internalOpts.ModelGuid = (byte[])options.ModelGuidBytes.Clone();
            }
            return internalOpts;
        }

        private void PopulateExistingDefinitions()
        {
            for (int i = 0; i < Template.Definitions.Count; i++)
            {
                string defName = Template.Definitions[i].Name;
                if (!string.IsNullOrEmpty(defName))
                {
                    _definitionNames.Add(defName.ToLowerInvariant());
                }
            }
        }

        private void ApplyInitialModelAttributes(VffCreateOptions? options)
        {
            if (options == null) return;
            var resolved = VffCreateMath.ResolveAttributeDicts(
                options.Attributes,
                options.AttributeDictName ?? "attributes",
                options.AttributeDicts);
            if (resolved.Count > 0)
            {
                Root.AddModelAttributes(resolved);
            }
        }

        // -- Public static integrity helpers --

        /// <summary>Compute the 32-bit VFF integrity word implied by the embedded ZIP archive in <paramref name="data"/>.</summary>
        public static uint ComputeIntegrityWord(byte[] data)
        {
            if (data == null) throw new SkpWriteException("data must not be null");
            try
            {
                int offset = VffArchive.FindSubarray(data, VffArchive.ZipLocal);
                if (offset < 0)
                {
                    throw new InvalidOperationException("not a VFF file: no embedded ZIP archive");
                }
                return VffArchive.IntegrityWord(VffArchive.ReadZip(data, offset));
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        /// <summary>Read the 32-bit integrity word stored in <paramref name="data"/>'s 13-byte VFF header block.</summary>
        public static uint ReadStoredIntegrityWord(byte[] data)
        {
            if (data == null) throw new SkpWriteException("data must not be null");
            try
            {
                return VffArchive.StoredIntegrityWord(data);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        /// <summary>Return <c>true</c> when <paramref name="data"/>'s stored VFF header integrity word matches its ZIP archive.</summary>
        public static bool CheckIntegrity(byte[] data)
        {
            if (data == null) throw new SkpWriteException("data must not be null");
            try
            {
                return VffArchive.VerifyIntegrity(data);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        internal string UniqueDefinitionName(string name)
        {
            string lower = name.ToLowerInvariant();
            if (_definitionNames.Add(lower))
            {
                return name;
            }
            int counter = 1;
            while (!_definitionNames.Add($"{name}#{counter.ToString(CultureInfo.InvariantCulture)}".ToLowerInvariant()))
            {
                counter += 1;
            }
            return $"{name}#{counter.ToString(CultureInfo.InvariantCulture)}";
        }

        // -- Appearance (materials & tags) --

        /// <summary>
        /// Register a solid-colour material and return its handle.
        /// An <paramref name="rgba"/> alpha below 255 without an explicit <paramref name="opacity"/>
        /// is written as the material's opacity (<c>A / 255.0</c>); an explicit <paramref name="opacity"/> wins.
        /// </summary>
        public int AddMaterial(
            string name,
            (int R, int G, int B, int A) rgba,
            double? opacity = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            var (red, green, blue, alphaByte) = VffCreateMath.ValidateRgba(rgba, "rgba");
            double alpha = opacity ?? (alphaByte < 255 ? alphaByte / 255.0 : 1.0);
            if (!VffTlv.IsFinite(alpha))
            {
                throw new SkpWriteException("material opacity must be finite");
            }
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            int id;
            try
            {
                id = Template.AddMaterial(name, (red, green, blue), alpha, resolved);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
            MaterialsByName[name] = id;
            return id;
        }

        /// <summary>Register a solid-colour opaque RGB material and return its handle.</summary>
        public int AddMaterial(
            string name,
            (int R, int G, int B) rgb,
            double? opacity = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null) =>
            AddMaterial(name, (rgb.R, rgb.G, rgb.B, 255), opacity, attributes, attributeDictName, attributeDicts);

        /// <summary>
        /// Register a PNG/JPEG-textured material from a file path on disk and return its handle.
        /// </summary>
        public int AddTextureMaterial(
            string name,
            string imagePath,
            double? appliedWidth = null,
            double? appliedHeight = null,
            double? opacity = null,
            string? filename = null,
            string? imageName = null,
            (int R, int G, int B)? averageColor = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            // Let raw filesystem errors propagate unwrapped, matching Python/TypeScript.
            byte[] imageBytes = File.ReadAllBytes(imagePath);
            string ext = VffCreateMath.ImageExtension(imageBytes);
            string baseName = VffCreateMath.PathBasename(imagePath);
            string sourceName = !string.IsNullOrEmpty(imageName)
                ? imageName!
                : (!string.IsNullOrEmpty(baseName) ? baseName : $"texture.{ext}");
            // Never the folder: it would put the author's own folders into every shared file.
            string storedFilename = filename ?? baseName;
            return RegisterTextureMaterial(
                name, imageBytes, sourceName, storedFilename,
                appliedWidth, appliedHeight, opacity, averageColor, resolved);
        }

        /// <summary>Register a PNG/JPEG-textured material from a file path configured with <see cref="VffTextureMaterialOptions"/>.</summary>
        public int AddTextureMaterial(string name, string imagePath, VffTextureMaterialOptions options)
        {
            var opts = options ?? new VffTextureMaterialOptions();
            return AddTextureMaterial(
                name, imagePath, opts.AppliedWidth, opts.AppliedHeight, opts.Opacity,
                opts.Filename, opts.ImageName, opts.AverageColor,
                opts.Attributes, opts.AttributeDictName ?? "attributes", opts.AttributeDicts);
        }

        /// <summary>Register a PNG/JPEG-textured material from bytes in memory and return its handle.</summary>
        public int AddTextureMaterialBytes(
            string name,
            byte[] imageBytes,
            double? appliedWidth = null,
            double? appliedHeight = null,
            double? opacity = null,
            string? filename = null,
            string? imageName = null,
            (int R, int G, int B)? averageColor = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            if (imageBytes == null || imageBytes.Length == 0)
            {
                throw new SkpWriteException($"empty texture image bytes for material: {name}");
            }
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            string ext = VffCreateMath.ImageExtension(imageBytes);
            string defaultName = $"{name}.{ext}";
            string sourceName = !string.IsNullOrEmpty(imageName) ? imageName! : defaultName;
            string storedFilename = filename ?? defaultName;
            return RegisterTextureMaterial(
                name, imageBytes, sourceName, storedFilename,
                appliedWidth, appliedHeight, opacity, averageColor, resolved);
        }

        /// <summary>Register a PNG/JPEG-textured material from bytes in memory configured with <see cref="VffTextureMaterialOptions"/>.</summary>
        public int AddTextureMaterialBytes(string name, byte[] imageBytes, VffTextureMaterialOptions options)
        {
            var opts = options ?? new VffTextureMaterialOptions();
            return AddTextureMaterialBytes(
                name, imageBytes, opts.AppliedWidth, opts.AppliedHeight, opts.Opacity,
                opts.Filename, opts.ImageName, opts.AverageColor,
                opts.Attributes, opts.AttributeDictName ?? "attributes", opts.AttributeDicts);
        }

        private int RegisterTextureMaterial(
            string name,
            byte[] imageBytes,
            string sourceName,
            string storedFilename,
            double? appliedWidth,
            double? appliedHeight,
            double? opacity,
            (int R, int G, int B)? averageColor,
            IReadOnlyList<AttributeDict> attributeDicts)
        {
            string entryName = VffCreateMath.TextureEntryName(sourceName);
            double width = appliedWidth ?? 1.0;
            double height = appliedHeight ?? 1.0;
            if (!VffTlv.IsFinite(width) || !VffTlv.IsFinite(height))
            {
                throw new SkpWriteException("a texture's applied size must be finite");
            }
            if (width <= 0.0 || height <= 0.0)
            {
                throw new SkpWriteException("a texture's applied size must be positive");
            }
            double alpha = opacity ?? 1.0;
            if (!VffTlv.IsFinite(alpha))
            {
                throw new SkpWriteException("texture opacity must be finite");
            }
            (byte R, byte G, byte B) average;
            if (averageColor.HasValue)
            {
                var c = VffCreateMath.ValidateRgba((averageColor.Value.R, averageColor.Value.G, averageColor.Value.B, 255), "averageColor");
                average = (c.R, c.G, c.B);
            }
            else
            {
                average = VffImageAverage.AverageTextureRgb(imageBytes);
            }
            int id;
            try
            {
                id = Template.AddTextureMaterial(
                    name, imageBytes, entryName, width, height, alpha, average, storedFilename, attributeDicts);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
            MaterialsByName[name] = id;
            return id;
        }

        /// <summary>Register a tag (layer) and return its handle.</summary>
        public int AddLayer(
            string name,
            (int R, int G, int B, int A)? color = null,
            bool hidden = false,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (LayersByName.TryGetValue(name, out int existing)) return existing;
            (byte R, byte G, byte B)? rgb = null;
            if (color.HasValue)
            {
                var c = VffCreateMath.ValidateRgba(color.Value, "color");
                rgb = (c.R, c.G, c.B);
            }
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            int id;
            try
            {
                id = Template.AddLayer(name, rgb, hidden, resolved);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
            LayersByName[name] = id;
            return id;
        }

        /// <summary>Register a tag (layer) with an RGB colour and return its handle.</summary>
        public int AddLayer(
            string name,
            (int R, int G, int B) color,
            bool hidden = false,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null) =>
            AddLayer(name, (color.R, color.G, color.B, 255), hidden, attributes, attributeDictName, attributeDicts);

        // -- Handle & placement validation --

        internal void ValidateMaterial(int? material)
        {
            if (material.HasValue && material.Value != 0 && !Template.MaterialIds.ContainsKey(material.Value))
            {
                throw new SkpWriteException($"unknown material handle: {material.Value}");
            }
        }

        internal void ValidateLayer(int? layer)
        {
            if (layer.HasValue && layer.Value != 0 && !Template.LayerIds.ContainsKey(layer.Value))
            {
                throw new SkpWriteException($"unknown layer handle: {layer.Value}");
            }
        }

        internal void CheckPlacement(
            VffComponentDefinitionBuilder definition,
            (double X, double Y, double Z) translation,
            double[]? matrix3x3,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation,
            int? material,
            int? layer)
        {
            if (definition == null)
            {
                throw new SkpWriteException("this needs a component definition builder");
            }
            if (!ReferenceEquals(definition.Builder, this))
            {
                throw new SkpWriteException("the definition belongs to a different builder");
            }
            if (!definition.IsClosed)
            {
                throw new SkpWriteException("close the definition before placing instances");
            }
            ValidateMaterial(material);
            ValidateLayer(layer);
            _ = VffCreateMath.Matrix13(translation, matrix3x3, rotation);
        }

        // -- Geometry --

        internal VffCurveHandle WriteCircleCurve(
            VffEntityEditor editor,
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments,
            int flags = 0x06)
        {
            var (centre, unitNormal, u, w, points) = VffCreateMath.ComputeCurvePoints(center, normal, radius, numSegments);
            double[] frame = VffCreateMath.BuildArcFrame(centre, unitNormal, radius, u, w, 0.0, 2.0 * Math.PI);
            try
            {
                var (curveId, edges) = editor.AddCurveEdges(points, closed: true, arcFrame: frame, flags: flags);
                return new VffCurveHandle(points, curveId, edges);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        internal void AddCircleTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments,
            int? material,
            int? layer,
            int? backMaterial,
            bool hidden,
            IReadOnlyList<UvCorrespondence>? frontUv,
            IReadOnlyList<UvCorrespondence>? backUv,
            IReadOnlyDictionary<string, object>? attributes,
            string attributeDictName,
            IReadOnlyList<AttributeDict>? attributeDicts,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes)
        {
            ValidateMaterial(material);
            ValidateMaterial(backMaterial);
            ValidateLayer(layer);
            var resolvedAttributes = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            var (_, unitNormal, _, _, points) = VffCreateMath.ComputeCurvePoints(center, normal, radius, numSegments);
            var rings = new List<List<(double X, double Y, double Z)>>();
            if (holes != null)
            {
                for (int i = 0; i < holes.Count; i++)
                {
                    var ring = VffCreateMath.PointsList(holes[i], "hole");
                    if (ring.Count < 3)
                    {
                        throw new SkpWriteException("a hole needs at least 3 points");
                    }
                    rings.Add(ring);
                }
            }
            var (nx, ny, nz, planeD) = VffCreateMath.PlaneFromPolygon(points);
            double tolerance = Math.Max(VffCreateMath.MaxSpan(points), 1.0) * 1e-6;
            for (int r = 0; r < rings.Count; r++)
            {
                for (int i = 0; i < rings[r].Count; i++)
                {
                    var pt = rings[r][i];
                    double distance = nx * pt.X + ny * pt.Y + nz * pt.Z - planeD;
                    if (Math.Abs(distance) > tolerance)
                    {
                        throw new SkpWriteException(
                            $"hole point ({pt.X}, {pt.Y}, {pt.Z}) is {Math.Abs(distance)} units off the face's own plane - "
                            + "a hole must lie on the same plane as the outer boundary");
                    }
                }
            }
            editor.ValidateFaceAttributes(resolvedAttributes, frontUv, backUv, material, backMaterial, unitNormal);
            var curve = WriteCircleCurve(editor, center, normal, radius, numSegments);
            AddFaceToWithResolvedAttrs(
                editor, curve.Points, material, layer, backMaterial, hidden,
                softEdges: false, smoothEdges: false, hiddenEdges: false,
                frontUv, backUv, resolvedAttributes, autoTriangulate: false, holes);
        }

        internal void AddArcTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            double startAngle,
            double endAngle,
            int numSegments,
            bool hiddenEdges,
            bool softEdges,
            bool smoothEdges)
        {
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            if (startAngle == endAngle)
            {
                throw new SkpWriteException("start_angle and end_angle must differ - use AddCircle for a full circle");
            }
            var (centre, unitNormal, u, w, points) = VffCreateMath.ComputeCurvePoints(
                center, normal, radius, numSegments, startAngle, endAngle);
            double[] frame = VffCreateMath.BuildArcFrame(centre, unitNormal, radius, u, w, startAngle, endAngle);
            try
            {
                editor.AddCurveEdges(
                    points,
                    closed: false,
                    arcFrame: frame,
                    flags: VffCreateMath.EdgeFlags(hiddenEdges, softEdges, smoothEdges));
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        internal void AddPolylineTo(
            VffEntityEditor editor,
            IReadOnlyList<(double X, double Y, double Z)> points,
            bool closed,
            bool hiddenEdges,
            bool softEdges,
            bool smoothEdges,
            int? layer)
        {
            ValidateLayer(layer);
            var vertices = VffCreateMath.PointsList(points, "polyline");
            if (vertices.Count < 2)
            {
                throw new SkpWriteException("a polyline needs at least 2 points");
            }
            try
            {
                editor.AddCurveEdges(
                    vertices,
                    closed: closed,
                    arcFrame: null,
                    layer: layer,
                    flags: VffCreateMath.EdgeFlags(hiddenEdges, softEdges, smoothEdges));
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        internal void AddFaceTo(
            VffEntityEditor editor,
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material,
            int? layer,
            int? backMaterial,
            bool hidden,
            bool softEdges,
            bool smoothEdges,
            bool hiddenEdges,
            IReadOnlyList<UvCorrespondence>? frontUv,
            IReadOnlyList<UvCorrespondence>? backUv,
            IReadOnlyDictionary<string, object>? attributes,
            string attributeDictName,
            IReadOnlyList<AttributeDict>? attributeDicts,
            bool autoTriangulate,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes)
        {
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            AddFaceToWithResolvedAttrs(
                editor, points, material, layer, backMaterial, hidden,
                softEdges, smoothEdges, hiddenEdges, frontUv, backUv,
                resolved, autoTriangulate, holes);
        }

        private void AddFaceToWithResolvedAttrs(
            VffEntityEditor editor,
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material,
            int? layer,
            int? backMaterial,
            bool hidden,
            bool softEdges,
            bool smoothEdges,
            bool hiddenEdges,
            IReadOnlyList<UvCorrespondence>? frontUv,
            IReadOnlyList<UvCorrespondence>? backUv,
            IReadOnlyList<AttributeDict> attributes,
            bool autoTriangulate,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes)
        {
            ValidateMaterial(material);
            ValidateMaterial(backMaterial);
            ValidateLayer(layer);
            var outer = VffCreateMath.PointsList(points, "face");
            if (outer.Count < 3)
            {
                throw new SkpWriteException("a face needs at least 3 points");
            }
            var rings = new List<IReadOnlyList<(double X, double Y, double Z)>>();
            if (holes != null)
            {
                for (int i = 0; i < holes.Count; i++)
                {
                    var ring = VffCreateMath.PointsList(holes[i], "hole");
                    if (ring.Count < 3)
                    {
                        throw new SkpWriteException("a hole needs at least 3 points");
                    }
                    rings.Add(ring);
                }
            }
            int flags = VffCreateMath.EdgeFlags(hiddenEdges, softEdges, smoothEdges);
            if (autoTriangulate && (frontUv != null || backUv != null))
            {
                throw new SkpWriteException("autoTriangulate cannot be combined with frontUv/backUv positioning");
            }
            if (rings.Count > 0 || !autoTriangulate)
            {
                var (nx, ny, nz, planeD) = VffCreateMath.PlaneFromPolygon(outer);
                double tolerance = Math.Max(VffCreateMath.MaxSpan(outer), 1.0) * 1e-6;
                for (int r = 0; r < rings.Count; r++)
                {
                    for (int i = 0; i < rings[r].Count; i++)
                    {
                        var pt = rings[r][i];
                        double distance = nx * pt.X + ny * pt.Y + nz * pt.Z - planeD;
                        if (Math.Abs(distance) > tolerance)
                        {
                            throw new SkpWriteException(
                                $"hole point ({pt.X}, {pt.Y}, {pt.Z}) is {Math.Abs(distance)} units off the face's own plane - "
                                + "a hole must lie on the same plane as the outer boundary");
                        }
                    }
                }
            }
            bool coplanar = VffCreateMath.IsCoplanar(outer);
            if (rings.Count > 0 || !autoTriangulate || outer.Count == 3 || coplanar)
            {
                try
                {
                    editor.AddFace(
                        outer, material, layer, backMaterial, hidden,
                        rings, flags, frontUv, backUv, attributes);
                }
                catch (Exception ex) when (!(ex is SkpWriteException))
                {
                    throw new SkpWriteException(ex.Message);
                }
                return;
            }
            for (int i = 1; i < outer.Count - 1; i++)
            {
                var triangle = new[] { outer[0], outer[i], outer[i + 1] };
                try
                {
                    editor.AddFace(
                        triangle, material, layer, backMaterial, hidden,
                        null, flags, frontUv, backUv, attributes);
                }
                catch (Exception ex) when (!(ex is SkpWriteException))
                {
                    throw new SkpWriteException(ex.Message);
                }
            }
        }

        /// <summary>Add a planar polygonal face at root level.</summary>
        public void AddFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material = null,
            int? layer = null,
            int? backMaterial = null,
            bool hidden = false,
            bool softEdges = false,
            bool smoothEdges = false,
            bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            bool autoTriangulate = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            AddFaceTo(
                Root, points, material, layer, backMaterial, hidden,
                softEdges, smoothEdges, hiddenEdges, frontUv, backUv,
                attributes, attributeDictName, attributeDicts, autoTriangulate, holes);
        }

        /// <summary>Add a closed circular curve (edges only, no face) at root level and return its <see cref="VffCurveHandle"/>.</summary>
        public VffCurveHandle AddCircleCurve(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments = 24,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false)
        {
            return WriteCircleCurve(
                Root, center, normal, radius, numSegments,
                VffCreateMath.EdgeFlags(hiddenEdges, softEdges, smoothEdges));
        }

        /// <summary>Add a circular face backed by a true SketchUp <c>ArcCurve</c> at root level.</summary>
        public void AddCircle(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            int numSegments = 24,
            int? material = null,
            int? layer = null,
            int? backMaterial = null,
            bool hidden = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            AddCircleTo(
                Root, center, normal, radius, numSegments,
                material, layer, backMaterial, hidden, frontUv, backUv,
                attributes, attributeDictName, attributeDicts, holes);
        }

        /// <summary>Add a partial open arc (<c>ArcCurve</c>, edges only) at root level.</summary>
        public void AddArc(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            double startAngle,
            double endAngle,
            int numSegments = 24,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false)
        {
            AddArcTo(
                Root, center, normal, radius, startAngle, endAngle, numSegments,
                hiddenEdges, softEdges, smoothEdges);
        }

        /// <summary>Add a freeform polyline curve (<c>Curve</c>, edges only) at root level.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            bool closed = false,
            bool hiddenEdges = false,
            bool softEdges = false,
            bool smoothEdges = false,
            int? layer = null)
        {
            AddPolylineTo(Root, points, closed, hiddenEdges, softEdges, smoothEdges, layer);
        }

        /// <summary>Add a freeform polyline curve configured with <see cref="PolylineOptions"/> at root level.</summary>
        public void AddPolyline(IReadOnlyList<(double X, double Y, double Z)> points, PolylineOptions options)
        {
            var opts = options ?? new PolylineOptions();
            AddPolyline(points, opts.Closed, opts.HiddenEdges, opts.SoftEdges, opts.SmoothEdges, opts.Layer);
        }

        // -- Component definitions, groups, & instances --

        /// <summary>
        /// Start a reusable component definition. Use in a <c>using</c> block or call
        /// <see cref="VffComponentDefinitionBuilder.Close"/> before placing instances.
        /// </summary>
        public VffComponentDefinitionBuilder AddComponentDefinition(
            string name,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            string? guid = null,
            bool isGroup = false,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            byte[]? guidBytes = !string.IsNullOrEmpty(guid) ? VffCreateMath.ArchiveUuidBytes(guid) : null;
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            return new VffComponentDefinitionBuilder(
                this,
                UniqueDefinitionName(name),
                kind: isGroup ? 1 : 0,
                owner: null,
                placement: null,
                alwaysFacesCamera: alwaysFacesCamera,
                shadowsFaceSun: shadowsFaceSun,
                guid: guidBytes,
                parent: null,
                attributeDicts: resolved);
        }

        internal VffGroupBuilder StartGroupIn(
            VffEntityEditor owner,
            VffComponentDefinitionBuilder? parent,
            string? name,
            (double X, double Y, double Z) translation,
            double[]? matrix3x3,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation,
            int? material,
            int? layer,
            IReadOnlyDictionary<string, object>? attributes,
            string attributeDictName,
            bool hidden,
            IReadOnlyList<AttributeDict>? attributeDicts)
        {
            ValidateMaterial(material);
            ValidateLayer(layer);
            if (parent == null)
            {
                _ = VffCreateMath.Matrix13(translation, matrix3x3, rotation);
            }
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            var placement = new VffGroupPlacementSpec
            {
                Translation = translation,
                Matrix3x3 = matrix3x3,
                Rotation = rotation,
                Material = material,
                Layer = layer,
                Hidden = hidden,
                Attributes = resolved,
            };
            return new VffGroupBuilder(this, name, owner, placement, parent);
        }

        /// <summary>
        /// Start a root-level group. Use in a <c>using</c> block or call
        /// <see cref="VffComponentDefinitionBuilder.Close"/> to emit its placement.
        /// </summary>
        public VffGroupBuilder AddGroup(
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            return StartGroupIn(
                Root, null, name, translation, matrix3x3, rotation,
                material, layer, attributes, attributeDictName, hidden, attributeDicts);
        }

        /// <summary>Place a component instance of an already-closed <paramref name="definition"/> at root level.</summary>
        public void AddInstance(
            VffComponentDefinitionBuilder definition,
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckPlacement(definition, translation, matrix3x3, rotation, material, layer);
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            Root.AddInstance(
                definition.Id,
                VffCreateMath.Matrix13(translation, matrix3x3, rotation),
                definition.Bounds,
                name ?? definition.Name,
                material,
                layer,
                hidden,
                resolved);
        }

        /// <summary>Place a group instance of an already-closed <paramref name="definition"/> at root level.</summary>
        public void AddGroupInstance(
            VffComponentDefinitionBuilder definition,
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null,
            int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckPlacement(definition, translation, matrix3x3, rotation, material, layer);
            var resolved = VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts);
            Root.AddGroup(
                definition.Id,
                VffCreateMath.Matrix13(translation, matrix3x3, rotation),
                definition.Bounds,
                name ?? definition.Name,
                material,
                layer,
                hidden,
                resolved);
        }

        // -- Annotations --

        internal void AddTextTo(
            VffEntityEditor editor,
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            int? layer,
            bool hidden,
            int leaderType,
            int arrowType,
            (double X, double Y)? screenPosition,
            bool displayLeader)
        {
            ValidateLayer(layer);
            var prepared = VffCreateMath.PrepareTextParams(
                text, point, leader, leaderType, arrowType, screenPosition, displayLeader);
            editor.AddText(
                text,
                prepared.Point,
                prepared.LabelPoint,
                prepared.LeaderType,
                prepared.ArrowType,
                prepared.Screen,
                prepared.DisplayLeader,
                layer,
                hidden);
        }

        /// <summary>Add a root-level leader or screen text annotation.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? leader = null,
            int? layer = null,
            bool hidden = false,
            int leaderType = 2,
            int arrowType = 3,
            (double X, double Y)? screenPosition = null,
            bool displayLeader = true)
        {
            AddTextTo(
                Root, text, point, leader ?? (15.0, 15.0, 15.0),
                layer, hidden, leaderType, arrowType, screenPosition, displayLeader);
        }

        /// <summary>Add a root-level leader or screen text annotation configured with <see cref="TextOptions"/>.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            TextOptions options)
        {
            var opts = options ?? new TextOptions();
            AddText(text, point, leader, opts.Layer, opts.Hidden, opts.LeaderType, opts.ArrowType, opts.ScreenPosition, opts.DisplayLeader);
        }

        internal void AddDimensionTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double? offsetScalar,
            (double X, double Y, double Z)? offsetVector,
            int? layer,
            bool hidden,
            string text)
        {
            ValidateLayer(layer);
            string validatedText = VffCreateMath.ValidateDimensionText(text);
            var prepared = VffCreateMath.PrepareDimensionParams(p1, p2, offsetScalar, offsetVector);
            editor.AddDimension(
                prepared.A, prepared.B, prepared.Normal, prepared.XAxis, prepared.Scalar, prepared.Axis,
                layer, hidden, validatedText);
        }

        /// <summary>Add a root-level free linear dimension at signed scalar perpendicular <paramref name="offset"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset = 10.0,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            AddDimensionTo(Root, p1, p2, offset, null, layer, hidden, text);
        }

        /// <summary>Add a root-level free linear dimension at signed scalar <paramref name="offset"/> with <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offset, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Add a root-level free linear dimension with an explicit 3D <paramref name="offsetVector"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            AddDimensionTo(Root, p1, p2, null, offsetVector, layer, hidden, text);
        }

        /// <summary>Add a root-level free linear dimension with an explicit 3D <paramref name="offsetVector"/> and <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offsetVector, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        internal void AddConstructionLineTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2,
            (double X, double Y, double Z)? direction,
            int? layer,
            bool hidden)
        {
            ValidateLayer(layer);
            var (p, dir, startParam, endParam) = VffCreateMath.ResolveConstructionLineParams(point, point2, direction);
            editor.AddGuideLine(p, dir, startParam, endParam, layer, hidden);
        }

        /// <summary>Add a root-level bounded (<paramref name="point2"/>) or unbounded (<paramref name="direction"/>) construction line.</summary>
        public void AddConstructionLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2 = null,
            (double X, double Y, double Z)? direction = null,
            int? layer = null,
            bool hidden = false)
        {
            AddConstructionLineTo(Root, point, point2, direction, layer, hidden);
        }

        internal void AddConstructionPointTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) position,
            int? layer,
            bool hidden)
        {
            ValidateLayer(layer);
            var p = VffCreateMath.FinitePoint3(position, "addConstructionPoint");
            try
            {
                editor.AddGuidePoint(p, layer, hidden);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        /// <summary>Add a root-level construction point.</summary>
        public void AddConstructionPoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false)
        {
            AddConstructionPointTo(Root, position, layer, hidden);
        }

        internal void AddSectionPlaneTo(
            VffEntityEditor editor,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            string name,
            string symbol,
            int? layer,
            bool hidden,
            bool locked,
            bool active)
        {
            ValidateLayer(layer);
            var p = VffCreateMath.FinitePoint3(point, "addSectionPlane");
            var n = VffCreateMath.FinitePoint3(normal, "addSectionPlane");
            if (n.X == 0.0 && n.Y == 0.0 && n.Z == 0.0)
            {
                throw new SkpWriteException("addSectionPlane: normal must be nonzero");
            }
            VffCreateMath.ValidateSectionNames(name, symbol);
            editor.AddSectionPlane(p, n, name, symbol, active, layer, hidden, locked);
        }

        /// <summary>Add a root-level section plane.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            string name = "",
            string symbol = "",
            int? layer = null,
            bool hidden = false,
            bool locked = false,
            bool active = false)
        {
            AddSectionPlaneTo(Root, point, normal, name, symbol, layer, hidden, locked, active);
        }

        /// <summary>Add a root-level section plane configured with <see cref="VffSectionPlaneOptions"/>.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            VffSectionPlaneOptions options)
        {
            var opts = options ?? new VffSectionPlaneOptions();
            AddSectionPlane(point, normal, opts.Name ?? "", opts.Symbol ?? "", opts.Layer, opts.Hidden, opts.Locked, opts.Active);
        }

        /// <summary>Add a root-level section plane configured with <see cref="SectionPlaneOptions"/>.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            SectionPlaneOptions options)
        {
            var opts = options ?? new SectionPlaneOptions();
            AddSectionPlane(point, normal, "", "", opts.Layer, opts.Hidden, opts.Locked, active: false);
        }

        // -- Scenes, camera, & document settings --

        private static ((double X, double Y, double Z) Eye,
            (double X, double Y, double Z) Target,
            (double X, double Y, double Z) Up,
            bool Perspective,
            double Fov,
            double OrthoHeight)
            ValidateCamera(
                (double X, double Y, double Z) eye,
                (double X, double Y, double Z) target,
                (double X, double Y, double Z)? up,
                bool perspective,
                double fov,
                double orthoHeight)
        {
            if (!VffTlv.IsFinite(eye.X) || !VffTlv.IsFinite(eye.Y) || !VffTlv.IsFinite(eye.Z)
                || !VffTlv.IsFinite(target.X) || !VffTlv.IsFinite(target.Y) || !VffTlv.IsFinite(target.Z)
                || !VffTlv.IsFinite(fov) || !VffTlv.IsFinite(orthoHeight)
                || (up.HasValue && (!VffTlv.IsFinite(up.Value.X) || !VffTlv.IsFinite(up.Value.Y) || !VffTlv.IsFinite(up.Value.Z))))
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            var d = (X: target.X - eye.X, Y: target.Y - eye.Y, Z: target.Z - eye.Z);
            if (!VffTlv.IsFinite(d.X) || !VffTlv.IsFinite(d.Y) || !VffTlv.IsFinite(d.Z))
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            if (d.X == 0.0 && d.Y == 0.0 && d.Z == 0.0)
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            var corrected = up ?? VffCreateMath.DefaultUpClassic(eye, target);
            double cx = d.Y * corrected.Z - d.Z * corrected.Y;
            double cy = d.Z * corrected.X - d.X * corrected.Z;
            double cz = d.X * corrected.Y - d.Y * corrected.X;
            if (VffTlv.Hypot3(cx, cy, cz) <= 1e-9
                * VffTlv.Hypot3(d.X, d.Y, d.Z)
                * Math.Max(VffTlv.Hypot3(corrected.X, corrected.Y, corrected.Z), 1e-300))
            {
                throw new SkpWriteException("scene up vector is zero or parallel to the view direction");
            }
            if (!(fov > 0.0 && fov < 180.0))
            {
                throw new SkpWriteException("scene field of view must be between 0 and 180 degrees");
            }
            if (orthoHeight <= 0.0)
            {
                throw new SkpWriteException("scene ortho_height must be positive");
            }
            return (eye, target, corrected, perspective, fov, orthoHeight);
        }

        /// <summary>Add a saved scene (page with camera and hidden tags) without altering the model start camera.</summary>
        public void AddScene(
            string name,
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z)? up = null,
            bool perspective = true,
            double fov = 35.0,
            double orthoHeight = 200.0,
            IReadOnlyList<int>? hiddenLayers = null)
        {
            if (string.IsNullOrEmpty(name))
            {
                throw new SkpWriteException("a scene needs a name");
            }
            VffCreateMath.CheckNoUnpairedSurrogate(name, "scene name");
            if (name.Length >= 0xFF)
            {
                throw new SkpWriteException("scene name too long to encode (255 char limit)");
            }
            for (int i = 0; i < Template.Scenes.Count; i++)
            {
                if (string.Equals(Template.Scenes[i].Name, name, StringComparison.Ordinal))
                {
                    throw new SkpWriteException($"a scene named \"{name}\" already exists");
                }
            }
            var hidden = new List<int>();
            if (hiddenLayers != null && hiddenLayers.Count > 0)
            {
                var known = new HashSet<int>(LayersByName.Values);
                var seen = new HashSet<int>();
                var unknown = new List<int>();
                for (int i = 0; i < hiddenLayers.Count; i++)
                {
                    int h = hiddenLayers[i];
                    if (!known.Contains(h))
                    {
                        unknown.Add(h);
                    }
                    else if (seen.Add(h))
                    {
                        hidden.Add(h);
                    }
                }
                if (unknown.Count > 0)
                {
                    throw new SkpWriteException(
                        $"hidden_layers has handles addLayer never returned: [{string.Join(", ", unknown)}]");
                }
            }
            var cam = ValidateCamera(eye, target, up, perspective, fov, orthoHeight);
            Template.AddScene(name, cam.Eye, cam.Target, cam.Up, cam.Perspective, cam.Fov, cam.OrthoHeight, hidden);
        }

        /// <summary>Set the model's start view camera (<c>0x01FA &gt; 0x34BC</c>).</summary>
        public void SetCamera(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z)? up = null,
            bool perspective = true,
            double fov = 35.0,
            double orthoHeight = 200.0)
        {
            var cam = ValidateCamera(eye, target, up, perspective, fov, orthoHeight);
            Template.SetCamera(cam.Eye, cam.Target, cam.Up, cam.Perspective, cam.Fov, cam.OrthoHeight);
        }

        /// <summary>Set the file/model UUID (<c>meta/meta.dat</c> <c>0x0066</c>); accepts 32 hex digits or 8-4-4-4-12.</summary>
        public void SetGuid(string guid)
        {
            if (guid == null)
            {
                throw new SkpWriteException("GUID must contain 32 hex digits or use 8-4-4-4-12 notation");
            }
            Template.Options.ModelGuid = VffCreateMath.ArchiveUuidBytes(guid);
        }

        /// <summary>Accept default document settings (<c>LengthUnit = 0</c>, <c>LengthPrecision = 3</c>); other values throw <see cref="SkpWriteException"/>.</summary>
        public void SetDocumentOptions(DocumentOptions options)
        {
            if (options == null) throw new ArgumentNullException(nameof(options));
            bool hasStyleItems = options.StyleItems != null && options.StyleItems.Count > 0;
            if (options.LengthUnit != 0 || options.LengthPrecision != 3 || hasStyleItems)
            {
                throw new SkpWriteException("VFF document options are not supported by the VFF writer yet");
            }
        }

        /// <summary>Attach or update named attribute dictionaries on the model root entity container.</summary>
        public void SetModelAttributes(
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            Root.AddModelAttributes(VffCreateMath.ResolveAttributeDicts(attributes, attributeDictName, attributeDicts));
        }

        // -- Output --

        /// <summary>Encode and return the finished SketchUp 2021+ VFF <c>.skp</c> bytes.</summary>
        public byte[] ToBytes()
        {
            if (OpenDefinitions.Count > 0)
            {
                VffComponentDefinitionBuilder? openBuilder = null;
                foreach (var d in OpenDefinitions)
                {
                    openBuilder = d;
                    break;
                }
                throw new SkpWriteException(
                    $"component definition \"{openBuilder!.Name}\" is still open - "
                    + "close it before saving the file");
            }
            Root.FinalizeContainer();
            try
            {
                return Template.Build();
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        /// <summary>Write the finished SketchUp 2021+ VFF <c>.skp</c> file to <paramref name="path"/>.</summary>
        public void Save(string path) => File.WriteAllBytes(path, ToBytes());
    }
}
