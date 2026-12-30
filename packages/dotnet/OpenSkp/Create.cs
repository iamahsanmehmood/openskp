using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace OpenSkp
{
    /// <summary>
    /// Create new legacy-format (v17) ``.skp`` files from scratch.
    ///
    /// This is a genuine, from-scratch binary writer for the same MFC
    /// <c>CArchive</c> object-stream format <see cref="Legacy"/> reads - built
    /// by inverting that reader's own decoding logic (the class-ref/back-ref
    /// protocol, entity preambles, drawbase records) and constructing the
    /// empty SketchUp 2017 document in code via <c>BlankDocument.cs</c>. No
    /// SketchUp SDK is called at runtime and no SDK-written file or byte blob
    /// is bundled; this file never links against or shells out to any
    /// proprietary library.
    ///
    /// Ported from openskp/create.py - see that module's own (extensively
    /// commented) docstring and inline comments for the full reasoning
    /// behind every non-obvious byte value here; comments in this file
    /// summarize the same ground-truth findings rather than re-deriving
    /// them independently.
    ///
    /// <b>Scope (deliberately limited for this first version, matching the
    /// Python writer):</b> faces built directly from vertex coordinates,
    /// sharing vertices/edges automatically wherever coordinates coincide
    /// exactly. Solid-color and PNG/JPEG/TIFF-textured materials, named layers,
    /// reusable component definitions with multiple positioned instances,
    /// and groups are all supported. A definition can nest instances (or
    /// group instances) of another, already-closed definition. A face's
    /// texture can be explicitly positioned (front/back independently) via
    /// <see cref="ComponentDefinitionBuilder.AddFace"/>'s <c>frontUv</c>/
    /// <c>backUv</c> parameters. Component definitions, instances, and faces
    /// can carry custom key/value metadata (string/int/double values) via
    /// their <c>attributes</c> parameters - the same mechanism SketchUp's
    /// own "dynamic component" attributes use; groups can carry them too,
    /// getting a real attribute container only when one is actually given
    /// (unlike a component instance, which always carries a real, if
    /// often empty, one).
    /// Circular faces and partial (open) arcs - real, editable-by-radius
    /// SketchUp arc/circle entities - are supported via <c>AddCircle</c>/
    /// <c>AddArc</c>, as are freeform polyline curves (<c>CCurve</c>) via
    /// <c>AddPolyline</c>. An instance/group placement's rotation can be
    /// given directly as an (axis, angle) pair instead of a hand-derived
    /// 3x3 matrix. <c>AddFace</c>'s <c>autoTriangulate</c> fan-splits a
    /// non-coplanar polygon into real, always-planar triangular faces
    /// instead of throwing - the same thing real SketchUp's own UI does
    /// silently for a not-quite-flat quad.
    ///
    /// Coordinates are in <b>inches</b> - SketchUp's own native internal unit
    /// for this era of the format. Converting from another unit is the
    /// caller's responsibility for now.
    ///
    /// Every new file opens to OpenSKP's default perspective start view
    /// (looking at the origin from <c>(90, -120, 80)</c> inches with a 35-degree
    /// vertical field of view) and <c>"OpenSKP Default"</c> plain white style.
    ///
    /// <b>Empty-document construction.</b> <c>BlankDocumentBuilder.BuildBlankV17()</c>
    /// synthesizes the entire classic v17 empty document field by field in C#
    /// and returns both the serialized bytes and the named offsets and MFC
    /// store-map slots where this file splices new records and renumbers
    /// downstream object references.
    /// </summary>
    public sealed class SkpWriteException : Exception
    {
        /// <summary>Initializes a writer exception with <paramref name="message"/>.</summary>
        public SkpWriteException(string message) : base(message) { }
    }

    /// <summary>Drawing properties for linear dimensions.</summary>
    public sealed class DimensionOptions
    {
        /// <summary>Optional layer handle returned by <c>SkpBuilder.AddLayer</c>.</summary>
        public int? Layer { get; set; }
        /// <summary>Whether the dimension entity is hidden.</summary>
        public bool Hidden { get; set; }
        /// <summary>Text shown instead of the measured length; empty keeps SketchUp's auto-computed measurement.</summary>
        public string Text { get; set; } = "";
    }

    /// <summary>Drawing properties for section planes.</summary>
    public sealed class SectionPlaneOptions
    {
        /// <summary>Optional layer handle returned by <c>SkpBuilder.AddLayer</c>.</summary>
        public int? Layer { get; set; }
        /// <summary>Whether the section plane entity is hidden.</summary>
        public bool Hidden { get; set; }
        /// <summary>Whether the section plane entity is locked.</summary>
        public bool Locked { get; set; }
    }

    /// <summary>Options for freeform polyline curves (<c>AddPolyline</c>).</summary>
    public sealed class PolylineOptions
    {
        /// <summary>Whether to connect the last point back to the first.</summary>
        public bool Closed { get; set; }
        /// <summary>Optional layer handle returned by <c>SkpBuilder.AddLayer</c> for every edge of the polyline.</summary>
        public int? Layer { get; set; }
        /// <summary>Whether newly declared edges are hidden.</summary>
        public bool HiddenEdges { get; set; }
        /// <summary>Whether newly declared edges are soft.</summary>
        public bool SoftEdges { get; set; }
        /// <summary>Whether newly declared edges are smooth.</summary>
        public bool SmoothEdges { get; set; }
    }

    /// <summary>Options for textured materials (<c>AddTextureMaterialBytes</c>).</summary>
    public sealed class TextureMaterialOptions
    {
        /// <summary>Applied tile height in inches (defaults to <c>1.0</c>).</summary>
        public double? AppliedHeight { get; set; }
        /// <summary>Applied tile width in inches (defaults to <c>1.0</c>).</summary>
        public double? AppliedWidth { get; set; }
        /// <summary>Material opacity in <c>[0.0, 1.0]</c>; <c>null</c> keeps fully opaque.</summary>
        public double? Opacity { get; set; }
        /// <summary>Optional stored texture file name; <c>null</c> defaults to <c>name + ext</c>.</summary>
        public string? Filename { get; set; }
        /// <summary>Optional single attribute dictionary entries.</summary>
        public IReadOnlyDictionary<string, object>? Attributes { get; set; }
        /// <summary>Dictionary name when <see cref="Attributes"/> is supplied.</summary>
        public string AttributeDictName { get; set; } = "attributes";
        /// <summary>Optional ordered list of typed attribute dictionaries.</summary>
        public IReadOnlyList<AttributeDict>? AttributeDicts { get; set; }
    }

    /// <summary>Text placement and drawing properties; point/leader are in owner-local inches.</summary>
    public sealed class TextOptions
    {
        /// <summary>Optional layer handle returned by <c>SkpBuilder.AddLayer</c>.</summary>
        public int? Layer { get; set; }
        /// <summary>Whether the text entity is hidden.</summary>
        public bool Hidden { get; set; }
        /// <summary>SketchUp leader mode (<c>0</c> = none/screen, <c>1</c> = view-based, <c>2</c> = pushpin).</summary>
        public int LeaderType { get; set; } = 2;
        /// <summary>SketchUp leader arrow style (<c>0</c> = none, <c>1</c> = slash, <c>2</c> = dot, <c>3</c> = closed, <c>4</c> = open).</summary>
        public int ArrowType { get; set; } = 3;
        /// <summary>Normalized viewport coordinates <c>(X, Y)</c> when <see cref="LeaderType"/> is <c>0</c> (screen text).</summary>
        public (double X, double Y)? ScreenPosition { get; set; }
        /// <summary>Whether the leader line is drawn.</summary>
        public bool DisplayLeader { get; set; } = true;
    }

    /// <summary>3D point convenience alias - a plain (X, Y, Z) tuple in
    /// inches, matching the rest of this codebase's own tuple convention
    /// (see Scene.cs).</summary>
    public static partial class SkpCreate
    {
        /// <summary>Start building a new legacy-format (v17) .skp file from
        /// scratch.
        ///
        /// <code>
        /// var builder = SkpCreate.NewFile();
        /// int red = builder.AddMaterial("Red", (255, 0, 0, 255));
        /// int roof = builder.AddLayer("Roof");
        /// builder.AddFace(new (double,double,double)[] {
        ///     (0,0,0), (100,0,0), (100,100,0), (0,100,0)
        /// }, material: red, layer: roof);
        /// builder.Save("output.skp");
        /// </code>
        ///
        /// See this file's own header comment for the current scope and
        /// limitations (no inline-declared nested groups; inches only).
        /// </summary>
        public static SkpBuilder NewFile(
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            var resolved = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            if (resolved != null && resolved.Count > 0)
            {
                foreach (var ad in resolved) ArchiveWriter.ValidateAttributeDict(ad);
                var defaults = new ClassicDefaults
                {
                    ModelAttributeDicts = resolved,
                };
                return new SkpBuilder(BlankDocumentBuilder.BuildBlankV17(defaults));
            }
            return new SkpBuilder();
        }
    }

    // ── ground-truth constants (see the module header comment above and
    // create.py's own inline comments for the full derivation of each) ──

    internal static class CreateConstants
    {
        internal const string ScaffoldSha256 = BlankDocumentBuilder.ScaffoldSha256;

        private static BlankDocument LoadBlankDocument()
        {
            var doc = BlankDocumentBuilder.BuildBlankV17();
            string digest;
            using (var sha = SHA256.Create())
            {
                digest = string.Concat(sha.ComputeHash(doc.Data).Select(b => b.ToString("x2")));
            }
            if (digest != ScaffoldSha256)
            {
                throw new SkpWriteException(
                    $"built blank document does not match the expected SHA-256 ({digest} != {ScaffoldSha256})");
            }
            return doc;
        }

        internal static readonly BlankDocument BlankDoc = LoadBlankDocument();

        internal static readonly int[] TailRefPositions = BlankDoc.TailRefPositions;

        internal static readonly int ActiveLayerAnchorRel = BlankDoc.ActiveLayerRefPos - BlankDoc.LayerInsertPos;

        internal const int LayerSchema = 3;

        internal static readonly int PidCounterPos = BlankDoc.PidCounterOffset;

        internal const int MaterialSchema = 12;
        internal const int DibSchema = 3;

        internal const int DefinitionSchema = 11;
        internal const int InstanceSchema = 6;
        internal const int GroupSchema = 1;
        internal const int ImageSchema = 6;
        internal const int ThumbnailSchema = 1;
        internal const int ViewPageSchema = 13;
        internal const uint PageCaptureAll = 0x7Fu;

        // 64x32 plain light-grey RGB PNG matching Python's create._scene_thumbnail_png().
        internal static readonly byte[] SceneThumbnailPng = new byte[]
        {
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
            0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x20, 0x08, 0x02, 0x00, 0x00, 0x00, 0x2D, 0xFF, 0xE9,
            0xD3, 0x00, 0x00, 0x00, 0x3F, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0xED, 0xCF, 0x31, 0x0D, 0x00,
            0x30, 0x0C, 0xC0, 0xB0, 0xF2, 0x47, 0x36, 0x58, 0x05, 0xB1, 0xC3, 0xAA, 0x14, 0x23, 0x48, 0xE6,
            0x1D, 0x37, 0x3A, 0xE0, 0x57, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
            0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
            0x5A, 0x03, 0xDA, 0x02, 0x59, 0x77, 0xC1, 0x0F, 0xFB, 0x62, 0x1F, 0x32, 0x00, 0x00, 0x00, 0x00,
            0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
        };

        internal static readonly byte[] SceneAxesHeader = new byte[]
        {
            0x01, 0, 0, 0, 0, 0, 0, 0, 0x01, 0x01, 0, 0, 0, 0, 0,
        };

        internal static readonly double[] SceneAxesDoubles = new double[]
        {
            0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1,
        };

        internal static readonly byte[] SceneTailFlags = new byte[] { 0x00, 0x00, 0x01, 0x01, 0x01 };

        internal static readonly byte[] StyleDeclPrefix = new byte[]
        {
            0xFF, 0xFF, 0x02, 0x00, 0x09, 0x00,
            (byte)'C', (byte)'S', (byte)'k', (byte)'p', (byte)'S', (byte)'t', (byte)'y', (byte)'l', (byte)'e',
        };

        internal static readonly int CCameraSlot = BlankDoc.CCameraSlot;
        internal static readonly int AttrContainerSlot = BlankDoc.AttrContainerSlot;
        internal static readonly int AttributeNamedSlot = BlankDoc.AttributeNamedSlot;

        internal const byte AttrTypeNull = 0x00;
        internal const byte AttrTypeByte = 0x02;
        internal const byte AttrTypeShort = 0x03;
        internal const byte AttrTypeInt32 = 0x04;
        internal const byte AttrTypeFloat = 0x05;
        internal const byte AttrTypeDouble = 0x06;
        internal const byte AttrTypeBool = 0x07;
        internal const byte AttrTypeColor = 0x08;
        internal const byte AttrTypeTime = 0x09;
        internal const byte AttrTypeString = 0x0A;
        internal const byte AttrTypeArray = 0x0B;
        internal const byte AttrTypeLength = 0x0C;
        internal const byte AttrTypePoint3d = 0x11;
        internal const byte AttrTypeVector3d = 0x12;

        // Minimal 176-byte CCamera body (schema 5) for an empty CThumbnail container.
        internal static readonly byte[] ThumbnailCameraBody = BlankDocumentBuilder.PackCameraBody(
            eye: (0.0, 0.0, 1.0),
            target: (0.0, 0.0, 0.0),
            up: (0.0, 1.0, 0.0),
            clipNear: 0.0,
            clipFar: 0.0,
            perspective: true,
            fov: 35.0,
            orthoHeight: 1.0);

        internal static readonly byte[] DefinitionBaseBlock =
            { 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 };

        internal const int FtcSchema = 4;
        internal const int ArcCurveSchema = 3;
        internal const int CCurveSchema = 4;

        internal const int SectionPlaneSchema = 3;
        internal const int DimensionLinearSchema = 6;
        internal const int SkFontSchema = 1;
        internal const int TextSchema = 9;
        internal const int ConstructionLineSchema = 1;
        internal const int ConstructionPointSchema = 0;

        internal const double ClineInfinite = 1e30;

        internal static readonly double[] IdentityUvMatrix = { 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0 };
    }

    /// <summary>Small math/geometry helpers shared by <see cref="ArchiveWriter"/>
    /// and the builder classes - direct ports of create.py's module-level
    /// free functions.</summary>
    internal static class CreateMath
    {
        internal static double Det3(double[][] m)
        {
            return m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                 - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                 + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
        }

        /// <summary>Solve the 3x3 linear system a @ x = b via Cramer's rule.</summary>
        internal static (double, double, double) Solve3x3(double[][] a, double[] b)
        {
            double d = Det3(a);
            if (Math.Abs(d) < 1e-9)
            {
                throw new SkpWriteException(
                    "the 3 texture-positioning points map to collinear (u, v) coordinates - "
                    + "cannot determine a texture mapping from them");
            }
            var cols = new double[3];
            for (int col = 0; col < 3; col++)
            {
                var ai = new double[3][];
                for (int r = 0; r < 3; r++)
                {
                    ai[r] = (double[])a[r].Clone();
                    ai[r][col] = b[r];
                }
                cols[col] = Det3(ai) / d;
            }
            return (cols[0], cols[1], cols[2]);
        }

        internal static (double X, double Y, double Z) Cross((double X, double Y, double Z) a, (double X, double Y, double Z) b) =>
            (a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X);

        internal static (double X, double Y, double Z) Normalize3((double X, double Y, double Z) v)
        {
            double length = Math.Sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z);
            if (length < 1e-9)
            {
                throw new SkpWriteException("cannot determine a texture-positioning basis: the face's first edge is degenerate");
            }
            return (v.X / length, v.Y / length, v.Z / length);
        }

        /// <summary>The row-major 3x3 rotation matrix for rotating by
        /// <paramref name="angle"/> radians (right-hand rule) around
        /// <paramref name="axis"/> (need not be a unit vector) - Rodrigues'
        /// rotation formula. Same row-major convention AddInstance's own
        /// matrix3x3 parameter uses, so this is a drop-in way to get a
        /// rotation without hand-deriving the matrix.</summary>
        internal static double[] RotationMatrix3x3((double X, double Y, double Z) axis, double angle)
        {
            double length = Math.Sqrt(axis.X * axis.X + axis.Y * axis.Y + axis.Z * axis.Z);
            if (length < 1e-9)
            {
                throw new SkpWriteException("rotation axis must not be the zero vector");
            }
            double x = axis.X / length, y = axis.Y / length, z = axis.Z / length;
            double c = Math.Cos(angle), s = Math.Sin(angle), t = 1.0 - c;
            return new[]
            {
                t * x * x + c,     t * x * y - s * z, t * x * z + s * y,
                t * x * y + s * z, t * y * y + c,     t * y * z - s * x,
                t * x * z - s * y, t * y * z + s * x, t * z * z + c,
            };
        }

        /// <summary>Shared by every AddInstance/AddGroup/AddGroupInstance
        /// call - matrix3x3 and rotation are alternate ways to specify the
        /// same underlying transform field, not two separate ones, so at
        /// most one (or neither, for identity) may be given.</summary>
        internal static bool IsFinite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);

        internal static double[]? ResolveMatrix3x3(double[]? matrix3x3, ((double X, double Y, double Z) Axis, double AngleRadians)? rotation)
        {
            if (matrix3x3 != null && rotation != null)
            {
                throw new SkpWriteException("pass at most one of matrix3x3/rotation - rotation is just a convenience for matrix3x3");
            }
            if (rotation != null)
            {
                return RotationMatrix3x3(rotation.Value.Axis, rotation.Value.AngleRadians);
            }
            return matrix3x3;
        }

        internal static double[]? ResolvePlacement(
            (double X, double Y, double Z) translation,
            double[]? matrix3x3,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation)
        {
            if (rotation != null)
            {
                var (axis, angle) = rotation.Value;
                if (!IsFinite(axis.X) || !IsFinite(axis.Y) || !IsFinite(axis.Z) || !IsFinite(angle))
                {
                    throw new SkpWriteException("rotation axis and angle must contain only finite numbers");
                }
            }
            var resolved = ResolveMatrix3x3(matrix3x3, rotation);
            if (resolved != null)
            {
                for (int i = 0; i < resolved.Length; i++)
                {
                    if (!IsFinite(resolved[i]))
                    {
                        throw new SkpWriteException("matrix3x3 must contain only finite numbers");
                    }
                }
            }
            if (!IsFinite(translation.X) || !IsFinite(translation.Y) || !IsFinite(translation.Z))
            {
                throw new SkpWriteException("translation must contain only finite numbers");
            }
            return resolved;
        }

        internal static void CheckFiniteCurve(
            (double X, double Y, double Z) center,
            (double X, double Y, double Z) normal,
            double radius,
            params double[] angles)
        {
            if (!IsFinite(center.X) || !IsFinite(center.Y) || !IsFinite(center.Z))
            {
                throw new SkpWriteException("a curve centre must contain only finite numbers");
            }
            if (!IsFinite(normal.X) || !IsFinite(normal.Y) || !IsFinite(normal.Z))
            {
                throw new SkpWriteException("a curve normal must contain only finite numbers");
            }
            if (!IsFinite(radius))
            {
                throw new SkpWriteException("a curve radius must be finite");
            }
            for (int i = 0; i < angles.Length; i++)
            {
                if (!IsFinite(angles[i]))
                {
                    throw new SkpWriteException("arc angles must contain only finite numbers");
                }
            }
        }

        internal static void CheckFinitePoints(
            IReadOnlyList<(double X, double Y, double Z)> points,
            string label)
        {
            for (int i = 0; i < points.Count; i++)
            {
                var p = points[i];
                if (!IsFinite(p.X) || !IsFinite(p.Y) || !IsFinite(p.Z))
                {
                    throw new SkpWriteException($"{label} point coordinate must be finite, got ({p.X}, {p.Y}, {p.Z})");
                }
            }
        }

        /// <summary>Turn (point, (u, v)) pins from tiles into texture-space
        /// inches so SketchUp's read-side division by (appliedWidth,
        /// appliedHeight) lands back on (u, v).</summary>
        internal static IReadOnlyList<UvCorrespondence>? ScalePins(
            IReadOnlyList<UvCorrespondence>? pins,
            Dictionary<int, (double Width, double Height)> appliedSizes,
            int? material)
        {
            if (pins == null || !material.HasValue || !appliedSizes.TryGetValue(material.Value, out var size))
            {
                return pins;
            }
            if (size.Width == 1.0 && size.Height == 1.0)
            {
                return pins;
            }
            var scaled = new List<UvCorrespondence>(pins.Count);
            foreach (var p in pins)
            {
                scaled.Add(new UvCorrespondence(p.Point, (p.Uv.U * size.Width, p.Uv.V * size.Height)));
            }
            return scaled;
        }

        /// <summary>An arbitrary orthonormal in-plane basis (U, W) for a
        /// circle/arc's plane, given only its normal: pick whichever of
        /// world +Z/+X is less parallel to normal as a seed and
        /// Gram-Schmidt it against normal to get U, then W = normal x U.</summary>
        internal static ((double X, double Y, double Z) U, (double X, double Y, double Z) W) CircleBasis((double X, double Y, double Z) normal)
        {
            (double X, double Y, double Z) seed = Math.Abs(normal.Z) < 0.9 ? (0.0, 0.0, 1.0) : (1.0, 0.0, 0.0);
            double dot = seed.X * normal.X + seed.Y * normal.Y + seed.Z * normal.Z;
            var uRaw = (seed.X - dot * normal.X, seed.Y - dot * normal.Y, seed.Z - dot * normal.Z);
            var u = Normalize3(uRaw);
            var w = Normalize3(Cross(normal, u));
            return (u, w);
        }

        /// <summary>The numSegments polygon vertices approximating a full
        /// circle in center/radius/normal's plane, walking
        /// counter-clockwise around normal (right-hand rule) starting at
        /// center + radius*u.</summary>
        internal static List<(double X, double Y, double Z)> CirclePoints(
            (double X, double Y, double Z) center, double radius, int numSegments,
            (double X, double Y, double Z) u, (double X, double Y, double Z) w)
        {
            var pts = new List<(double, double, double)>(numSegments);
            for (int i = 0; i < numSegments; i++)
            {
                double angle = 2.0 * Math.PI * i / numSegments;
                double c = Math.Cos(angle), s = Math.Sin(angle);
                pts.Add((
                    center.X + radius * (c * u.X + s * w.X),
                    center.Y + radius * (c * u.Y + s * w.Y),
                    center.Z + radius * (c * u.Z + s * w.Z)));
            }
            return pts;
        }

        /// <summary>The numSegments + 1 points (both endpoints included)
        /// tracing a PARTIAL arc from startAngle to endAngle.</summary>
        internal static List<(double X, double Y, double Z)> ArcPoints(
            (double X, double Y, double Z) center, double radius, int numSegments,
            (double X, double Y, double Z) u, (double X, double Y, double Z) w,
            double startAngle, double endAngle)
        {
            var pts = new List<(double, double, double)>(numSegments + 1);
            for (int i = 0; i <= numSegments; i++)
            {
                double angle = startAngle + (endAngle - startAngle) * i / numSegments;
                double c = Math.Cos(angle), s = Math.Sin(angle);
                pts.Add((
                    center.X + radius * (c * u.X + s * w.X),
                    center.Y + radius * (c * u.Y + s * w.Y),
                    center.Z + radius * (c * u.Z + s * w.Z)));
            }
            return pts;
        }

        /// <summary>Fit the 3x3 UV-to-world affine matrix ground truth
        /// shows real SketchUp stores for a positioned texture, from
        /// exactly 3 (world point, (u, v)) correspondences.</summary>
        internal static double[] SolveUvMatrix(
            IReadOnlyList<((double X, double Y, double Z) Point, (double U, double V) Uv)> pairs,
            ((double X, double Y, double Z) U, (double X, double Y, double Z) W) basis)
        {
            if (pairs.Count != 3)
            {
                throw new SkpWriteException("texture positioning needs exactly 3 (point, uv) pairs");
            }
            var (uAxis, wAxis) = basis;
            var a = new double[3][];
            var bx = new double[3];
            var by = new double[3];
            for (int i = 0; i < 3; i++)
            {
                var (pt, uv) = pairs[i];
                a[i] = new[] { uv.U, uv.V, 1.0 };
                bx[i] = pt.X * uAxis.X + pt.Y * uAxis.Y + pt.Z * uAxis.Z;
                by[i] = pt.X * wAxis.X + pt.Y * wAxis.Y + pt.Z * wAxis.Z;
            }
            var (a0, c0, e0) = Solve3x3(a, bx);
            var (b0, d0, f0) = Solve3x3(a, by);
            return new[] { a0, b0, 0.0, c0, d0, 0.0, e0, f0, 1.0 };
        }

        internal static double[] UvMatrixForFace(
            IReadOnlyList<((double X, double Y, double Z) Point, (double U, double V) Uv)> pairs,
            (double X, double Y, double Z) normal)
        {
            return SolveUvMatrix(pairs, FaceGroups.FaceUvBasis(normal));
        }

        private static double MaxSpan(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
            double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
            double minZ = double.PositiveInfinity, maxZ = double.NegativeInfinity;
            foreach (var p in points)
            {
                if (p.X < minX) minX = p.X;
                if (p.X > maxX) maxX = p.X;
                if (p.Y < minY) minY = p.Y;
                if (p.Y > maxY) maxY = p.Y;
                if (p.Z < minZ) minZ = p.Z;
                if (p.Z > maxZ) maxZ = p.Z;
            }
            return Math.Max(maxX - minX, Math.Max(maxY - minY, maxZ - minZ));
        }

        /// <summary>Newell's method: sums a cross-product-like term over
        /// every edge rather than reading the normal off just the first 3
        /// points. That first-3-points approach breaks for concave
        /// polygons whenever the first vertex happens to be a reflex
        /// corner (wrong-signed normal) - Newell's sum is the polygon's
        /// true area-weighted normal regardless of convexity, as long as
        /// it's planar and simple (non-self-intersecting). Every point is
        /// then checked to actually lie on the fitted plane (tolerance
        /// scaled to the face's own size) - a mesh built from
        /// slightly-off-plane input would otherwise silently warp instead
        /// of failing loudly.</summary>
        internal static (double Nx, double Ny, double Nz, double D) PlaneFromPolygon(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            int n = points.Count;
            double nx = 0, ny = 0, nz = 0;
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
            nx /= length; ny /= length; nz /= length;
            double cx = 0, cy = 0, cz = 0;
            foreach (var p in points) { cx += p.X; cy += p.Y; cz += p.Z; }
            cx /= n; cy /= n; cz /= n;
            double d = nx * cx + ny * cy + nz * cz;

            double span = MaxSpan(points);
            double tol = Math.Max(span, 1.0) * 1e-6;
            foreach (var p in points)
            {
                double dist = nx * p.X + ny * p.Y + nz * p.Z - d;
                if (Math.Abs(dist) > tol)
                {
                    throw new SkpWriteException(
                        $"face points are not coplanar (point ({p.X}, {p.Y}, {p.Z}) is {Math.Abs(dist):G6} units "
                        + "off the fitted plane) - openskp only supports planar faces");
                }
            }
            return (nx, ny, nz, d);
        }

        /// <summary>hole in the order SketchUp saves it: reversed when its
        /// Newell normal points the same way as normal, the outer
        /// boundary's.</summary>
        internal static IReadOnlyList<(double X, double Y, double Z)> WoundOpposite(
            IReadOnlyList<(double X, double Y, double Z)> hole, (double X, double Y, double Z) normal)
        {
            int n = hole.Count;
            double hx = 0, hy = 0, hz = 0;
            for (int i = 0; i < n; i++)
            {
                var (x0, y0, z0) = hole[i];
                var (x1, y1, z1) = hole[(i + 1) % n];
                hx += (y0 - y1) * (z0 + z1);
                hy += (z0 - z1) * (x0 + x1);
                hz += (x0 - x1) * (y0 + y1);
            }
            if (hx * normal.X + hy * normal.Y + hz * normal.Z <= 0) return hole;
            var reversed = new List<(double X, double Y, double Z)>(hole);
            reversed.Reverse();
            return reversed;
        }

        /// <summary>Same fit/tolerance <see cref="PlaneFromPolygon"/> uses,
        /// but returns a bool for "not coplanar" instead of throwing - used
        /// by AddFace's autoTriangulate to decide whether a
        /// fan-triangulation fallback is even needed. Still throws for a
        /// collinear/degenerate input (no triangulation fixes that).</summary>
        internal static bool IsCoplanar(IReadOnlyList<(double X, double Y, double Z)> points)
        {
            int n = points.Count;
            double nx = 0, ny = 0, nz = 0;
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
            nx /= length; ny /= length; nz /= length;
            double cx = 0, cy = 0, cz = 0;
            foreach (var p in points) { cx += p.X; cy += p.Y; cz += p.Z; }
            cx /= n; cy /= n; cz /= n;
            double d = nx * cx + ny * cy + nz * cz;
            double span = MaxSpan(points);
            double tol = Math.Max(span, 1.0) * 1e-6;
            foreach (var p in points)
            {
                if (Math.Abs(nx * p.X + ny * p.Y + nz * p.Z - d) > tol) return false;
            }
            return true;
        }

        internal static double PositiveRadius(double radius)
        {
            if (radius <= 0.0)
            {
                throw new SkpWriteException($"a curve radius must be positive, got {radius}");
            }
            return radius;
        }

        internal static int DetectImageSubtype(byte[] imageBytes)
        {
            if (imageBytes.Length >= 8
                && imageBytes[0] == 0x89 && imageBytes[1] == 0x50 && imageBytes[2] == 0x4E && imageBytes[3] == 0x47
                && imageBytes[4] == 0x0D && imageBytes[5] == 0x0A && imageBytes[6] == 0x1A && imageBytes[7] == 0x0A)
            {
                return 4;
            }
            if (imageBytes.Length >= 3 && imageBytes[0] == 0xFF && imageBytes[1] == 0xD8 && imageBytes[2] == 0xFF)
            {
                return 1;
            }
            if (imageBytes.Length >= 4
                && ((imageBytes[0] == 0x49 && imageBytes[1] == 0x49 && imageBytes[2] == 0x2A && imageBytes[3] == 0x00)
                    || (imageBytes[0] == 0x4D && imageBytes[1] == 0x4D && imageBytes[2] == 0x00 && imageBytes[3] == 0x2A)))
            {
                return 3;
            }
            throw new SkpWriteException(
                "unrecognized image format - only PNG, JPEG, and TIFF textures are supported "
                + "(detected from the file's own magic bytes, not its extension)");
        }

        /// <summary>A fresh 16-byte v4 UUID in Windows GUID byte order (Data1/Data2/Data3 little-endian),
        /// matching CArchive's on-disk GUID layout.</summary>
        internal static byte[] NewGuidBytes()
        {
            return Guid.NewGuid().ToByteArray();
        }

        /// <summary>Parse a canonical 32-hex or 8-4-4-4-12 UUID string into 16 Windows-order GUID bytes,
        /// or generate a new random v4 UUID when <paramref name="value"/> is null or empty.</summary>
        internal static byte[] ArchiveUuid(string? value)
        {
            if (string.IsNullOrEmpty(value))
            {
                return NewGuidBytes();
            }
            string hex;
            if (value!.Length == 32)
            {
                hex = value;
            }
            else if (value.Length == 36
                && value[8] == '-' && value[13] == '-' && value[18] == '-' && value[23] == '-')
            {
                var sb = new StringBuilder(32);
                for (int i = 0; i < value.Length; i++)
                {
                    if (i != 8 && i != 13 && i != 18 && i != 23) sb.Append(value[i]);
                }
                hex = sb.ToString();
            }
            else
            {
                throw new SkpWriteException("GUID must contain 32 hex digits or use 8-4-4-4-12 notation");
            }
            for (int i = 0; i < hex.Length; i++)
            {
                char c = hex[i];
                bool isHex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
                if (!isHex)
                {
                    throw new SkpWriteException("GUID contains a non-hex digit");
                }
            }
            return Guid.ParseExact(hex, "N").ToByteArray();
        }
    }

    /// <summary>The args <see cref="ArchiveWriter.WriteArcCurve"/> needs,
    /// bundled so <see cref="ArchiveWriter.WriteFace"/>/<see cref="ArchiveWriter.WriteArc"/>
    /// can pass them through to the first newly-declared edge's own inline
    /// curve declaration - mirrors create.py's curve_params tuple.</summary>
    internal readonly struct ArcCurveParams
    {
        public readonly (double X, double Y, double Z) Center;
        public readonly (double X, double Y, double Z) Normal;
        public readonly (double X, double Y, double Z) XAxis;
        public readonly double StartAngle;
        public readonly double EndAngle;
        public readonly double Radius;
        public readonly int NumSegments;

        public ArcCurveParams(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, (double X, double Y, double Z) xAxis,
            double startAngle, double endAngle, double radius, int numSegments)
        {
            Center = center;
            Normal = normal;
            XAxis = xAxis;
            StartAngle = startAngle;
            EndAngle = endAngle;
            Radius = radius;
            NumSegments = numSegments;
        }
    }

    internal readonly struct StoredScene
    {
        public readonly string Name;
        public readonly (double X, double Y, double Z) Eye;
        public readonly (double X, double Y, double Z) Target;
        public readonly (double X, double Y, double Z) Up;
        public readonly bool Perspective;
        public readonly double Fov;
        public readonly double OrthoHeight;
        public readonly IReadOnlyList<int> HiddenLayers;

        public StoredScene(
            string name,
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z) up,
            bool perspective,
            double fov,
            double orthoHeight,
            IReadOnlyList<int> hiddenLayers)
        {
            Name = name;
            Eye = eye;
            Target = target;
            Up = up;
            Perspective = perspective;
            Fov = fov;
            OrthoHeight = orthoHeight;
            HiddenLayers = hiddenLayers;
        }
    }

    internal readonly struct SceneBlock
    {
        public readonly byte[] Data;
        public readonly int SlotsUsed;
        public readonly int FirstSceneSlot;
        public readonly int StyleSlot;
        public readonly int StyleClassSlot;
        public readonly long NextPid;

        public SceneBlock(byte[] data, int slotsUsed, int firstSceneSlot, int styleSlot, int styleClassSlot, long nextPid)
        {
            Data = data;
            SlotsUsed = slotsUsed;
            FirstSceneSlot = firstSceneSlot;
            StyleSlot = styleSlot;
            StyleClassSlot = styleClassSlot;
            NextPid = nextPid;
        }
    }

    /// <summary>Explicit empty/null attribute value (<c>CAttributeNamed</c> tag <c>0x00</c>).</summary>
    public readonly struct AttrNull : IEquatable<AttrNull>
    {
        /// <summary>Singleton empty attribute value.</summary>
        public static readonly AttrNull Instance = default;
        /// <inheritdoc />
        public bool Equals(AttrNull other) => true;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrNull;
        /// <inheritdoc />
        public override int GetHashCode() => 0;
        /// <inheritdoc />
        public override string ToString() => "";
    }

    /// <summary>Unsigned 8-bit integer attribute value (<c>CAttributeNamed</c> tag <c>0x02</c>).</summary>
    public readonly struct AttrByte : IEquatable<AttrByte>
    {
        /// <summary>Unsigned 8-bit integer value in <c>0..255</c>.</summary>
        public byte Value { get; }
        /// <summary>Initializes an unsigned 8-bit integer attribute value.</summary>
        public AttrByte(int value)
        {
            if (value < 0 || value > 255) throw new SkpWriteException($"AttrByte value out of range (0..255): {value}");
            Value = (byte)value;
        }
        /// <inheritdoc />
        public bool Equals(AttrByte other) => Value == other.Value;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrByte o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>Signed 16-bit integer attribute value (<c>CAttributeNamed</c> tag <c>0x03</c>).</summary>
    public readonly struct AttrShort : IEquatable<AttrShort>
    {
        /// <summary>Signed 16-bit integer value in <c>-32768..32767</c>.</summary>
        public short Value { get; }
        /// <summary>Initializes a signed 16-bit integer attribute value.</summary>
        public AttrShort(int value)
        {
            if (value < short.MinValue || value > short.MaxValue)
            {
                throw new SkpWriteException($"AttrShort value out of range (-32768..32767): {value}");
            }
            Value = (short)value;
        }
        /// <inheritdoc />
        public bool Equals(AttrShort other) => Value == other.Value;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrShort o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>Signed 32-bit integer attribute value (<c>CAttributeNamed</c> tag <c>0x04</c>).</summary>
    public readonly struct AttrInt32 : IEquatable<AttrInt32>
    {
        /// <summary>Signed 32-bit integer value.</summary>
        public int Value { get; }
        /// <summary>Initializes a signed 32-bit integer attribute value.</summary>
        public AttrInt32(int value) { Value = value; }
        /// <inheritdoc />
        public bool Equals(AttrInt32 other) => Value == other.Value;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrInt32 o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>IEEE-754 32-bit single-precision float attribute value (<c>CAttributeNamed</c> tag <c>0x05</c>).</summary>
    public readonly struct AttrFloat : IEquatable<AttrFloat>
    {
        /// <summary>32-bit single-precision floating-point value.</summary>
        public float Value { get; }
        /// <summary>Initializes a 32-bit float attribute value.</summary>
        public AttrFloat(double value)
        {
            float f = (float)value;
            if (float.IsNaN(f) || float.IsInfinity(f))
            {
                throw new SkpWriteException("AttrFloat value must be finite");
            }
            Value = f;
        }
        /// <inheritdoc />
        public bool Equals(AttrFloat other) => Value.Equals(other.Value);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrFloat o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>IEEE-754 64-bit double-precision float attribute value (<c>CAttributeNamed</c> tag <c>0x06</c>).</summary>
    public readonly struct AttrDouble : IEquatable<AttrDouble>
    {
        /// <summary>64-bit double-precision floating-point value.</summary>
        public double Value { get; }
        /// <summary>Initializes a 64-bit double attribute value.</summary>
        public AttrDouble(double value)
        {
            if (double.IsNaN(value) || double.IsInfinity(value))
            {
                throw new SkpWriteException("AttrDouble value must be finite");
            }
            Value = value;
        }
        /// <inheritdoc />
        public bool Equals(AttrDouble other) => Value.Equals(other.Value);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrDouble o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>Boolean attribute value (<c>CAttributeNamed</c> tag <c>0x07</c>).</summary>
    public readonly struct AttrBool : IEquatable<AttrBool>
    {
        /// <summary>Boolean value.</summary>
        public bool Value { get; }
        /// <summary>Initializes a boolean attribute value.</summary>
        public AttrBool(bool value) { Value = value; }
        /// <inheritdoc />
        public bool Equals(AttrBool other) => Value == other.Value;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrBool o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value ? "1" : "0";
    }

    /// <summary>4-byte RGBA colour attribute value (<c>CAttributeNamed</c> tag <c>0x08</c>).</summary>
    public readonly struct AttrColor : IEquatable<AttrColor>
    {
        /// <summary>Red channel in <c>0..255</c>.</summary>
        public byte R { get; }
        /// <summary>Green channel in <c>0..255</c>.</summary>
        public byte G { get; }
        /// <summary>Blue channel in <c>0..255</c>.</summary>
        public byte B { get; }
        /// <summary>Alpha channel in <c>0..255</c>.</summary>
        public byte A { get; }
        /// <summary>Initializes a 4-byte RGBA colour attribute value.</summary>
        public AttrColor(int r, int g, int b, int a = 255)
        {
            if (r < 0 || r > 255 || g < 0 || g > 255 || b < 0 || b > 255 || a < 0 || a > 255)
            {
                throw new SkpWriteException("AttrColor channels must be in 0..255");
            }
            R = (byte)r; G = (byte)g; B = (byte)b; A = (byte)a;
        }
        /// <inheritdoc />
        public bool Equals(AttrColor other) => R == other.R && G == other.G && B == other.B && A == other.A;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrColor o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => (R << 24) | (G << 16) | (B << 8) | A;
        /// <inheritdoc />
        public override string ToString() => $"{R},{G},{B},{A}";
    }

    /// <summary>Unsigned 32-bit Unix timestamp attribute value (<c>CAttributeNamed</c> tag <c>0x09</c>).</summary>
    public readonly struct AttrTimestamp : IEquatable<AttrTimestamp>
    {
        /// <summary>Unsigned 32-bit Unix seconds value.</summary>
        public uint Value { get; }
        /// <summary>Initializes a Unix timestamp attribute value.</summary>
        public AttrTimestamp(long value)
        {
            if (value < 0 || value > uint.MaxValue)
            {
                throw new SkpWriteException($"AttrTimestamp value out of range (0..4294967295): {value}");
            }
            Value = (uint)value;
        }
        /// <inheritdoc />
        public bool Equals(AttrTimestamp other) => Value == other.Value;
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrTimestamp o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Value.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>UTF-16 string attribute value (<c>CAttributeNamed</c> tag <c>0x0A</c>).</summary>
    public readonly struct AttrString : IEquatable<AttrString>
    {
        /// <summary>String value.</summary>
        public string Value { get; }
        /// <summary>Initializes a string attribute value.</summary>
        public AttrString(string value)
        {
            Value = value ?? throw new SkpWriteException("AttrString value must not be null");
        }
        /// <inheritdoc />
        public bool Equals(AttrString other) => string.Equals(Value, other.Value, StringComparison.Ordinal);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrString o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Value != null ? StringComparer.Ordinal.GetHashCode(Value) : 0;
        /// <inheritdoc />
        public override string ToString() => Value ?? "";
    }

    /// <summary>Typed array attribute value (<c>CAttributeNamed</c> tag <c>0x0B</c>).</summary>
    public readonly struct AttrArray : IEquatable<AttrArray>
    {
        /// <summary>Ordered element list.</summary>
        public IReadOnlyList<object> Items { get; }
        /// <summary>Initializes a typed array attribute value.</summary>
        public AttrArray(IReadOnlyList<object> items)
        {
            Items = items ?? throw new SkpWriteException("AttrArray items must not be null");
        }
        /// <inheritdoc />
        public bool Equals(AttrArray other)
        {
            if (ReferenceEquals(Items, other.Items)) return true;
            if (Items == null || other.Items == null || Items.Count != other.Items.Count) return false;
            for (int i = 0; i < Items.Count; i++)
            {
                if (!Equals(Items[i], other.Items[i])) return false;
            }
            return true;
        }
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrArray o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Items?.Count ?? 0;
        /// <inheritdoc />
        public override string ToString() => Items == null ? "" : string.Join(",", Items);
    }

    /// <summary>SketchUp Length attribute value in inches (<c>CAttributeNamed</c> tag <c>0x0C</c>).</summary>
    public readonly struct AttrLength : IEquatable<AttrLength>
    {
        /// <summary>Length value in inches.</summary>
        public double Inches { get; }
        /// <summary>Initializes a SketchUp Length attribute value in inches.</summary>
        public AttrLength(double inches)
        {
            if (double.IsNaN(inches) || double.IsInfinity(inches))
            {
                throw new SkpWriteException("AttrLength value must be finite");
            }
            Inches = inches;
        }
        /// <inheritdoc />
        public bool Equals(AttrLength other) => Inches.Equals(other.Inches);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrLength o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => Inches.GetHashCode();
        /// <inheritdoc />
        public override string ToString() => Inches.ToString(System.Globalization.CultureInfo.InvariantCulture);
    }

    /// <summary>3D point attribute value (<c>CAttributeNamed</c> tag <c>0x11</c>).</summary>
    public readonly struct AttrPoint3d : IEquatable<AttrPoint3d>
    {
        /// <summary>X coordinate in inches.</summary>
        public double X { get; }
        /// <summary>Y coordinate in inches.</summary>
        public double Y { get; }
        /// <summary>Z coordinate in inches.</summary>
        public double Z { get; }
        /// <summary>Initializes a 3D point attribute value.</summary>
        public AttrPoint3d(double x, double y, double z)
        {
            if (double.IsNaN(x) || double.IsInfinity(x) ||
                double.IsNaN(y) || double.IsInfinity(y) ||
                double.IsNaN(z) || double.IsInfinity(z))
            {
                throw new SkpWriteException("AttrPoint3d coordinates must be finite");
            }
            X = x; Y = y; Z = z;
        }
        /// <inheritdoc />
        public bool Equals(AttrPoint3d other) => X.Equals(other.X) && Y.Equals(other.Y) && Z.Equals(other.Z);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrPoint3d o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => X.GetHashCode() ^ (Y.GetHashCode() * 397) ^ (Z.GetHashCode() * 7919);
        /// <inheritdoc />
        public override string ToString() => string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0},{1},{2}", X, Y, Z);
    }

    /// <summary>3D vector attribute value (<c>CAttributeNamed</c> tag <c>0x12</c>).</summary>
    public readonly struct AttrVector3d : IEquatable<AttrVector3d>
    {
        /// <summary>X component.</summary>
        public double X { get; }
        /// <summary>Y component.</summary>
        public double Y { get; }
        /// <summary>Z component.</summary>
        public double Z { get; }
        /// <summary>Initializes a 3D vector attribute value.</summary>
        public AttrVector3d(double x, double y, double z)
        {
            if (double.IsNaN(x) || double.IsInfinity(x) ||
                double.IsNaN(y) || double.IsInfinity(y) ||
                double.IsNaN(z) || double.IsInfinity(z))
            {
                throw new SkpWriteException("AttrVector3d components must be finite");
            }
            X = x; Y = y; Z = z;
        }
        /// <inheritdoc />
        public bool Equals(AttrVector3d other) => X.Equals(other.X) && Y.Equals(other.Y) && Z.Equals(other.Z);
        /// <inheritdoc />
        public override bool Equals(object? obj) => obj is AttrVector3d o && Equals(o);
        /// <inheritdoc />
        public override int GetHashCode() => X.GetHashCode() ^ (Y.GetHashCode() * 397) ^ (Z.GetHashCode() * 7919);
        /// <inheritdoc />
        public override string ToString() => string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0},{1},{2}", X, Y, Z);
    }

    /// <summary>One (dict_name, entries) pair of custom key/value metadata -
    /// entries values may be string, int, double, or any <c>Attr*</c> typed
    /// attribute wrapper struct.</summary>
    public readonly struct AttributeDict
    {
        /// <summary>Name of the SketchUp attribute dictionary (for example <c>"dynamic_attributes"</c>).</summary>
        public readonly string DictName;
        /// <summary>Key/value entries written into this attribute dictionary.</summary>
        public readonly IReadOnlyDictionary<string, object> Entries;
        internal readonly IReadOnlyList<KeyValuePair<string, object>>? OrderedEntries;

        /// <summary>Initializes a named attribute dictionary.</summary>
        public AttributeDict(string dictName, IReadOnlyDictionary<string, object> entries)
        {
            DictName = dictName;
            Entries = entries;
            OrderedEntries = null;
        }

        /// <summary>Initializes a named attribute dictionary preserving exact entry order.</summary>
        public AttributeDict(string dictName, IReadOnlyList<KeyValuePair<string, object>> orderedEntries)
        {
            DictName = dictName;
            OrderedEntries = orderedEntries;
            var dict = new Dictionary<string, object>();
            if (orderedEntries != null)
            {
                foreach (var kv in orderedEntries) dict[kv.Key] = kv.Value;
            }
            Entries = dict;
        }

        internal IEnumerable<KeyValuePair<string, object>> GetEntries()
        {
            if (OrderedEntries != null) return OrderedEntries;
            if (Entries != null) return Entries;
            return Array.Empty<KeyValuePair<string, object>>();
        }
    }

    /// <summary>One (world point, (u, v)) texture-positioning correspondence -
    /// see <see cref="ComponentDefinitionBuilder.AddFace"/>'s frontUv/backUv
    /// parameters.</summary>
    public readonly struct UvCorrespondence
    {
        /// <summary>3D sample point on the face plane, in inches.</summary>
        public readonly (double X, double Y, double Z) Point;
        /// <summary>Texture <c>(U, V)</c> coordinates paired with <see cref="Point"/>.</summary>
        public readonly (double U, double V) Uv;

        /// <summary>Initializes one 3D-point-to-UV texture pin correspondence.</summary>
        public UvCorrespondence((double X, double Y, double Z) point, (double U, double V) uv)
        {
            Point = point;
            Uv = uv;
        }
    }

    /// <summary>Write-side mirror of Legacy.cs's Archive slot/class-ref
    /// bookkeeping - emits the same MFC CArchive tag protocol (0xFFFF
    /// new-class, 0x8000|slot short class-ref, plain u16 back-ref) that
    /// Legacy.cs decodes, inverted for writing. Direct port of create.py's
    /// _ArchiveWriter.</summary>
    internal sealed class ArchiveWriter
    {
        internal int NextSlot;
        internal readonly Dictionary<string, int> ClassSlot;
        internal long NextPid;
        internal readonly int AttrContainerSlot;
        internal readonly int AttributeNamedSlot;
        internal readonly int CCameraSlot;
        internal readonly List<byte> Buf = new List<byte>();

        internal ArchiveWriter(
            int nextSlot,
            Dictionary<string, int> classSlot,
            long nextPid = 1,
            int? attrContainerSlot = null,
            int? attributeNamedSlot = null,
            int? ccameraSlot = null)
        {
            NextSlot = nextSlot;
            ClassSlot = new Dictionary<string, int>(classSlot);
            NextPid = nextPid;
            AttrContainerSlot = attrContainerSlot ?? CreateConstants.AttrContainerSlot;
            AttributeNamedSlot = attributeNamedSlot ?? CreateConstants.AttributeNamedSlot;
            CCameraSlot = ccameraSlot ?? CreateConstants.CCameraSlot;
        }

        private int Alloc()
        {
            int s = NextSlot;
            NextSlot += 1;
            return s;
        }

        private long AllocPid()
        {
            long p = NextPid;
            NextPid += 1;
            return p;
        }

        // ── low-level byte emission (explicit little-endian, matching
        // Tlv.cs's own read-side convention) ──

        internal void AddU16(ushort v)
        {
            Buf.Add((byte)(v & 0xFF));
            Buf.Add((byte)((v >> 8) & 0xFF));
        }

        internal void AddU32(uint v)
        {
            Buf.Add((byte)(v & 0xFF));
            Buf.Add((byte)((v >> 8) & 0xFF));
            Buf.Add((byte)((v >> 16) & 0xFF));
            Buf.Add((byte)((v >> 24) & 0xFF));
        }

        internal void AddI32(int v) => AddU32(unchecked((uint)v));

        internal void AddF32(float v)
        {
            var bytes = BitConverter.GetBytes(v);
            if (!BitConverter.IsLittleEndian) Array.Reverse(bytes);
            Buf.AddRange(bytes);
        }

        internal void AddF64(double v)
        {
            long bits = BitConverter.DoubleToInt64Bits(v);
            for (int i = 0; i < 8; i++)
            {
                Buf.Add((byte)((bits >> (8 * i)) & 0xFF));
            }
        }

        internal void AddRaw(byte[] bytes) => Buf.AddRange(bytes);

        internal void AddZeros(int n)
        {
            for (int i = 0; i < n; i++) Buf.Add(0);
        }

        /// <summary>Patch a u32 already written into <see cref="Buf"/> at
        /// <paramref name="pos"/> - used for the definition entity-count
        /// field, patched only once the definition's body has finished
        /// writing (see ComponentDefinitionBuilder.Dispose).</summary>
        internal void PatchU32(int pos, uint value)
        {
            Buf[pos] = (byte)(value & 0xFF);
            Buf[pos + 1] = (byte)((value >> 8) & 0xFF);
            Buf[pos + 2] = (byte)((value >> 16) & 0xFF);
            Buf[pos + 3] = (byte)((value >> 24) & 0xFF);
        }

        internal int NewOfKnownClass(string className, int? schema = null)
        {
            if (!ClassSlot.TryGetValue(className, out int existingSlot))
            {
                if (schema == null)
                {
                    throw new SkpWriteException($"{className} not yet declared and no schema given");
                }
                AddU16(0xFFFF);
                AddU16((ushort)schema.Value);
                var nameBytes = Encoding.ASCII.GetBytes(className);
                AddU16((ushort)nameBytes.Length);
                AddRaw(nameBytes);
                ClassSlot[className] = Alloc();
                return Alloc();
            }
            // slot == 0x7FFF is deliberately excluded from the short form
            // even though it numerically fits in 15 bits: 0x8000 | 0x7FFF
            // == 0xFFFF, which Archive.ReadObject (Legacy.cs) checks for
            // "new class declaration" BEFORE it ever checks the class-ref
            // high bit - a class landing at exactly that slot would be
            // silently misinterpreted as the start of a bogus class
            // record, desyncing every read after it. The escape form has
            // no such collision.
            int slot = existingSlot;
            if (slot < 0x7FFF)
            {
                AddU16((ushort)(0x8000 | slot));
            }
            else
            {
                AddU16(0x7FFF);
                AddU32(0x80000000u | (uint)slot);
            }
            return Alloc();
        }

        internal void Null_() => AddU16(0);

        internal void Backref(int slot)
        {
            // Same exclusion as NewOfKnownClass, for the plain (no
            // class-ref bit) case: a bare slot value of 0x7FFF is
            // indistinguishable from the big-tag escape marker itself -
            // ReadObject checks tag == 0x7FFF before it ever falls through
            // to "plain object back-ref", so it would consume the next 4
            // bytes as a bogus slot number instead.
            if (slot < 0x7FFF)
            {
                AddU16((ushort)slot);
            }
            else
            {
                AddU16(0x7FFF);
                AddU32((uint)slot);
            }
        }

        private static byte[] EncodePid(long pid)
        {
            int mask = 0;
            var pidBytes = new List<byte>();
            for (int bit = 0; bit < 8; bit++)
            {
                byte byteVal = (byte)((pid >> (8 * bit)) & 0xFF);
                if (byteVal != 0)
                {
                    mask |= 1 << bit;
                    pidBytes.Add(byteVal);
                }
            }
            var result = new byte[1 + pidBytes.Count];
            result[0] = (byte)mask;
            for (int i = 0; i < pidBytes.Count; i++) result[i + 1] = pidBytes[i];
            return result;
        }

        internal void Preamble(long? pid = null, bool realAttrs = false)
        {
            if (realAttrs)
            {
                // Ground truth: CComponentDefinition and CComponentInstance
                // both reference a real (but childless) CAttributeContainer
                // here instead of the null pointer every other entity in
                // this project uses.
                AddU16((ushort)(0x8000 | AttrContainerSlot));
                Alloc(); // a class-ref always allocates a new object slot, even a bookkeeping-only one
                AddZeros(3); // the container's own nested preamble: null attrs (2) + mask=0 (1)
                AddU16(0); // empty children-list terminator
            }
            else
            {
                Null_(); // no CAttributeContainer
            }
            long p = pid ?? AllocPid();
            AddRaw(EncodePid(p));
        }

        /// <summary>Like Preamble(realAttrs: true), but the attribute
        /// container's children list holds real content instead of closing
        /// immediately: an optional CFaceTextureCoords (frontMatrix/
        /// backMatrix - faces with explicit texture positioning only)
        /// followed by zero or more named CAttributeNamed dictionaries.</summary>
        internal void PreambleWithRealAttrs(
            double[]? frontMatrix = null,
            double[]? backMatrix = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            long? pid = null)
        {
            AddU16((ushort)(0x8000 | AttrContainerSlot));
            Alloc();
            AddZeros(3);
            if (attributeDicts != null)
            {
                foreach (var ad in attributeDicts)
                {
                    WriteAttributeDict(ad);
                }
            }
            if (frontMatrix != null || backMatrix != null)
            {
                WriteFaceTextureCoords(frontMatrix, backMatrix);
            }
            Null_(); // children-list terminator
            long p = pid ?? AllocPid();
            AddRaw(EncodePid(p));
        }

        internal static void ValidateAttributeValue(string key, object? value, int depth = 0)
        {
            if (depth > 64)
            {
                throw new SkpWriteException($"attribute '{key}': array nesting exceeds maximum depth (64)");
            }
            if (value == null || value is AttrNull) return;
            if (value is string || value is AttrString) return;
            if (value is int || value is AttrInt32) return;
            if (value is AttrByte || value is AttrShort || value is AttrFloat || value is AttrBool ||
                value is AttrColor || value is AttrTimestamp || value is AttrLength ||
                value is AttrPoint3d || value is AttrVector3d)
            {
                return;
            }
            if (value is AttrDouble ad)
            {
                if (double.IsNaN(ad.Value) || double.IsInfinity(ad.Value))
                {
                    throw new SkpWriteException($"attribute '{key}': non-finite floating-point value");
                }
                return;
            }
            if (value is double dv)
            {
                if (double.IsNaN(dv) || double.IsInfinity(dv))
                {
                    throw new SkpWriteException($"attribute '{key}': non-finite floating-point value");
                }
                return;
            }
            if (value is float fv)
            {
                if (float.IsNaN(fv) || float.IsInfinity(fv))
                {
                    throw new SkpWriteException($"attribute '{key}': non-finite floating-point value");
                }
                return;
            }
            if (value is AttrArray aa)
            {
                foreach (var item in aa.Items) ValidateAttributeValue(key, item, depth + 1);
                return;
            }
            if (value is IReadOnlyList<object?> roList)
            {
                foreach (var item in roList) ValidateAttributeValue(key, item, depth + 1);
                return;
            }
            throw new SkpWriteException(
                $"attribute '{key}': unsupported value type {value.GetType().Name} "
                + "(use string, int, double, IReadOnlyList<object>, or an Attr* typed wrapper)");
        }

        internal static void ValidateAttributeEntries(IReadOnlyDictionary<string, object> entries)
        {
            foreach (var kv in entries)
            {
                ValidateAttributeValue(kv.Key, kv.Value);
            }
        }

        internal static void ValidateAttributeDict(AttributeDict dict)
        {
            if (dict.DictName == null)
            {
                throw new SkpWriteException("attribute dictionary name must not be null");
            }
            foreach (var kv in dict.GetEntries())
            {
                if (kv.Key == null)
                {
                    throw new SkpWriteException("attribute key must not be null");
                }
                if (kv.Key.Length == 0)
                {
                    throw new SkpWriteException("attribute key must not be empty (empty string terminates CAttributeNamed)");
                }
                ValidateAttributeValue(kv.Key, kv.Value);
            }
        }

        private void WriteTypedAttributeValue(object? value)
        {
            if (value == null || value is AttrNull)
            {
                Buf.Add(CreateConstants.AttrTypeNull);
            }
            else if (value is AttrByte ab)
            {
                Buf.Add(CreateConstants.AttrTypeByte);
                Buf.Add(ab.Value);
            }
            else if (value is AttrShort ash)
            {
                Buf.Add(CreateConstants.AttrTypeShort);
                AddU16(unchecked((ushort)ash.Value));
            }
            else if (value is AttrInt32 ai)
            {
                Buf.Add(CreateConstants.AttrTypeInt32);
                AddI32(ai.Value);
            }
            else if (value is int iv)
            {
                Buf.Add(CreateConstants.AttrTypeInt32);
                AddI32(iv);
            }
            else if (value is AttrFloat af)
            {
                Buf.Add(CreateConstants.AttrTypeFloat);
                AddF32(af.Value);
            }
            else if (value is AttrDouble ad)
            {
                Buf.Add(CreateConstants.AttrTypeDouble);
                AddF64(ad.Value);
            }
            else if (value is double dv)
            {
                Buf.Add(CreateConstants.AttrTypeDouble);
                AddF64(dv);
            }
            else if (value is float fv)
            {
                Buf.Add(CreateConstants.AttrTypeDouble);
                AddF64(fv);
            }
            else if (value is AttrBool abo)
            {
                Buf.Add(CreateConstants.AttrTypeBool);
                Buf.Add(abo.Value ? (byte)1 : (byte)0);
            }
            else if (value is AttrColor ac)
            {
                Buf.Add(CreateConstants.AttrTypeColor);
                Buf.Add(ac.R);
                Buf.Add(ac.G);
                Buf.Add(ac.B);
                Buf.Add(ac.A);
            }
            else if (value is AttrTimestamp ats)
            {
                Buf.Add(CreateConstants.AttrTypeTime);
                AddU32(ats.Value);
            }
            else if (value is AttrString ast)
            {
                Buf.Add(CreateConstants.AttrTypeString);
                WriteStr(ast.Value);
            }
            else if (value is string s)
            {
                Buf.Add(CreateConstants.AttrTypeString);
                WriteStr(s);
            }
            else if (value is AttrArray aa)
            {
                Buf.Add(CreateConstants.AttrTypeArray);
                AddU32((uint)aa.Items.Count);
                foreach (var item in aa.Items) WriteTypedAttributeValue(item);
            }
            else if (value is IReadOnlyList<object?> roList)
            {
                Buf.Add(CreateConstants.AttrTypeArray);
                AddU32((uint)roList.Count);
                foreach (var item in roList) WriteTypedAttributeValue(item);
            }
            else if (value is AttrLength al)
            {
                Buf.Add(CreateConstants.AttrTypeLength);
                AddF64(al.Inches);
            }
            else if (value is AttrPoint3d ap)
            {
                Buf.Add(CreateConstants.AttrTypePoint3d);
                AddF64(ap.X);
                AddF64(ap.Y);
                AddF64(ap.Z);
            }
            else if (value is AttrVector3d av)
            {
                Buf.Add(CreateConstants.AttrTypeVector3d);
                AddF64(av.X);
                AddF64(av.Y);
                AddF64(av.Z);
            }
            else
            {
                throw new SkpWriteException($"unsupported attribute value type {value.GetType().Name}");
            }
        }

        internal void WriteAttributeDict(AttributeDict dict)
        {
            ValidateAttributeDict(dict);
            AddU16((ushort)(0x8000 | AttributeNamedSlot));
            Alloc();
            AddZeros(3); // this dict's own preamble: null attrs (2) + mask=0 (1), pid=0
            AddU32(0); // ground truth: read and discarded by the reader too
            WriteStr(dict.DictName);
            foreach (var kv in dict.GetEntries())
            {
                WriteStr(kv.Key);
                WriteTypedAttributeValue(kv.Value);
            }
            WriteStr(""); // empty-key terminator
            AddU32(0); // ground truth: read and discarded by the reader too
        }

        internal void WriteAttributeDict(string dictName, IReadOnlyDictionary<string, object> entries) =>
            WriteAttributeDict(new AttributeDict(dictName, entries));

        /// <summary>Write one CFaceTextureCoords record - the explicit
        /// front/back texture-positioning data a face's attribute
        /// container holds when either side has been explicitly
        /// positioned. frontMatrix/backMatrix are the 9-value row-major
        /// UV-to-world affine matrices from CreateMath.UvMatrixForFace, or
        /// null for a side that isn't explicitly positioned (written as
        /// identity).</summary>
        internal void WriteFaceTextureCoords(double[]? frontMatrix, double[]? backMatrix)
        {
            NewOfKnownClass("CFaceTextureCoords", CreateConstants.FtcSchema);
            Preamble(pid: 0);
            AddU32(0); // ground truth: read and discarded by the reader too
            var ks = new double[24];
            var front = frontMatrix ?? CreateConstants.IdentityUvMatrix;
            var back = backMatrix ?? CreateConstants.IdentityUvMatrix;
            Array.Copy(front, 0, ks, 0, 9);
            Array.Copy(back, 0, ks, 12, 9);
            foreach (var v in ks) AddF64(v);
            AddU32(0); // front pin count - this writer always emits a solved matrix, never raw pins
            AddU32(0); // back pin count
            AddU32(frontMatrix != null ? 1u : 0u); // fflags bit 0: front painted/positioned
            AddU32(backMatrix != null ? 1u : 0u); // bflags bit 0: back painted/positioned
        }

        internal void Drawbase(int mat = 0, int layer = 0, bool hidden = false, bool soft = false, bool smooth = false, bool locked = false)
        {
            var b = new byte[10];
            b[0] = (byte)(mat & 0xFF);
            b[1] = (byte)((mat >> 8) & 0xFF);
            b[2] = (byte)(hidden ? 1 : 0);
            // offsets 3-4: Legacy.cs's reader documents these as unused
            // padding, but real SketchUp silently drops any entity whose
            // drawbase has them zeroed - ground-truth-confirmed by diffing
            // real SDK-authored files. Must be 1, 1.
            b[3] = 1;
            b[4] = 1;
            b[5] = (byte)(soft ? 1 : 0);
            b[6] = (byte)(smooth ? 1 : 0);
            b[7] = (byte)(locked ? 1 : 0);
            b[8] = (byte)(layer & 0xFF);
            b[9] = (byte)((layer >> 8) & 0xFF);
            AddRaw(b);
        }

        internal int WriteVertex((double X, double Y, double Z) point)
        {
            int slot = NewOfKnownClass("CVertex", 0);
            Preamble();
            AddF64(point.X);
            AddF64(point.Y);
            AddF64(point.Z);
            return slot;
        }

        /// <summary>Write one CArcCurve record and return its slot - the
        /// shared geometric-parameter object a circle/arc's straight CEdge
        /// segments each carry a backref to. xAxis is the arc's own fixed
        /// 0-angle reference direction (a unit vector times radius, in the
        /// plane perpendicular to normal) - startAngle/endAngle (radians)
        /// are offsets from it, not the direction to the start point
        /// itself. The last three of the 14 stored values are the arc's y
        /// axis, normal x xAxis (the 90-degree direction, also of length
        /// radius).</summary>
        internal int WriteArcCurve(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, (double X, double Y, double Z) xAxis,
            double startAngle, double endAngle, double radius, int numSegments)
        {
            if (numSegments < 0 || numSegments > 0xFF)
            {
                throw new SkpWriteException($"num_segments must be between 0 and 255, got {numSegments}");
            }
            int slot = NewOfKnownClass("CArcCurve", CreateConstants.ArcCurveSchema);
            Preamble();
            Buf.Add(0);
            Buf.Add((byte)numSegments);
            AddZeros(3);
            foreach (var v in new[]
            {
                center.X, center.Y, center.Z, normal.X, normal.Y, normal.Z, xAxis.X, xAxis.Y, xAxis.Z,
                startAngle, endAngle,
                normal.Y * xAxis.Z - normal.Z * xAxis.Y,
                normal.Z * xAxis.X - normal.X * xAxis.Z,
                normal.X * xAxis.Y - normal.Y * xAxis.X,
            })
            {
                AddF64(v);
            }
            return slot;
        }

        /// <summary>Write one CCurve record and return its slot - a
        /// freeform polyline curve grouping (as opposed to CArcCurve's arc
        /// geometry): a labeled set of already-straight CEdge segments,
        /// with no geometric data of its own beyond how many edges share
        /// it. Ground truth: the record is just a 1-byte field - always 1
        /// in every sample tested (open or closed) - followed by numEdges
        /// as a u32.</summary>
        internal int WriteCurve(int numEdges)
        {
            int slot = NewOfKnownClass("CCurve", CreateConstants.CCurveSchema);
            Preamble();
            Buf.Add(1);
            AddU32((uint)numEdges);
            return slot;
        }

        internal void WriteStr(string s)
        {
            var encoded = Encoding.Unicode.GetBytes(s); // UTF-16LE on every .NET platform
            long n = encoded.Length / 2;
            if (n >= 0xFFFFFFFFL)
            {
                throw new SkpWriteException("string too long to encode");
            }
            Buf.Add(0xFF);
            Buf.Add(0xFE);
            Buf.Add(0xFF);
            if (n < 0xFF)
            {
                Buf.Add((byte)n);
            }
            else if (n < 0xFFFE)
            {
                Buf.Add(0xFF);
                AddU16((ushort)n);
            }
            else
            {
                Buf.Add(0xFF);
                AddU16(0xFFFF);
                AddU32((uint)n);
            }
            AddRaw(encoded);
        }

        internal int WriteMaterial(
            string name,
            (byte R, byte G, byte B, byte A) rgba,
            double? opacity = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (opacity.HasValue && !CreateMath.IsFinite(opacity.Value))
            {
                throw new SkpWriteException("material opacity must be finite");
            }
            if (attributeDicts != null)
            {
                foreach (var ad in attributeDicts) ValidateAttributeDict(ad);
            }
            int slot = NewOfKnownClass("CMaterial", CreateConstants.MaterialSchema);
            if (attributeDicts != null && attributeDicts.Count > 0)
            {
                PreambleWithRealAttrs(attributeDicts: attributeDicts);
            }
            else
            {
                Preamble();
            }
            WriteStr(name);
            AddU16(0); // texflag: solid color, no texture
            Buf.Add(rgba.R); Buf.Add(rgba.G); Buf.Add(rgba.B); Buf.Add(rgba.A);
            WriteStr(""); // texture path (empty - no texture)
            AddZeros(8); // unknown/padding - ground truth is all-zero here
            // Stored TRANSPARENCY (0 = opaque); see WriteTexturedMaterial.
            AddF64(opacity.HasValue ? 1.0 - opacity.Value : 1.0);
            Buf.Add(opacity.HasValue ? (byte)1 : (byte)0); // use_opacity gates it
            return slot;
        }

        /// <summary>Write one image-textured CMaterial record (embedding
        /// imageBytes verbatim inside a CDib sub-object) and return its
        /// slot. texturePath is stored as-is. subtype is CDib's image
        /// format tag (4 for PNG, 1 for JPEG).
        ///
        /// appliedWidth/appliedHeight both default to 1.0. Pass the
        /// material's real-world tile size for a textured material used
        /// with default (unpositioned) projection, to make the texture
        /// repeat at a specific size instead of every 1 inch (real
        /// SketchUp writes the material's own size here - a file authored
        /// in SketchUp Web carries 8.0 x 16.0 for a brick) - the reader's
        /// own ground-truth-derived UV formula divides a face's final UV
        /// by the material's applied width/height, for a default-projected
        /// face exactly as much as a positioned (frontUv/backUv) one.
        ///
        /// appliedWidth and opacity are appended after appliedHeight
        /// (rather than sitting next to it) so an existing positional call
        /// passing appliedHeight as the 5th argument keeps meaning what it
        /// always meant.</summary>
        private static (byte R, byte G, byte B, byte A) AverageTextureRgba(byte[] imageBytes, int subtype)
        {
            if (subtype != 4) return (255, 255, 255, 255);
            try
            {
                var (width, height, rgba) = GlbTextures.DecodePngRgba(imageBytes);
                ulong count = (ulong)width * (ulong)height;
                if (count == 0 || (ulong)rgba.Length != count * 4UL)
                {
                    return (255, 255, 255, 255);
                }
                ulong sr = 0, sg = 0, sb = 0, sa = 0;
                for (int i = 0; i < rgba.Length; i += 4)
                {
                    sr += rgba[i];
                    sg += rgba[i + 1];
                    sb += rgba[i + 2];
                    sa += rgba[i + 3];
                }
                return (
                    (byte)(sr / count),
                    (byte)(sg / count),
                    (byte)(sb / count),
                    (byte)(sa / count)
                );
            }
            catch
            {
                return (255, 255, 255, 255);
            }
        }

        internal int WriteTexturedMaterial(
            string name, byte[] imageBytes, string texturePath, int subtype,
            double? appliedHeight = null, double? appliedWidth = null, double? opacity = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (opacity.HasValue && !CreateMath.IsFinite(opacity.Value))
            {
                throw new SkpWriteException("texture opacity must be finite");
            }
            if (attributeDicts != null)
            {
                foreach (var ad in attributeDicts) ValidateAttributeDict(ad);
            }
            int slot = NewOfKnownClass("CMaterial", CreateConstants.MaterialSchema);
            if (attributeDicts != null && attributeDicts.Count > 0)
            {
                PreambleWithRealAttrs(attributeDicts: attributeDicts);
            }
            else
            {
                Preamble();
            }
            WriteStr(name);
            AddU16(1); // texflag: textured
            AddZeros(2); // texture-flag pad (v17+)
            NewOfKnownClass("CDib", CreateConstants.DibSchema);
            AddU32((uint)subtype);
            AddU32((uint)imageBytes.Length);
            AddRaw(imageBytes);
            if (subtype == 1)
            {
                // JPEG only: one extra u32 real SketchUp always writes here -
                // ground-truth confirmed constant 90 regardless of the
                // source JPEG's own actual encoded quality.
                AddU32(90);
            }
            // Applied size: how much MODEL SPACE one tile of the image
            // covers, in inches - two plain f64s. For a texture applied
            // WITHOUT positioning it is the only thing that says how big
            // the image is - such faces carry no per-face UV record at
            // all, so a wrong size here is the whole mapping wrong.
            AddF64(appliedWidth ?? 1.0);
            AddF64(appliedHeight ?? 1.0);
            WriteStr(texturePath);
            var (avgR, avgG, avgB, avgA) = AverageTextureRgba(imageBytes, subtype);
            // Image average RGBA, 0x00 separator, then material paint RGBA (alpha 255;
            // colorization is gated on the u32 material-type field below).
            AddRaw(new byte[] { avgR, avgG, avgB, avgA, 0, avgR, avgG, avgB, 255 });
            WriteStr(""); // second name field - empty in ground truth
            AddU32(1); AddU32(0); // blob (colorize-related, ground truth: 1, 0)
            // Opacity, and the u8 that GATES it. The stored f64 is
            // TRANSPARENCY (0 = opaque) - the reader turns it into the
            // opacity factor exposed with 1.0 - stored, and only when the
            // flag is set - so an opacity argument here is written
            // inverted and round-trips as itself. Hardcoding 1.0/false
            // meant a translucent material came out solid: a pool's water
            // at 0.6 exported as an opaque slab.
            AddF64(opacity.HasValue ? 1.0 - opacity.Value : 1.0);
            Buf.Add(opacity.HasValue ? (byte)1 : (byte)0);
            return slot;
        }

        /// <summary>Write one CLayer record and return its slot. CLayer is
        /// always already declared (the scaffold's Layer0 guarantees it),
        /// so this never emits a new-class declaration - only a short
        /// class-ref. Ground truth shows each top-level layer record
        /// contains a second, embedded pid (inside a 5-byte block after
        /// the visible name) - so each layer consumes 2 pids, not 1.
        /// withPids=false (used only for the layer a component definition
        /// embeds internally) omits both.</summary>
        internal int WriteLayer(
            string name,
            bool withPids = true,
            bool hidden = false,
            (byte R, byte G, byte B, byte A)? rgba = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (attributeDicts != null)
            {
                foreach (var ad in attributeDicts) ValidateAttributeDict(ad);
            }
            int slot = NewOfKnownClass("CLayer", CreateConstants.LayerSchema);
            if (attributeDicts != null && attributeDicts.Count > 0)
            {
                PreambleWithRealAttrs(attributeDicts: attributeDicts, pid: withPids ? (long?)null : 0);
            }
            else
            {
                Preamble(pid: withPids ? (long?)null : 0);
            }
            WriteStr(name);
            long pid2 = withPids ? AllocPid() : 0;
            // byte 0 is the hidden flag, bytes 1-2 are always zero (ground truth)
            Buf.Add((byte)(hidden ? 1 : 0));
            Buf.Add(0);
            Buf.Add(0);
            AddRaw(EncodePid(pid2));
            WriteStr($"Layer_{name}");
            AddU16(256); // ground truth is a constant 256 here
            if (rgba.HasValue)
            {
                var c = rgba.Value;
                Buf.Add(c.R); Buf.Add(c.G); Buf.Add(c.B); Buf.Add(c.A);
            }
            else
            {
                AddZeros(4);
            }
            WriteStr(""); // second name field - empty in ground truth
            AddZeros(8);
            AddF64(0.5); // 21-byte tail, opacity-like f64=0.5
            AddZeros(5);
            return slot;
        }

        /// <summary>Write a CThumbnail with a default camera and no image -
        /// ground truth shows the image itself is optional.</summary>
        internal void WriteThumbnail()
        {
            NewOfKnownClass("CThumbnail", CreateConstants.ThumbnailSchema);
            Preamble(pid: 0); // structural container: ground truth carries no pid
            AddU16((ushort)(0x8000 | CCameraSlot));
            Alloc();
            AddRaw(CreateConstants.ThumbnailCameraBody);
            Null_(); // no thumbnail image
        }

        /// <summary>Begin a CComponentDefinition record - everything up to
        /// (not including) its internal entity list. Returns
        /// (definitionSlot, countPatchPos): the caller writes the
        /// definition's geometry via further WriteFace calls, then must
        /// patch a u32 entity count at countPatchPos and call
        /// WriteDefinitionTail to close it out.</summary>
        internal (int Slot, int CountPatchPos) WriteDefinitionHeader(IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            int slot = NewOfKnownClass("CComponentDefinition", CreateConstants.DefinitionSchema);
            if (attributeDicts != null && attributeDicts.Count > 0)
            {
                PreambleWithRealAttrs(attributeDicts: attributeDicts);
            }
            else
            {
                Preamble(realAttrs: true); // ground truth: a real pid and a real (empty) attr container
            }
            AddRaw(CreateConstants.DefinitionBaseBlock);
            AddU32(1); // nlayers: always 1, an embedded copy of Layer0
            int embeddedLayerSlot = WriteLayer("Layer0", withPids: false);
            Backref(embeddedLayerSlot); // "decl": this definition's own active layer
            // A separate field from nested instances (which live in the
            // entity list just below, like any other entity) - ground
            // truth shows this counts CComponentDefinition classes declared
            // inline within this definition's own header, a distinct and
            // rarer construct this project has not needed.
            AddU32(0);
            int countPatchPos = Buf.Count;
            AddU32(0); // placeholder entity count, patched by the caller
            return (slot, countPatchPos);
        }

        /// <summary>Close out a CComponentDefinition record: relationship
        /// count, GUID, name, timestamp, behavior flags, and a default
        /// thumbnail.</summary>
        internal int WriteDefinitionTail(
            string name,
            bool isGroup = false,
            byte[]? guid = null,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            AddU32(0); // nrel: CRelationship count - always 0, not supported
            AddU16(0);
            AddRaw(guid ?? CreateMath.NewGuidBytes());
            WriteStr(name);
            WriteStr(""); // description - empty in ground truth
            WriteStr(""); // second name field - empty in ground truth
            AddU32((uint)DateTimeOffset.UtcNow.ToUnixTimeSeconds());
            // 43-byte gap; byte -9 (offset 34) carries the always-faces-camera (bit 0)
            // and shadows-face-sun (bit 1) behavior flags. The last u32 is 1 for the
            // definition of a group and 0 for a component's (SUComponentType_Group).
            byte behaviorByte = (byte)((alwaysFacesCamera ? 1 : 0) | (shadowsFaceSun ? 2 : 0));
            AddZeros(34);
            Buf.Add(behaviorByte);
            AddZeros(4);
            int groupFlagPos = Buf.Count;
            AddU32(isGroup ? 1u : 0u);
            WriteThumbnail();
            return groupFlagPos;
        }

        private void WriteInstanceLike(
            string className, int schema, bool realAttrs,
            int definitionSlot, string name,
            (double X, double Y, double Z) translation,
            double[]? matrix3x3,
            int mat, int layer,
            IReadOnlyList<AttributeDict>? attributeDicts,
            bool hidden)
        {
            NewOfKnownClass(className, schema);
            if (realAttrs && attributeDicts != null && attributeDicts.Count > 0)
            {
                PreambleWithRealAttrs(attributeDicts: attributeDicts);
            }
            else
            {
                Preamble(realAttrs: realAttrs);
            }
            Drawbase(mat: mat, layer: layer, hidden: hidden);
            Backref(definitionSlot);
            var m = matrix3x3 ?? new double[] { 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0 };
            foreach (var v in m) AddF64(v);
            AddF64(translation.X);
            AddF64(translation.Y);
            AddF64(translation.Z);
            AddF64(1.0);
            WriteStr(name);
            AddRaw(CreateMath.NewGuidBytes());
        }

        /// <summary>Write one CComponentInstance placing a copy of
        /// definitionSlot and return how many new root-entity-list slots
        /// it consumed - always 1. matrix3x3 is a row-major 3x3
        /// rotation/scale matrix (identity if null); translation is
        /// applied after it. Ground truth shows the file's transform
        /// encoding is exactly this 3x3 matrix (9 f64s) + translation
        /// (3 f64s) + a trailing 1.0 - the 4th row of a standard 4x4
        /// affine matrix, always [0, 0, 0, 1], is omitted entirely.</summary>
        internal int WriteInstance(
            int definitionSlot, string name,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            int instanceMaterial = 0, int instanceLayer = 0,
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            bool hidden = false)
        {
            // ground truth: instances also carry a real (empty) attr
            // container, unlike CGroup
            WriteInstanceLike(
                "CComponentInstance", CreateConstants.InstanceSchema, true,
                definitionSlot, name, translation, matrix3x3, instanceMaterial, instanceLayer,
                attributeDicts, hidden);
            return 1;
        }

        /// <summary>Write one CGroup placing a copy of definitionSlot and
        /// return how many new root-entity-list slots it consumed - always
        /// 1, same contract as WriteInstance. A group is structurally
        /// almost identical to a component instance - the two real
        /// differences are its class name/schema (CGroup, schema 1) and its
        /// attribute pointer: unlike CComponentInstance (which always
        /// carries a real, if often empty, CAttributeContainer regardless
        /// of whether attributes are given), a group only gets one when
        /// attributeDicts is actually given - matching WriteFace's
        /// conditional pattern instead. A real production Group WITH
        /// attributes (SketchUp 2020 export, ground truth) carries a
        /// genuine CAttributeContainer at this exact schema; a
        /// never-attributed group still correctly gets a null pointer
        /// either way (openskp#261).</summary>
        internal int WriteGroup(
            int definitionSlot, string name,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            int groupMaterial = 0, int groupLayer = 0,
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            bool hidden = false)
        {
            WriteInstanceLike(
                "CGroup", CreateConstants.GroupSchema, attributeDicts != null && attributeDicts.Count > 0,
                definitionSlot, name, translation, matrix3x3, groupMaterial, groupLayer,
                attributeDicts, hidden);
            return 1;
        }

        /// <summary>Write one CImage placing definitionSlot (the quad +
        /// texture material AddImage built for it) - return contract
        /// matches WriteInstance/WriteGroup (always 1).
        ///
        /// Legacy.cs's image reader treats CImage as "instance-shaped":
        /// preamble, drawbase, a definition back-ref, a 3x4 placement, a
        /// constant 1.0, a source-path string, and a 16-byte GUID -
        /// field-for-field identical in count and order to WriteInstance's
        /// own matrix3x3(9)+translation(3)+1.0(1)=13 f64s, name string,
        /// GUID. The source-path string is always empty - ground truth
        /// shows real SketchUp writes it empty too. No material argument -
        /// an Image entity isn't painted a material the way a face or
        /// instance can be; its appearance comes entirely from the
        /// definition's own textured face.</summary>
        internal int WriteImage(
            int definitionSlot,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            int imageLayer = 0,
            bool hidden = false)
        {
            WriteInstanceLike(
                "CImage", CreateConstants.ImageSchema, false,
                definitionSlot, "", translation, matrix3x3, 0, imageLayer,
                null, hidden);
            return 1;
        }

        private static (int, int) EdgeKeyOf(int a, int b) => a < b ? (a, b) : (b, a);

        /// <summary>Write a chain of straight CEdge records connecting
        /// points in order, sharing vertices/edges via vertexSlots/
        /// edgeRegistry exactly like WriteFace (which uses this for its
        /// own, always-closed polygon boundary) - closed=true also
        /// connects the last point back to the first; closed=false stops
        /// after the last pair. At most one of curveParams/
        /// polylineNumEdges should be given - both describe the SAME
        /// first-use-inline-declaration pattern (the shared curve object
        /// is declared inline as the FIRST newly-declared edge's own
        /// "curve" field, and every other edge newly declared by this call
        /// backrefs that same slot instead of writing a null curve).</summary>
        internal (List<int> EdgeSlots, List<int> EdgeSenses, int NewEntities) WriteEdgeChain(
            IReadOnlyList<(double X, double Y, double Z)> points,
            Dictionary<(double, double, double), int> vertexSlots,
            Dictionary<(int, int), (int EdgeSlot, int FwdV1)> edgeRegistry,
            bool closed,
            bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false,
            ArcCurveParams? curveParams = null,
            int? polylineNumEdges = null,
            int edgeLayer = 0)
        {
            int n = points.Count;
            int pairCount = closed ? n : n - 1;
            var curveForSeg = new (bool IsArc, ArcCurveParams Arc, int PolyEdges, int RunId)?[pairCount];
            if ((curveParams != null || polylineNumEdges.HasValue) && pairCount >= 2)
            {
                var tempSlots = new Dictionary<(double, double, double), int>();
                int nextTemp = -1;
                var addedEdges = new HashSet<(int, int)>();
                var segIsNew = new bool[pairCount];
                for (int i = 0; i < pairCount; i++)
                {
                    var p1 = points[i];
                    var p2 = points[(i + 1) % n];
                    if (p1 == p2) continue;
                    if (!vertexSlots.TryGetValue(p1, out int s1) && !tempSlots.TryGetValue(p1, out s1))
                    {
                        s1 = nextTemp--;
                        tempSlots[p1] = s1;
                    }
                    if (!vertexSlots.TryGetValue(p2, out int s2) && !tempSlots.TryGetValue(p2, out s2))
                    {
                        s2 = nextTemp--;
                        tempSlots[p2] = s2;
                    }
                    var ek = EdgeKeyOf(s1, s2);
                    if (!edgeRegistry.ContainsKey(ek) && addedEdges.Add(ek))
                    {
                        segIsNew[i] = true;
                    }
                }
                var runs = new List<List<int>>();
                var curRun = new List<int>();
                for (int i = 0; i < pairCount; i++)
                {
                    if (segIsNew[i])
                    {
                        curRun.Add(i);
                    }
                    else if (curRun.Count > 0)
                    {
                        runs.Add(curRun);
                        curRun = new List<int>();
                    }
                }
                if (curRun.Count > 0) runs.Add(curRun);
                if (closed && runs.Count >= 2 && runs[0][0] == 0 && runs[runs.Count - 1][runs[runs.Count - 1].Count - 1] == pairCount - 1)
                {
                    var merged = new List<int>(runs[runs.Count - 1].Count + runs[0].Count);
                    merged.AddRange(runs[runs.Count - 1]);
                    merged.AddRange(runs[0]);
                    var nextRuns = new List<List<int>> { merged };
                    for (int r = 1; r < runs.Count - 1; r++) nextRuns.Add(runs[r]);
                    runs = nextRuns;
                }
                for (int runId = 0; runId < runs.Count; runId++)
                {
                    var run = runs[runId];
                    int runLen = run.Count;
                    if (runLen < 2) continue;
                    if (curveParams != null)
                    {
                        var cp = curveParams.Value;
                        var subCp = cp;
                        if (runLen != cp.NumSegments)
                        {
                            int s0 = run[0];
                            double sweep = cp.EndAngle - cp.StartAngle;
                            double a0 = cp.StartAngle + sweep * ((double)s0 / cp.NumSegments);
                            double a1 = cp.StartAngle + sweep * ((double)(s0 + runLen) / cp.NumSegments);
                            if (closed && s0 + runLen > cp.NumSegments)
                            {
                                a0 -= 2.0 * Math.PI;
                                a1 -= 2.0 * Math.PI;
                            }
                            subCp = new ArcCurveParams(cp.Center, cp.Normal, cp.XAxis, a0, a1, cp.Radius, runLen);
                        }
                        foreach (int segIdx in run) curveForSeg[segIdx] = (true, subCp, 0, runId);
                    }
                    else
                    {
                        foreach (int segIdx in run) curveForSeg[segIdx] = (false, default, runLen, runId);
                    }
                }
            }

            var edgeSlots = new List<int>();
            var edgeSenses = new List<int>();
            int newEntities = 0;
            var runCurveSlots = new Dictionary<int, int>();

            for (int i = 0; i < pairCount; i++)
            {
                var p1 = points[i];
                var p2 = points[(i + 1) % n];
                if (p1 == p2) continue;
                bool hasV1 = vertexSlots.TryGetValue(p1, out int v1Known);
                bool hasV2 = vertexSlots.TryGetValue(p2, out int v2Known);
                (int, int)? key = (hasV1 && hasV2) ? EdgeKeyOf(v1Known, v2Known) : ((int, int)?)null;
                if (key.HasValue && edgeRegistry.TryGetValue(key.Value, out var existing))
                {
                    edgeSlots.Add(existing.EdgeSlot);
                    edgeSenses.Add(existing.FwdV1 == v1Known ? 0 : 1);
                    continue;
                }

                int edgeSlot = NewOfKnownClass("CEdge", 2);
                Preamble();
                Drawbase(layer: edgeLayer, hidden: hiddenEdges, soft: softEdges, smooth: smoothEdges);
                foreach (var pt in new[] { p1, p2 })
                {
                    if (!vertexSlots.TryGetValue(pt, out int vs))
                    {
                        vs = WriteVertex(pt);
                        vertexSlots[pt] = vs;
                    }
                    else
                    {
                        Backref(vs);
                    }
                }
                var spec = curveForSeg[i];
                if (spec == null)
                {
                    Null_(); // curve = null
                }
                else
                {
                    var sv = spec.Value;
                    if (runCurveSlots.TryGetValue(sv.RunId, out int cSlot))
                    {
                        Backref(cSlot);
                    }
                    else if (sv.IsArc)
                    {
                        var cp = sv.Arc;
                        runCurveSlots[sv.RunId] = WriteArcCurve(cp.Center, cp.Normal, cp.XAxis, cp.StartAngle, cp.EndAngle, cp.Radius, cp.NumSegments);
                    }
                    else
                    {
                        runCurveSlots[sv.RunId] = WriteCurve(sv.PolyEdges);
                    }
                }
                edgeSlots.Add(edgeSlot);
                edgeSenses.Add(0);
                newEntities++;
                int s1Final = vertexSlots[p1], s2Final = vertexSlots[p2];
                edgeRegistry[EdgeKeyOf(s1Final, s2Final)] = (edgeSlot, s1Final);
            }

            return (edgeSlots, edgeSenses, newEntities);
        }

        /// <summary>Write a partial (open) arc as a chain of straight
        /// CEdge records - no face, unlike WriteFace's always-closed
        /// polygon boundary. Returns how many new root-entity-list slots
        /// were consumed.</summary>
        internal int WriteArc(
            IReadOnlyList<(double X, double Y, double Z)> points,
            Dictionary<(double, double, double), int> vertexSlots,
            Dictionary<(int, int), (int, int)> edgeRegistry,
            ArcCurveParams curveParams,
            bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false)
        {
            var (_, _, newEntities) = WriteEdgeChain(points, vertexSlots, edgeRegistry, false, hiddenEdges, softEdges, smoothEdges, curveParams, null);
            return newEntities;
        }

        /// <summary>Write a freeform polyline curve - a chain of straight
        /// CEdge records connecting points in order, all sharing one
        /// CCurve grouping, no face. closed=true additionally connects the
        /// last point back to the first.</summary>
        internal int WritePolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            Dictionary<(double, double, double), int> vertexSlots,
            Dictionary<(int, int), (int, int)> edgeRegistry,
            bool closed = false, bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false, int layer = 0)
        {
            int n = points.Count;
            int pairCount = closed ? n : n - 1;
            var (_, _, newEntities) = WriteEdgeChain(points, vertexSlots, edgeRegistry, closed, hiddenEdges, softEdges, smoothEdges, null, pairCount, layer);
            return newEntities;
        }

        /// <summary>Write one planar face and return how many new
        /// root-entity-list slots it consumed (edges newly declared, plus
        /// the face itself). points form a closed polygon in order (do
        /// not repeat the first point at the end). Vertices and edges are
        /// shared automatically across calls via vertexSlots/edgeRegistry
        /// wherever coordinates coincide exactly. holes, if given, is a
        /// sequence of point lists - each an independent closed polygon
        /// cut out of the face, saved wound opposite to the outer boundary
        /// as SketchUp saves it, whichever way it is passed; ground truth shows a hole is just another
        /// CLoop in the face's own nloops list, with its own independent
        /// edges - the ONLY difference from the outer boundary loop is its
        /// first flag byte (0 instead of 1).</summary>
        internal int WriteFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            Dictionary<(double, double, double), int> vertexSlots,
            Dictionary<(int, int), (int, int)> edgeRegistry,
            int faceMaterial = 0, int faceLayer = 0, int backMaterial = 0,
            bool hidden = false, bool softEdges = false, bool smoothEdges = false, bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            ArcCurveParams? curveParams = null,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            holes ??= Array.Empty<IReadOnlyList<(double, double, double)>>();
            // Validate everything that CAN fail (a degenerate UV
            // correspondence, an unsupported attribute value) before
            // writing a single byte or touching vertexSlots/edgeRegistry
            // below - WriteEdgeChain mutates both this writer's own buffer
            // AND those caller-owned, shared-across-calls dicts as it
            // goes, with no rollback if something later in this method
            // throws; a caller that catches the exception and tries to
            // keep building (e.g. skipping one bad face while replaying
            // many, see Edit.cs) would otherwise be left with orphaned,
            // uncounted edges silently corrupting the rest of the file.
            var (nx, ny, nz, d) = CreateMath.PlaneFromPolygon(points);
            double[]? frontMatrix = frontUv != null ? CreateMath.UvMatrixForFace(ToPairs(frontUv), (nx, ny, nz)) : null;
            double[]? backMatrix = backUv != null ? CreateMath.UvMatrixForFace(ToPairs(backUv), (nx, ny, nz)) : null;
            if (attributeDicts != null)
            {
                foreach (var ad in attributeDicts) ValidateAttributeDict(ad);
            }
            if (holes.Count > 0)
            {
                double span = 0;
                foreach (var axis in new Func<(double X, double Y, double Z), double>[] { p => p.X, p => p.Y, p => p.Z })
                {
                    double min = double.PositiveInfinity, max = double.NegativeInfinity;
                    foreach (var p in points) { double v = axis(p); if (v < min) min = v; if (v > max) max = v; }
                    span = Math.Max(span, max - min);
                }
                double tol = Math.Max(span, 1.0) * 1e-6;
                foreach (var hole in holes)
                {
                    if (hole.Count < 3)
                    {
                        throw new SkpWriteException("a hole needs at least 3 points");
                    }
                    foreach (var p in hole)
                    {
                        double dist = nx * p.X + ny * p.Y + nz * p.Z - d;
                        if (Math.Abs(dist) > tol)
                        {
                            throw new SkpWriteException(
                                $"hole point ({p.X}, {p.Y}, {p.Z}) is {Math.Abs(dist):G6} units off the face's own "
                                + "plane - a hole must lie on the same plane as the outer boundary");
                        }
                    }
                }
            }

            var (edgeSlots, edgeSenses, newEntitiesStart) = WriteEdgeChain(points, vertexSlots, edgeRegistry, true, hiddenEdges, softEdges, smoothEdges, curveParams);
            int newEntities = newEntitiesStart;
            var holeLoops = new List<(List<int> EdgeSlots, List<int> EdgeSenses)>();
            foreach (var passed in holes)
            {
                var hole = CreateMath.WoundOpposite(passed, (nx, ny, nz));
                var (hEdgeSlots, hEdgeSenses, hNew) = WriteEdgeChain(hole, vertexSlots, edgeRegistry, true, hiddenEdges, softEdges, smoothEdges, null);
                holeLoops.Add((hEdgeSlots, hEdgeSenses));
                newEntities += hNew;
            }

            NewOfKnownClass("CFace", 3);
            if (frontUv != null || backUv != null || (attributeDicts != null && attributeDicts.Count > 0))
            {
                PreambleWithRealAttrs(frontMatrix, backMatrix, attributeDicts);
            }
            else
            {
                Preamble();
            }
            Drawbase(mat: faceMaterial, layer: faceLayer, hidden: hidden);
            // SketchUp stores a face's plane as n.p + d = 0 (checked on real files), so d is minus the
            // fitted n.centroid; PlaneFromPolygon returns +n.centroid.
            AddF64(nx); AddF64(ny); AddF64(nz); AddF64(-d);
            AddU32((uint)(1 + holes.Count)); // nloops

            int loopSlot = NewOfKnownClass("CLoop", 1);
            Preamble(pid: 0); // structural object: ground truth uses pid 0
            // Legacy.cs's reader treats these 2 bytes as opaque, but real
            // SketchUp requires 01 01, not 00 00 - same silent-drop failure
            // mode as the drawbase padding above.
            Buf.Add(1); Buf.Add(1);
            for (int i = 0; i < edgeSlots.Count; i++)
            {
                NewOfKnownClass("CEdgeUse", 1);
                Preamble(pid: 0);
                Backref(edgeSlots[i]);
                Buf.Add((byte)edgeSenses[i]);
                Backref(loopSlot);
            }
            Null_(); // loop terminator

            foreach (var (hEdgeSlots, hEdgeSenses) in holeLoops)
            {
                int hLoopSlot = NewOfKnownClass("CLoop", 1);
                Preamble(pid: 0);
                Buf.Add(0); Buf.Add(1); // ground truth: 0 marks a hole loop, not the boundary
                for (int i = 0; i < hEdgeSlots.Count; i++)
                {
                    NewOfKnownClass("CEdgeUse", 1);
                    Preamble(pid: 0);
                    Backref(hEdgeSlots[i]);
                    Buf.Add((byte)hEdgeSenses[i]);
                    Backref(hLoopSlot);
                }
                Null_();
            }

            AddU16((ushort)backMaterial);
            newEntities += 1; // the face itself
            return newEntities;
        }

        internal static void ValidateFinitePoint((double X, double Y, double Z) p, string caller)
        {
            if (double.IsNaN(p.X) || double.IsInfinity(p.X) ||
                double.IsNaN(p.Y) || double.IsInfinity(p.Y) ||
                double.IsNaN(p.Z) || double.IsInfinity(p.Z))
            {
                throw new SkpWriteException($"{caller}: coordinates must be finite");
            }
        }

        internal static (double Dx, double Dy, double Dz, double StartParam, double EndParam) ResolveConstructionLineParams(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2,
            (double X, double Y, double Z)? direction)
        {
            ValidateFinitePoint(point, "AddConstructionLine");
            if ((point2 == null) == (direction == null))
            {
                throw new SkpWriteException("AddConstructionLine: pass exactly one of point2 or direction");
            }
            if (point2 != null)
            {
                var p2 = point2.Value;
                ValidateFinitePoint(p2, "AddConstructionLine");
                double dx = p2.X - point.X;
                double dy = p2.Y - point.Y;
                double dz = p2.Z - point.Z;
                double length = Math.Sqrt(dx * dx + dy * dy + dz * dz);
                if (double.IsNaN(length) || double.IsInfinity(length) || length == 0.0)
                {
                    throw new SkpWriteException("AddConstructionLine: point and point2 coincide");
                }
                return (dx / length, dy / length, dz / length, 0.0, length);
            }
            var d = direction!.Value;
            ValidateFinitePoint(d, "AddConstructionLine");
            double dlen = Math.Sqrt(d.X * d.X + d.Y * d.Y + d.Z * d.Z);
            if (double.IsNaN(dlen) || double.IsInfinity(dlen) || dlen == 0.0)
            {
                throw new SkpWriteException("AddConstructionLine: direction must be finite and nonzero");
            }
            return (d.X / dlen, d.Y / dlen, d.Z / dlen, -CreateConstants.ClineInfinite, CreateConstants.ClineInfinite);
        }

        public void WriteConstructionLine(
            (double X, double Y, double Z) point,
            double dx, double dy, double dz,
            double startParam, double endParam,
            int layer = 0, bool hidden = false)
        {
            NewOfKnownClass("CConstructionLine", CreateConstants.ConstructionLineSchema);
            Preamble();
            Drawbase(layer: layer, hidden: hidden);
            foreach (var v in new[] { point.X, point.Y, point.Z, dx, dy, dz, startParam, endParam })
            {
                AddF64(v);
            }
            AddZeros(4); // trailer
        }

        public void WriteConstructionPoint((double X, double Y, double Z) position, int layer = 0, bool hidden = false)
        {
            ValidateFinitePoint(position, "AddConstructionPoint");
            NewOfKnownClass("CConstructionPoint", CreateConstants.ConstructionPointSchema);
            Preamble();
            Drawbase(layer: layer, hidden: hidden);
            foreach (var v in new[] { position.X, position.Y, position.Z, 0.0, 0.0, 0.0 })
            {
                AddF64(v);
            }
            AddZeros(1);
        }

        internal static (double A, double B, double C, double D) PrepareSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal)
        {
            ValidateFinitePoint(point, "AddSectionPlane");
            ValidateFinitePoint(normal, "AddSectionPlane");
            double nlen = Math.Sqrt(normal.X * normal.X + normal.Y * normal.Y + normal.Z * normal.Z);
            if (double.IsNaN(nlen) || double.IsInfinity(nlen) || nlen == 0.0)
            {
                throw new SkpWriteException("AddSectionPlane: normal must be nonzero");
            }
            double a = normal.X / nlen, b = normal.Y / nlen, c = normal.Z / nlen;
            double d = -(a * point.X + b * point.Y + c * point.Z);
            if (double.IsNaN(d) || double.IsInfinity(d))
            {
                throw new SkpWriteException("AddSectionPlane: section plane offset must be finite");
            }
            return (a, b, c, d);
        }

        internal void WriteSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            int layer = 0,
            bool hidden = false,
            bool locked = false)
        {
            var (a, b, c, d) = PrepareSectionPlane(point, normal);
            NewOfKnownClass("CSectionPlane", CreateConstants.SectionPlaneSchema);
            Preamble();
            Drawbase(0, layer, hidden, false, false, locked);
            AddF64(a);
            AddF64(b);
            AddF64(c);
            AddF64(d);
        }

        internal (int FirstSceneSlot, int StyleSlot, int StyleClassSlot) WriteScenes(
            IReadOnlyList<StoredScene> scenes,
            byte[] rendering,
            byte[] shadow,
            byte[] styleObject)
        {
            int firstSceneSlot = 0;
            int styleSlot = 0;
            int styleClassSlot = 0;
            for (int i = 0; i < scenes.Count; i++)
            {
                var sc = scenes[i];
                int sceneSlot = NewOfKnownClass("CViewPage", CreateConstants.ViewPageSchema);
                if (i == 0) firstSceneSlot = sceneSlot;
                Preamble();
                WriteStr(sc.Name);
                WriteStr("");
                AddU32(CreateConstants.PageCaptureAll);
                AddU16((ushort)(0x8000 | CCameraSlot));
                Alloc();
                AddRaw(BlankDocumentBuilder.PackCameraBody(
                    eye: sc.Eye,
                    target: sc.Target,
                    up: sc.Up,
                    clipNear: 1.0,
                    clipFar: 1000.0,
                    perspective: sc.Perspective,
                    fov: sc.Fov,
                    orthoHeight: sc.OrthoHeight));
                Null_(); // no thumbnail CDib
                Buf.Add(0);
                AddRaw(rendering);
                if (i == 0)
                {
                    AddRaw(styleObject);
                    styleClassSlot = Alloc();
                    styleSlot = Alloc();
                }
                else
                {
                    Backref(styleSlot);
                }
                AddZeros(3);
                AddRaw(shadow);
                AddRaw(CreateConstants.SceneAxesHeader);
                foreach (double v in CreateConstants.SceneAxesDoubles) AddF64(v);
                Buf.Add(0);
                AddU32(0); // no hidden entities
                AddU32((uint)sc.HiddenLayers.Count);
                foreach (int h in sc.HiddenLayers) Backref(h);
                AddU32(0); // no section planes
                Buf.Add(0x01);
                AddF64(-1.0);
                AddF64(-1.0);
                AddRaw(CreateConstants.SceneTailFlags);
                AddU32((uint)CreateConstants.SceneThumbnailPng.Length);
                AddRaw(CreateConstants.SceneThumbnailPng);
            }
            return (firstSceneSlot, styleSlot, styleClassSlot);
        }

        private static IReadOnlyList<((double, double, double), (double, double))> ToPairs(IReadOnlyList<UvCorrespondence> uv)
        {
            var list = new List<((double, double, double), (double, double))>(uv.Count);
            foreach (var c in uv) list.Add((c.Point, c.Uv));
            return list;
        }
    }

    /// <summary>The AddFace/AddInstance shape SkpBuilder and
    /// ComponentDefinitionBuilder both expose identically - lets Edit.cs's
    /// replay logic write one generic _ReplayBody-style helper that works
    /// against either the root builder or a nested definition builder,
    /// mirroring how edit.py's own _replay_body accepts either a Python
    /// SkpBuilder or ComponentDefinitionBuilder as its untyped `target`.</summary>
    internal interface IGeometryTarget
    {
        void AddFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material = null, int? layer = null, int? backMaterial = null,
            bool hidden = false, bool softEdges = false, bool smoothEdges = false, bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null, IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool autoTriangulate = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null);

        void AddInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null);

        void AddGroupInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null);

        void AddConstructionLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2 = null,
            (double X, double Y, double Z)? direction = null,
            int? layer = null,
            bool hidden = false);

        void AddConstructionPoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false);
    }

    /// <summary>Shared by SkpBuilder.AddFace and
    /// ComponentDefinitionBuilder.AddFace - writes points as one face
    /// normally, unless autoTriangulate is set AND the points aren't
    /// coplanar, in which case it fan-triangulates from points[0] and
    /// writes one real, always-planar triangular face per fan wedge
    /// instead of throwing. This mirrors real SketchUp's own UI behavior:
    /// a 4-point face you draw that isn't quite flat is silently split
    /// into 2 triangles rather than rejected. Not attempted for a
    /// genuinely degenerate (collinear) input, or when holes is given.
    /// Not compatible with frontUv/backUv: positioning a texture from one
    /// 3-point correspondence doesn't generalize to a fan of independently
    /// drawn triangles.</summary>
    internal static class FaceWriting
    {
        internal static int WriteFaceOrTriangulate(
            ArchiveWriter writer,
            IReadOnlyList<(double X, double Y, double Z)> points,
            Dictionary<(double, double, double), int> vertexSlots,
            Dictionary<(int, int), (int, int)> edgeRegistry,
            int material, int layer, int backMaterial,
            bool hidden, bool softEdges, bool smoothEdges, bool hiddenEdges,
            IReadOnlyList<UvCorrespondence>? frontUv, IReadOnlyList<UvCorrespondence>? backUv,
            IReadOnlyList<AttributeDict>? attributeDicts,
            bool autoTriangulate,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null)
        {
            bool hasHoles = holes != null && holes.Count > 0;
            if (hasHoles || !autoTriangulate || points.Count == 3 || CreateMath.IsCoplanar(points))
            {
                return writer.WriteFace(
                    points, vertexSlots, edgeRegistry,
                    material, layer, backMaterial,
                    hidden, softEdges, smoothEdges, hiddenEdges,
                    frontUv, backUv, attributeDicts,
                    holes: holes);
            }
            if (frontUv != null || backUv != null)
            {
                throw new SkpWriteException("auto_triangulate cannot be combined with front_uv/back_uv positioning");
            }
            foreach (var p in points)
            {
                if (double.IsNaN(p.X) || double.IsInfinity(p.X) ||
                    double.IsNaN(p.Y) || double.IsInfinity(p.Y) ||
                    double.IsNaN(p.Z) || double.IsInfinity(p.Z))
                {
                    throw new SkpWriteException("face contains non-finite coordinates");
                }
            }
            var triangles = new List<(double X, double Y, double Z)[]>();
            for (int i = 1; i < points.Count - 1; i++)
            {
                var tri = new[] { points[0], points[i], points[i + 1] };
                try
                {
                    CreateMath.PlaneFromPolygon(tri);
                }
                catch (SkpWriteException)
                {
                    continue;
                }
                triangles.Add(tri);
            }
            if (triangles.Count == 0)
            {
                throw new SkpWriteException("triangulation has no non-degenerate faces");
            }
            int total = 0;
            foreach (var tri in triangles)
            {
                total += writer.WriteFace(
                    tri, vertexSlots, edgeRegistry,
                    material, layer, backMaterial,
                    hidden, softEdges, smoothEdges, hiddenEdges,
                    null, null, attributeDicts);
            }
            return total;
        }
    }

    /// <summary>Display settings supported by the legacy v17 document scaffold.</summary>
    public sealed class DocumentOptions
    {
        /// <summary>Native UnitsOptions values: inches=0, feet=1, mm=2, cm=3, metres=4, yards=5.</summary>
        public int LengthUnit { get; set; } = 0;
        /// <summary>Decimal display precision for length measurements (<c>0</c> to <c>6</c>).</summary>
        public int LengthPrecision { get; set; } = 3;
        /// <summary>Native style item IDs and scalar values (colors are packed ABGR uint32 values).</summary>
        public Dictionary<int, double> StyleItems { get; set; } = new Dictionary<int, double>();
    }

    internal static class DocumentOptionsPatching
    {
        private static void WriteU32At(byte[] buf, int pos, uint v)
        {
            buf[pos] = (byte)(v & 0xFF);
            buf[pos + 1] = (byte)((v >> 8) & 0xFF);
            buf[pos + 2] = (byte)((v >> 16) & 0xFF);
            buf[pos + 3] = (byte)((v >> 24) & 0xFF);
        }

        private static void WriteU32At(List<byte> buf, int pos, uint v)
        {
            buf[pos] = (byte)(v & 0xFF);
            buf[pos + 1] = (byte)((v >> 8) & 0xFF);
            buf[pos + 2] = (byte)((v >> 16) & 0xFF);
            buf[pos + 3] = (byte)((v >> 24) & 0xFF);
        }

        private static uint ReadU32At(List<byte> buf, int pos) =>
            (uint)buf[pos] | ((uint)buf[pos + 1] << 8) | ((uint)buf[pos + 2] << 16) | ((uint)buf[pos + 3] << 24);

        public static void PatchDocumentPrefix(byte[] prefix, BlankDocument doc, DocumentOptions options)
        {
            var u = doc.UnitOptionOffsets;
            WriteU32At(prefix, u["LengthPrecision"], (uint)options.LengthPrecision);
            WriteU32At(prefix, u["LengthFormat"], 0u); // LengthFormat: decimal
            WriteU32At(prefix, u["LengthUnit"], (uint)options.LengthUnit);
            WriteU32At(prefix, u["AreaUnit"], (uint)options.LengthUnit);
            WriteU32At(prefix, u["VolumeUnit"], (uint)options.LengthUnit);
            foreach (var (id, offset, isBool) in doc.RenderingOptionFields)
            {
                if (!options.StyleItems.TryGetValue(id, out double v)) continue;
                if (isBool)
                {
                    prefix[offset] = v != 0.0 ? (byte)1 : (byte)0;
                }
                else
                {
                    WriteU32At(prefix, offset, unchecked((uint)(long)v));
                }
            }
        }

        public static void PatchStyleItems(List<byte> tail, int pos, int styleItemCount, DocumentOptions options)
        {
            for (int i = 0; i < styleItemCount; i++)
            {
                int id = unchecked((int)ReadU32At(tail, pos));
                bool valid = ReadU32At(tail, pos + 4) != 0;
                pos += 8;
                if (!valid) continue;
                uint kind = ReadU32At(tail, pos);
                pos += 4;
                int size = kind == 1 ? 1 : (kind == 7 ? 8 : 4);
                if (options.StyleItems.TryGetValue(id, out double v))
                {
                    if (kind == 1)
                    {
                        tail[pos] = v != 0.0 ? (byte)1 : (byte)0;
                    }
                    else if (kind == 4)
                    {
                        WriteU32At(tail, pos, unchecked((uint)(long)v));
                    }
                    else if (kind == 6)
                    {
                        var fBytes = BitConverter.GetBytes((float)v);
                        if (!BitConverter.IsLittleEndian) Array.Reverse(fBytes);
                        for (int b = 0; b < 4; b++) tail[pos + b] = fBytes[b];
                    }
                    else if (kind == 7)
                    {
                        var dBytes = BitConverter.GetBytes(v);
                        if (!BitConverter.IsLittleEndian) Array.Reverse(dBytes);
                        for (int b = 0; b < 8; b++) tail[pos + b] = dBytes[b];
                    }
                }
                pos += size;
            }
        }
    }

    /// <summary>Accumulates one component/group definition's geometry.
    /// Construct via <see cref="SkpBuilder.AddComponentDefinition"/> or
    /// <see cref="SkpBuilder.AddGroup"/>, not directly - use it with a
    /// <c>using</c> block. A component definition needs a separate
    /// <see cref="SkpBuilder.AddInstance"/> call per placement; a group
    /// places itself automatically when Dispose runs.
    ///
    /// <code>
    /// using (var chair = builder.AddComponentDefinition("Chair"))
    /// {
    ///     chair.AddFace(new (double,double,double)[] { (0,0,0), (20,0,0), (20,20,0), (0,20,0) });
    /// }
    /// builder.AddInstance(chair, translation: (100, 0, 0));
    /// </code>
    ///
    /// Note: unlike Python's context manager, Dispose() always attempts to
    /// finalize this definition (patch the entity count, write the tail,
    /// flush a pending group placement) even if the body of the using
    /// block itself threw - a narrow, documented divergence from
    /// create.py's own __exit__, which deliberately does nothing when an
    /// exception is already propagating (there is no fully portable,
    /// reliable way to detect "Dispose is running during exception
    /// unwinding" from inside Dispose itself in .NET). In the rare case
    /// where the block's own exception happened before any geometry was
    /// added, Dispose() will throw a new "no geometry" SkpWriteException
    /// that may replace the original exception in the propagation - if
    /// this matters for your use case, catch and handle within the using
    /// block instead of letting an exception escape it.
    /// </summary>
    public sealed class ComponentDefinitionBuilder : IDisposable, IGeometryTarget
    {
        internal readonly SkpBuilder Skp;
        internal readonly int Slot;
        /// <summary>Name of this component or group definition.</summary>
        public string Name { get; }
        private readonly int _countPatchPos;
        private readonly Dictionary<(double, double, double), int> _vertexSlots = new Dictionary<(double, double, double), int>();
        private readonly Dictionary<(int, int), (int, int)> _edgeRegistry = new Dictionary<(int, int), (int, int)>();
        private int _newEntityCount;
        private bool _closed;
        internal bool Closed => _closed;

        // Set only by SkpBuilder.AddGroup - a group places itself
        // immediately on close, unlike a plain component definition, which
        // needs an explicit later AddInstance call.
        private readonly GroupPlacement? _groupPlacement;
        private readonly byte[] _guid;
        private readonly bool _isGroup;
        private readonly bool _alwaysFacesCamera;
        private readonly bool _shadowsFaceSun;
        internal int? _groupFlagPos;

        internal ComponentDefinitionBuilder(
            SkpBuilder skp,
            int slot,
            string name,
            int countPatchPos,
            GroupPlacement? groupPlacement,
            byte[] guid,
            bool isGroup = false,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            Skp = skp;
            Slot = slot;
            Name = name;
            _countPatchPos = countPatchPos;
            _groupPlacement = groupPlacement;
            _guid = guid;
            _isGroup = isGroup;
            _alwaysFacesCamera = alwaysFacesCamera;
            _shadowsFaceSun = shadowsFaceSun;
        }

        private void CheckWritable(string action)
        {
            if (_closed)
            {
                throw new SkpWriteException(
                    $"component definition '{Name}' has already closed (its using block exited) - cannot add more {action} to it");
            }
        }

        /// <summary>Add one planar face to this definition - same
        /// behavior as <see cref="SkpBuilder.AddFace"/>, except
        /// vertices/edges are shared only within this definition, never
        /// with the root model or other definitions.</summary>
        public void AddFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material = null, int? layer = null, int? backMaterial = null,
            bool hidden = false, bool softEdges = false, bool smoothEdges = false, bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null, IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool autoTriangulate = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckWritable("faces");
            Skp.CheckMaterialHandle(material, "material");
            Skp.CheckMaterialHandle(backMaterial, "backMaterial");
            Skp.CheckLayerHandle(layer);
            CreateMath.CheckFinitePoints(points, "face");
            if (points.Count < 3)
            {
                throw new SkpWriteException("a face needs at least 3 points");
            }
            if (holes != null)
            {
                for (int i = 0; i < holes.Count; i++) CreateMath.CheckFinitePoints(holes[i], "face hole");
            }
            var resolvedAttributeDicts = BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            var scaledFront = CreateMath.ScalePins(frontUv, Skp.AppliedSizes, material);
            var scaledBack = CreateMath.ScalePins(backUv, Skp.AppliedSizes, backMaterial);
            _newEntityCount += FaceWriting.WriteFaceOrTriangulate(
                Skp.DefinitionWriter!, points, _vertexSlots, _edgeRegistry,
                material ?? 0, layer ?? 0, backMaterial ?? 0,
                hidden, softEdges, smoothEdges, hiddenEdges,
                scaledFront, scaledBack, resolvedAttributeDicts, autoTriangulate,
                holes: holes);
        }

        /// <summary>Add one circular face to this definition - same
        /// behavior as <see cref="SkpBuilder.AddCircle"/>, except
        /// vertices/edges are shared only within this definition.</summary>
        public void AddCircle(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, double radius,
            int numSegments = 24,
            int? material = null, int? layer = null, int? backMaterial = null,
            bool hidden = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null, IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckWritable("faces");
            Skp.CheckMaterialHandle(material, "material");
            Skp.CheckMaterialHandle(backMaterial, "backMaterial");
            Skp.CheckLayerHandle(layer);
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            normal = CreateMath.Normalize3(normal);
            radius = CreateMath.PositiveRadius(radius);
            CreateMath.CheckFiniteCurve(center, normal, radius);
            var writer = Skp.DefinitionWriter!;
            var (u, w) = CreateMath.CircleBasis(normal);
            var xAxis = (radius * u.X, radius * u.Y, radius * u.Z);
            var curveParams = new ArcCurveParams(center, normal, xAxis, 0.0, 2.0 * Math.PI, radius, numSegments);
            var points = CreateMath.CirclePoints(center, radius, numSegments, u, w);
            var resolvedAttributeDicts = BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            var scaledFront = CreateMath.ScalePins(frontUv, Skp.AppliedSizes, material);
            var scaledBack = CreateMath.ScalePins(backUv, Skp.AppliedSizes, backMaterial);
            _newEntityCount += writer.WriteFace(
                points, _vertexSlots, _edgeRegistry,
                material ?? 0, layer ?? 0, backMaterial ?? 0,
                hidden, false, false, false,
                scaledFront, scaledBack, resolvedAttributeDicts,
                curveParams: curveParams);
        }

        /// <summary>Add one partial (open) arc to this definition - same
        /// behavior as <see cref="SkpBuilder.AddArc"/>, except
        /// vertices/edges are shared only within this definition.</summary>
        public void AddArc(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, double radius,
            double startAngle, double endAngle,
            int numSegments = 24,
            bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false)
        {
            CheckWritable("arcs");
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            if (endAngle == startAngle)
            {
                throw new SkpWriteException("start_angle and end_angle must differ - use AddCircle for a full circle");
            }
            normal = CreateMath.Normalize3(normal);
            radius = CreateMath.PositiveRadius(radius);
            CreateMath.CheckFiniteCurve(center, normal, radius, startAngle, endAngle);
            var writer = Skp.DefinitionWriter!;
            var (u, w) = CreateMath.CircleBasis(normal);
            var xAxis = (radius * u.X, radius * u.Y, radius * u.Z);
            var curveParams = new ArcCurveParams(center, normal, xAxis, startAngle, endAngle, radius, numSegments);
            var points = CreateMath.ArcPoints(center, radius, numSegments, u, w, startAngle, endAngle);
            _newEntityCount += writer.WriteArc(points, _vertexSlots, _edgeRegistry, curveParams, hiddenEdges, softEdges, smoothEdges);
        }

        /// <summary>Add one freeform polyline curve to this definition -
        /// same behavior as <c>SkpBuilder.AddPolyline</c>, except
        /// vertices/edges are shared only within this definition.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            bool closed = false, bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false,
            int? layer = null)
        {
            CheckWritable("polylines");
            Skp.CheckLayerHandle(layer);
            CreateMath.CheckFinitePoints(points, "polyline");
            if (points.Count < 2)
            {
                throw new SkpWriteException("a polyline needs at least 2 points");
            }
            _newEntityCount += Skp.DefinitionWriter!.WritePolyline(points, _vertexSlots, _edgeRegistry, closed, hiddenEdges, softEdges, smoothEdges, layer ?? 0);
        }

        /// <summary>Add one freeform polyline curve to this definition configured with <see cref="PolylineOptions"/>.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            PolylineOptions options)
        {
            var opts = options ?? new PolylineOptions();
            AddPolyline(points, opts.Closed, opts.HiddenEdges, opts.SoftEdges, opts.SmoothEdges, opts.Layer);
        }

        /// <summary>Add a construction/guide line to this definition (local
        /// coordinates) - same behavior as
        /// <see cref="SkpBuilder.AddConstructionLine"/>.</summary>
        public void AddConstructionLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2 = null,
            (double X, double Y, double Z)? direction = null,
            int? layer = null,
            bool hidden = false)
        {
            CheckWritable("construction lines");
            Skp.CheckLayerHandle(layer);
            var (dx, dy, dz, startParam, endParam) = ArchiveWriter.ResolveConstructionLineParams(point, point2, direction);
            Skp.DefinitionWriter!.WriteConstructionLine(point, dx, dy, dz, startParam, endParam, layer ?? 0, hidden);
            _newEntityCount += 1;
        }

        /// <summary>Add a construction/guide point to this definition (local
        /// coordinates) - same behavior as
        /// <see cref="SkpBuilder.AddConstructionPoint"/>.</summary>
        public void AddConstructionPoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false)
        {
            CheckWritable("construction points");
            Skp.CheckLayerHandle(layer);
            Skp.DefinitionWriter!.WriteConstructionPoint(position, layer ?? 0, hidden);
            _newEntityCount += 1;
        }

        /// <summary>Add a section plane inside this component definition.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            int? layer = null,
            bool hidden = false,
            bool locked = false)
        {
            CheckWritable("section planes");
            Skp.CheckLayerHandle(layer);
            Skp.DefinitionWriter!.WriteSectionPlane(point, normal, layer ?? 0, hidden, locked);
            _newEntityCount += 1;
        }

        /// <summary>Add a section plane inside this component definition configured with <see cref="SectionPlaneOptions"/>.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            SectionPlaneOptions options)
        {
            var opts = options ?? new SectionPlaneOptions();
            AddSectionPlane(point, normal, opts.Layer, opts.Hidden, opts.Locked);
        }

        /// <summary>Place one instance of another, already-closed
        /// component definition inside this one - the same nesting real
        /// SketchUp supports. definition must come from this same
        /// builder, and must already be closed - only one definition can
        /// be open on a given builder at once, and that one is always
        /// `this` while its own using block is active, so any OTHER
        /// definition from this builder reachable here was necessarily
        /// closed before `this` was even opened - that ordering is also
        /// what rules out cycles.</summary>
        public void AddInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckWritable("instances");
            Skp.CheckMaterialHandle(material, "material");
            Skp.CheckLayerHandle(layer);
            if (!ReferenceEquals(definition.Skp, Skp))
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' belongs to a different builder (a different NewFile() call) - its slot number is meaningless here");
            }
            if (ReferenceEquals(definition, this))
            {
                throw new SkpWriteException($"component definition '{Name}' cannot nest an instance of itself");
            }
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            var resolvedAttributeDicts = BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            _newEntityCount += Skp.DefinitionWriter!.WriteInstance(
                definition.Slot, name ?? definition.Name, translation, resolved, material ?? 0, layer ?? 0,
                resolvedAttributeDicts, hidden);
        }

        /// <summary>Place another, already-closed component definition
        /// inside this one as a *group* (CGroup) rather than a component
        /// instance - otherwise identical to <see cref="AddInstance"/>,
        /// including the same already-closed/same-builder/no-self-
        /// reference requirements. Unlike the self-placing
        /// <see cref="SkpBuilder.AddGroup"/> at the root level, a nested
        /// group can't be declared inline: this format has no way to
        /// embed one definition's declaration inside another's - so build
        /// the group's geometry with a normal AddComponentDefinition
        /// first, then place it here.</summary>
        public void AddGroupInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckWritable("groups");
            Skp.CheckMaterialHandle(material, "material");
            Skp.CheckLayerHandle(layer);
            if (!ReferenceEquals(definition.Skp, Skp))
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' belongs to a different builder (a different NewFile() call) - its slot number is meaningless here");
            }
            if (ReferenceEquals(definition, this))
            {
                throw new SkpWriteException($"component definition '{Name}' cannot nest a group instance of itself");
            }
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            var resolvedAttributeDicts = BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            _newEntityCount += Skp.DefinitionWriter!.WriteGroup(definition.Slot, name ?? definition.Name, translation, resolved, material ?? 0, layer ?? 0, resolvedAttributeDicts, hidden);
            // the definition behind a group is a group's definition to SketchUp: flag it (it closed earlier in the same definition buffer, which is only copied out on save). A definition placed both as a group and as a component instance reads as a group.
            if (definition._groupFlagPos.HasValue) Skp.DefinitionWriter!.PatchU32(definition._groupFlagPos.Value, 1u);
        }

        /// <summary>Add a FREE linear dimension between two explicit points
        /// (inches, definition-local space) - same behavior as
        /// <c>SkpBuilder.AddDimension</c>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset = 10.0,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            CheckWritable("dimensions");
            Skp.CheckLayerHandle(layer);
            Skp.WriteDimensionTo(Skp.DefinitionWriter!, p1, p2, offset, null, layer, hidden, text);
            _newEntityCount += 1;
        }

        /// <summary>Place a linear dimension at signed scalar <paramref name="offset"/> in definition-local space with <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offset, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Place a linear dimension using an explicit 3D offset vector
        /// (inches, definition-local space) whose component perpendicular to
        /// p1-&gt;p2 determines the plane and side of the dimension line.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            CheckWritable("dimensions");
            Skp.CheckLayerHandle(layer);
            Skp.WriteDimensionTo(Skp.DefinitionWriter!, p1, p2, 0.0, offsetVector, layer, hidden, text);
            _newEntityCount += 1;
        }

        /// <summary>Place a linear dimension in definition-local space with <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offsetVector, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Add owner-local leader or screen text, with optional tag and hidden state.</summary>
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
            CheckWritable("text");
            Skp.CheckLayerHandle(layer);
            Skp.WriteTextTo(
                Skp.DefinitionWriter!,
                text,
                point,
                leader ?? (15.0, 15.0, 15.0),
                layer,
                hidden,
                leaderType,
                arrowType,
                screenPosition,
                displayLeader);
            _newEntityCount += 1;
        }

        /// <summary>Add owner-local leader or screen text configured with <see cref="TextOptions"/>.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            TextOptions options)
        {
            var opts = options ?? new TextOptions();
            AddText(
                text,
                point,
                leader,
                opts.Layer,
                opts.Hidden,
                opts.LeaderType,
                opts.ArrowType,
                opts.ScreenPosition,
                opts.DisplayLeader);
        }

        internal static List<AttributeDict>? BuildAttributeDicts(
            IReadOnlyDictionary<string, object>? attributes,
            string dictName,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            bool hasAttributes = attributes != null && attributes.Count > 0;
            bool hasAttributeDicts = attributeDicts != null && attributeDicts.Count > 0;
            if (hasAttributes && hasAttributeDicts)
            {
                throw new SkpWriteException(
                    "pass either attributes/attributeDictName or attributeDicts, not both");
            }
            if (hasAttributes)
            {
                return new List<AttributeDict> { new AttributeDict(dictName, attributes!) };
            }
            if (hasAttributeDicts)
            {
                return new List<AttributeDict>(attributeDicts!);
            }
            return null;
        }

        /// <summary>Finalizes this definition's entity stream and flushes its auto-placement if created via <see cref="SkpBuilder.AddGroup"/>.</summary>
        public void Dispose()
        {
            if (_closed) return;
            if (_newEntityCount == 0)
            {
                throw new SkpWriteException($"component definition '{Name}' has no geometry - add at least one face");
            }
            var writer = Skp.DefinitionWriter!;
            writer.PatchU32(_countPatchPos, (uint)_newEntityCount);
            _groupFlagPos = writer.WriteDefinitionTail(
                Name,
                _groupPlacement.HasValue || _isGroup,
                _guid,
                _alwaysFacesCamera,
                _shadowsFaceSun);
            _closed = true;
            Skp.ClearOpenDefinition(this);
            if (_groupPlacement.HasValue)
            {
                // Deferred rather than written here: writing immediately
                // would call EnsureGeometryWriter() and lock in root-level
                // slot numbering right away, which would wrongly reject
                // any further AddGroup/AddComponentDefinition call after
                // this one - group placements are flushed together the
                // first time anything actually needs the geometry writer.
                Skp.EnqueuePendingGroup(this, _groupPlacement.Value);
            }
        }
    }

    /// <summary>(translation, matrix3x3, material, layer, attributeDicts,
    /// hidden) for a group's deferred self-placement - mirrors create.py's
    /// group_placement tuple.</summary>
    internal readonly struct GroupPlacement
    {
        public readonly (double X, double Y, double Z) Translation;
        public readonly double[]? Matrix3x3;
        public readonly int Material;
        public readonly int Layer;
        public readonly IReadOnlyList<AttributeDict>? AttributeDicts;
        public readonly bool Hidden;

        public GroupPlacement((double X, double Y, double Z) translation, double[]? matrix3x3, int material, int layer, IReadOnlyList<AttributeDict>? attributeDicts, bool hidden)
        {
            Translation = translation;
            Matrix3x3 = matrix3x3;
            Material = material;
            Layer = layer;
            AttributeDicts = attributeDicts;
            Hidden = hidden;
        }
    }

    /// <summary>Accumulates geometry and writes it into a new legacy-format
    /// (v17) .skp file. Construct via <see cref="SkpCreate.NewFile"/>, not
    /// directly. Direct port of create.py's SkpBuilder - see this file's
    /// own header comment (and create.py's module docstring) for the full
    /// splicing strategy this constructor and <see cref="ToBytes"/>
    /// implement.</summary>
    public sealed class SkpBuilder : IGeometryTarget
    {
        private readonly byte[] _data;
        private readonly int _materialInsertPos;
        private readonly int _base;
        private readonly int _layerCountPos;
        private readonly int _origLayerCount;
        private readonly int _layerInsertPos;
        private readonly int _defCountPos;
        private readonly int _origDefCount;
        private readonly int _rootCountPos;
        private readonly int _origRootCount;
        private readonly int _tailPos;

        // The scaffold-derived starting slot for anything written AFTER the
        // (always byte-for-byte-copied) layer/definition/root-entity
        // region - i.e. where geometry's own new slots would start if zero
        // materials or layers are added. Materials splice in before the
        // layer list and layers splice in right after the existing ones,
        // so every slot from here on shifts by however many slots each
        // section ends up consuming.
        private readonly int _scaffoldNextSlot;
        private readonly Dictionary<string, int> _scaffoldClassSlot;

        // Materials always start allocating at `_base`, the same slot the
        // (possibly absent) material section would have occupied.
        private readonly ArchiveWriter _materialWriter;

        // First persistent id this builder hands out: one past the scaffold's
        // own counter.
        internal readonly long _pidStart;

        /// <summary>The next free persistent ID: sections are written in order
        /// (materials, layers, definitions, root geometry), each continuing
        /// where the previous one stopped.</summary>
        internal long NextPid() =>
            (_geometryWriter ?? DefinitionWriter ?? _layerWriter ?? _materialWriter).NextPid;

        /// <summary>Every material registered so far, by name - populated
        /// by AddMaterial/AddTextureMaterial as a side effect (they
        /// already de-dupe by name through this same dictionary), not
        /// something a caller needs to maintain separately.</summary>
        public Dictionary<string, int> MaterialsByName { get; } = new Dictionary<string, int>();
        internal readonly Dictionary<int, (double Width, double Height)> AppliedSizes =
            new Dictionary<int, (double Width, double Height)>();
        private int _materialCount;

        // Deferred: layers splice in AFTER materials, so the layer
        // writer's starting slot depends on the final material count.
        // Constructed lazily on the first AddLayer() call.
        private readonly int _layerWriterBase;
        private ArchiveWriter? _layerWriter;
        private int _layerWriterStart;

        /// <summary>Every layer registered so far, by name - same pattern
        /// as MaterialsByName, populated automatically by AddLayer.</summary>
        public Dictionary<string, int> LayersByName { get; } = new Dictionary<string, int>();
        private int _layerCount;
        private readonly List<StoredScene> _scenes = new List<StoredScene>();

        // Deferred the same way as the layer writer: component
        // definitions splice in after layers, before root-level geometry,
        // so their starting slot depends on the final material+layer
        // shift.
        internal ArchiveWriter? DefinitionWriter;
        private int _definitionWriterStart;
        private int _definitionCount;
        private ComponentDefinitionBuilder? _openDefinition;
        private readonly List<(ComponentDefinitionBuilder Comp, GroupPlacement Placement)> _pendingGroups =
            new List<(ComponentDefinitionBuilder, GroupPlacement)>();

        private ArchiveWriter? _geometryWriter;
        private readonly Dictionary<(double, double, double), int> _vertexSlots = new Dictionary<(double, double, double), int>();
        private readonly Dictionary<(int, int), (int, int)> _edgeRegistry = new Dictionary<(int, int), (int, int)>();
        private int _newEntityCount;
        private int _faceCount;
        private DocumentOptions? _documentOptions;

        /// <summary>Set decimal display units and working/saved style values without scaling geometry.</summary>
        public void SetDocumentOptions(DocumentOptions options)
        {
            if (options == null) throw new ArgumentNullException(nameof(options));
            if (options.LengthUnit < 0 || options.LengthUnit > 5 ||
                options.LengthPrecision < 0 || options.LengthPrecision > 6)
            {
                throw new SkpWriteException("invalid decimal display units or precision");
            }
            var copied = new Dictionary<int, double>();
            if (options.StyleItems != null)
            {
                foreach (var kv in options.StyleItems)
                {
                    if (double.IsNaN(kv.Value) || double.IsInfinity(kv.Value) ||
                        kv.Value < -2147483648.0 || kv.Value > 4294967295.0)
                    {
                        throw new SkpWriteException("style scalar is out of range");
                    }
                    copied[kv.Key] = kv.Value;
                }
            }
            _documentOptions = new DocumentOptions
            {
                LengthUnit = options.LengthUnit,
                LengthPrecision = options.LengthPrecision,
                StyleItems = copied,
            };
        }

        // One CSkFont per file, serialized inline at the first
        // dimension/text's font field (exactly as SketchUp writes it) and
        // re-used by back-ref afterwards - see AddDimension/AddText.
        private readonly BlankDocument _doc;
        private readonly byte[] _dimFontPayload;
        private int? _dimFontSlot;
        private byte[]? _modelGuid;

        /// <summary>Set the file/model UUID (also its identity when imported as a component).
        /// Accepts 32 hex digits or 8-4-4-4-12, case-insensitive; invalid values throw
        /// <see cref="SkpWriteException"/>. Empty generates a new UUID.</summary>
        public void SetGuid(string guid)
        {
            if (guid == null)
            {
                throw new SkpWriteException("GUID must contain 32 hex digits or use 8-4-4-4-12 notation");
            }
            _modelGuid = CreateMath.ArchiveUuid(guid);
        }

        internal SkpBuilder(BlankDocument? doc = null, bool preserveDocGuid = false)
        {
            _doc = doc ?? CreateConstants.BlankDoc;
            bool hasCustomDocGuid = preserveDocGuid;
            if (!hasCustomDocGuid && doc != null)
            {
                for (int i = 0; i < 16; i++)
                {
                    if (_doc.Data[_doc.ModelGuidOffset + i] != CreateConstants.BlankDoc.Data[CreateConstants.BlankDoc.ModelGuidOffset + i])
                    {
                        hasCustomDocGuid = true;
                        break;
                    }
                }
            }
            _modelGuid = hasCustomDocGuid ? null : CreateMath.ArchiveUuid("");
            _dimFontPayload = BlankDocumentBuilder.PackSkFontBody(
                _doc.DimFontName,
                _doc.DimFontPointSize,
                _doc.DimFontFlags,
                _doc.DimFontUseWorldSize,
                _doc.DimFontWorldSize);
            _data = _doc.Data;
            _materialInsertPos = _doc.MaterialInsertPos;
            _base = _doc.MaterialBaseSlot;
            _layerCountPos = _doc.LayerCountPos;
            _origLayerCount = _doc.OrigLayerCount;
            _layerInsertPos = _doc.LayerInsertPos;
            _defCountPos = _doc.DefCountPos;
            _origDefCount = _doc.OrigDefCount;
            _rootCountPos = _doc.RootCountPos;
            _origRootCount = _doc.OrigRootCount;
            _tailPos = _doc.TailPos;
            _scaffoldNextSlot = _doc.ScaffoldNextSlot;
            _scaffoldClassSlot = new Dictionary<string, int>(_doc.ScaffoldClassSlot.ToDictionary(kv => kv.Key, kv => kv.Value));
            _pidStart = (long)BitConverter.ToUInt64(_data, _doc.PidCounterOffset);
            _materialWriter = new ArchiveWriter(
                _base,
                new Dictionary<string, int>(),
                _pidStart,
                _doc.AttrContainerSlot,
                _doc.AttributeNamedSlot,
                _doc.CCameraSlot);
            _layerWriterBase = _doc.LayerWriterBaseSlot;
        }

        /// <summary>Register a solid-color material and return a handle to
        /// pass as AddFace's material argument. rgba is (r, g, b, a),
        /// each 0-255.
        ///
        /// Calling this again with a name already registered returns the
        /// same handle rather than creating a duplicate material.
        ///
        /// All materials must be added before the first AddFace call - the
        /// geometry section's slot numbering is fixed once writing begins,
        /// and depends on the final material count. They must also come
        /// before any AddLayer or AddComponentDefinition call - materials
        /// are spliced in earlier in the file, so both of those sections'
        /// own slot numbering depends on the final material count too.</summary>
        public int AddMaterial(
            string name,
            (int R, int G, int B, int A) rgba,
            double? opacity = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (_geometryWriter != null)
            {
                throw new SkpWriteException("AddMaterial must be called before any AddFace calls");
            }
            if (_layerWriter != null)
            {
                throw new SkpWriteException("AddMaterial must be called before any AddLayer calls");
            }
            if (DefinitionWriter != null)
            {
                throw new SkpWriteException("AddMaterial must be called before any AddComponentDefinition calls");
            }
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            ValidateByteRange(rgba.R, nameof(rgba.R));
            ValidateByteRange(rgba.G, nameof(rgba.G));
            ValidateByteRange(rgba.B, nameof(rgba.B));
            ValidateByteRange(rgba.A, nameof(rgba.A));
            if (rgba.A < 255)
            {
                if (!opacity.HasValue) opacity = rgba.A / 255.0;
                rgba = (rgba.R, rgba.G, rgba.B, 255);
            }
            var resolvedDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            int slot = _materialWriter.WriteMaterial(name, ((byte)rgba.R, (byte)rgba.G, (byte)rgba.B, (byte)rgba.A), opacity, resolvedDicts);
            MaterialsByName[name] = slot;
            _materialCount += 1;
            return slot;
        }

        /// <summary>Convenience overload defaulting alpha to 255 (opaque).</summary>
        public int AddMaterial(
            string name,
            (int R, int G, int B) rgb,
            double? opacity = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null) =>
            AddMaterial(name, (rgb.R, rgb.G, rgb.B, 255), opacity, attributes, attributeDictName, attributeDicts);

        private static void ValidateByteRange(int v, string label)
        {
            if (v < 0 || v > 255)
            {
                throw new SkpWriteException("rgba must be 4 integers in 0-255");
            }
        }

        /// <summary>Register an image-textured material from a local PNG
        /// or JPEG file and return a handle to pass as AddFace's material
        /// argument. The format is detected from the file's own magic
        /// bytes, not its extension - PNG and JPEG are the only two this
        /// project has confirmed the on-disk CDib subtype tag for via SDK
        /// ground truth. Same ordering rules as AddMaterial.
        ///
        /// appliedHeight/appliedWidth, if given, are the applied size in
        /// INCHES - how much model space one tile of the image covers.
        /// Both default to 1.0. A texture applied without positioning
        /// carries no per-face UV record, so this pair IS its mapping -
        /// see WriteTexturedMaterial's own note for why it matters even
        /// for AddFace's frontUv/backUv pinning (a positioned mapping
        /// still divides by it). appliedWidth and opacity sit after
        /// appliedHeight (not alongside it) so an existing positional call
        /// passing appliedHeight as the 3rd argument keeps meaning what it
        /// always meant.
        ///
        /// filename, if given, is the stored texture path; null stores the
        /// file name of imagePath without its folder.</summary>
        public int AddTextureMaterial(
            string name, string imagePath, double? appliedHeight = null, double? appliedWidth = null, double? opacity = null, string? filename = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes", IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (_geometryWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterial must be called before any AddFace calls");
            }
            if (_layerWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterial must be called before any AddLayer calls");
            }
            if (DefinitionWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterial must be called before any AddComponentDefinition calls");
            }
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            var resolvedDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            byte[] imageBytes = System.IO.File.ReadAllBytes(imagePath);
            int subtype = CreateMath.DetectImageSubtype(imageBytes);
            int slot = _materialWriter.WriteTexturedMaterial(name, imageBytes, filename ?? VffCreateMath.PathBasename(imagePath), subtype, appliedHeight, appliedWidth, opacity, resolvedDicts);
            MaterialsByName[name] = slot;
            AppliedSizes[slot] = (appliedWidth ?? 1.0, appliedHeight ?? 1.0);
            _materialCount += 1;
            return slot;
        }

        /// <summary>Register an image-textured material from PNG, JPEG, or TIFF bytes in memory.
        /// When <paramref name="filename"/> is <c>null</c>, the stored texture path defaults to
        /// <paramref name="name"/> plus <c>.png</c>, <c>.jpg</c>, or <c>.tif</c> according to the
        /// detected image subtype.</summary>
        public int AddTextureMaterialBytes(
            string name,
            byte[] imageBytes,
            double? appliedHeight = null,
            double? appliedWidth = null,
            double? opacity = null,
            string? filename = null,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (_geometryWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterialBytes must be called before any AddFace calls");
            }
            if (_layerWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterialBytes must be called before any AddLayer calls");
            }
            if (DefinitionWriter != null)
            {
                throw new SkpWriteException("AddTextureMaterialBytes must be called before any AddComponentDefinition calls");
            }
            if (MaterialsByName.TryGetValue(name, out int existing)) return existing;
            var resolvedDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            if (imageBytes == null || imageBytes.Length == 0)
            {
                throw new SkpWriteException($"empty texture image bytes for material: {name}");
            }
            int subtype = CreateMath.DetectImageSubtype(imageBytes);
            string ext = subtype == 1 ? ".jpg" : (subtype == 3 ? ".tif" : ".png");
            string storedPath = filename ?? (name + ext);
            int slot = _materialWriter.WriteTexturedMaterial(name, imageBytes, storedPath, subtype, appliedHeight, appliedWidth, opacity, resolvedDicts);
            MaterialsByName[name] = slot;
            AppliedSizes[slot] = (appliedWidth ?? 1.0, appliedHeight ?? 1.0);
            _materialCount += 1;
            return slot;
        }

        /// <summary>Register an image-textured material from PNG, JPEG, or TIFF bytes in memory configured with <see cref="TextureMaterialOptions"/>.</summary>
        public int AddTextureMaterialBytes(string name, byte[] imageBytes, TextureMaterialOptions options)
        {
            var opts = options ?? new TextureMaterialOptions();
            return AddTextureMaterialBytes(
                name,
                imageBytes,
                opts.AppliedHeight,
                opts.AppliedWidth,
                opts.Opacity,
                opts.Filename,
                opts.Attributes,
                opts.AttributeDictName ?? "attributes",
                opts.AttributeDicts);
        }

        internal int RegisterBuiltInLayer0()
        {
            int materialShift = _materialWriter.NextSlot - _base;
            ushort rawSlot = (ushort)(_data[_doc.ActiveLayerRefPos] | (_data[_doc.ActiveLayerRefPos + 1] << 8));
            int slot = (rawSlot & 0x7FFF) + materialShift;
            LayersByName["Layer0"] = slot;
            return slot;
        }

        /// <summary>Register a layer and return a handle to pass as
        /// AddFace's layer argument.
        ///
        /// Calling this again with a name already registered returns the
        /// same handle rather than creating a duplicate layer (color/
        /// hidden are ignored on a repeat call - only the first
        /// registration sets them).
        ///
        /// All layers must be added before the first AddFace call, for
        /// the same reason as AddMaterial. They must also come before any
        /// AddComponentDefinition call.</summary>
        public int AddLayer(
            string name,
            (int R, int G, int B, int A)? color = null,
            bool hidden = false,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            if (_geometryWriter != null)
            {
                throw new SkpWriteException("AddLayer must be called before any AddFace calls");
            }
            if (DefinitionWriter != null)
            {
                throw new SkpWriteException("AddLayer must be called before any AddComponentDefinition calls");
            }
            if (LayersByName.TryGetValue(name, out int existing)) return existing;
            (byte, byte, byte, byte)? rgba = null;
            if (color.HasValue)
            {
                var c = color.Value;
                ValidateByteRange(c.R, "r"); ValidateByteRange(c.G, "g"); ValidateByteRange(c.B, "b"); ValidateByteRange(c.A, "a");
                rgba = ((byte)c.R, (byte)c.G, (byte)c.B, (byte)c.A);
            }
            var resolvedDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            if (_layerWriter == null)
            {
                int materialShift = _materialWriter.NextSlot - _base;
                _layerWriterStart = _layerWriterBase + materialShift;
                // CLayer's class declaration lives inside Layer0's
                // copied-through bytes, which - like everything else after
                // the material section - shifts by materialShift. The
                // scaffold-derived class_slot dict still has its raw,
                // unshifted value, so correct every entry before handing
                // it to a writer that might look one up.
                _layerWriter = new ArchiveWriter(
                    _layerWriterStart,
                    MaterialShiftedClassSlot(),
                    _materialWriter.NextPid,
                    _doc.AttrContainerSlot,
                    _doc.AttributeNamedSlot,
                    _doc.CCameraSlot);
            }
            int slot = _layerWriter.WriteLayer(name, hidden: hidden, rgba: rgba, attributeDicts: resolvedDicts);
            LayersByName[name] = slot;
            _layerCount += 1;
            return slot;
        }

        /// <summary>Convenience overload defaulting alpha to 255 (opaque).</summary>
        public int AddLayer(
            string name,
            (int R, int G, int B) color,
            bool hidden = false,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null) =>
            AddLayer(name, (color.R, color.G, color.B, 255), hidden, attributes, attributeDictName, attributeDicts);

        /// <summary>Reject a material/backMaterial argument that isn't a
        /// handle this builder's own AddMaterial()/AddTextureMaterial()
        /// actually returned. Without this, a stray value - most commonly
        /// a layer handle passed to the wrong parameter by mistake - gets
        /// written straight into the file as a material reference: this
        /// project's own reader tolerates the dangling reference silently,
        /// but real SketchUp rejects the whole file as corrupt on open,
        /// with no indication of which call caused it.</summary>
        internal void CheckMaterialHandle(int? value, string param)
        {
            if (value.HasValue && value.Value != 0 && !MaterialsByName.ContainsValue(value.Value))
            {
                throw new SkpWriteException(
                    $"{param}={value.Value} is not a handle this builder's AddMaterial()/" +
                    "AddTextureMaterial() returned - passing an unrelated value (e.g. a layer " +
                    "handle by mistake) would silently write an invalid material reference that " +
                    "real SketchUp rejects on open");
            }
        }

        /// <summary>Reject a layer argument that isn't a handle this
        /// builder's own AddLayer() actually returned - see
        /// CheckMaterialHandle for why this matters.</summary>
        internal void CheckLayerHandle(int? value, string param = "layer")
        {
            if (value.HasValue && value.Value != 0 && !LayersByName.ContainsValue(value.Value))
            {
                throw new SkpWriteException(
                    $"{param}={value.Value} is not a handle this builder's AddLayer() returned - " +
                    "passing an unrelated value (e.g. a material handle by mistake) would silently " +
                    "write an invalid layer reference that real SketchUp rejects on open");
            }
        }

        private Dictionary<string, int> MaterialShiftedClassSlot()
        {
            int materialShift = _materialWriter.NextSlot - _base;
            var result = new Dictionary<string, int>();
            foreach (var kv in _scaffoldClassSlot) result[kv.Key] = kv.Value + materialShift;
            return result;
        }

        private int LayerShift() => _layerWriter == null ? 0 : _layerWriter.NextSlot - _layerWriterStart;

        /// <summary>The class_slot dictionary a writer positioned right
        /// after the layer section (a definition writer, or root geometry
        /// if no definitions exist) should start from.</summary>
        private Dictionary<string, int> PostLayerClassSlot() =>
            _layerWriter != null ? new Dictionary<string, int>(_layerWriter.ClassSlot) : MaterialShiftedClassSlot();

        private ComponentDefinitionBuilder StartDefinition(
            string name,
            string caller,
            GroupPlacement? groupPlacement,
            IReadOnlyList<AttributeDict>? attributeDicts,
            byte[]? guid = null,
            bool isGroup = false,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            if (_geometryWriter != null)
            {
                throw new SkpWriteException($"{caller} must be called before any AddFace/AddInstance calls");
            }
            if (_openDefinition != null)
            {
                throw new SkpWriteException(
                    $"component definition '{_openDefinition.Name}' is still open - exit its using block before starting another");
            }
            if (DefinitionWriter == null)
            {
                _definitionWriterStart = _scaffoldNextSlot + (_materialWriter.NextSlot - _base) + LayerShift();
                DefinitionWriter = new ArchiveWriter(
                    _definitionWriterStart,
                    PostLayerClassSlot(),
                    NextPid(),
                    _doc.AttrContainerSlot,
                    _doc.AttributeNamedSlot,
                    _doc.CCameraSlot);
            }
            var (slot, countPatchPos) = DefinitionWriter.WriteDefinitionHeader(attributeDicts);
            _definitionCount += 1;
            var comp = new ComponentDefinitionBuilder(
                this,
                slot,
                name,
                countPatchPos,
                groupPlacement,
                guid ?? CreateMath.NewGuidBytes(),
                isGroup,
                alwaysFacesCamera,
                shadowsFaceSun);
            _openDefinition = comp;
            return comp;
        }

        /// <summary>Start a new reusable component definition. Use the
        /// returned object with a using block, adding its geometry via
        /// .AddFace inside it; once closed (Dispose), pass it to
        /// AddInstance to place copies of it in the model.
        ///
        /// <code>
        /// using (var chair = builder.AddComponentDefinition("Chair"))
        /// {
        ///     chair.AddFace(new (double,double,double)[] { (0,0,0), (20,0,0), (20,20,0), (0,20,0) });
        /// }
        /// builder.AddInstance(chair, translation: (100, 0, 0));
        /// </code>
        ///
        /// Must be called before any AddFace/AddInstance call on the
        /// builder itself - component definitions splice in after
        /// materials and layers, before root-level geometry.
        ///
        /// attributes, if given, is custom key/value metadata (values may
        /// be string, int, or double) attached to the definition itself,
        /// under a dictionary named attributeDictName.
        /// guid, if given, sets the definition's canonical UUID (32 hex
        /// digits or 8-4-4-4-12, case-insensitive).</summary>
        public ComponentDefinitionBuilder AddComponentDefinition(
            string name,
            IReadOnlyDictionary<string, object>? attributes = null,
            string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            string? guid = null,
            bool isGroup = false,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            byte[] resolvedGuid = CreateMath.ArchiveUuid(guid);
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            return StartDefinition(
                name,
                "AddComponentDefinition",
                null,
                resolvedAttributeDicts,
                resolvedGuid,
                isGroup,
                alwaysFacesCamera,
                shadowsFaceSun);
        }

        /// <summary>Start a new group. Use the returned object with a
        /// using block, adding its geometry via .AddFace inside it - the
        /// group is placed at translation/matrix3x3 automatically when
        /// Dispose runs, unlike AddComponentDefinition there is no
        /// separate placement call.
        ///
        /// <code>
        /// using (var table = builder.AddGroup("Table", translation: (50, 0, 0)))
        /// {
        ///     table.AddFace(new (double,double,double)[] { (0,0,0), (30,0,0), (30,30,0), (0,30,0) });
        /// }
        /// </code>
        ///
        /// Same ordering rule as AddComponentDefinition. rotation, if
        /// given, is an (axis, angleRadians) pair - an alternative to
        /// hand-deriving matrix3x3 for the common case of a pure rotation;
        /// pass at most one of the two.</summary>
        public ComponentDefinitionBuilder AddGroup(
            string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckMaterialHandle(material, "material");
            CheckLayerHandle(layer);
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            var placement = new GroupPlacement(translation, resolved, material ?? 0, layer ?? 0, resolvedAttributeDicts, hidden);
            return StartDefinition(name ?? "Group", "AddGroup", placement, null);
        }

        private int DefinitionShift() => DefinitionWriter == null ? 0 : DefinitionWriter.NextSlot - _definitionWriterStart;

        private Dictionary<string, int> PostDefinitionClassSlot() =>
            DefinitionWriter != null ? new Dictionary<string, int>(DefinitionWriter.ClassSlot) : PostLayerClassSlot();

        /// <summary>Place one instance of definition (from
        /// AddComponentDefinition, already closed) in the model.
        ///
        /// matrix3x3 is a row-major 3x3 rotation/scale matrix (identity if
        /// null); translation is applied after it, in inches.
        /// material/layer, if given, are handles from AddMaterial/AddLayer
        /// applied to the instance itself (not its contents).
        ///
        /// rotation, if given, is an (axis, angleRadians) pair - an
        /// alternative to matrix3x3 for the common case of a pure
        /// rotation, so the caller doesn't have to hand-derive a rotation
        /// matrix (Rodrigues' formula) themselves; pass at most one of the
        /// two.
        ///
        /// attributes, if given, is custom key/value metadata attached to
        /// this instance specifically, under a dictionary named
        /// attributeDictName.
        ///
        /// hidden hides this specific placement (SketchUp's "Hide" on the
        /// instance) - its contents still exist in the file, just not
        /// shown by default.</summary>
        public void AddInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckMaterialHandle(material, "material");
            CheckLayerHandle(layer);
            if (!ReferenceEquals(definition.Skp, this))
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' belongs to a different builder (a different NewFile() call) - its slot number is meaningless here");
            }
            if (!definition.Closed)
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' is still open - exit its using block before calling AddInstance");
            }
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            EnsureGeometryWriter();
            _newEntityCount += _geometryWriter!.WriteInstance(
                definition.Slot, name ?? definition.Name, translation, resolved, material ?? 0, layer ?? 0,
                resolvedAttributeDicts, hidden);
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Place an already-closed component definition at the root level as a SketchUp Group (<c>CGroup</c>).</summary>
        public void AddGroupInstance(
            ComponentDefinitionBuilder definition, string? name = null,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? material = null, int? layer = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckMaterialHandle(material, "material");
            CheckLayerHandle(layer);
            if (!ReferenceEquals(definition.Skp, this))
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' belongs to a different builder (a different NewFile() call) - its slot number is meaningless here");
            }
            if (!definition.Closed)
            {
                throw new SkpWriteException(
                    $"component definition '{definition.Name}' is still open - exit its using block before calling AddGroupInstance");
            }
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            EnsureGeometryWriter();
            _newEntityCount += _geometryWriter!.WriteGroup(
                definition.Slot, name ?? definition.Name, translation, resolved, material ?? 0, layer ?? 0,
                resolvedAttributeDicts, hidden);
            if (definition._groupFlagPos.HasValue) DefinitionWriter!.PatchU32(definition._groupFlagPos.Value, 1u);
            _faceCount += 1;
        }

        /// <summary>Place a SketchUp Image entity (File > Import > Image) -
        /// a picture placed as its own object, distinct from painting a
        /// texture material onto an ordinary face (an Image gets its own
        /// Outliner classification and explode behavior a plain textured
        /// face doesn't).
        ///
        /// width/height size the image's quad in inches; the image covers
        /// it edge to edge, undistorted regardless of the source file's
        /// own pixel aspect ratio (get the ratio right yourself if that
        /// matters - this does not auto-derive it). translation/
        /// matrix3x3/rotation/hidden place it exactly like AddInstance -
        /// the quad starts in the XY plane; rotate it to stand upright
        /// (e.g. on a wall) the same way you would any other placement.
        /// layer, if given, is a handle from AddLayer.
        ///
        /// <code>
        /// builder.AddImage("photo.jpg", 48, 36,
        ///     translation: (0, 0, 40),
        ///     rotation: ((1, 0, 0), Math.PI / 2));
        /// </code>
        ///
        /// Must be called before any AddLayer/AddComponentDefinition/
        /// AddGroup/AddFace/AddInstance call - like AddTextureMaterial
        /// (which this calls internally to register the image itself), it
        /// needs a material, and this writer's file format requires every
        /// material to be registered before any geometry section begins.
        ///
        /// The image's quad and UV mapping are pinned explicitly (AddFace's
        /// frontUv), not left to the default per-material tile-size
        /// projection - the read-side UV formula divides by the
        /// material's applied height even for a pinned mapping, and
        /// AddTextureMaterial's default height (1.0) makes that division
        /// a no-op against this method's own 0..1 pins.
        ///
        /// Unlike every other entity this writer produces, CImage's exact
        /// binary schema version (see CreateConstants.ImageSchema) is a
        /// best-effort guess, not calibrated against a real
        /// SketchUp-authored Image entity - none was available. This
        /// project's own reader round-trips the result correctly, but real
        /// SketchUp's acceptance of the file is unverified beyond the
        /// Python port's own real-SketchUp test (placement/orientation/
        /// texture all confirmed correct there - see CHECKLIST.md).</summary>
        public void AddImage(
            string imagePath, double width, double height,
            (double X, double Y, double Z) translation = default,
            double[]? matrix3x3 = null,
            ((double X, double Y, double Z) Axis, double AngleRadians)? rotation = null,
            int? layer = null,
            bool hidden = false,
            string? filename = null)
        {
            CheckLayerHandle(layer);
            var resolved = CreateMath.ResolvePlacement(translation, matrix3x3, rotation);
            int mat = AddTextureMaterial($"__openskp_image_{_materialCount}", imagePath, filename: filename);
            ComponentDefinitionBuilder imageDef;
            using (imageDef = AddComponentDefinition($"Image{_definitionCount}"))
            {
                // Standard (0,0)-at-bottom-left, V increasing upward - no
                // vertical flip. Every other UV-related fact in this file
                // is calibrated against real SketchUp output; this one
                // specific sense is NOT (no ground truth available - see
                // this method's own warning above) and could come out
                // upside down in real SketchUp if its texture sampling
                // flips V the other way.
                imageDef.AddFace(
                    new (double, double, double)[] { (0, 0, 0), (width, 0, 0), (width, height, 0), (0, height, 0) },
                    material: mat,
                    frontUv: new[]
                    {
                        new UvCorrespondence((0, 0, 0), (0.0, 0.0)),
                        new UvCorrespondence((width, 0, 0), (1.0, 0.0)),
                        new UvCorrespondence((0, height, 0), (0.0, 1.0)),
                    });
            }
            EnsureGeometryWriter();
            _newEntityCount += _geometryWriter!.WriteImage(imageDef.Slot, translation, resolved, layer ?? 0, hidden);
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        private void EnsureGeometryWriter()
        {
            if (_geometryWriter != null) return;
            if (_openDefinition != null)
            {
                // Calling this while a definition/group is still open
                // would lock in the geometry writer's starting slot
                // before that definition (and anything added to it
                // afterward) finishes growing DefinitionWriter - the
                // locked-in slot would then be too low, corrupting every
                // back-reference root-level geometry makes.
                throw new SkpWriteException(
                    $"component definition '{_openDefinition.Name}' is still open - exit its using block before adding root-level geometry");
            }
            int materialShift = _materialWriter.NextSlot - _base;
            _geometryWriter = new ArchiveWriter(
                _scaffoldNextSlot + materialShift + LayerShift() + DefinitionShift(),
                PostDefinitionClassSlot(),
                NextPid(),
                _doc.AttrContainerSlot,
                _doc.AttributeNamedSlot,
                _doc.CCameraSlot);
            // Flush any groups that closed earlier, in the order they
            // were created - deferred until now so closing one group
            // doesn't lock in root-level slot numbering before a later
            // AddGroup/AddComponentDefinition call has had a chance to
            // run.
            foreach (var (comp, placement) in _pendingGroups)
            {
                _newEntityCount += _geometryWriter.WriteGroup(
                    comp.Slot, comp.Name, placement.Translation, placement.Matrix3x3, placement.Material, placement.Layer, placement.AttributeDicts, placement.Hidden);
                _faceCount += 1;
            }
            _pendingGroups.Clear();
        }

        internal void ClearOpenDefinition(ComponentDefinitionBuilder comp)
        {
            if (ReferenceEquals(_openDefinition, comp)) _openDefinition = null;
        }

        internal void EnqueuePendingGroup(ComponentDefinitionBuilder comp, GroupPlacement placement)
        {
            _pendingGroups.Add((comp, placement));
        }

        /// <summary>Add one planar face, defined by 3 or more coplanar
        /// points (in inches) forming a closed polygon in order - do not
        /// repeat the first point at the end.
        ///
        /// Vertices and edges are automatically shared with previously-
        /// added faces wherever a point's (x, y, z) coordinates match
        /// exactly (same double values) - build a connected mesh by
        /// reusing the same point tuples across AddFace calls, not by
        /// re-deriving numerically-close-but-not-identical coordinates.
        ///
        /// material/backMaterial, if given, are handles returned by
        /// AddMaterial (or AddTextureMaterial) - applied to the face's
        /// front/back side respectively. layer, if given, is a handle
        /// returned by AddLayer.
        ///
        /// hidden hides the face. softEdges/smoothEdges/hiddenEdges
        /// control any edge newly created by this call (not one already
        /// shared with a previous face).
        ///
        /// frontUv/backUv, if given, explicitly position that side's
        /// texture instead of the default planar projection: exactly 3
        /// (point, (u, v)) correspondences.
        ///
        /// By default, non-coplanar points throws SkpWriteException - this
        /// writer only stores true planar faces. autoTriangulate=true
        /// instead mirrors real SketchUp's own behavior when you draw a
        /// not-quite-flat polygon: it's silently fan-triangulated from
        /// points[0] into several always-planar triangular faces (2 for a
        /// quad) rather than rejected. Not compatible with frontUv/backUv.
        ///
        /// holes, if given, is a sequence of point lists - each an
        /// independent closed polygon cut out of the face, e.g. a window
        /// opening in a wall. Pass a hole wound either way: it is saved
        /// wound opposite to the outer boundary, as SketchUp saves it. Every
        /// hole's points must lie on the same plane as points itself. Not
        /// combined with autoTriangulate.</summary>
        public void AddFace(
            IReadOnlyList<(double X, double Y, double Z)> points,
            int? material = null, int? layer = null, int? backMaterial = null,
            bool hidden = false, bool softEdges = false, bool smoothEdges = false, bool hiddenEdges = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null, IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            bool autoTriangulate = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckMaterialHandle(material, "material");
            CheckMaterialHandle(backMaterial, "backMaterial");
            CheckLayerHandle(layer);
            CreateMath.CheckFinitePoints(points, "face");
            if (points.Count < 3)
            {
                throw new SkpWriteException("a face needs at least 3 points");
            }
            if (holes != null)
            {
                for (int i = 0; i < holes.Count; i++) CreateMath.CheckFinitePoints(holes[i], "face hole");
            }
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            var scaledFront = CreateMath.ScalePins(frontUv, AppliedSizes, material);
            var scaledBack = CreateMath.ScalePins(backUv, AppliedSizes, backMaterial);
            EnsureGeometryWriter();
            _newEntityCount += FaceWriting.WriteFaceOrTriangulate(
                _geometryWriter!, points, _vertexSlots, _edgeRegistry,
                material ?? 0, layer ?? 0, backMaterial ?? 0,
                hidden, softEdges, smoothEdges, hiddenEdges,
                scaledFront, scaledBack, resolvedAttributeDicts, autoTriangulate,
                holes: holes);
            _faceCount += 1;
        }

        /// <summary>Add one circular face - a true SketchUp circle
        /// (editable by radius, re-tessellatable, selectable as a single
        /// "Curve" entity), not numSegments disconnected straight edges
        /// that merely happen to trace that shape.
        ///
        /// center/radius are in inches; normal is the circle's plane
        /// normal (need not be a unit vector - it's normalized
        /// automatically), also the resulting face's front-side normal.
        /// numSegments (3-255) controls tessellation, matching SketchUp's
        /// own circle tool default of 24.</summary>
        public void AddCircle(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, double radius,
            int numSegments = 24,
            int? material = null, int? layer = null, int? backMaterial = null,
            bool hidden = false,
            IReadOnlyList<UvCorrespondence>? frontUv = null, IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyDictionary<string, object>? attributes = null, string attributeDictName = "attributes",
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            CheckMaterialHandle(material, "material");
            CheckMaterialHandle(backMaterial, "backMaterial");
            CheckLayerHandle(layer);
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            normal = CreateMath.Normalize3(normal);
            radius = CreateMath.PositiveRadius(radius);
            CreateMath.CheckFiniteCurve(center, normal, radius);
            var resolvedAttributeDicts = ComponentDefinitionBuilder.BuildAttributeDicts(attributes, attributeDictName, attributeDicts);
            var scaledFront = CreateMath.ScalePins(frontUv, AppliedSizes, material);
            var scaledBack = CreateMath.ScalePins(backUv, AppliedSizes, backMaterial);
            EnsureGeometryWriter();
            var (u, w) = CreateMath.CircleBasis(normal);
            var xAxis = (radius * u.X, radius * u.Y, radius * u.Z);
            var curveParams = new ArcCurveParams(center, normal, xAxis, 0.0, 2.0 * Math.PI, radius, numSegments);
            var points = CreateMath.CirclePoints(center, radius, numSegments, u, w);
            _newEntityCount += _geometryWriter!.WriteFace(
                points, _vertexSlots, _edgeRegistry,
                material ?? 0, layer ?? 0, backMaterial ?? 0,
                hidden, false, false, false,
                scaledFront, scaledBack, resolvedAttributeDicts,
                curveParams: curveParams);
            _faceCount += 1;
        }

        /// <summary>Add one partial (open) arc - a genuine SketchUp arc
        /// entity (editable by radius/angle, re-tessellatable), not
        /// disconnected straight edges that merely trace that shape.
        /// Unlike AddCircle, this creates edges only, no face.
        ///
        /// startAngle/endAngle (radians) measure the sweep from an
        /// arbitrary but fixed 0-angle reference direction in the circle's
        /// plane (perpendicular to normal, chosen automatically the same
        /// way for every arc/circle built by this same normal). Sweeps in
        /// either direction and sweeps beyond a full turn are both valid.</summary>
        public void AddArc(
            (double X, double Y, double Z) center, (double X, double Y, double Z) normal, double radius,
            double startAngle, double endAngle,
            int numSegments = 24,
            bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false)
        {
            if (numSegments < 3 || numSegments > 255)
            {
                throw new SkpWriteException($"num_segments must be between 3 and 255, got {numSegments}");
            }
            if (endAngle == startAngle)
            {
                throw new SkpWriteException("start_angle and end_angle must differ - use AddCircle for a full circle");
            }
            normal = CreateMath.Normalize3(normal);
            radius = CreateMath.PositiveRadius(radius);
            CreateMath.CheckFiniteCurve(center, normal, radius, startAngle, endAngle);
            EnsureGeometryWriter();
            var (u, w) = CreateMath.CircleBasis(normal);
            var xAxis = (radius * u.X, radius * u.Y, radius * u.Z);
            var curveParams = new ArcCurveParams(center, normal, xAxis, startAngle, endAngle, radius, numSegments);
            var points = CreateMath.ArcPoints(center, radius, numSegments, u, w, startAngle, endAngle);
            _newEntityCount += _geometryWriter!.WriteArc(points, _vertexSlots, _edgeRegistry, curveParams, hiddenEdges, softEdges, smoothEdges);
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Add one freeform polyline curve - a chain of straight
        /// edges (points in order, at least 2) grouped into one genuine
        /// SketchUp "Curve" entity, not disconnected individual edges that
        /// merely happen to connect end-to-end. No face, unlike AddFace.
        ///
        /// closed, if true, also connects the last point back to the
        /// first.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            bool closed = false, bool hiddenEdges = false, bool softEdges = false, bool smoothEdges = false,
            int? layer = null)
        {
            CheckLayerHandle(layer);
            CreateMath.CheckFinitePoints(points, "polyline");
            if (points.Count < 2)
            {
                throw new SkpWriteException("a polyline needs at least 2 points");
            }
            EnsureGeometryWriter();
            _newEntityCount += _geometryWriter!.WritePolyline(points, _vertexSlots, _edgeRegistry, closed, hiddenEdges, softEdges, smoothEdges, layer ?? 0);
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Add one freeform polyline curve configured with <see cref="PolylineOptions"/>.</summary>
        public void AddPolyline(
            IReadOnlyList<(double X, double Y, double Z)> points,
            PolylineOptions options)
        {
            var opts = options ?? new PolylineOptions();
            AddPolyline(points, opts.Closed, opts.HiddenEdges, opts.SoftEdges, opts.SmoothEdges, opts.Layer);
        }

        /// <summary>Add a FREE linear dimension between two explicit points
        /// (inches, world space). offset is the dimension line's offset
        /// from the measured segment, in inches (signed).
        ///
        /// The record layout is the byte-exact one the real SketchUp SDK
        /// writes for free dimensions (generated via SketchUpAPI and
        /// harvested - see docs/dimension-record-notes.md): connection type
        /// 1 with the point stored inline in each connection block and null
        /// object refs. Free dimensions render in any orientation; anchored
        /// (type 2) dimensions are a future refinement.</summary>
        private static ((double X, double Y, double Z) Normal, (double X, double Y, double Z) XAxis, double Offset)
            PrepareDimension(
                (double X, double Y, double Z) p1,
                (double X, double Y, double Z) p2,
                double offset,
                (double X, double Y, double Z)? offsetVector)
        {
            static bool IsFinite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);
            var normal = (X: 0.0, Y: 0.0, Z: 1.0);
            var xaxis = (X: 1.0, Y: 0.0, Z: 0.0);
            if (offsetVector.HasValue)
            {
                var ov = offsetVector.Value;
                if (!IsFinite(p1.X) || !IsFinite(p1.Y) || !IsFinite(p1.Z) ||
                    !IsFinite(p2.X) || !IsFinite(p2.Y) || !IsFinite(p2.Z) ||
                    !IsFinite(ov.X) || !IsFinite(ov.Y) || !IsFinite(ov.Z))
                {
                    throw new SkpWriteException("AddDimension coordinates must be finite");
                }
                if (p1 == p2)
                {
                    throw new SkpWriteException("AddDimension endpoints coincide");
                }
                double dx = p2.X - p1.X, dy = p2.Y - p1.Y, dz = p2.Z - p1.Z;
                double length = Math.Sqrt(dx * dx + dy * dy + dz * dz);
                if (!IsFinite(length) || length == 0.0)
                {
                    throw new SkpWriteException("AddDimension segment length must be finite and nonzero");
                }
                xaxis = (dx / length, dy / length, dz / length);
                double nx = xaxis.Y * ov.Z - xaxis.Z * ov.Y;
                double ny = xaxis.Z * ov.X - xaxis.X * ov.Z;
                double nz = xaxis.X * ov.Y - xaxis.Y * ov.X;
                offset = Math.Sqrt(nx * nx + ny * ny + nz * nz);
                if (!IsFinite(offset))
                {
                    throw new SkpWriteException("AddDimension offset must be finite");
                }
                if (offset > 0.0)
                {
                    normal = (nx / offset, ny / offset, nz / offset);
                }
                else
                {
                    var seed = Math.Abs(xaxis.Z) < 0.9 ? (X: 0.0, Y: 0.0, Z: 1.0) : (X: 0.0, Y: 1.0, Z: 0.0);
                    double cx = xaxis.Y * seed.Z - xaxis.Z * seed.Y;
                    double cy = xaxis.Z * seed.X - xaxis.X * seed.Z;
                    double cz = xaxis.X * seed.Y - xaxis.Y * seed.X;
                    double clen = Math.Sqrt(cx * cx + cy * cy + cz * cz);
                    normal = (cx / clen, cy / clen, cz / clen);
                }
            }
            else
            {
                if (!IsFinite(p1.X) || !IsFinite(p1.Y) || !IsFinite(p1.Z) ||
                    !IsFinite(p2.X) || !IsFinite(p2.Y) || !IsFinite(p2.Z) ||
                    !IsFinite(offset))
                {
                    throw new SkpWriteException("AddDimension coordinates must be finite");
                }
                if (p1 == p2)
                {
                    throw new SkpWriteException("AddDimension endpoints coincide");
                }
            }
            return (normal, xaxis, offset);
        }

        private static void ValidateDimensionText(string text)
        {
            if (text == null)
            {
                throw new SkpWriteException("AddDimension text must be a string");
            }
            long utf16Len = text.Length;
            if (utf16Len >= 0xFFFFFFFFL)
            {
                throw new SkpWriteException("string too long to encode");
            }
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= text.Length || !char.IsLowSurrogate(text[i + 1]))
                    {
                        throw new SkpWriteException("AddDimension text contains an unpaired UTF-16 surrogate");
                    }
                    i++;
                }
                else if (char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException("AddDimension text contains an unpaired UTF-16 surrogate");
                }
            }
        }

        internal void WriteDimensionTo(
            ArchiveWriter w,
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset,
            (double X, double Y, double Z)? offsetVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            ValidateDimensionText(text);
            var (normal, xaxis, resolvedOffset) = PrepareDimension(p1, p2, offset, offsetVector);
            EmitDimensionTo(w, p1, p2, normal, xaxis, resolvedOffset, offsetVector.HasValue, layer, hidden, text);
        }

        private void EmitDimensionTo(
            ArchiveWriter w,
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) normal,
            (double X, double Y, double Z) xaxis,
            double offset,
            bool hasVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            w.NewOfKnownClass("CDimensionLinear", CreateConstants.DimensionLinearSchema);
            w.Preamble();
            w.Drawbase(0, layer ?? 0, hidden);
            w.WriteStr(text); // empty = auto-computed measurement text
            if (_dimFontSlot == null)
            {
                _dimFontSlot = w.NewOfKnownClass("CSkFont", CreateConstants.SkFontSchema);
                w.AddRaw(_dimFontPayload);
            }
            else
            {
                w.Backref(_dimFontSlot.Value);
            }
            // connection 1: [u8 0][u32 0][u32 type=1][u32 4][point A], null ref
            w.AddZeros(5);
            w.AddU32(1);
            w.AddU32(4);
            w.AddF64(p1.X);
            w.AddF64(p1.Y);
            w.AddF64(p1.Z);
            w.AddU16(0);
            // connection 2: [u16 0][f64 0][u32 type=1][u32 4][point B], null ref
            w.AddZeros(10);
            w.AddU32(1);
            w.AddU32(4);
            w.AddF64(p2.X);
            w.AddF64(p2.Y);
            w.AddF64(p2.Z);
            w.AddU16(0);
            // placement block: SDK free-dimension defaults or constrained plane + offset
            w.AddZeros(2);
            w.AddF64(0.0);
            w.AddF64(normal.X);
            w.AddF64(normal.Y);
            w.AddF64(normal.Z);
            w.AddF64(xaxis.X);
            w.AddF64(xaxis.Y);
            w.AddF64(xaxis.Z);
            w.AddU32(hasVector ? 1u : 0u);
            w.AddF64(offset);
            w.AddF64(0.0);
            w.AddU32(1);
        }

        private static ((double X, double Y, double Z) Label, (double X, double Y) Screen, int EffLeaderType, bool EffDisplayLeader) PrepareText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            int leaderType,
            int arrowType,
            (double X, double Y)? screenPosition,
            bool displayLeader)
        {
            if (text == null)
            {
                throw new SkpWriteException("AddText text must be a string");
            }
            long utf16Len = text.Length;
            if (utf16Len >= 0xFFFFFFFFL)
            {
                throw new SkpWriteException("string too long to encode");
            }
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= text.Length || !char.IsLowSurrogate(text[i + 1]))
                    {
                        throw new SkpWriteException("AddText text contains an unpaired UTF-16 surrogate");
                    }
                    i++;
                }
                else if (char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException("AddText text contains an unpaired UTF-16 surrogate");
                }
            }
            bool IsFinite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);
            var lb = leader;
            if (!IsFinite(point.X) || !IsFinite(point.Y) || !IsFinite(point.Z) ||
                !IsFinite(leader.X) || !IsFinite(leader.Y) || !IsFinite(leader.Z))
            {
                throw new SkpWriteException("AddText coordinates must be finite");
            }
            if (leaderType < 0 || leaderType > 2 || arrowType < 0 || arrowType > 4)
            {
                throw new SkpWriteException("AddText invalid leader or arrow type");
            }
            var screen = (X: 0.0, Y: 0.0);
            if (screenPosition.HasValue)
            {
                var sp = screenPosition.Value;
                if (!IsFinite(sp.X) || !IsFinite(sp.Y) || sp.X < 0.0 || sp.X > 1.0 || sp.Y < 0.0 || sp.Y > 1.0)
                {
                    throw new SkpWriteException("AddText screen position must be between zero and one");
                }
                screen = sp;
            }
            int effLeaderType = screenPosition.HasValue ? 0 : (leaderType == 0 ? 2 : leaderType);
            bool effDisplayLeader = displayLeader && (screenPosition.HasValue || leaderType != 0);
            return (lb, screen, effLeaderType, effDisplayLeader);
        }

        private void EmitTextTo(
            ArchiveWriter w,
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) lb,
            (double X, double Y) screen,
            int? layer,
            bool hidden,
            int effLeaderType,
            int arrowType,
            bool effDisplayLeader)
        {
            w.NewOfKnownClass("CText", CreateConstants.TextSchema);
            w.Preamble();
            w.Drawbase(0, layer ?? 0, hidden);
            if (_dimFontSlot == null)
            {
                _dimFontSlot = w.NewOfKnownClass("CSkFont", CreateConstants.SkFontSchema);
                w.AddRaw(_dimFontPayload);
            }
            else
            {
                w.Backref(_dimFontSlot.Value);
            }
            w.AddF64(screen.X);
            w.AddF64(screen.Y);
            w.AddU32(1);
            w.AddU32(4);
            w.AddF64(point.X);
            w.AddF64(point.Y);
            w.AddF64(point.Z);
            w.AddZeros(12);
            w.AddF64(lb.X);
            w.AddF64(lb.Y);
            w.AddF64(lb.Z);
            w.AddZeros(16);
            w.AddF64(1.0);
            w.AddU32((uint)effLeaderType);
            w.AddU32(1);
            w.AddU16(1);
            w.AddU32((uint)arrowType);
            w.Buf.Add(effDisplayLeader ? (byte)1 : (byte)0);
            w.WriteStr(text);
            w.AddZeros(5);
        }

        internal void WriteTextTo(
            ArchiveWriter w,
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            int? layer = null,
            bool hidden = false,
            int leaderType = 2,
            int arrowType = 3,
            (double X, double Y)? screenPosition = null,
            bool displayLeader = true)
        {
            var (lb, screen, effLeaderType, effDisplayLeader) =
                PrepareText(text, point, leader, leaderType, arrowType, screenPosition, displayLeader);
            EmitTextTo(w, text, point, lb, screen, layer, hidden, effLeaderType, arrowType, effDisplayLeader);
        }

        /// <summary>Adds a free linear dimension between <paramref name="p1"/> and <paramref name="p2"/> (inches, world space) at signed perpendicular <paramref name="offset"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset = 10.0,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            CheckLayerHandle(layer);
            ValidateDimensionText(text);
            var (normal, xaxis, resolvedOffset) = PrepareDimension(p1, p2, offset, null);
            EnsureGeometryWriter();
            EmitDimensionTo(_geometryWriter!, p1, p2, normal, xaxis, resolvedOffset, false, layer, hidden, text);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Places a linear dimension at signed scalar <paramref name="offset"/> in world space with <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            double offset,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offset, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Place a linear dimension using an explicit 3D offset vector
        /// (inches, world space) whose component perpendicular to p1-&gt;p2
        /// determines the plane and side of the dimension line.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            CheckLayerHandle(layer);
            ValidateDimensionText(text);
            var (normal, xaxis, resolvedOffset) = PrepareDimension(p1, p2, 0.0, offsetVector);
            EnsureGeometryWriter();
            EmitDimensionTo(_geometryWriter!, p1, p2, normal, xaxis, resolvedOffset, true, layer, hidden, text);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Places a linear dimension in world space with <see cref="DimensionOptions"/>.</summary>
        public void AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) offsetVector,
            DimensionOptions options)
        {
            var opts = options ?? new DimensionOptions();
            AddDimension(p1, p2, offsetVector, opts.Layer, opts.Hidden, opts.Text ?? "");
        }

        /// <summary>Add a leader or screen text anchored at point (inches,
        /// world space), with the label floating at point + leader.</summary>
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
            CheckLayerHandle(layer);
            var resolvedLeader = leader ?? (15.0, 15.0, 15.0);
            var (lb, screen, effLeaderType, effDisplayLeader) =
                PrepareText(text, point, resolvedLeader, leaderType, arrowType, screenPosition, displayLeader);
            EnsureGeometryWriter();
            EmitTextTo(
                _geometryWriter!,
                text,
                point,
                lb,
                screen,
                layer,
                hidden,
                effLeaderType,
                arrowType,
                effDisplayLeader);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Adds a root-level leader or screen text configured with <see cref="TextOptions"/>.</summary>
        public void AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) leader,
            TextOptions options)
        {
            var opts = options ?? new TextOptions();
            AddText(
                text,
                point,
                leader,
                opts.Layer,
                opts.Hidden,
                opts.LeaderType,
                opts.ArrowType,
                opts.ScreenPosition,
                opts.DisplayLeader);
        }

        /// <summary>Add a construction/guide line (SketchUp's Construction
        /// Line tool). Pass exactly one of point2 (a bounded segment
        /// between point and point2, matching Entities#add_cline(p1, p2))
        /// or direction (an unbounded guide line through point, matching
        /// Entities#add_cline(point, vector)).
        ///
        /// Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against
        /// both a v2020-downgrade save and a genuinely v17-native save):
        /// the record stores a point + normalized direction + two signed
        /// distance parameters along that direction marking the visible
        /// segment's start/end. An unbounded direction is written as the
        /// real ±1e30 sentinel SketchUp itself uses.</summary>
        public void AddConstructionLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z)? point2 = null,
            (double X, double Y, double Z)? direction = null,
            int? layer = null,
            bool hidden = false)
        {
            CheckLayerHandle(layer);
            var (dx, dy, dz, startParam, endParam) = ArchiveWriter.ResolveConstructionLineParams(point, point2, direction);
            EnsureGeometryWriter();
            _geometryWriter!.WriteConstructionLine(point, dx, dy, dz, startParam, endParam, layer ?? 0, hidden);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Add a construction/guide point (SketchUp's Construction
        /// Point tool) at position (inches, world space).
        ///
        /// Ground truth (real SketchUp 2025, SDK/Ruby cross-checked): a
        /// second, always-zero 3-double block and a trailing zero byte
        /// follow the position - reserved/unused, written as zero to match
        /// every real-file sample seen.</summary>
        public void AddConstructionPoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false)
        {
            CheckLayerHandle(layer);
            ArchiveWriter.ValidateFinitePoint(position, "AddConstructionPoint");
            EnsureGeometryWriter();
            _geometryWriter!.WriteConstructionPoint(position, layer ?? 0, hidden);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Add a section plane (SketchUp's Section Plane tool)
        /// through point with the given normal (need not be unit length),
        /// matching Entities#add_section_plane([point, normal]).
        ///
        /// Ground truth (real SketchUp 2025, SDK/Ruby cross-checked against
        /// a genuinely v17-native save): the record is preamble + drawbase
        /// + the plane as 4 doubles (a, b, c, d) satisfying
        /// a*x + b*y + c*z + d = 0 for every point on the plane - the same
        /// implicit form Sketchup::SectionPlane#get_plane returns (normal
        /// normalized, d = -(normal . point)). A name/short-label pair can
        /// follow on v18+ saves per the reader (Legacy.cs's
        /// ReadSectionPlane) - omitted here since this writer only ever
        /// produces v17-tagged files, same scope as AddDimension/AddText/
        /// AddConstructionLine.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            int? layer = null,
            bool hidden = false,
            bool locked = false)
        {
            CheckLayerHandle(layer);
            ArchiveWriter.PrepareSectionPlane(point, normal);
            EnsureGeometryWriter();
            _geometryWriter!.WriteSectionPlane(point, normal, layer ?? 0, hidden, locked);
            _newEntityCount += 1;
            _faceCount += 1; // reuses the "at least one root entity" check in ToBytes
        }

        /// <summary>Adds a root-level section plane configured with <see cref="SectionPlaneOptions"/>.</summary>
        public void AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            SectionPlaneOptions options)
        {
            var opts = options ?? new SectionPlaneOptions();
            AddSectionPlane(point, normal, opts.Layer, opts.Hidden, opts.Locked);
        }

        /// <summary>Add a saved scene (SketchUp's Scenes tabs; a "page" in the SDK): a named camera
        /// plus the layers (tags) it hides. Captures everything (flags <c>0x7F</c>), preserves
        /// insertion order, and selects the first scene without changing the model start camera.</summary>
        public void AddScene(
            string name,
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z)? up = null,
            bool perspective = true,
            double fov = 35.0,
            double orthoHeight = 200.0,
            IEnumerable<int>? hiddenLayers = null)
        {
            if (string.IsNullOrEmpty(name))
            {
                throw new SkpWriteException("a scene needs a name");
            }
            CheckNoUnpairedSurrogate(name, "scene name");
            if (name.Length >= 0xFF)
            {
                throw new SkpWriteException("scene name too long to encode (255 char limit)");
            }
            for (int i = 0; i < _scenes.Count; i++)
            {
                if (string.Equals(_scenes[i].Name, name, StringComparison.Ordinal))
                {
                    throw new SkpWriteException($"a scene named \"{name}\" already exists");
                }
            }
            var hidden = new List<int>();
            if (hiddenLayers != null)
            {
                var known = new HashSet<int>(LayersByName.Values);
                var seen = new HashSet<int>();
                var unknown = new List<int>();
                foreach (int h in hiddenLayers)
                {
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
                        $"hidden_layers has handles AddLayer never returned: [{string.Join(", ", unknown)}]");
                }
            }
            if (!CreateMath.IsFinite(eye.X) || !CreateMath.IsFinite(eye.Y) || !CreateMath.IsFinite(eye.Z) ||
                !CreateMath.IsFinite(target.X) || !CreateMath.IsFinite(target.Y) || !CreateMath.IsFinite(target.Z) ||
                !CreateMath.IsFinite(fov) || !CreateMath.IsFinite(orthoHeight) ||
                (up.HasValue && (!CreateMath.IsFinite(up.Value.X) || !CreateMath.IsFinite(up.Value.Y) || !CreateMath.IsFinite(up.Value.Z))))
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            double dx = target.X - eye.X, dy = target.Y - eye.Y, dz = target.Z - eye.Z;
            double dlen = Math.Sqrt(dx * dx + dy * dy + dz * dz);
            if (!(dlen > 0.0) || !CreateMath.IsFinite(dlen))
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            var resolvedUp = up ?? DefaultSceneUp(eye, target);
            double ulen = Math.Sqrt(resolvedUp.X * resolvedUp.X + resolvedUp.Y * resolvedUp.Y + resolvedUp.Z * resolvedUp.Z);
            double cx = dy * resolvedUp.Z - dz * resolvedUp.Y;
            double cy = dz * resolvedUp.X - dx * resolvedUp.Z;
            double cz = dx * resolvedUp.Y - dy * resolvedUp.X;
            double clen = Math.Sqrt(cx * cx + cy * cy + cz * cz);
            if (clen <= 1e-9 * dlen * Math.Max(ulen, 1e-300))
            {
                throw new SkpWriteException("scene up vector is zero or parallel to the view direction");
            }
            if (!(fov > 0.0 && fov < 180.0))
            {
                throw new SkpWriteException("scene field of view must be between 0 and 180 degrees");
            }
            if (!(orthoHeight > 0.0))
            {
                throw new SkpWriteException("scene ortho_height must be positive");
            }
            _scenes.Add(new StoredScene(name, eye, target, resolvedUp, perspective, fov, orthoHeight, hidden));
        }

        private static (double X, double Y, double Z) DefaultSceneUp(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target)
        {
            double dx = target.X - eye.X, dy = target.Y - eye.Y, dz = target.Z - eye.Z;
            double n = Math.Sqrt(dx * dx + dy * dy + dz * dz);
            if (!(n > 0.0) || !CreateMath.IsFinite(n))
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            dx /= n; dy /= n; dz /= n;
            double ux = -dz * dx, uy = -dz * dy, uz = 1.0 - dz * dz;
            double un = Math.Sqrt(ux * ux + uy * uy + uz * uz);
            if (un < 1e-9) return (0.0, 1.0, 0.0);
            return (ux / un, uy / un, uz / un);
        }

        private static void CheckNoUnpairedSurrogate(string text, string label)
        {
            for (int i = 0; i < text.Length; i++)
            {
                char ch = text[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= text.Length || !char.IsLowSurrogate(text[i + 1]))
                    {
                        throw new SkpWriteException($"{label} is not valid text: unpaired UTF-16 surrogate");
                    }
                    i++;
                }
                else if (char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException($"{label} is not valid text: unpaired UTF-16 surrogate");
                }
            }
        }

        private static byte[] BackrefBytes(int slot)
        {
            if (slot < 0x7FFF)
            {
                return new byte[] { (byte)(slot & 0xFF), (byte)((slot >> 8) & 0xFF) };
            }
            uint v = (uint)slot;
            return new byte[]
            {
                0xFF, 0x7F,
                (byte)(v & 0xFF), (byte)((v >> 8) & 0xFF), (byte)((v >> 16) & 0xFF), (byte)((v >> 24) & 0xFF),
            };
        }

        private SceneBlock SerializeScenes(int firstSlot, long nextPid, byte[] patchedPrefix, List<byte> patchedTail)
        {
            int roOff = _doc.RenderingOptionsOffset;
            int roLen = _doc.RenderingOptionsLen;
            int shOff = _doc.ShadowInfoTailRel;
            int shLen = _doc.ShadowInfoLen;
            int styleLen = _doc.StyleTailRefs.SelectedRef - _doc.StyleObjectTailRel;
            if (roOff + roLen > patchedPrefix.Length || shOff + shLen > patchedTail.Count || styleLen < CreateConstants.StyleDeclPrefix.Length)
            {
                throw new SkpWriteException("scaffold layout not as expected for scenes");
            }
            var rendering = new byte[roLen];
            Array.Copy(patchedPrefix, roOff, rendering, 0, roLen);
            var shadow = new byte[shLen];
            patchedTail.CopyTo(shOff, shadow, 0, shLen);
            var styleObject = new byte[styleLen];
            patchedTail.CopyTo(_doc.StyleObjectTailRel, styleObject, 0, styleLen);
            for (int i = 0; i < CreateConstants.StyleDeclPrefix.Length; i++)
            {
                if (styleObject[i] != CreateConstants.StyleDeclPrefix[i])
                {
                    throw new SkpWriteException("scaffold layout not as expected for scenes");
                }
            }
            var sw = new ArchiveWriter(
                firstSlot,
                new Dictionary<string, int>(),
                nextPid,
                _doc.AttrContainerSlot,
                _doc.AttributeNamedSlot,
                _doc.CCameraSlot);
            var (firstSceneSlot, styleSlot, styleClassSlot) = sw.WriteScenes(_scenes, rendering, shadow, styleObject);
            return new SceneBlock(sw.Buf.ToArray(), sw.NextSlot - firstSlot, firstSceneSlot, styleSlot, styleClassSlot, sw.NextPid);
        }

        /// <summary>Return the finished file's bytes.</summary>
        public byte[] ToBytes()
        {
            if (_pendingGroups.Count > 0)
            {
                // A file with only groups (no AddFace/AddInstance call)
                // would otherwise never flush them - EnsureGeometryWriter
                // is a no-op once already created, so this is safe to call
                // unconditionally alongside every other call site.
                EnsureGeometryWriter();
            }
            if (_faceCount == 0)
            {
                throw new SkpWriteException("no geometry added - call AddFace at least once before saving");
            }

            // Every new-class declaration and every new object allocation
            // each consume one archive slot; NextSlot already reflects the
            // running total, so each shift is just the delta since its
            // writer started.
            int materialShift = _materialWriter.NextSlot - _base;
            int layerShift = LayerShift();
            int definitionShift = DefinitionShift();
            int geometryInitialSlot = _scaffoldNextSlot + materialShift + layerShift + definitionShift;
            int geometryShift = _geometryWriter!.NextSlot - geometryInitialSlot;
            int newRootCount = _origRootCount + _newEntityCount;
            int totalTailShift = materialShift + layerShift + definitionShift + geometryShift;

            var outBuf = new List<byte>(_data.Length + _materialWriter.Buf.Count + (DefinitionWriter?.Buf.Count ?? 0) + _geometryWriter.Buf.Count + 256);

            // The 4 bytes right before the material insertion point are a
            // reserved (always-present) mat_count field - zero/implicit in
            // the zero-material scaffold, not a gap that needs new bytes
            // inserted. Real SketchUp overwrites them in place rather than
            // growing the file by 4 extra bytes here.
            var prefix = new byte[_materialInsertPos - 4];
            Array.Copy(_data, 0, prefix, 0, prefix.Length);
            if (_modelGuid != null)
            {
                Array.Copy(_modelGuid, 0, prefix, _doc.ModelGuidOffset, 16);
            }
            if (_documentOptions != null)
            {
                DocumentOptionsPatching.PatchDocumentPrefix(prefix, _doc, _documentOptions);
            }

            var tail = new List<byte>(_data.Length - _tailPos);
            for (int i = _tailPos; i < _data.Length; i++) tail.Add(_data[i]);
            if (_documentOptions != null)
            {
                DocumentOptionsPatching.PatchStyleItems(tail, _doc.SavedStyleItemsTailRel, _doc.StyleItemCount, _documentOptions);
                DocumentOptionsPatching.PatchStyleItems(tail, _doc.WorkingStyleItemsTailRel, _doc.StyleItemCount, _documentOptions);
            }

            SceneBlock? sceneBlock = null;
            if (_scenes.Count > 0)
            {
                sceneBlock = SerializeScenes(_scaffoldNextSlot + totalTailShift, NextPid(), prefix, tail);
            }

            // The model's 64-bit next-persistent-ID counter: the next unused
            // pid after every section has allocated its entities.
            ulong nextPid = (ulong)(sceneBlock.HasValue ? sceneBlock.Value.NextPid : NextPid());
            for (int i = 0; i < 8; i++)
            {
                prefix[_doc.PidCounterOffset + i] = (byte)(nextPid >> (8 * i));
            }
            outBuf.AddRange(prefix);
            AppendU32(outBuf, (uint)_materialCount);
            outBuf.AddRange(_materialWriter.Buf);

            // materialInsertPos -> layerInsertPos: Layer0 (and any other
            // already-existing layers) plus the layer_count field,
            // unmodified except for that count.
            var middle1 = new byte[_layerInsertPos - _materialInsertPos];
            Array.Copy(_data, _materialInsertPos, middle1, 0, middle1.Length);
            int layerCountRel = _layerCountPos - _materialInsertPos;
            uint newLayerCount = (uint)(_origLayerCount + _layerCount);
            middle1[layerCountRel] = (byte)(newLayerCount & 0xFF);
            middle1[layerCountRel + 1] = (byte)((newLayerCount >> 8) & 0xFF);
            middle1[layerCountRel + 2] = (byte)((newLayerCount >> 16) & 0xFF);
            middle1[layerCountRel + 3] = (byte)((newLayerCount >> 24) & 0xFF);
            outBuf.AddRange(middle1);
            if (_layerWriter != null) outBuf.AddRange(_layerWriter.Buf);

            // layerInsertPos -> defCountPos: just the active-layer anchor,
            // which needs +materialShift (never +layerShift - Layer0
            // itself never moves just because more layers are appended
            // after it).
            var middle2A = new List<byte>(_defCountPos - _layerInsertPos);
            for (int i = _layerInsertPos; i < _defCountPos; i++) middle2A.Add(_data[i]);
            if (materialShift != 0)
            {
                ShiftRef(middle2A, _doc.ActiveLayerRefPos - _doc.LayerInsertPos, materialShift);
            }
            outBuf.AddRange(middle2A);

            AppendU32(outBuf, (uint)(_origDefCount + _definitionCount));
            if (DefinitionWriter != null) outBuf.AddRange(DefinitionWriter.Buf);

            // defCountPos+4 -> rootCountPos: any already-existing
            // definitions (none, in the blank scaffold), unmodified.
            for (int i = _defCountPos + 4; i < _rootCountPos; i++) outBuf.Add(_data[i]);

            AppendU32(outBuf, (uint)newRootCount);
            for (int i = _rootCountPos + 4; i < _tailPos; i++) outBuf.Add(_data[i]);
            outBuf.AddRange(_geometryWriter.Buf);

            var sortedRefs = _doc.TailRefPositions.OrderBy(p => p).ToArray();
            var shifts = new Dictionary<int, int>(sortedRefs.Length);
            foreach (int pos in sortedRefs) shifts[pos] = totalTailShift;
            if (sceneBlock.HasValue)
            {
                var sb = sceneBlock.Value;
                foreach (int pos in _doc.FontTailRefs)
                {
                    shifts[pos] = (shifts.TryGetValue(pos, out int cur) ? cur : totalTailShift) + sb.SlotsUsed;
                }
                int s0 = _doc.StyleTailRefs.SelectedRef;
                int s1 = _doc.StyleTailRefs.WorkingRef;
                int scaffoldStyle = _data[_tailPos + s0] | (_data[_tailPos + s0 + 1] << 8);
                int scaffoldClass = (_data[_tailPos + s1] | (_data[_tailPos + s1 + 1] << 8)) & 0x7FFF;
                shifts[s0] = sb.StyleSlot - scaffoldStyle;
                shifts[s1] = sb.StyleClassSlot - scaffoldClass;
            }
            int growth = 0;
            int styleStart = _doc.StyleObjectTailRel;
            int styleEnd = 0;
            foreach (int pos in sortedRefs)
            {
                int here = pos + growth;
                if (pos == _doc.StyleTailRefs.SelectedRef) styleEnd = here;
                growth += ShiftRef(tail, here, shifts[pos]);
                if (pos < _doc.StyleObjectTailRel) styleStart = _doc.StyleObjectTailRel + growth;
            }
            if (sceneBlock.HasValue)
            {
                var sb = sceneBlock.Value;
                int countPos = _doc.PageListTailRel + 4;
                if (!(countPos + 6 <= styleStart && styleStart < styleEnd &&
                      tail[styleStart] == 0xFF && tail[styleStart + 1] == 0xFF))
                {
                    throw new SkpWriteException("scaffold style object not where expected");
                }
                for (int i = 0; i < 6; i++)
                {
                    if (tail[countPos + i] != 0)
                    {
                        throw new SkpWriteException("scaffold scene list is not empty where expected");
                    }
                }
                for (int i = 0; i < countPos; i++) outBuf.Add(tail[i]);
                AppendU32(outBuf, (uint)_scenes.Count);
                outBuf.AddRange(sb.Data);
                outBuf.AddRange(BackrefBytes(sb.FirstSceneSlot));
                for (int i = countPos + 6; i < styleStart; i++) outBuf.Add(tail[i]);
                outBuf.AddRange(BackrefBytes(sb.StyleSlot));
                for (int i = styleEnd; i < tail.Count; i++) outBuf.Add(tail[i]);
            }
            else
            {
                outBuf.AddRange(tail);
            }
            return outBuf.ToArray();
        }

        private static void AppendU32(List<byte> buf, uint v)
        {
            buf.Add((byte)(v & 0xFF));
            buf.Add((byte)((v >> 8) & 0xFF));
            buf.Add((byte)((v >> 16) & 0xFF));
            buf.Add((byte)((v >> 24) & 0xFF));
        }

        /// <summary>Renumber the u16 archive slot-reference at pos by
        /// shift, preserving the 0x8000 class-ref tag bit if the
        /// reference carries one. Widens to the 6-byte escape form (same
        /// encoding ArchiveWriter.NewOfKnownClass/Backref use, and the
        /// same &lt; 0x7FFF boundary) if the shifted slot would land at or
        /// past 0x7FFF - the scaffold's own references always start small
        /// enough to fit in 2 bytes on their own (it's a blank document),
        /// but a large enough shift can push one past that boundary;
        /// masking it back into 15 bits instead of widening would
        /// silently renumber it to the wrong slot entirely, corrupting
        /// whatever it points to. Returns the number of bytes the field
        /// grew by (0 or 4).</summary>
        internal static int ShiftRef(List<byte> buf, int pos, int shift)
        {
            ushort u16 = (ushort)(buf[pos] | (buf[pos + 1] << 8));
            int tagBit = u16 & 0x8000;
            int slot = u16 & 0x7FFF;
            int newSlot = slot + shift;
            if (newSlot < 0x7FFF)
            {
                ushort newVal = (ushort)(tagBit | newSlot);
                buf[pos] = (byte)(newVal & 0xFF);
                buf[pos + 1] = (byte)((newVal >> 8) & 0xFF);
                return 0;
            }
            uint val = tagBit != 0 ? (0x80000000u | (uint)newSlot) : (uint)newSlot;
            var replacement = new byte[]
            {
                // 0x7FFF is the big-tag escape marker. 0xFFFF is the "new class
                // declaration" tag, which the reader dispatches on first: a file
                // with this marker loads in our readers but SketchUp's own
                // library rejects it.
                0xFF, 0x7F,
                (byte)(val & 0xFF), (byte)((val >> 8) & 0xFF), (byte)((val >> 16) & 0xFF), (byte)((val >> 24) & 0xFF),
            };
            buf.RemoveRange(pos, 2);
            buf.InsertRange(pos, replacement);
            return 4;
        }

        /// <summary>Write the finished file to path.</summary>
        public void Save(string path)
        {
            System.IO.File.WriteAllBytes(path, ToBytes());
        }
    }
}
