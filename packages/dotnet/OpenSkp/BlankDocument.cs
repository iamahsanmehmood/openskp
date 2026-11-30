using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace OpenSkp
{
    /// <summary>
    /// Document-level settings extracted from an opened classic <c>.skp</c> file
    /// so <see cref="SkpEdit.OpenExisting"/> preserves the source file's defaults.
    /// </summary>
    internal sealed class ClassicDefaults
    {
        internal string ModelGuid { get; set; } = BlankDocumentBuilder.DefaultModelGuid;
        internal bool HasModelGuid { get; set; }
        internal uint SaveTimestamp { get; set; } = BlankDocumentBuilder.DefaultSaveTimestampUnix;
        internal uint NoScaleMask { get; set; }
        internal string ModelDescription { get; set; } = string.Empty;

        // PageOptions & SlideshowOptions
        internal bool ShowTransition { get; set; } = true;
        internal double TransitionTime { get; set; } = 1.0;
        internal bool LoopSlideshow { get; set; } = true;
        internal double SlideTime { get; set; } = 2.0;

        // UnitsOptions
        internal int LengthPrecision { get; set; } = 3;
        internal int LengthFormat { get; set; } = 0;
        internal int LengthUnit { get; set; } = 0;
        internal bool LengthSnapEnabled { get; set; } = false;
        internal double LengthSnapLength { get; set; } = 0.1;
        internal int AnglePrecision { get; set; } = 1;
        internal bool AngleSnapEnabled { get; set; } = true;
        internal double SnapAngle { get; set; } = 15.0;
        internal bool SuppressUnitsDisplay { get; set; } = false;
        internal bool ForceInchDisplay { get; set; } = false;
        internal int AreaUnit { get; set; } = 0;
        internal int VolumeUnit { get; set; } = 0;
        internal int AreaPrecision { get; set; } = 3;
        internal int VolumePrecision { get; set; } = 3;

        // Start CCamera
        internal (double X, double Y, double Z) CameraEye { get; set; } = BlankDocumentBuilder.DefaultCameraEye;
        internal (double X, double Y, double Z) CameraTarget { get; set; } = BlankDocumentBuilder.DefaultCameraTarget;
        internal (double X, double Y, double Z) CameraUp { get; set; } = BlankDocumentBuilder.DefaultCameraUp;
        internal double CameraClipNear { get; set; } = BlankDocumentBuilder.DefaultCameraClipNear;
        internal double CameraClipFar { get; set; } = BlankDocumentBuilder.DefaultCameraClipFar;
        internal bool CameraPerspective { get; set; } = BlankDocumentBuilder.DefaultCameraPerspective;
        internal double CameraFov { get; set; } = BlankDocumentBuilder.DefaultCameraFov;
        internal double CameraOrthoHeight { get; set; } = BlankDocumentBuilder.DefaultCameraOrthoHeight;
        internal (double X, double Y, double Z) CameraWindowParams { get; set; } = (0.0, 0.0, 0.0);
        internal double CameraAspectRatio { get; set; } = 0.0;
        internal bool CameraFovIsHeight { get; set; } = true;
        internal byte CameraFlag { get; set; } = 0;
        internal string CameraDescription { get; set; } = string.Empty;
        internal double CameraImageWidth { get; set; } = 0.0;
        internal bool CameraIs2d { get; set; } = false;
        internal double CameraScale2d { get; set; } = 1.0;
        internal (double X, double Y) CameraCenter2d { get; set; } = (0.0, 0.0);

        // Layer0
        internal (byte R, byte G, byte B, byte A) Layer0Color { get; set; } = BlankDocumentBuilder.DefaultLayer0Color;
        internal bool Layer0Hidden { get; set; }

        // CShadowInfo
        internal uint ShadowTime { get; set; } = BlankDocumentBuilder.DefaultShadowTimeUnix;
        internal bool DaylightSavings { get; set; }
        internal string City { get; set; } = BlankDocumentBuilder.DefaultCity;
        internal string Country { get; set; } = BlankDocumentBuilder.DefaultCountry;
        internal double Longitude { get; set; } = BlankDocumentBuilder.DefaultLongitude;
        internal double Latitude { get; set; } = BlankDocumentBuilder.DefaultLatitude;
        internal double TzOffset { get; set; } = BlankDocumentBuilder.DefaultTzOffset;
        internal double NorthAngle { get; set; } = 0.0;
        internal double NorthDirX { get; set; } = 1.0;
        internal double NorthDirY { get; set; } = 0.0;
        internal bool DisplayNorth { get; set; }
        internal bool DisplayOnAllFaces { get; set; } = true;
        internal bool DisplayOnGroundPlane { get; set; } = true;
        internal bool EdgesCastShadows { get; set; }
        internal uint ShadowLight { get; set; } = BlankDocumentBuilder.DefaultShadowLight;
        internal uint ShadowDark { get; set; } = BlankDocumentBuilder.DefaultShadowDark;
        internal bool UseSunForAllShading { get; set; }

        // CDimensionStyle & CTextStyle fonts
        internal string DimFontName { get; set; } = BlankDocumentBuilder.DefaultFontName;
        internal ushort DimFontFlags { get; set; }
        internal uint DimFontPointSize { get; set; } = BlankDocumentBuilder.DefaultFontPointSize;
        internal bool DimFontUseWorldSize { get; set; }
        internal double DimFontWorldSize { get; set; } = 1.0;
        internal string TextFontName { get; set; } = BlankDocumentBuilder.DefaultFontName;
        internal ushort TextFontFlags { get; set; }
        internal uint TextFontPointSize { get; set; } = BlankDocumentBuilder.DefaultFontPointSize;
        internal bool TextFontUseWorldSize { get; set; }
        internal double TextFontWorldSize { get; set; } = 1.0;

        // CSkpStyleManager (saved + working styles)
        internal string SavedStyleGuid { get; set; } = BlankDocumentBuilder.DefaultSavedStyleGuid;
        internal string SavedStyleName { get; set; } = BlankDocumentBuilder.DefaultStyleName;
        internal string SavedStyleDescription { get; set; } = BlankDocumentBuilder.DefaultStyleDescription;
        internal Dictionary<int, double> SavedStyleItems { get; set; } = new Dictionary<int, double>();
        internal string WorkingStyleGuid { get; set; } = BlankDocumentBuilder.DefaultWorkingStyleGuid;
        internal string WorkingStyleName { get; set; } = BlankDocumentBuilder.DefaultStyleName;
        internal string WorkingStyleDescription { get; set; } = BlankDocumentBuilder.DefaultStyleDescription;
        internal Dictionary<int, double> WorkingStyleItems { get; set; } = new Dictionary<int, double>();
        internal bool ActiveStyleChanged { get; set; }
    }

    /// <summary>
    /// Serialized empty v17 <c>.skp</c> document together with every named splice
    /// position, field offset, length, and MFC store-map slot <c>Create.cs</c> needs.
    /// </summary>
    internal sealed class BlankDocument
    {
        internal byte[] Data { get; }
        internal int ModelGuidOffset { get; }
        internal int PidCounterOffset { get; }
        internal int NextPid { get; }
        internal int NoScaleMaskOffset { get; }
        internal IReadOnlyDictionary<string, int> UnitOptionOffsets { get; }
        internal int AttrContainerSlot { get; }
        internal int AttributeNamedSlot { get; }
        internal int CCameraSlot { get; }
        internal int CameraBodyOffset { get; }
        internal int CameraBodyLen { get; }
        internal int RenderingOptionsOffset { get; }
        internal int RenderingOptionsLen { get; }
        internal (int Id, int Offset, bool IsBool)[] RenderingOptionFields { get; }
        internal int MaterialCountPos { get; }
        internal int MaterialInsertPos { get; }
        internal int MaterialBaseSlot { get; }
        internal int LayerCountPos { get; }
        internal int OrigLayerCount { get; }
        internal int LayerInsertPos { get; }
        internal int LayerWriterBaseSlot { get; }
        internal int ActiveLayerRefPos { get; }
        internal int DefCountPos { get; }
        internal int OrigDefCount { get; }
        internal int RootCountPos { get; }
        internal int OrigRootCount { get; }
        internal int TailPos { get; }
        internal int ScaffoldNextSlot { get; }
        internal IReadOnlyDictionary<string, int> ScaffoldClassSlot { get; }
        internal int ShadowInfoTailRel { get; }
        internal int ShadowInfoLen { get; }
        internal int PageListTailRel { get; }
        internal int[] FontTailRefs { get; }
        internal int StyleObjectTailRel { get; }
        internal (int SelectedRef, int WorkingRef) StyleTailRefs { get; }
        internal int[] TailRefPositions { get; }
        internal int SavedStyleGuidTailRel { get; }
        internal int WorkingStyleGuidTailRel { get; }
        internal int SavedStyleItemsTailRel { get; }
        internal int WorkingStyleItemsTailRel { get; }
        internal int StyleItemCount { get; }
        internal string DimFontName { get; }
        internal ushort DimFontFlags { get; }
        internal uint DimFontPointSize { get; }
        internal bool DimFontUseWorldSize { get; }
        internal double DimFontWorldSize { get; }

        internal BlankDocument(
            byte[] data,
            int modelGuidOffset,
            int pidCounterOffset,
            int nextPid,
            int noScaleMaskOffset,
            IReadOnlyDictionary<string, int> unitOptionOffsets,
            int attrContainerSlot,
            int attributeNamedSlot,
            int ccameraSlot,
            int cameraBodyOffset,
            int cameraBodyLen,
            int renderingOptionsOffset,
            int renderingOptionsLen,
            (int Id, int Offset, bool IsBool)[] renderingOptionFields,
            int materialCountPos,
            int materialInsertPos,
            int materialBaseSlot,
            int layerCountPos,
            int origLayerCount,
            int layerInsertPos,
            int layerWriterBaseSlot,
            int activeLayerRefPos,
            int defCountPos,
            int origDefCount,
            int rootCountPos,
            int origRootCount,
            int tailPos,
            int scaffoldNextSlot,
            IReadOnlyDictionary<string, int> scaffoldClassSlot,
            int shadowInfoTailRel,
            int shadowInfoLen,
            int pageListTailRel,
            int[] fontTailRefs,
            int styleObjectTailRel,
            (int SelectedRef, int WorkingRef) styleTailRefs,
            int[] tailRefPositions,
            int savedStyleGuidTailRel,
            int workingStyleGuidTailRel,
            int savedStyleItemsTailRel,
            int workingStyleItemsTailRel,
            int styleItemCount,
            string dimFontName,
            ushort dimFontFlags,
            uint dimFontPointSize,
            bool dimFontUseWorldSize,
            double dimFontWorldSize)
        {
            Data = data;
            ModelGuidOffset = modelGuidOffset;
            PidCounterOffset = pidCounterOffset;
            NextPid = nextPid;
            NoScaleMaskOffset = noScaleMaskOffset;
            UnitOptionOffsets = unitOptionOffsets;
            AttrContainerSlot = attrContainerSlot;
            AttributeNamedSlot = attributeNamedSlot;
            CCameraSlot = ccameraSlot;
            CameraBodyOffset = cameraBodyOffset;
            CameraBodyLen = cameraBodyLen;
            RenderingOptionsOffset = renderingOptionsOffset;
            RenderingOptionsLen = renderingOptionsLen;
            RenderingOptionFields = renderingOptionFields;
            MaterialCountPos = materialCountPos;
            MaterialInsertPos = materialInsertPos;
            MaterialBaseSlot = materialBaseSlot;
            LayerCountPos = layerCountPos;
            OrigLayerCount = origLayerCount;
            LayerInsertPos = layerInsertPos;
            LayerWriterBaseSlot = layerWriterBaseSlot;
            ActiveLayerRefPos = activeLayerRefPos;
            DefCountPos = defCountPos;
            OrigDefCount = origDefCount;
            RootCountPos = rootCountPos;
            OrigRootCount = origRootCount;
            TailPos = tailPos;
            ScaffoldNextSlot = scaffoldNextSlot;
            ScaffoldClassSlot = scaffoldClassSlot;
            ShadowInfoTailRel = shadowInfoTailRel;
            ShadowInfoLen = shadowInfoLen;
            PageListTailRel = pageListTailRel;
            FontTailRefs = fontTailRefs;
            StyleObjectTailRel = styleObjectTailRel;
            StyleTailRefs = styleTailRefs;
            TailRefPositions = tailRefPositions;
            SavedStyleGuidTailRel = savedStyleGuidTailRel;
            WorkingStyleGuidTailRel = workingStyleGuidTailRel;
            SavedStyleItemsTailRel = savedStyleItemsTailRel;
            WorkingStyleItemsTailRel = workingStyleItemsTailRel;
            StyleItemCount = styleItemCount;
            DimFontName = dimFontName;
            DimFontFlags = dimFontFlags;
            DimFontPointSize = dimFontPointSize;
            DimFontUseWorldSize = dimFontUseWorldSize;
            DimFontWorldSize = dimFontWorldSize;
        }
    }

    internal static class BlankDocumentBuilder
    {
        internal const string ScaffoldSha256 = "2952885516eba6a4266678ba84e5b62d0538ca2630a6d1a98c7e218f5eab90a5";

        private static readonly byte[] Utf16StringMarker = { 0xFF, 0xFE, 0xFF };

        // CAttributeNamed value-type tags used in OptionsManager providers and ModelProperties.
        private const byte AttrInt32 = 0x04;
        private const byte AttrDouble = 0x06;
        private const byte AttrBool = 0x07;

        // CSkpStyle typed-property value tags.
        private const uint StyleBool = 1;
        private const uint StyleUInt32 = 4;
        private const uint StyleFloat32 = 6;
        private const uint StyleFloat64 = 7;

        // File-header defaults (deterministic OpenSKP UUIDv5 under RFC 4122 OID namespace).
        private const string FileMagicText = "SketchUp Model";
        private const string VersionStringV17 = "{17.0.1}";
        internal const string DefaultModelGuid = "76774bbc-1cde-5fba-b9ba-6914fe7e4bda";
        internal const uint DefaultSaveTimestampUnix = 946684800u; // 2000-01-01T00:00:00Z
        private const uint Utf16LeCodepage = 1200u; // Windows UTF-16LE code page (0x04B0)
        internal const int InitialNextPersistentId = 6;

        // Persistent entity IDs assigned in the empty document (1..5 -> next free PID = 6).
        private const int SavedStylePid = 1;
        private const int DimStyleFontPid = 2;
        private const int TextStyleFontPid = 3;
        private const int Layer0Pid = 4;
        private const int Layer0MaterialPid = 5;

        // Saved and working CSkpStyle GUIDs (deterministic OpenSKP UUIDv5 under OID namespace).
        internal const string DefaultSavedStyleGuid = "d2957f00-13db-5621-8993-cee60bbb9f03";
        internal const string DefaultWorkingStyleGuid = "9cc8082f-1730-5af9-a42a-02571a0803bb";
        internal const string DefaultStyleName = "OpenSKP Default";
        internal const string DefaultStyleDescription =
            "Plain white background with neutral front and back face shading.";

        // OpenSKP start camera rule:
        //   - target at world origin (0, 0, 0);
        //   - eye at (90, -120, 80) inches in the front-right-top (+X, -Y, +Z) octant:
        //     horizontal distance hypot(90, -120) = 150 in (3-4-5 right triangle * 30),
        //     eye-to-origin distance hypot(150, 80) = 170 in (8-15-17 right triangle * 10);
        //   - up = world +Z orthogonalized against view direction (-9/17, 12/17, -8/17),
        //     giving exact rational unit vector (-24/85, 32/85, 15/17);
        //   - 35 deg vertical field of view in 3D perspective, 150 in parallel height,
        //     near/far clip planes at 1 in and 2000 in.
        internal static readonly (double X, double Y, double Z) DefaultCameraEye = (90.0, -120.0, 80.0);
        internal static readonly (double X, double Y, double Z) DefaultCameraTarget = (0.0, 0.0, 0.0);
        internal static readonly (double X, double Y, double Z) DefaultCameraUp =
            (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
        internal const double DefaultCameraClipNear = 1.0;
        internal const double DefaultCameraClipFar = 2000.0;
        internal const bool DefaultCameraPerspective = true;
        internal const double DefaultCameraFov = 35.0;
        internal const double DefaultCameraOrthoHeight = 150.0;

        // Default unlocated shadow settings (no city/country, 0 lat/lon/TZ, 2025 vernal equinox 14:00 UTC).
        internal const uint DefaultShadowTimeUnix = 1742479200u; // 2025-03-20T14:00:00Z
        internal const string DefaultCity = "";
        internal const string DefaultCountry = "";
        internal const double DefaultLongitude = 0.0;
        internal const double DefaultLatitude = 0.0;
        internal const double DefaultTzOffset = 0.0;
        internal const uint DefaultShadowLight = 75u;
        internal const uint DefaultShadowDark = 35u;

        // Cross-platform annotation font available on both Windows and macOS.
        internal const string DefaultFontName = "Verdana";
        internal const uint DefaultFontPointSize = 10u;

        // Plain OpenSKP style and default layer colours (RGBA).
        private static readonly (byte R, byte G, byte B, byte A) DefaultBackgroundColor = (255, 255, 255, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultForegroundColor = (0, 0, 0, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultFaceFrontColor = (242, 242, 242, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultFaceBackColor = (148, 166, 184, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultSkyColor = (220, 232, 244, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultGroundColor = (210, 208, 202, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultHorizonColor = (255, 255, 255, 0);
        private static readonly (byte R, byte G, byte B, byte A) DefaultHighlightColor = (0, 120, 215, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultLockedColor = (200, 40, 40, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultConstructionColor = (112, 112, 112, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultSectionActiveColor = (80, 120, 160, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultSectionInactiveColor = (176, 176, 176, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultSectionCutColor = (32, 32, 32, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultSectionFillColor = (48, 48, 48, 255);
        internal static readonly (byte R, byte G, byte B, byte A) DefaultLayer0Color = (120, 120, 120, 255);
        private const double DefaultCreaseAngleRad = 0.2617993877991494; // 15 deg = pi / 12 rad

        // SketchUp 2017 CVersionMap schema table (alphabetical class name -> schema version).
        internal static readonly (string ClassName, uint Schema)[] VersionMapV17 =
        {
            ("CArcCurve", 3),
            ("CAttribute", 0),
            ("CAttributeContainer", 0),
            ("CAttributeNamed", 1),
            ("CBackgroundImage", 10),
            ("CCamera", 5),
            ("CComponent", 11),
            ("CComponentBehavior", 5),
            ("CComponentDefinition", 10),
            ("CComponentInstance", 5),
            ("CConstructionGeometry", 0),
            ("CConstructionLine", 1),
            ("CConstructionPoint", 0),
            ("CCurve", 4),
            ("CDefinitionList", 0),
            ("CDib", 3),
            ("CDimension", 1),
            ("CDimensionLinear", 6),
            ("CDimensionRadial", 2),
            ("CDimensionStyle", 4),
            ("CDrawingElement", 9),
            ("CEdge", 2),
            ("CEdgeUse", 1),
            ("CEntity", 5),
            ("CFace", 3),
            ("CFaceTextureCoords", 4),
            ("CFontManager", 0),
            ("CGroup", 1),
            ("CImage", 1),
            ("CLayer", 2),
            ("CLayerManager", 4),
            ("CLoop", 1),
            ("CMaterial", 12),
            ("CMaterialManager", 4),
            ("CPageList", 1),
            ("CPolyline3d", 0),
            ("CRelationship", 0),
            ("CRelationshipMap", 0),
            ("CRenderingOptions", 36),
            ("CSchemaFile", 1),
            ("CSchemaFilterFile", 0),
            ("CSchemaZipFile", 1),
            ("CSectionPlane", 2),
            ("CShadowInfo", 7),
            ("CSkFont", 1),
            ("CSketchCS", 0),
            ("CSketchUpModel", 26),
            ("CSketchUpPage", 1),
            ("CSkpStyle", 1),
            ("CSkpStyleManager", 2),
            ("CText", 9),
            ("CTextStyle", 5),
            ("CTexture", 6),
            ("CThumbnail", 1),
            ("CVertex", 0),
            ("CViewPage", 12),
            ("CWatermark", 1),
            ("CWatermarkManager", 2),
        };

        private const string VersionMapSentinel = "End-Of-Version-Map";

        internal static uint PackAbgr(byte r, byte g, byte b, byte a = 255) =>
            (uint)r | ((uint)g << 8) | ((uint)b << 16) | ((uint)a << 24);

        private static uint PackAbgr((byte R, byte G, byte B, byte A) c) =>
            PackAbgr(c.R, c.G, c.B, c.A);

        private static (byte R, byte G, byte B, byte A) UnpackAbgr(double word)
        {
            uint u = unchecked((uint)(long)word);
            return ((byte)(u & 0xFF), (byte)((u >> 8) & 0xFF), (byte)((u >> 16) & 0xFF), (byte)((u >> 24) & 0xFF));
        }

        internal static byte[] UuidToBytesLe(string canonicalGuid)
        {
            string hex = canonicalGuid.Replace("-", string.Empty);
            var raw = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                raw[i] = Convert.ToByte(hex.Substring(2 * i, 2), 16);
            }
            int[] order = { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };
            var result = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                result[i] = raw[order[i]];
            }
            return result;
        }

        private static string BytesLeToUuid(byte[] raw, int offset)
        {
            int[] order = { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };
            var sb = new StringBuilder(36);
            for (int i = 0; i < 16; i++)
            {
                if (i == 4 || i == 6 || i == 8 || i == 10)
                {
                    sb.Append('-');
                }
                sb.Append(raw[offset + order[i]].ToString("x2"));
            }
            return sb.ToString();
        }

        private static byte[] EncodeUtf16Str(string text)
        {
            byte[] raw = Encoding.Unicode.GetBytes(text);
            int codeUnits = raw.Length / 2;
            var outBuf = new List<byte>(10 + raw.Length);
            outBuf.AddRange(Utf16StringMarker);
            if (codeUnits < 0xFF)
            {
                outBuf.Add((byte)codeUnits);
            }
            else if (codeUnits < 0xFFFF)
            {
                outBuf.Add(0xFF);
                outBuf.Add((byte)(codeUnits & 0xFF));
                outBuf.Add((byte)((codeUnits >> 8) & 0xFF));
            }
            else
            {
                outBuf.Add(0xFF);
                outBuf.Add(0xFF);
                outBuf.Add(0xFF);
                uint cu = (uint)codeUnits;
                outBuf.Add((byte)(cu & 0xFF));
                outBuf.Add((byte)((cu >> 8) & 0xFF));
                outBuf.Add((byte)((cu >> 16) & 0xFF));
                outBuf.Add((byte)((cu >> 24) & 0xFF));
            }
            outBuf.AddRange(raw);
            return outBuf.ToArray();
        }

        private static void AppendF64(List<byte> buf, double v)
        {
            long bits = BitConverter.DoubleToInt64Bits(v);
            for (int i = 0; i < 8; i++)
            {
                buf.Add((byte)((bits >> (8 * i)) & 0xFF));
            }
        }

        internal static byte[] PackSkFontBody(
            string faceName = DefaultFontName,
            uint pointSize = DefaultFontPointSize,
            ushort flags = 0,
            bool useWorldSize = false,
            double worldSize = 1.0)
        {
            var outBuf = new List<byte>(32 + faceName.Length * 2);
            outBuf.Add(0);
            outBuf.Add(0);
            outBuf.Add(0); // CEntity preamble: null attrs (2B) + pid=0 mask (1B)
            outBuf.AddRange(EncodeUtf16Str(faceName));
            outBuf.Add((byte)(flags & 0xFF));
            outBuf.Add((byte)((flags >> 8) & 0xFF));
            outBuf.Add((byte)(pointSize & 0xFF));
            outBuf.Add((byte)((pointSize >> 8) & 0xFF));
            outBuf.Add((byte)((pointSize >> 16) & 0xFF));
            outBuf.Add((byte)((pointSize >> 24) & 0xFF));
            outBuf.Add(useWorldSize ? (byte)1 : (byte)0);
            AppendF64(outBuf, worldSize);
            return outBuf.ToArray();
        }

        internal static byte[] PackCameraBody(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z) up,
            double clipNear = DefaultCameraClipNear,
            double clipFar = DefaultCameraClipFar,
            bool perspective = DefaultCameraPerspective,
            double fov = DefaultCameraFov,
            double orthoHeight = DefaultCameraOrthoHeight,
            (double X, double Y, double Z)? windowParams = null,
            double aspectRatio = 0.0,
            bool fovIsHeight = true,
            byte cameraFlag = 0,
            string description = "",
            double imageWidth = 0.0,
            bool is2d = false,
            double scale2d = 1.0,
            (double X, double Y)? center2d = null)
        {
            var wp = windowParams ?? (0.0, 0.0, 0.0);
            var c2 = center2d ?? (0.0, 0.0);
            var outBuf = new List<byte>(176 + description.Length * 2);
            AppendF64(outBuf, eye.X);
            AppendF64(outBuf, eye.Y);
            AppendF64(outBuf, eye.Z);
            AppendF64(outBuf, target.X);
            AppendF64(outBuf, target.Y);
            AppendF64(outBuf, target.Z);
            AppendF64(outBuf, up.X);
            AppendF64(outBuf, up.Y);
            AppendF64(outBuf, up.Z);
            AppendF64(outBuf, clipNear);
            AppendF64(outBuf, clipFar);
            outBuf.Add(perspective ? (byte)1 : (byte)0);
            AppendF64(outBuf, fov);
            AppendF64(outBuf, orthoHeight);
            AppendF64(outBuf, wp.X);
            AppendF64(outBuf, wp.Y);
            AppendF64(outBuf, wp.Z);
            AppendF64(outBuf, aspectRatio);
            outBuf.Add(fovIsHeight ? (byte)1 : (byte)0);
            outBuf.Add(cameraFlag);
            outBuf.AddRange(EncodeUtf16Str(description));
            AppendF64(outBuf, imageWidth);
            outBuf.Add(is2d ? (byte)1 : (byte)0);
            AppendF64(outBuf, scale2d);
            AppendF64(outBuf, c2.X);
            AppendF64(outBuf, c2.Y);
            return outBuf.ToArray();
        }

        // Default 56-entry CSkpStyle property table: (KeyId, Kind, Value).
        private static readonly (uint KeyId, uint? Kind, double Value)[] DefaultStyleProperties =
        {
            (1000, StyleUInt32, 1),                                      // EdgeDisplayMode: show edges
            (1001, StyleUInt32, 0),                                      // EdgeType: standard strokes
            (1002, StyleUInt32, 1),                                      // EdgeColorMode: all same
            (1004, StyleBool, 0),                                        // ExtendLines: false
            (1005, StyleUInt32, 4),                                      // LineExtension: 4 px
            (1006, StyleBool, 1),                                        // DrawSilhouettes (Profiles): true
            (1007, StyleUInt32, 2),                                      // SilhouetteWidth: 2 px
            (1008, StyleBool, 0),                                        // DrawDepthQue: false
            (1009, StyleUInt32, 3),                                      // DepthQueWidth: 3 px
            (1010, StyleBool, 0),                                        // DrawLineEnds (Endpoints): false
            (1011, StyleUInt32, 4),                                      // LineEndWidth: 4 px
            (1012, StyleBool, 0),                                        // JitterEdges: false
            (1014, StyleUInt32, PackAbgr(DefaultForegroundColor)),       // ForegroundColor: black
            (1015, StyleBool, 0),                                        // DrawBackEdges: false
            (1016, StyleBool, 1),                                        // Edge halo / stroke flag: true
            (2001, StyleUInt32, 2),                                      // RenderMode: ShadedWithTextures
            (2002, StyleUInt32, PackAbgr(DefaultFaceFrontColor)),        // FaceFrontColor: neutral light grey
            (2003, StyleUInt32, PackAbgr(DefaultFaceBackColor)),         // FaceBackColor: slate blue-grey
            (2004, StyleBool, 0),                                        // ModelTransparency (X-ray): false
            (2005, StyleBool, 1),                                        // MaterialTransparency: true
            (2006, StyleUInt32, 0),                                      // TransparencySort: faster (0)
            (2007, StyleBool, 1),                                        // Texture: true
            (2008, StyleFloat64, 0.5),                                   // X-ray transparency factor: 0.5
            (4000, StyleUInt32, PackAbgr(DefaultBackgroundColor)),       // BackgroundColor: white
            (4001, StyleUInt32, PackAbgr(DefaultSkyColor)),              // SkyColor
            (4002, StyleBool, 0),                                        // DrawHorizon (Sky): false
            (4003, StyleUInt32, PackAbgr(DefaultGroundColor)),           // GroundColor
            (4004, StyleBool, 0),                                        // DrawGround: false
            (4005, StyleUInt32, 50),                                     // GroundTransparency: 50
            (4006, StyleBool, 1),                                        // DrawUnderground: true
            (4007, StyleUInt32, PackAbgr(DefaultHorizonColor)),          // HorizonColor: transparent white
            (5000, StyleBool, 0),                                        // DisplayWatermarks: false
            (5001, null, 0),                                             // Watermarks list: empty (count = 0)
            (7000, StyleUInt32, PackAbgr(DefaultHighlightColor)),        // HighlightColor
            (7001, StyleUInt32, PackAbgr(DefaultLockedColor)),           // LockedColor
            (7002, StyleUInt32, PackAbgr(DefaultConstructionColor)),     // ConstructionColor
            (7003, StyleUInt32, PackAbgr(DefaultSectionActiveColor)),   // SectionActiveColor
            (7004, StyleUInt32, PackAbgr(DefaultSectionInactiveColor)), // SectionInactiveColor
            (7005, StyleUInt32, PackAbgr(DefaultSectionCutColor)),      // SectionDefaultCutColor
            (7008, StyleBool, 1),                                        // DisplaySketchAxes: true
            (7010, StyleBool, 0),                                        // DrawHidden: false
            (7011, StyleBool, 0),                                        // DisplayColorByLayer: false
            (7012, StyleBool, 0),                                        // HideConstructionGeometry: false
            (7013, StyleUInt32, 3),                                      // SectionDisplayMode: planes (1) | cuts (2)
            (7014, StyleUInt32, 3),                                      // SectionCutWidth: 3 px
            (7015, StyleBool, 0),                                        // SectionCutFilled: false
            (7016, StyleUInt32, PackAbgr(DefaultSectionFillColor)),     // SectionDefaultFillColor
            (7017, StyleBool, 0),                                        // DrawHiddenGeometry: false
            (7018, StyleBool, 0),                                        // DrawHiddenObjects: false
            (8000, StyleBool, 1),                                        // Match Photo background image: true
            (8001, StyleFloat64, 1.0),                                   // Match Photo background opacity: 1.0
            (8002, StyleBool, 0),                                        // Match Photo foreground photo: false
            (8003, StyleFloat64, 0.5),                                   // Match Photo foreground opacity: 0.5
            (8100, StyleBool, 0),                                        // AmbientOcclusion: false
            (8102, StyleFloat32, 10.0),                                  // AmbientOcclusionDistance: 10.0
            (8103, StyleFloat32, 0.0),                                   // AmbientOcclusionIntensity: 0.0
        };

        private sealed class BlankArchiveBuilder
        {
            private readonly ClassicDefaults _d;
            internal readonly List<byte> Buf = new List<byte>(6144);
            internal int NextSlot = 1;
            internal readonly Dictionary<string, int> ClassSlot = new Dictionary<string, int>();

            internal BlankArchiveBuilder(ClassicDefaults defaults)
            {
                _d = defaults;
            }

            private void U8(byte value) => Buf.Add(value);

            private void U16(ushort value)
            {
                Buf.Add((byte)(value & 0xFF));
                Buf.Add((byte)((value >> 8) & 0xFF));
            }

            private void U32(uint value)
            {
                Buf.Add((byte)(value & 0xFF));
                Buf.Add((byte)((value >> 8) & 0xFF));
                Buf.Add((byte)((value >> 16) & 0xFF));
                Buf.Add((byte)((value >> 24) & 0xFF));
            }

            private void I32(int value) => U32(unchecked((uint)value));

            private void U64(ulong value)
            {
                for (int i = 0; i < 8; i++)
                {
                    Buf.Add((byte)((value >> (8 * i)) & 0xFF));
                }
            }

            private void F32(float value)
            {
                byte[] bytes = BitConverter.GetBytes(value);
                if (!BitConverter.IsLittleEndian)
                {
                    Array.Reverse(bytes);
                }
                Buf.AddRange(bytes);
            }

            private void F64(double value) => AppendF64(Buf, value);

            private void Rgba(byte r, byte g, byte b, byte a = 255)
            {
                Buf.Add(r);
                Buf.Add(g);
                Buf.Add(b);
                Buf.Add(a);
            }

            private void Rgba((byte R, byte G, byte B, byte A) c) => Rgba(c.R, c.G, c.B, c.A);

            private void Uuid(string canonicalGuid) => Buf.AddRange(UuidToBytesLe(canonicalGuid));

            private void Str(string text) => Buf.AddRange(EncodeUtf16Str(text));

            private void Zeros(int count)
            {
                for (int i = 0; i < count; i++)
                {
                    Buf.Add(0);
                }
            }

            private int AllocSlot()
            {
                int slot = NextSlot;
                NextSlot += 1;
                return slot;
            }

            private void NullRef() => U16(0);

            private void Backref(int slot) => U16((ushort)slot);

            private int NewObject(string className, ushort schema)
            {
                if (!ClassSlot.TryGetValue(className, out int cslot))
                {
                    U16(0xFFFF);
                    U16(schema);
                    byte[] ascii = Encoding.ASCII.GetBytes(className);
                    U16((ushort)ascii.Length);
                    Buf.AddRange(ascii);
                    ClassSlot[className] = AllocSlot();
                    return AllocSlot();
                }
                U16((ushort)(0x8000 | cslot));
                return AllocSlot();
            }

            private void EncodePid(long pid)
            {
                byte mask = 0;
                var payload = new List<byte>(8);
                for (int bit = 0; bit < 8; bit++)
                {
                    byte byteVal = (byte)((pid >> (8 * bit)) & 0xFF);
                    if (byteVal != 0)
                    {
                        mask |= (byte)(1 << bit);
                        payload.Add(byteVal);
                    }
                }
                U8(mask);
                Buf.AddRange(payload);
            }

            private void EntityPreamble(long pid = 0)
            {
                NullRef();
                EncodePid(pid);
            }

            private int WriteAttrBool(string key, bool value)
            {
                Str(key);
                U8(AttrBool);
                int valOffset = Buf.Count;
                U8(value ? (byte)1 : (byte)0);
                return valOffset;
            }

            private int WriteAttrInt32(string key, int value)
            {
                Str(key);
                U8(AttrInt32);
                int valOffset = Buf.Count;
                I32(value);
                return valOffset;
            }

            private int WriteAttrDouble(string key, double value)
            {
                Str(key);
                U8(AttrDouble);
                int valOffset = Buf.Count;
                F64(value);
                return valOffset;
            }

            // ── document sections ────────────────────────────────────────────

            internal int WriteFileHeader()
            {
                Str(FileMagicText);
                Str(VersionStringV17);
                int modelGuidOffset = Buf.Count;
                Uuid(_d.ModelGuid);
                Str(string.Empty); // saved file path string (empty in a fresh document)
                U32(_d.SaveTimestamp);
                return modelGuidOffset;
            }

            internal void WriteVersionMap()
            {
                NewObject("CVersionMap", 0);
                foreach (var (clsName, schemaVer) in VersionMapV17)
                {
                    Str(clsName);
                    U32(schemaVer);
                }
                Str(VersionMapSentinel);
            }

            internal (int PidCounterOffset, int NoScaleMaskOffset) WriteModelPreamble()
            {
                U32(0); // model header word 0
                U32(1); // model header format flag (1 in v17+)
                U32(Utf16LeCodepage);
                U32(0); // preview thumbnail status (0 = none)
                int pidCounterOffset = Buf.Count;
                U64(InitialNextPersistentId);
                NullRef(); // null model preview CDib pointer
                U32(1); // post-thumbnail model flag
                Zeros(7); // reserved pre-behavior model header bytes (all 0)
                int noScaleMaskOffset = Buf.Count;
                U32(_d.NoScaleMask);
                Str(_d.ModelDescription);
                U32(3); // options-manager format version
                return (pidCounterOffset, noScaleMaskOffset);
            }

            internal Dictionary<string, int> WriteOptionsProviders()
            {
                U32(4); // four named SUOptionsProvider tables follow

                // 1. NamedOptions (empty)
                Str("NamedOptions");
                Str(string.Empty);

                // 2. PageOptions
                Str("PageOptions");
                WriteAttrBool("ShowTransition", _d.ShowTransition);
                WriteAttrDouble("TransitionTime", _d.TransitionTime);
                Str(string.Empty);

                // 3. SlideshowOptions
                Str("SlideshowOptions");
                WriteAttrBool("LoopSlideshow", _d.LoopSlideshow);
                WriteAttrDouble("SlideTime", _d.SlideTime);
                Str(string.Empty);

                // 4. UnitsOptions
                Str("UnitsOptions");
                var unitOffsets = new Dictionary<string, int>
                {
                    ["LengthPrecision"] = WriteAttrInt32("LengthPrecision", _d.LengthPrecision),
                    ["LengthFormat"] = WriteAttrInt32("LengthFormat", _d.LengthFormat),
                    ["LengthUnit"] = WriteAttrInt32("LengthUnit", _d.LengthUnit),
                };
                WriteAttrBool("LengthSnapEnabled", _d.LengthSnapEnabled);
                WriteAttrDouble("LengthSnapLength", _d.LengthSnapLength);
                WriteAttrInt32("AnglePrecision", _d.AnglePrecision);
                WriteAttrBool("AngleSnapEnabled", _d.AngleSnapEnabled);
                WriteAttrDouble("SnapAngle", _d.SnapAngle);
                WriteAttrBool("SuppressUnitsDisplay", _d.SuppressUnitsDisplay);
                WriteAttrBool("ForceInchDisplay", _d.ForceInchDisplay);
                unitOffsets["AreaUnit"] = WriteAttrInt32("AreaUnit", _d.AreaUnit);
                unitOffsets["VolumeUnit"] = WriteAttrInt32("VolumeUnit", _d.VolumeUnit);
                WriteAttrInt32("AreaPrecision", _d.AreaPrecision);
                WriteAttrInt32("VolumePrecision", _d.VolumePrecision);
                Str(string.Empty);
                return unitOffsets;
            }

            internal void WriteModelProperties()
            {
                // CAttributeContainer holding one CAttributeNamed("ModelProperties")
                NewObject("CAttributeContainer", 0);
                EntityPreamble(0);

                NewObject("CAttributeNamed", 1);
                EntityPreamble(0);
                U32(0); // CAttribute flags
                Str("ModelProperties");
                WriteAttrBool("IsClassified", false);
                WriteAttrBool("IsDynamic", false);
                WriteAttrBool("IsLive", false);
                Str(string.Empty); // end of CAttributeNamed entries

                NullRef(); // end of CAttributeContainer children
                Zeros(6);  // three null u16 fields before model CCamera
            }

            internal (int BodyOffset, int BodyLen) WriteModelCamera()
            {
                NewObject("CCamera", 5);
                int bodyOffset = Buf.Count;
                byte[] body = PackCameraBody(
                    eye: _d.CameraEye,
                    target: _d.CameraTarget,
                    up: _d.CameraUp,
                    clipNear: _d.CameraClipNear,
                    clipFar: _d.CameraClipFar,
                    perspective: _d.CameraPerspective,
                    fov: _d.CameraFov,
                    orthoHeight: _d.CameraOrthoHeight,
                    windowParams: _d.CameraWindowParams,
                    aspectRatio: _d.CameraAspectRatio,
                    fovIsHeight: _d.CameraFovIsHeight,
                    cameraFlag: _d.CameraFlag,
                    description: _d.CameraDescription,
                    imageWidth: _d.CameraImageWidth,
                    is2d: _d.CameraIs2d,
                    scale2d: _d.CameraScale2d,
                    center2d: _d.CameraCenter2d);
                Buf.AddRange(body);
                return (bodyOffset, body.Length);
            }

            internal (int Offset, int Len, (int Id, int Offset, bool IsBool)[] Fields) WriteRenderingOptions()
            {
                EntityPreamble(0); // CRenderingOptions CEntity preamble
                int roStart = Buf.Count;
                var fields = new List<(int Id, int Offset, bool IsBool)>(41);
                var overrides = _d.WorkingStyleItems;

                byte StyleU8(byte defaultVal, int? styleItem = null)
                {
                    if (styleItem.HasValue && overrides.TryGetValue(styleItem.Value, out double ov))
                    {
                        return ov != 0.0 ? (byte)1 : (byte)0;
                    }
                    return defaultVal;
                }

                uint StyleU32Val(uint defaultVal, int? styleItem = null)
                {
                    if (styleItem.HasValue && overrides.TryGetValue(styleItem.Value, out double ov))
                    {
                        return unchecked((uint)(long)ov);
                    }
                    return defaultVal;
                }

                double StyleF64Val(double defaultVal, int styleItem) =>
                    overrides.TryGetValue(styleItem, out double ov) ? ov : defaultVal;

                void RoU8(byte val, int? styleItem = null)
                {
                    if (styleItem.HasValue)
                    {
                        fields.Add((styleItem.Value, Buf.Count, true));
                    }
                    U8(StyleU8(val, styleItem));
                }

                void RoU32(uint val, int? styleItem = null)
                {
                    if (styleItem.HasValue)
                    {
                        fields.Add((styleItem.Value, Buf.Count, false));
                    }
                    U32(StyleU32Val(val, styleItem));
                }

                void RoRgba((byte R, byte G, byte B, byte A) rgba, int? styleItem = null)
                {
                    if (styleItem.HasValue)
                    {
                        fields.Add((styleItem.Value, Buf.Count, false));
                        if (overrides.TryGetValue(styleItem.Value, out double ov))
                        {
                            Rgba(UnpackAbgr(ov));
                            return;
                        }
                    }
                    Rgba(rgba);
                }

                RoU32(2, 2001);                               // RenderMode: ShadedWithTextures
                RoU8(0, 2004);                                // ModelTransparency (X-ray)
                RoU8(1, 2005);                                // MaterialTransparency
                RoU8(0, 1012);                                // JitterEdges
                RoU32(1, 1000);                               // EdgeDisplayMode: show edges
                RoRgba(DefaultBackgroundColor, 4000);         // BackgroundColor
                RoRgba(DefaultForegroundColor, 1014);         // ForegroundColor
                RoRgba(DefaultHighlightColor, 7000);          // HighlightColor
                RoRgba(DefaultConstructionColor, 7002);       // ConstructionColor
                RoU8(0);                                      // DisplayShadows
                RoU8(0);                                      // DisplayInstanceAxes
                RoU8(0, 7011);                                // DisplayColorByLayer (Color by Tag)
                RoU8(1, 2007);                                // Texture
                RoU32(1, 1002);                               // EdgeColorMode: all same
                RoU8(0, 1004);                                // ExtendLines
                RoU32(4, 1005);                               // LineExtension: 4 px
                RoU8(1, 1006);                                // DrawSilhouettes (Profiles)
                RoU32(2, 1007);                               // SilhouetteWidth: 2 px
                RoU8(0, 1008);                                // DrawDepthQue
                RoU32(3, 1009);                               // DepthQueWidth: 3 px
                RoU8(0, 1010);                                // DrawLineEnds (Endpoints)
                RoU32(4, 1011);                               // LineEndWidth: 4 px
                RoU8(0);                                      // DrawProfilesOnly
                RoU8(0, 7010);                                // DrawHidden
                U32(0);                                       // reserved rendering-options word (0)
                RoRgba(DefaultFaceFrontColor, 2002);          // FaceFrontColor
                RoRgba(DefaultFaceBackColor, 2003);           // FaceBackColor
                F64(0.70);                                    // InactiveFade
                F64(0.50);                                    // InstanceFade
                RoU8(0);                                      // InactiveHidden
                RoU8(0);                                      // InstanceHidden
                RoU8(0);                                      // DisplayFog
                RoRgba(DefaultBackgroundColor);               // FogColor
                RoU8(1);                                      // FogUseBkColor
                F64(-1.0);                                    // FogStartDist (-1 = automatic)
                F64(-1.0);                                    // FogEndDist (-1 = automatic)
                U32(1);                                       // fog / stroke mode constant (1)
                RoU32(0, 1001);                               // EdgeType: standard strokes
                RoU8(1, 7008);                                // DisplaySketchAxes
                RoU8(1);                                      // DisplayText
                RoU8(1);                                      // DisplayDims
                RoU8(0, 7012);                                // HideConstructionGeometry
                RoRgba(DefaultSkyColor, 4001);                // SkyColor
                RoRgba(DefaultHorizonColor, 4007);            // HorizonColor
                RoRgba(DefaultGroundColor, 4003);             // GroundColor
                RoU8(0, 4002);                                // DrawHorizon
                RoU8(0, 4004);                                // DrawGround
                RoU8(1, 4006);                                // DrawUnderground
                RoU32(50, 4005);                              // GroundTransparency: 50
                RoRgba(DefaultSectionActiveColor, 7003);      // SectionActiveColor
                RoRgba(DefaultSectionInactiveColor, 7004);    // SectionInactiveColor
                RoRgba(DefaultSectionCutColor, 7005);         // SectionDefaultCutColor
                RoU32(3, 7014);                               // SectionCutWidth: 3 px
                U32(StyleU32Val(3, 7013));                    // SectionDisplayMode: planes (1) | cuts (2)
                RoU32(0, 2006);                               // TransparencySort: faster (0)
                U8(StyleU8(1, 1016));                         // edge halo flag (style item 1016)
                F64(DefaultCreaseAngleRad);                   // 15 deg in radians (crease / halo angle)
                RoU8(1);                                      // ShowViewName: true
                RoRgba(DefaultLockedColor, 7001);             // LockedColor
                RoU8(0, 5000);                                // DisplayWatermarks: false
                F64(StyleF64Val(0.5, 2008));                  // transparency factor (style item 2008)
                RoU8(0, 1015);                                // DrawBackEdges
                U8(StyleU8(1, 8000));                         // Match Photo background image (item 8000)
                F64(StyleF64Val(1.0, 8001));                  // Match Photo background opacity (item 8001)
                U8(StyleU8(0, 8002));                         // Match Photo foreground photo (item 8002)
                F64(StyleF64Val(0.5, 8003));                  // Match Photo foreground opacity (item 8003)

                int roLen = Buf.Count - roStart;
                fields.Sort((a, b) => a.Id.CompareTo(b.Id));
                return (roStart, roLen, fields.ToArray());
            }

            internal (int MaterialCountPos, int MaterialInsertPos, int MaterialBaseSlot) WriteComponentAndMaterialManager()
            {
                U32(0); // post-rendering-options word 0
                U32(1); // post-rendering-options word 1
                EntityPreamble(0); // CSketchUpModel CEntity preamble (null model attributes)
                Zeros(3); // CComponent base header pad (offsets 0..2)
                U8(1); // CComponent base flag 0
                U8(1); // CComponent base flag 1
                EntityPreamble(0); // CMaterialManager CEntity preamble
                Zeros(5); // CMaterialManager header pad
                int materialCountPos = Buf.Count;
                U32(0); // material_count = 0
                int materialInsertPos = Buf.Count;
                int materialBaseSlot = NextSlot;
                return (materialCountPos, materialInsertPos, materialBaseSlot);
            }

            internal (
                int LayerCountPos,
                int OrigLayerCount,
                int LayerInsertPos,
                int LayerWriterBaseSlot,
                int ActiveLayerRefPos,
                Dictionary<string, int> MiddleClassSlot) WriteLayerManager()
            {
                NullRef(); // active material ref (null = default unpainted)
                EntityPreamble(0); // CLayerManager CEntity preamble
                int layerCountPos = Buf.Count;
                const int origLayerCount = 1;
                U32(origLayerCount);

                // Default untagged layer "Layer0" (schema 3, layer pid=4, material pid=5)
                int layer0Slot = NewObject("CLayer", 3);
                var middleClassSlot = new Dictionary<string, int> { ["CLayer"] = ClassSlot["CLayer"] };
                EntityPreamble(Layer0Pid);
                Str("Layer0");
                U8(_d.Layer0Hidden ? (byte)1 : (byte)0);
                U16(0); // layer flags = 0
                EncodePid(Layer0MaterialPid);
                Str("Layer_Layer0");
                U16(0x0100); // embedded layer-colour material flag (256)
                Rgba(_d.Layer0Color);
                Str(string.Empty); // empty texture path
                U32(0); // colorize mode = 0
                U32(0); // colorize flags = 0
                F64(0.5); // default layer material alpha/transparency
                U8(0); // use_opacity = False
                U32(0); // layer trailer word = 0

                int layerInsertPos = Buf.Count;
                int layerWriterBaseSlot = NextSlot;
                int activeLayerRefPos = Buf.Count;
                Backref(layer0Slot); // active layer back-ref -> Layer0
                return (
                    layerCountPos,
                    origLayerCount,
                    layerInsertPos,
                    layerWriterBaseSlot,
                    activeLayerRefPos,
                    middleClassSlot);
            }

            internal (
                int DefCountPos,
                int OrigDefCount,
                int RootCountPos,
                int OrigRootCount,
                int TailPos,
                int ScaffoldNextSlot) WriteDefinitionAndRootLists()
            {
                int defCountPos = Buf.Count;
                const int origDefCount = 0;
                U32(origDefCount);

                int rootCountPos = Buf.Count;
                const int origRootCount = 0;
                U32(origRootCount);

                int tailPos = Buf.Count;
                int scaffoldNextSlot = NextSlot;
                return (defCountPos, origDefCount, rootCountPos, origRootCount, tailPos, scaffoldNextSlot);
            }

            internal (int ShadowTailRel, int ShadowLen, int PageListTailRel) WriteShadowInfo(int tailPos)
            {
                U32(0); // root CRelationship list count = 0
                U16(0); // root component closing word = 0
                EntityPreamble(0); // CShadowInfo CEntity preamble

                int shadowStart = Buf.Count;
                U32(_d.ShadowTime);
                U8(_d.DaylightSavings ? (byte)1 : (byte)0);
                Str(_d.City);
                Str(_d.Country);
                F64(_d.Longitude);
                F64(_d.Latitude);
                F64(_d.TzOffset);
                F64(_d.NorthAngle);
                F64(_d.NorthDirX);
                F64(_d.NorthDirY);
                U8(_d.DisplayNorth ? (byte)1 : (byte)0);
                U8(_d.DisplayOnAllFaces ? (byte)1 : (byte)0);
                U8(_d.DisplayOnGroundPlane ? (byte)1 : (byte)0);
                U8(_d.EdgesCastShadows ? (byte)1 : (byte)0);
                U32(_d.ShadowLight);
                U32(_d.ShadowDark);
                int shadowLen = Buf.Count - shadowStart;

                int pageListTailRel = Buf.Count - tailPos;
                U8(_d.UseSunForAllShading ? (byte)1 : (byte)0);
                return (shadowStart - tailPos, shadowLen, pageListTailRel);
            }

            internal void WritePageList()
            {
                EntityPreamble(0); // CPageList CEntity preamble
                U32(0); // page_count = 0
                NullRef(); // selected_page_ref = null
            }

            internal void WriteModelAxes()
            {
                Zeros(3); // page-list closing bytes (0)
                EntityPreamble(0); // CSketchCS CEntity preamble
                U8(1); // axis flag 0
                U8(1); // axis flag 1
                Zeros(5); // axis header pad
                F64(0.0); // origin.x
                F64(0.0); // origin.y
                F64(0.0); // origin.z
                F64(1.0); // x_axis.x
                F64(0.0); // x_axis.y
                F64(0.0); // x_axis.z
                F64(0.0); // y_axis.x
                F64(1.0); // y_axis.y
                F64(0.0); // y_axis.z
                F64(0.0); // z_axis.x
                F64(0.0); // z_axis.y
                F64(1.0); // z_axis.z
                Zeros(68); // empty post-axes model tables before CDimensionStyle
            }

            private int WriteSkFont(
                string faceName,
                uint pointSize,
                long pid,
                ushort flags = 0,
                bool useWorldSize = false,
                double worldSize = 1.0)
            {
                int slot = NewObject("CSkFont", 1);
                EntityPreamble(pid);
                Str(faceName);
                U16(flags);
                U32(pointSize);
                U8(useWorldSize ? (byte)1 : (byte)0);
                F64(worldSize);
                return slot;
            }

            internal int WriteDimensionStyle()
            {
                EntityPreamble(0); // CDimensionStyle CEntity preamble
                int dimFontSlot = WriteSkFont(
                    _d.DimFontName,
                    _d.DimFontPointSize,
                    DimStyleFontPid,
                    _d.DimFontFlags,
                    _d.DimFontUseWorldSize,
                    _d.DimFontWorldSize);
                U8(0); // has_3d = False
                U8(1); // dimension text visibility / placement flag
                U32(4); // extension_line_offset = 4
                U32(8); // extension_line_overshoot = 8
                U32(1); // line_weight = 1
                U32(3); // arrow_type = 3 (closed arrow)
                U32(8); // arrow_size = 8
                U8(0); // highlight_non_associative = False
                Rgba(DefaultLockedColor);
                U8(1); // show_radial_prefix = True
                U8(0); // hide_out_of_plane = False
                F64(0.5); // hide_out_of_plane_value = 0.5
                U8(0); // hide_small = False
                F64(8.0); // hide_small_value = 8.0
                Rgba(48, 48, 48, 255); // dimension colour = dark charcoal
                U8(0); // use_text_color = False
                Zeros(3); // text alignment / flags = 0
                U8(1); // show_units = True
                Zeros(3); // dimension-style trailer pad
                return dimFontSlot;
            }

            internal int[] WriteTextStyleAndFontManager(int tailPos, int dimFontSlot)
            {
                var fontRefs = new List<int>(4);
                EntityPreamble(0); // CTextStyle CEntity preamble

                // Inline CSkFont for leader/screen text: its short class-ref (0x8000|11) shifts when slots grow.
                fontRefs.Add(Buf.Count - tailPos);
                int textFontSlot = WriteSkFont(
                    _d.TextFontName,
                    _d.TextFontPointSize,
                    TextStyleFontPid,
                    _d.TextFontFlags,
                    _d.TextFontUseWorldSize,
                    _d.TextFontWorldSize);
                U32(2); // leader_type = 2 (pushpin)
                U32(1); // display_leader = 1
                U8(0); // text-style flag = 0
                U32(3); // arrow_type = 3 (closed arrow)
                U8(1); // leader visibility flag = 1
                Rgba(32, 32, 32, 255); // text colour = dark charcoal
                Rgba(32, 32, 32, 255); // leader colour = dark charcoal
                fontRefs.Add(Buf.Count - tailPos);
                Backref(textFontSlot);

                // CFontManager: [preamble][count = 2][dim_font ref][text_font ref][closing u16 = 0]
                EntityPreamble(0);
                U32(2);
                fontRefs.Add(Buf.Count - tailPos);
                Backref(dimFontSlot);
                fontRefs.Add(Buf.Count - tailPos);
                Backref(textFontSlot);
                U16(0);
                return fontRefs.ToArray();
            }

            private int WriteStyleProperties(
                (uint KeyId, uint? Kind, double Value)[] properties,
                Dictionary<int, double> overrides)
            {
                U32((uint)properties.Length);
                int itemsStart = Buf.Count;
                foreach (var (keyId, kind, defaultVal) in properties)
                {
                    U32(keyId);
                    if (!kind.HasValue)
                    {
                        U32(0);
                        continue;
                    }
                    double value = overrides.TryGetValue((int)keyId, out double ov) ? ov : defaultVal;
                    U32(1);
                    U32(kind.Value);
                    if (kind.Value == StyleBool)
                    {
                        U8(value != 0.0 ? (byte)1 : (byte)0);
                    }
                    else if (kind.Value == StyleUInt32)
                    {
                        U32(unchecked((uint)(long)value));
                    }
                    else if (kind.Value == StyleFloat32)
                    {
                        F32((float)value);
                    }
                    else if (kind.Value == StyleFloat64)
                    {
                        F64(value);
                    }
                    else
                    {
                        throw new InvalidOperationException($"unsupported style property kind {kind.Value}");
                    }
                }
                return itemsStart;
            }

            private (int Slot, int GuidOffset, int ItemsOffset) WriteSkpStyle(
                string name,
                string description,
                string guid,
                long pid,
                Dictionary<int, double> overrides)
            {
                int slot = NewObject("CSkpStyle", 2);
                EntityPreamble(pid);
                int guidOffset = Buf.Count;
                Uuid(guid);
                Str(string.Empty); // source .style path
                U32(3); // style format version = 3
                Str(name);
                Str(description);
                int itemsOffset = WriteStyleProperties(DefaultStyleProperties, overrides);
                return (slot, guidOffset, itemsOffset);
            }

            internal (
                int StyleObjectTailRel,
                (int SelectedRef, int WorkingRef) StyleTailRefs,
                int SavedGuidTailRel,
                int WorkingGuidTailRel,
                int SavedItemsTailRel,
                int WorkingItemsTailRel,
                int StyleItemCount) WriteStyleManager(int tailPos)
            {
                EntityPreamble(0); // CSkpStyleManager CEntity preamble
                U32(1); // saved style count = 1

                int styleObjectTailRel = Buf.Count - tailPos;
                var (savedSlot, savedGuidOff, savedItemsOff) = WriteSkpStyle(
                    _d.SavedStyleName,
                    _d.SavedStyleDescription,
                    _d.SavedStyleGuid,
                    SavedStylePid,
                    _d.SavedStyleItems);

                int selectedRefTailRel = Buf.Count - tailPos;
                Backref(savedSlot); // selected saved style back-ref

                int workingRefTailRel = Buf.Count - tailPos;
                var (_, workingGuidOff, workingItemsOff) = WriteSkpStyle(
                    _d.WorkingStyleName,
                    _d.WorkingStyleDescription,
                    _d.WorkingStyleGuid,
                    0,
                    _d.WorkingStyleItems);

                U8(_d.ActiveStyleChanged ? (byte)1 : (byte)0);
                return (
                    styleObjectTailRel,
                    (selectedRefTailRel, workingRefTailRel),
                    savedGuidOff - tailPos,
                    workingGuidOff - tailPos,
                    savedItemsOff - tailPos,
                    workingItemsOff - tailPos,
                    DefaultStyleProperties.Length);
            }

            internal void WriteWatermarkManagerAndTrailer()
            {
                bool displayWm = _d.WorkingStyleItems.TryGetValue(5000, out double wm) && wm != 0.0;
                EntityPreamble(0); // CWatermarkManager CEntity preamble
                U32(0); // watermark_count = 0
                U32(0); // watermark flags / selection = 0
                U8(displayWm ? (byte)1 : (byte)0);
                U32(0); // closing model trailer = 0
            }
        }

        internal static BlankDocument BuildBlankV17(ClassicDefaults? defaults = null)
        {
            var d = defaults ?? new ClassicDefaults();
            var b = new BlankArchiveBuilder(d);
            int modelGuidOffset = b.WriteFileHeader();
            b.WriteVersionMap();
            var (pidCounterOffset, noScaleMaskOffset) = b.WriteModelPreamble();
            var unitOptionOffsets = b.WriteOptionsProviders();
            b.WriteModelProperties();
            var (cameraBodyOffset, cameraBodyLen) = b.WriteModelCamera();
            var (roOffset, roLen, roFields) = b.WriteRenderingOptions();
            var (matCountPos, matInsertPos, matBaseSlot) = b.WriteComponentAndMaterialManager();
            var (
                layerCountPos,
                origLayerCount,
                layerInsertPos,
                layerWriterBaseSlot,
                activeLayerRefPos,
                scaffoldClassSlot) = b.WriteLayerManager();
            var (
                defCountPos,
                origDefCount,
                rootCountPos,
                origRootCount,
                tailPos,
                scaffoldNextSlot) = b.WriteDefinitionAndRootLists();
            var (shadowTailRel, shadowLen, pageListTailRel) = b.WriteShadowInfo(tailPos);
            b.WritePageList();
            b.WriteModelAxes();
            int dimFontSlot = b.WriteDimensionStyle();
            int[] fontTailRefs = b.WriteTextStyleAndFontManager(tailPos, dimFontSlot);
            var (
                styleObjectTailRel,
                styleTailRefs,
                savedGuidTailRel,
                workingGuidTailRel,
                savedItemsTailRel,
                workingItemsTailRel,
                styleItemCount) = b.WriteStyleManager(tailPos);
            b.WriteWatermarkManagerAndTrailer();

            int[] tailRefPositions = fontTailRefs
                .Concat(new[] { styleTailRefs.SelectedRef, styleTailRefs.WorkingRef })
                .ToArray();

            return new BlankDocument(
                data: b.Buf.ToArray(),
                modelGuidOffset: modelGuidOffset,
                pidCounterOffset: pidCounterOffset,
                nextPid: InitialNextPersistentId,
                noScaleMaskOffset: noScaleMaskOffset,
                unitOptionOffsets: unitOptionOffsets,
                attrContainerSlot: b.ClassSlot["CAttributeContainer"],
                attributeNamedSlot: b.ClassSlot["CAttributeNamed"],
                ccameraSlot: b.ClassSlot["CCamera"],
                cameraBodyOffset: cameraBodyOffset,
                cameraBodyLen: cameraBodyLen,
                renderingOptionsOffset: roOffset,
                renderingOptionsLen: roLen,
                renderingOptionFields: roFields,
                materialCountPos: matCountPos,
                materialInsertPos: matInsertPos,
                materialBaseSlot: matBaseSlot,
                layerCountPos: layerCountPos,
                origLayerCount: origLayerCount,
                layerInsertPos: layerInsertPos,
                layerWriterBaseSlot: layerWriterBaseSlot,
                activeLayerRefPos: activeLayerRefPos,
                defCountPos: defCountPos,
                origDefCount: origDefCount,
                rootCountPos: rootCountPos,
                origRootCount: origRootCount,
                tailPos: tailPos,
                scaffoldNextSlot: scaffoldNextSlot,
                scaffoldClassSlot: scaffoldClassSlot,
                shadowInfoTailRel: shadowTailRel,
                shadowInfoLen: shadowLen,
                pageListTailRel: pageListTailRel,
                fontTailRefs: fontTailRefs,
                styleObjectTailRel: styleObjectTailRel,
                styleTailRefs: styleTailRefs,
                tailRefPositions: tailRefPositions,
                savedStyleGuidTailRel: savedGuidTailRel,
                workingStyleGuidTailRel: workingGuidTailRel,
                savedStyleItemsTailRel: savedItemsTailRel,
                workingStyleItemsTailRel: workingItemsTailRel,
                styleItemCount: styleItemCount,
                dimFontName: d.DimFontName,
                dimFontFlags: d.DimFontFlags,
                dimFontPointSize: d.DimFontPointSize,
                dimFontUseWorldSize: d.DimFontUseWorldSize,
                dimFontWorldSize: d.DimFontWorldSize);
        }

        // ── classic defaults extraction for OpenExisting() ───────────────────

        private static bool IsFinite(double v) => !double.IsNaN(v) && !double.IsInfinity(v);

        private static ushort ReadU16Le(byte[] data, int pos) =>
            (ushort)(data[pos] | (data[pos + 1] << 8));

        private static uint ReadU32Le(byte[] data, int pos) =>
            (uint)data[pos]
            | ((uint)data[pos + 1] << 8)
            | ((uint)data[pos + 2] << 16)
            | ((uint)data[pos + 3] << 24);

        private static int ReadI32Le(byte[] data, int pos) => unchecked((int)ReadU32Le(data, pos));

        private static float ReadF32Le(byte[] data, int pos)
        {
            if (BitConverter.IsLittleEndian)
            {
                return BitConverter.ToSingle(data, pos);
            }
            byte[] tmp = { data[pos + 3], data[pos + 2], data[pos + 1], data[pos] };
            return BitConverter.ToSingle(tmp, 0);
        }

        private static double ReadF64Le(byte[] data, int pos)
        {
            long bits = 0;
            for (int i = 0; i < 8; i++)
            {
                bits |= (long)data[pos + i] << (8 * i);
            }
            return BitConverter.Int64BitsToDouble(bits);
        }

        private static int FindSubarray(byte[] haystack, byte[] needle, int start = 0, int end = -1)
        {
            if (end < 0 || end > haystack.Length) end = haystack.Length;
            if (needle.Length == 0 || end - start < needle.Length) return -1;
            int limit = end - needle.Length;
            for (int i = Math.Max(start, 0); i <= limit; i++)
            {
                bool ok = true;
                for (int j = 0; j < needle.Length; j++)
                {
                    if (haystack[i + j] != needle[j])
                    {
                        ok = false;
                        break;
                    }
                }
                if (ok) return i;
            }
            return -1;
        }

        private static int FindClassDecl(byte[] raw, string className, ushort minSchema, ushort maxSchema)
        {
            int nameLen = className.Length;
            int limit = raw.Length - (6 + nameLen);
            for (int i = 0; i <= limit; i++)
            {
                if (raw[i] != 0xFF || raw[i + 1] != 0xFF) continue;
                ushort schema = ReadU16Le(raw, i + 2);
                if (schema < minSchema || schema > maxSchema) continue;
                ushort nlen = ReadU16Le(raw, i + 4);
                if (nlen != nameLen) continue;
                bool match = true;
                for (int k = 0; k < nameLen; k++)
                {
                    if (raw[i + 6 + k] != (byte)className[k])
                    {
                        match = false;
                        break;
                    }
                }
                if (match) return i;
            }
            return -1;
        }

        private static (string Text, int End)? ReadUtf16At(byte[] data, int pos)
        {
            if (pos + 4 > data.Length
                || data[pos] != 0xFF
                || data[pos + 1] != 0xFE
                || data[pos + 2] != 0xFF)
            {
                return null;
            }
            uint count = data[pos + 3];
            int p = pos + 4;
            if (count == 0xFF)
            {
                if (p + 2 > data.Length) return null;
                count = ReadU16Le(data, p);
                p += 2;
                if (count == 0xFFFF)
                {
                    if (p + 4 > data.Length) return null;
                    count = ReadU32Le(data, p);
                    p += 4;
                }
            }
            if (count > 16384u) return null;
            int byteLen = (int)(2 * count);
            int end = p + byteLen;
            if (end > data.Length) return null;
            string text = Encoding.Unicode.GetString(data, p, byteLen);
            return (text, end);
        }

        private static int? SkipPidAt(byte[] data, int pos, bool hasPid)
        {
            if (!hasPid) return pos;
            if (pos >= data.Length) return null;
            byte mask = data[pos];
            int p = pos + 1;
            while (mask != 0)
            {
                p += mask & 1;
                mask >>= 1;
            }
            return p <= data.Length ? p : (int?)null;
        }

        private static (string FaceName, ushort Flags, uint PointSize, bool UseWorldSize, double WorldSize, int End)?
            ParseSkFontBodyAt(byte[] data, int pos, bool hasPid)
        {
            if (pos + 2 > data.Length || ReadU16Le(data, pos) != 0) return null;
            int? p0 = SkipPidAt(data, pos + 2, hasPid);
            if (!p0.HasValue) return null;
            var faceRes = ReadUtf16At(data, p0.Value);
            if (!faceRes.HasValue) return null;
            string faceName = faceRes.Value.Text;
            int p = faceRes.Value.End;
            if (faceName.Length < 1 || faceName.Length > 128) return null;
            for (int i = 0; i < faceName.Length; i++)
            {
                if (faceName[i] < 32) return null;
            }
            if (p + 15 > data.Length) return null;
            ushort flags = ReadU16Le(data, p);
            uint pointSize = ReadU32Le(data, p + 2);
            byte useWorldU8 = data[p + 6];
            double worldSize = ReadF64Le(data, p + 7);
            if (flags > 15 || pointSize < 1 || pointSize > 512 || useWorldU8 > 1) return null;
            if (!IsFinite(worldSize) || worldSize <= 0.0 || worldSize > 1e6) return null;
            return (faceName, flags, pointSize, useWorldU8 != 0, worldSize, p + 15);
        }

        internal static ClassicDefaults ExtractClassicDefaults(byte[] raw, SkpModel? model = null)
        {
            var defaults = new ClassicDefaults();

            var s0 = ReadUtf16At(raw, 0);
            if (!s0.HasValue || s0.Value.Text != FileMagicText) return defaults;
            var s1 = ReadUtf16At(raw, s0.Value.End);
            if (!s1.HasValue) return defaults;
            string verStr = s1.Value.Text;
            int p = s1.Value.End;
            var mVer = Regex.Match(verStr, @"^\{(\d+)\.");
            int ver = mVer.Success ? int.Parse(mVer.Groups[1].Value) : 0;
            bool hasPid = ver >= 17;

            // 1. Header GUID & timestamp.
            byte[] vmapDecl =
            {
                0xFF, 0xFF, 0x00, 0x00, 0x0B, 0x00,
                (byte)'C', (byte)'V', (byte)'e', (byte)'r', (byte)'s', (byte)'i', (byte)'o', (byte)'n', (byte)'M', (byte)'a', (byte)'p',
            };
            if (p + 20 <= raw.Length)
            {
                var sNote = ReadUtf16At(raw, p + 16);
                if (sNote.HasValue && sNote.Value.End + 4 + vmapDecl.Length <= raw.Length)
                {
                    int afterTs = sNote.Value.End + 4;
                    if (FindSubarray(raw, vmapDecl, afterTs, afterTs + vmapDecl.Length) == afterTs)
                    {
                        defaults.ModelGuid = BytesLeToUuid(raw, p);
                        defaults.HasModelGuid = true;
                        defaults.SaveTimestamp = ReadU32Le(raw, sNote.Value.End);
                    }
                }
            }

            // 2. Model CCamera.
            int camDecl = FindClassDecl(raw, "CCamera", 1, 5);
            int prefixEnd = camDecl >= 0 ? camDecl : Math.Min(raw.Length, 65536);
            if (camDecl >= 0)
            {
                ushort camSchema = ReadU16Le(raw, camDecl + 2);
                int cp = camDecl + 6 + 7;
                if (cp + 139 <= raw.Length)
                {
                    double ex = ReadF64Le(raw, cp);
                    double ey = ReadF64Le(raw, cp + 8);
                    double ez = ReadF64Le(raw, cp + 16);
                    double tx = ReadF64Le(raw, cp + 24);
                    double ty = ReadF64Le(raw, cp + 32);
                    double tz = ReadF64Le(raw, cp + 40);
                    double ux = ReadF64Le(raw, cp + 48);
                    double uy = ReadF64Le(raw, cp + 56);
                    double uz = ReadF64Le(raw, cp + 64);
                    double cnear = ReadF64Le(raw, cp + 72);
                    double cfar = ReadF64Le(raw, cp + 80);
                    byte persp = raw[cp + 88];
                    double fov = ReadF64Le(raw, cp + 89);
                    double orthoH = ReadF64Le(raw, cp + 97);
                    double wx = ReadF64Le(raw, cp + 105);
                    double wy = ReadF64Le(raw, cp + 113);
                    double wz = ReadF64Le(raw, cp + 121);
                    double aspect = ReadF64Le(raw, cp + 129);
                    byte fovH = raw[cp + 137];
                    byte cflag = raw[cp + 138];
                    var descRes = ReadUtf16At(raw, cp + 139);
                    bool floatsOk = new[]
                    {
                        ex, ey, ez, tx, ty, tz, ux, uy, uz, cnear, cfar, fov, orthoH, wx, wy, wz, aspect,
                    }.All(IsFinite);
                    if (descRes.HasValue && floatsOk && fov > 0.0 && orthoH >= 0.0)
                    {
                        defaults.CameraEye = (ex, ey, ez);
                        defaults.CameraTarget = (tx, ty, tz);
                        defaults.CameraUp = (ux, uy, uz);
                        defaults.CameraClipNear = cnear;
                        defaults.CameraClipFar = cfar;
                        defaults.CameraPerspective = persp != 0;
                        defaults.CameraFov = fov;
                        defaults.CameraOrthoHeight = orthoH;
                        defaults.CameraWindowParams = (wx, wy, wz);
                        defaults.CameraAspectRatio = aspect;
                        defaults.CameraFovIsHeight = fovH != 0;
                        defaults.CameraFlag = cflag;
                        defaults.CameraDescription = descRes.Value.Text;
                        int cp2 = descRes.Value.End;
                        if (camSchema >= 3 && cp2 + 33 <= raw.Length)
                        {
                            double iw = ReadF64Le(raw, cp2);
                            byte is2d = raw[cp2 + 8];
                            double s2d = ReadF64Le(raw, cp2 + 9);
                            double cx2d = ReadF64Le(raw, cp2 + 17);
                            double cy2d = ReadF64Le(raw, cp2 + 25);
                            if (IsFinite(iw) && IsFinite(s2d) && IsFinite(cx2d) && IsFinite(cy2d))
                            {
                                defaults.CameraImageWidth = iw;
                                defaults.CameraIs2d = is2d != 0;
                                defaults.CameraScale2d = s2d;
                                defaults.CameraCenter2d = (cx2d, cy2d);
                            }
                        }
                    }
                }
            }

            // 3. OptionsProviders in prefix before CCamera.
            Dictionary<string, double> ReadProvider(string pname)
            {
                byte[] marker = EncodeUtf16Str(pname);
                int idx = FindSubarray(raw, marker, 0, prefixEnd);
                var entries = new Dictionary<string, double>();
                if (idx < 0) return entries;
                int op = idx + marker.Length;
                while (op < prefixEnd)
                {
                    var kr = ReadUtf16At(raw, op);
                    if (!kr.HasValue) return new Dictionary<string, double>();
                    string key = kr.Value.Text;
                    op = kr.Value.End;
                    if (key.Length == 0) return entries;
                    if (op >= prefixEnd) return new Dictionary<string, double>();
                    byte tag = raw[op];
                    op += 1;
                    if (tag == AttrBool && op + 1 <= prefixEnd)
                    {
                        entries[key] = raw[op] != 0 ? 1.0 : 0.0;
                        op += 1;
                    }
                    else if (tag == AttrInt32 && op + 4 <= prefixEnd)
                    {
                        entries[key] = ReadI32Le(raw, op);
                        op += 4;
                    }
                    else if (tag == AttrDouble && op + 8 <= prefixEnd)
                    {
                        entries[key] = ReadF64Le(raw, op);
                        op += 8;
                    }
                    else
                    {
                        return new Dictionary<string, double>();
                    }
                }
                return new Dictionary<string, double>();
            }

            var pageOpts = ReadProvider("PageOptions");
            if (pageOpts.TryGetValue("ShowTransition", out double st)) defaults.ShowTransition = st != 0.0;
            if (pageOpts.TryGetValue("TransitionTime", out double tt)) defaults.TransitionTime = tt;

            var slideOpts = ReadProvider("SlideshowOptions");
            if (slideOpts.TryGetValue("LoopSlideshow", out double ls)) defaults.LoopSlideshow = ls != 0.0;
            if (slideOpts.TryGetValue("SlideTime", out double slt)) defaults.SlideTime = slt;

            var unitOpts = ReadProvider("UnitsOptions");
            if (unitOpts.TryGetValue("LengthPrecision", out double lp)) defaults.LengthPrecision = (int)lp;
            if (unitOpts.TryGetValue("LengthFormat", out double lf)) defaults.LengthFormat = (int)lf;
            if (unitOpts.TryGetValue("LengthUnit", out double lu)) defaults.LengthUnit = (int)lu;
            if (unitOpts.TryGetValue("LengthSnapEnabled", out double lse)) defaults.LengthSnapEnabled = lse != 0.0;
            if (unitOpts.TryGetValue("LengthSnapLength", out double lsl)) defaults.LengthSnapLength = lsl;
            if (unitOpts.TryGetValue("AnglePrecision", out double ap)) defaults.AnglePrecision = (int)ap;
            if (unitOpts.TryGetValue("AngleSnapEnabled", out double ase)) defaults.AngleSnapEnabled = ase != 0.0;
            if (unitOpts.TryGetValue("SnapAngle", out double sa)) defaults.SnapAngle = sa;
            if (unitOpts.TryGetValue("SuppressUnitsDisplay", out double sud)) defaults.SuppressUnitsDisplay = sud != 0.0;
            if (unitOpts.TryGetValue("ForceInchDisplay", out double fid)) defaults.ForceInchDisplay = fid != 0.0;
            if (unitOpts.TryGetValue("AreaUnit", out double au)) defaults.AreaUnit = (int)au;
            if (unitOpts.TryGetValue("VolumeUnit", out double vu)) defaults.VolumeUnit = (int)vu;
            if (unitOpts.TryGetValue("AreaPrecision", out double arp)) defaults.AreaPrecision = (int)arp;
            if (unitOpts.TryGetValue("VolumePrecision", out double vop)) defaults.VolumePrecision = (int)vop;

            // 4. Parsed model properties (Layer0).
            if (model != null)
            {
                foreach (var lay in model.Layers)
                {
                    if (lay.Name == "Layer0")
                    {
                        defaults.Layer0Color = (
                            (byte)(lay.ColorR & 0xFF),
                            (byte)(lay.ColorG & 0xFF),
                            (byte)(lay.ColorB & 0xFF),
                            255);
                        defaults.Layer0Hidden = lay.Hidden;
                        break;
                    }
                }
            }

            // 5. CSkpStyle saved + working styles.
            int styleDecl = FindClassDecl(raw, "CSkpStyle", 1, 2);
            if (styleDecl >= 0)
            {
                ushort styleSchema = ReadU16Le(raw, styleDecl + 2);
                int styleDeclEnd = styleDecl + 6 + 9;

                (string? Guid, string Name, string Desc, Dictionary<int, double> Items, int End)?
                    ParseStyleBody(int sp0)
                {
                    int sp = sp0;
                    if (sp + 2 > raw.Length || ReadU16Le(raw, sp) != 0) return null;
                    int? sp2 = SkipPidAt(raw, sp + 2, hasPid);
                    if (!sp2.HasValue) return null;
                    sp = sp2.Value;
                    string? sguid = null;
                    if (styleSchema >= 2 || ver >= 6)
                    {
                        if (sp + 16 > raw.Length) return null;
                        sguid = BytesLeToUuid(raw, sp);
                        sp += 16;
                    }
                    var rPath = ReadUtf16At(raw, sp);
                    if (!rPath.HasValue || rPath.Value.End + 4 > raw.Length) return null;
                    sp = rPath.Value.End;
                    uint fmtVer = ReadU32Le(raw, sp);
                    if (fmtVer > 10) return null;
                    sp += 4;
                    var rName = ReadUtf16At(raw, sp);
                    if (!rName.HasValue) return null;
                    var rDesc = ReadUtf16At(raw, rName.Value.End);
                    if (!rDesc.HasValue || rDesc.Value.End + 4 > raw.Length) return null;
                    sp = rDesc.Value.End;
                    uint nprops = ReadU32Le(raw, sp);
                    if (nprops > 256) return null;
                    sp += 4;
                    var items = new Dictionary<int, double>();
                    for (uint k = 0; k < nprops; k++)
                    {
                        if (sp + 8 > raw.Length) return null;
                        uint propId = ReadU32Le(raw, sp);
                        uint valid = ReadU32Le(raw, sp + 4);
                        sp += 8;
                        if (valid == 0) continue;
                        if (sp + 4 > raw.Length) return null;
                        uint kind = ReadU32Le(raw, sp);
                        sp += 4;
                        if (kind == StyleBool && sp + 1 <= raw.Length)
                        {
                            items[(int)propId] = raw[sp] != 0 ? 1.0 : 0.0;
                            sp += 1;
                        }
                        else if (kind == StyleUInt32 && sp + 4 <= raw.Length)
                        {
                            items[(int)propId] = ReadU32Le(raw, sp);
                            sp += 4;
                        }
                        else if (kind == StyleFloat32 && sp + 4 <= raw.Length)
                        {
                            items[(int)propId] = ReadF32Le(raw, sp);
                            sp += 4;
                        }
                        else if (kind == StyleFloat64 && sp + 8 <= raw.Length)
                        {
                            items[(int)propId] = ReadF64Le(raw, sp);
                            sp += 8;
                        }
                        else
                        {
                            return null;
                        }
                    }
                    return (sguid, rName.Value.Text, rDesc.Value.Text, items, sp);
                }

                var parsedStyles = new List<(string? Guid, string Name, string Desc, Dictionary<int, double> Items, int End)>();
                var firstSt = ParseStyleBody(styleDeclEnd);
                if (firstSt.HasValue)
                {
                    parsedStyles.Add(firstSt.Value);
                    byte[] verMarker = { 0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF };
                    int scanPos = firstSt.Value.End;
                    while (scanPos + 20 < raw.Length)
                    {
                        int idx3 = FindSubarray(raw, verMarker, scanPos);
                        if (idx3 < 0) break;
                        bool foundNext = false;
                        int startCand = Math.Max(firstSt.Value.End, idx3 - 96);
                        for (int candSp = startCand; candSp < idx3 - 18; candSp++)
                        {
                            var stNext = ParseStyleBody(candSp);
                            if (stNext.HasValue && stNext.Value.End > idx3)
                            {
                                parsedStyles.Add(stNext.Value);
                                scanPos = stNext.Value.End;
                                foundNext = true;
                                break;
                            }
                        }
                        if (!foundNext) scanPos = idx3 + 4;
                    }
                }

                if (parsedStyles.Count > 0)
                {
                    var saved = parsedStyles[0];
                    var working = parsedStyles[parsedStyles.Count - 1];
                    if (!string.IsNullOrEmpty(saved.Guid)) defaults.SavedStyleGuid = saved.Guid!;
                    defaults.SavedStyleName = saved.Name;
                    defaults.SavedStyleDescription = saved.Desc;
                    defaults.SavedStyleItems = new Dictionary<int, double>(saved.Items);

                    if (!string.IsNullOrEmpty(working.Guid))
                    {
                        defaults.WorkingStyleGuid = working.Guid!;
                    }
                    else if (!string.IsNullOrEmpty(saved.Guid))
                    {
                        defaults.WorkingStyleGuid = saved.Guid!;
                    }
                    defaults.WorkingStyleName = working.Name;
                    defaults.WorkingStyleDescription = working.Desc;
                    defaults.WorkingStyleItems = new Dictionary<int, double>(working.Items);
                    if (working.End < raw.Length && raw[working.End] <= 1)
                    {
                        defaults.ActiveStyleChanged = raw[working.End] != 0;
                    }
                }
            }

            if (model != null)
            {
                if (model.FaceFrontColor.HasValue)
                {
                    var fc = model.FaceFrontColor.Value;
                    double v = PackAbgr((byte)fc.R, (byte)fc.G, (byte)fc.B, 255);
                    defaults.WorkingStyleItems[2002] = v;
                    if (!defaults.SavedStyleItems.ContainsKey(2002)) defaults.SavedStyleItems[2002] = v;
                }
                if (model.FaceBackColor.HasValue)
                {
                    var bc = model.FaceBackColor.Value;
                    double v = PackAbgr((byte)bc.R, (byte)bc.G, (byte)bc.B, 255);
                    defaults.WorkingStyleItems[2003] = v;
                    if (!defaults.SavedStyleItems.ContainsKey(2003)) defaults.SavedStyleItems[2003] = v;
                }
                double cbtVal = model.ColorByTag ? 1.0 : 0.0;
                defaults.WorkingStyleItems[7011] = cbtVal;
                if (!defaults.SavedStyleItems.ContainsKey(7011)) defaults.SavedStyleItems[7011] = cbtVal;
            }

            // 6. Model CShadowInfo.
            int pos = prefixEnd;
            while (true)
            {
                int idx = FindSubarray(raw, Utf16StringMarker, pos);
                if (idx < 5 || idx + 70 > raw.Length) break;
                byte dst = raw[idx - 1];
                if (dst <= 1)
                {
                    var rcity = ReadUtf16At(raw, idx);
                    if (rcity.HasValue && rcity.Value.Text.Length <= 128)
                    {
                        var rcountry = ReadUtf16At(raw, rcity.Value.End);
                        if (rcountry.HasValue && rcountry.Value.Text.Length <= 128 && rcountry.Value.End + 63 <= raw.Length)
                        {
                            int ep = rcountry.Value.End;
                            double lon = ReadF64Le(raw, ep);
                            double lat = ReadF64Le(raw, ep + 8);
                            double tz = ReadF64Le(raw, ep + 16);
                            double na = ReadF64Le(raw, ep + 24);
                            double nx = ReadF64Le(raw, ep + 32);
                            double ny = ReadF64Le(raw, ep + 40);
                            byte f0 = raw[ep + 48];
                            byte f1 = raw[ep + 49];
                            byte f2 = raw[ep + 50];
                            byte f3 = raw[ep + 51];
                            uint light = ReadU32Le(raw, ep + 52);
                            uint dark = ReadU32Le(raw, ep + 56);
                            byte useSun = raw[ep + 60];
                            ushort nextU16 = ReadU16Le(raw, ep + 61);
                            double nlen = Math.Sqrt(nx * nx + ny * ny);
                            if (IsFinite(lon) && IsFinite(lat) && IsFinite(tz) && IsFinite(na) && IsFinite(nx) && IsFinite(ny)
                                && lon >= -180.5 && lon <= 180.5
                                && lat >= -90.5 && lat <= 90.5
                                && tz >= -24.5 && tz <= 24.5
                                && nlen >= 0.99 && nlen <= 1.01
                                && f0 <= 1 && f1 <= 1 && f2 <= 1 && f3 <= 1 && useSun <= 1
                                && light <= 100 && dark <= 100
                                && nextU16 == 0)
                            {
                                defaults.ShadowTime = ReadU32Le(raw, idx - 5);
                                defaults.DaylightSavings = dst != 0;
                                defaults.City = rcity.Value.Text;
                                defaults.Country = rcountry.Value.Text;
                                defaults.Longitude = lon;
                                defaults.Latitude = lat;
                                defaults.TzOffset = tz;
                                defaults.NorthAngle = na;
                                defaults.NorthDirX = nx;
                                defaults.NorthDirY = ny;
                                defaults.DisplayNorth = f0 != 0;
                                defaults.DisplayOnAllFaces = f1 != 0;
                                defaults.DisplayOnGroundPlane = f2 != 0;
                                defaults.EdgesCastShadows = f3 != 0;
                                defaults.ShadowLight = light;
                                defaults.ShadowDark = dark;
                                defaults.UseSunForAllShading = useSun != 0;
                                break;
                            }
                        }
                    }
                }
                pos = idx + 3;
            }

            // 7. CDimensionStyle & CTextStyle CSkFont records in the tail before CSkpStyleManager.
            int fontSearchEnd = styleDecl >= 0 ? styleDecl : raw.Length;
            int fontSearchStart = Math.Max(prefixEnd, fontSearchEnd - 1024);
            var foundFonts = new List<(string Name, ushort Flags, uint PointSize, bool UseWorld, double WorldSize)>();
            int fpos = fontSearchStart;
            while (fpos + 20 <= fontSearchEnd)
            {
                int fIdx = FindSubarray(raw, Utf16StringMarker, fpos, fontSearchEnd);
                if (fIdx < 2) break;
                (string FaceName, ushort Flags, uint PointSize, bool UseWorldSize, double WorldSize, int End)? parsedFont = null;
                int maxBack = hasPid ? 10 : 2;
                for (int back = 2; back <= maxBack; back++)
                {
                    int cand = fIdx - back;
                    if (cand < fontSearchStart) continue;
                    var pf = ParseSkFontBodyAt(raw, cand, hasPid);
                    if (pf.HasValue && pf.Value.End > fIdx)
                    {
                        parsedFont = pf;
                        break;
                    }
                }
                if (parsedFont.HasValue)
                {
                    var pf = parsedFont.Value;
                    foundFonts.Add((pf.FaceName, pf.Flags, pf.PointSize, pf.UseWorldSize, pf.WorldSize));
                    fpos = pf.End;
                }
                else
                {
                    fpos = fIdx + 3;
                }
            }

            if (foundFonts.Count >= 2)
            {
                var df = foundFonts[foundFonts.Count - 2];
                var tf = foundFonts[foundFonts.Count - 1];
                defaults.DimFontName = df.Name;
                defaults.DimFontFlags = df.Flags;
                defaults.DimFontPointSize = df.PointSize;
                defaults.DimFontUseWorldSize = df.UseWorld;
                defaults.DimFontWorldSize = df.WorldSize;
                defaults.TextFontName = tf.Name;
                defaults.TextFontFlags = tf.Flags;
                defaults.TextFontPointSize = tf.PointSize;
                defaults.TextFontUseWorldSize = tf.UseWorld;
                defaults.TextFontWorldSize = tf.WorldSize;
            }
            else if (foundFonts.Count == 1)
            {
                var df = foundFonts[0];
                defaults.DimFontName = df.Name;
                defaults.DimFontFlags = df.Flags;
                defaults.DimFontPointSize = df.PointSize;
                defaults.DimFontUseWorldSize = df.UseWorld;
                defaults.DimFontWorldSize = df.WorldSize;
                defaults.TextFontName = df.Name;
                defaults.TextFontFlags = df.Flags;
                defaults.TextFontPointSize = df.PointSize;
                defaults.TextFontUseWorldSize = df.UseWorld;
                defaults.TextFontWorldSize = df.WorldSize;
            }

            return defaults;
        }
    }
}
