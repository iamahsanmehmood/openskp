using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;
using OpenSkp.VffWriter;

namespace OpenSkp
{
    /// <summary>
    /// Complete, code-built empty 2021+ VFF <c>.skp</c> document produced by
    /// <see cref="BlankDocumentVffBuilder.BuildBlankVff"/>.
    /// </summary>
    public sealed class BlankDocumentVff
    {
        /// <summary>Full serialized VFF <c>.skp</c> file bytes (69-byte header + embedded ZIP).</summary>
        public byte[] Data { get; }
        /// <summary>Final 69-byte VFF header (including patched 32-bit integrity word).</summary>
        public byte[] Header { get; }
        /// <summary>Byte offset of the <c>"VFF"</c> trailer magic inside <see cref="Header"/>.</summary>
        public int HeaderVffOffset { get; }
        /// <summary>Byte offset of the 4-byte integrity word inside <see cref="Header"/>.</summary>
        public int IntegrityWordOffset { get; }
        /// <summary>Byte offset where the embedded ZIP archive starts inside <see cref="Data"/>.</summary>
        public int ZipOffset { get; }
        /// <summary>File header version string (e.g. <c>"{25.0.571}"</c>).</summary>
        public string VersionString { get; }
        /// <summary>VFF model revision number stored in the header and <c>meta/meta.dat</c>.</summary>
        public int ModelRevision { get; }
        /// <summary>Initial next persistent entity ID (<c>17</c> after built-in IDs <c>1..16</c>).</summary>
        public int InitialNextId { get; }
        /// <summary>Name of the default layer/tag (<c>"Layer0"</c>).</summary>
        public string DefaultLayerName { get; }
        /// <summary>Persistent entity ID of <c>Layer0</c>.</summary>
        public int DefaultLayerId { get; }
        /// <summary>Persistent entity ID of <c>Layer0</c>'s colour-by-tag material.</summary>
        public int DefaultLayerMaterialId { get; }
        /// <summary>Archive folder name for <c>Layer0</c>'s material (<c>"Layer_Layer0"</c>).</summary>
        public string DefaultLayerMaterialFolder { get; }
        /// <summary>Default RGB colour applied to newly added tags when no colour is specified.</summary>
        public (byte R, byte G, byte B) DefaultNewLayerRgb { get; }
        /// <summary>Name of the default annotation font (<c>"Verdana"</c>).</summary>
        public string DefaultFontName { get; }
        /// <summary>Persistent entity ID of the default annotation font.</summary>
        public int DefaultFontId { get; }
        /// <summary>Name of the default visual style (<c>"OpenSKP Default"</c>).</summary>
        public string DefaultStyleName { get; }
        /// <summary>Persistent entity ID of the saved default visual style.</summary>
        public int DefaultStyleId { get; }
        /// <summary>Archive folder name for the saved default visual style.</summary>
        public string SavedStyleFolder { get; }
        /// <summary>Archive folder name for the working copy of the default visual style.</summary>
        public string WorkingStyleFolder { get; }
        /// <summary>Ordered built-in line style <c>(Name, PersistentId)</c> pairs.</summary>
        public IReadOnlyList<(string Name, int Id)> LineStyleIds { get; }
        /// <summary>Default start camera eye position in inches.</summary>
        public (double X, double Y, double Z) DefaultCameraEye { get; }
        /// <summary>Default start camera target position in inches.</summary>
        public (double X, double Y, double Z) DefaultCameraTarget { get; }
        /// <summary>Default start camera up vector.</summary>
        public (double X, double Y, double Z) DefaultCameraUp { get; }
        /// <summary>Whether the default start camera uses perspective projection.</summary>
        public bool DefaultCameraPerspective { get; }
        /// <summary>Default start camera vertical field of view in degrees.</summary>
        public double DefaultCameraFov { get; }
        /// <summary>Default start camera orthographic view height in inches.</summary>
        public double DefaultCameraOrthoHeight { get; }
        /// <summary>Uncompressed <c>meta/meta.dat</c> bytes.</summary>
        public byte[] MetaDat { get; }
        /// <summary>Uncompressed <c>materials/Layer_Layer0/material.xml</c> bytes.</summary>
        public byte[] Layer0MaterialXml { get; }
        /// <summary>Uncompressed <c>styles/OpenSKP Default/style.xml</c> bytes.</summary>
        public byte[] StyleXml { get; }
        /// <summary>Uncompressed minimal 1x1 transparent PNG placeholder bytes.</summary>
        public byte[] ThumbnailPng { get; }
        /// <summary>Uncompressed <c>model.dat</c> bytes.</summary>
        public byte[] ModelDat { get; }
        /// <summary>Ordered ZIP entries packed into <see cref="Data"/>.</summary>
        public IReadOnlyList<VffZipEntry> Entries { get; }

        internal BlankDocumentVff(
            byte[] data,
            byte[] header,
            int headerVffOffset,
            int integrityWordOffset,
            int zipOffset,
            string versionString,
            int modelRevision,
            int initialNextId,
            string defaultLayerName,
            int defaultLayerId,
            int defaultLayerMaterialId,
            string defaultLayerMaterialFolder,
            (byte R, byte G, byte B) defaultNewLayerRgb,
            string defaultFontName,
            int defaultFontId,
            string defaultStyleName,
            int defaultStyleId,
            string savedStyleFolder,
            string workingStyleFolder,
            IReadOnlyList<(string Name, int Id)> lineStyleIds,
            (double X, double Y, double Z) defaultCameraEye,
            (double X, double Y, double Z) defaultCameraTarget,
            (double X, double Y, double Z) defaultCameraUp,
            bool defaultCameraPerspective,
            double defaultCameraFov,
            double defaultCameraOrthoHeight,
            byte[] metaDat,
            byte[] layer0MaterialXml,
            byte[] styleXml,
            byte[] thumbnailPng,
            byte[] modelDat,
            IReadOnlyList<VffZipEntry> entries)
        {
            Data = data;
            Header = header;
            HeaderVffOffset = headerVffOffset;
            IntegrityWordOffset = integrityWordOffset;
            ZipOffset = zipOffset;
            VersionString = versionString;
            ModelRevision = modelRevision;
            InitialNextId = initialNextId;
            DefaultLayerName = defaultLayerName;
            DefaultLayerId = defaultLayerId;
            DefaultLayerMaterialId = defaultLayerMaterialId;
            DefaultLayerMaterialFolder = defaultLayerMaterialFolder;
            DefaultNewLayerRgb = defaultNewLayerRgb;
            DefaultFontName = defaultFontName;
            DefaultFontId = defaultFontId;
            DefaultStyleName = defaultStyleName;
            DefaultStyleId = defaultStyleId;
            SavedStyleFolder = savedStyleFolder;
            WorkingStyleFolder = workingStyleFolder;
            LineStyleIds = lineStyleIds;
            DefaultCameraEye = defaultCameraEye;
            DefaultCameraTarget = defaultCameraTarget;
            DefaultCameraUp = defaultCameraUp;
            DefaultCameraPerspective = defaultCameraPerspective;
            DefaultCameraFov = defaultCameraFov;
            DefaultCameraOrthoHeight = defaultCameraOrthoHeight;
            MetaDat = metaDat;
            Layer0MaterialXml = layer0MaterialXml;
            StyleXml = styleXml;
            ThumbnailPng = thumbnailPng;
            ModelDat = modelDat;
            Entries = entries;
        }
    }

    /// <summary>
    /// Builds OpenSKP's empty SketchUp 2021+ VFF <c>.skp</c> document entirely in code.
    /// No <c>.skp</c> file, rendered SketchUp thumbnail, or opaque binary template blob
    /// is bundled or read at runtime.
    /// </summary>
    public static class BlankDocumentVffBuilder
    {
        // -- Wire constants --
        private static readonly byte[] Utf16StringMarker = { 0xFF, 0xFE, 0xFF };
        private static readonly byte[] VffTrailerMagic = { 0x56, 0x46, 0x46 };
        private const int VffTrailerPayloadBytes = 8;
        private const int VffContainerVersion = 1;

        private const string FileMagicText = "SketchUp Model";
        internal const string DefaultVffVersionString = "{25.0.571}";
        private const string DefaultAppVersion = "25.0.571";
        private const int DefaultReleaseYearCode = 24;
        private const int DefaultReleaseChannel = 0;
        internal const int DefaultVffModelRevision = 17;

        // Deterministic RFC 4122 UUIDv5 identifiers under NAMESPACE_OID in the blank
        // document (CreateVff replaces the file's model GUID with a fresh UUIDv4 on
        // every write unless modelGuid or guidSeed is supplied).
        internal const string DefaultVffModelGuid = "47a410a7-cea2-539e-8be9-a61d34f0bda9";
        private const string DefaultSavedPath = "";
        private const string DefaultClientApp = "";
        private const uint DefaultSaveTimestampUnix = 946684800u; // 2000-01-01T00:00:00Z
        private const ulong DefaultHistorySessionToken = 0x7D5A00A281FF1897UL;
        private const string DefaultUnitsName = "Inches";

        // Sequential persistent entity IDs for the 16 built-in entities (1..16 -> next = 17):
        //   1 = Layer0, 2 = Layer_Layer0, 3 = Verdana font, 4 = OpenSKP Default style,
        //   5..16 = 12 built-in CLineStyle records.
        internal const string DefaultVffLayerName = "Layer0";
        internal const int DefaultVffLayerPid = 1;
        internal const int DefaultVffLayerMaterialPid = 2;
        internal static readonly (byte R, byte G, byte B) DefaultVffLayer0ColorRgb = (120, 120, 120);
        internal static readonly (byte R, byte G, byte B) DefaultVffNewLayerColorRgb = (120, 120, 120);

        internal const string DefaultVffFontName = "Verdana";
        internal const int DefaultVffFontPid = 3;
        private const uint DefaultFontPointSize = 10u;
        private const double DefaultFontWorldSize = 6.0;

        internal const string DefaultVffStyleName = "OpenSKP Default";
        private const string DefaultStyleDescription = "Plain white background with neutral front and back face shading.";
        internal const int DefaultVffStylePid = 4;
        private const string DefaultStyleGuid = "dbc39fea-8813-510b-84df-c2be5594bbc8";
        private const string DefaultWorkingStyleGuid = "8b2a89e7-d2fd-5716-9035-4446a1d5f99d";

        internal const int InitialVffNextPersistentId = 17;

        private const string ModelThumbnailEntry = "meta/model_thumbnail.png";
        private const string PreviewThumbnailEntry = "meta/preview_thumbnail.png";
        private const string MetaDatEntry = "meta/meta.dat";
        private const string ModelDatEntry = "model.dat";
        private const uint MetaImageFormatPng = 4u;

        // OpenSKP start camera rule (matching classic BlankDocument.cs):
        internal static readonly (double X, double Y, double Z) DefaultVffCameraEye = (90.0, -120.0, 80.0);
        internal static readonly (double X, double Y, double Z) DefaultVffCameraTarget = (0.0, 0.0, 0.0);
        internal static readonly (double X, double Y, double Z) DefaultVffCameraUp = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
        private const double DefaultCameraClipNear = 1.0;
        private const double DefaultCameraClipFar = 2000.0;
        internal const bool DefaultVffCameraPerspective = true;
        internal const double DefaultVffCameraFov = 35.0;
        internal const double DefaultVffCameraOrthoHeight = 150.0;
        private const double DefaultCameraAspectRatio = 0.0;
        private const bool DefaultCameraFovIsHeight = true;
        private const double DefaultCameraImageWidth = 0.0;
        private const bool DefaultCameraIs2D = false;
        private const double DefaultCameraScale2D = 1.0;
        private static readonly (double X, double Y) DefaultCameraCenter2D = (0.0, 0.0);

        // OpenSKP definition thumbnail camera rule (0x1585 > 0x251C > 0x251D > 0x34BC):
        internal static readonly (double X, double Y, double Z) DefaultVffThumbnailCameraEye = (9.0, -12.0, 8.0);
        internal static readonly (double X, double Y, double Z) DefaultVffThumbnailCameraTarget = (0.0, 0.0, 0.0);
        internal static readonly (double X, double Y, double Z) DefaultVffThumbnailCameraUp = (-24.0 / 85.0, 32.0 / 85.0, 15.0 / 17.0);
        internal const double DefaultVffThumbnailCameraFov = 35.0;
        internal const double DefaultVffThumbnailCameraOrthoHeight = 15.0;
        internal const double DefaultVffThumbnailCameraScale2D = 1.0;

        // Default unlocated shadow settings (2025 vernal equinox 14:00 UTC).
        private const uint DefaultShadowTimeUnix = 1742479200u;
        private const string DefaultCity = "";
        private const string DefaultCountry = "";
        private const double DefaultLongitude = 0.0;
        private const double DefaultLatitude = 0.0;
        private const double DefaultTzOffset = 0.0;
        private static readonly (double X, double Y, double Z) DefaultNorthVector = (0.0, 1.0, 0.0);
        private const uint DefaultShadowLight = 75u;
        private const uint DefaultShadowDark = 35u;

        // Plain OpenSKP style palette (RGBA).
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
        private static readonly (byte R, byte G, byte B, byte A) DefaultTextColor = (32, 32, 32, 255);
        private static readonly (byte R, byte G, byte B, byte A) DefaultDimColor = (48, 48, 48, 255);
        private const double DefaultCreaseAngleRad = 0.2617993877991494; // 15 deg = pi / 12 rad

        // -- TLV Tags (16-bit little-endian integers; file order = low byte first) --
        internal const int T_META = 0x0064;
        internal const int T_META_GUID = 0x0066;
        internal const int T_META_MODEL_THUMBNAIL = 0x0067;
        internal const int T_META_PREVIEW_THUMBNAIL = 0x0068;
        internal const int T_META_HAS_THUMBNAIL = 0x0069;
        internal const int T_META_MODEL_NAME = 0x006A;
        internal const int T_META_MODEL_DESC = 0x006B;
        internal const int T_META_AUTHOR = 0x006C;
        internal const int T_META_UNITS = 0x006D;
        internal const int T_META_SOURCE = 0x006E;
        internal const int T_META_SAVED_PATH = 0x006F;
        internal const int T_META_SHOW_UNITS = 0x0070;
        internal const int T_META_GEOREFERENCED = 0x0071;
        internal const int T_META_DYNAMIC_FLAG = 0x0072;
        internal const int T_META_CONTAINER_VER = 0x0073;
        internal const int T_META_MODEL_REVISION = 0x0074;
        internal const int T_META_APP_VERSION = 0x0075;
        internal const int T_META_RELEASE_YEAR = 0x0076;
        internal const int T_META_RELEASE_CHANNEL = 0x0077;
        internal const int T_META_HISTORY = 0x0078;
        internal const int T_META_CLASSIFIED = 0x0079;
        internal const int T_META_HISTORY_INNER = 0x00C8;
        internal const int T_META_HISTORY_ENTRY = 0x00C9;
        internal const int T_META_HISTORY_ITEM = 0x00CA;
        internal const int T_META_HISTORY_APP = 0x00CB;
        internal const int T_META_HISTORY_TIME = 0x00CC;
        internal const int T_META_HISTORY_TOKEN = 0x00CD;
        internal const int T_META_FILE_REF = 0x2328;
        internal const int T_META_FILE_FORMAT = 0x2329;
        internal const int T_META_FILE_PATH = 0x232A;

        internal const int T_DOC_ZERO_WORD = 0x0063;
        internal const int T_DOCUMENT = 0x01F4;
        internal const int T_NEXT_ID = 0x01F5;
        internal const int T_ENTITIES = 0x01F6;
        internal const int T_MATERIALS = 0x01F7;
        internal const int T_LAYERS = 0x01F8;
        internal const int T_DEFINITIONS = 0x01F9;
        internal const int T_CAMERA_MODEL = 0x01FA;
        internal const int T_RENDERING = 0x01FB;
        internal const int T_AXES = 0x01FC;
        internal const int T_FONTS = 0x01FD;
        internal const int T_TEXT_STYLE = 0x01FE;
        internal const int T_DIMENSION_STYLE = 0x01FF;
        internal const int T_OPTIONS_MODEL = 0x0200;
        internal const int T_PREVIEW_DIB = 0x0201;
        internal const int T_CLASSIFICATIONS = 0x0203;
        internal const int T_SHADOWS = 0x0204;
        internal const int T_WATERMARKS = 0x0205;
        internal const int T_STYLES = 0x0206;
        internal const int T_PAGES_MODEL = 0x0207;
        internal const int T_LINE_STYLES = 0x0208;
        internal const int T_MODEL_PROPS = 0x0209;
        internal const int T_META_PATH = 0x020A;
        internal const int T_MODEL_FLAG_BYTE = 0x020C;
        internal const int T_MODEL_FEATURE_MASK = 0x020D;
        internal const int T_MODEL_BEHAVIOUR = 0x020E;
        internal const int T_MODEL_TRAILER = 0x020F;
        internal const int T_OVERLAYS = 0x0210;

        internal const int T_NEXT_ID_WRAP = 0x03E8;
        internal const int T_NEXT_ID_VAL = 0x03E9;

        internal const int T_ENTITY_BASE = 0x05DC;
        internal const int T_ATTR_BLOCK = 0x05DD;
        internal const int T_ENTITY_ID = 0x05DE;
        internal const int T_DRAWING = 0x07D0;
        internal const int T_FLAGS = 0x07D3;

        internal const int T_DEFINITION_CONTAINER = 0x1388;
        internal const int T_RELATIONSHIPS = 0x139B;
        internal const int T_EMPTY = 0x139E;
        internal const int T_FLAGS_CONTAINER = 0x139F;
        internal const int T_DEFINITION_SECTION = 0x1770;
        internal const int T_DEFINITION_LIST = 0x1771;
        internal const int T_DEFINITION_BEHAVIOUR = 0x1B58;
        internal const int T_BEHAVIOUR_SNAP_TO = 0x1B59;
        internal const int T_BEHAVIOUR_NO_SCALE = 0x1B5A;
        internal const int T_BEHAVIOUR_CUTS_OPENING = 0x1B5B;
        internal const int T_BEHAVIOUR_IS_2D = 0x1B5C;
        internal const int T_DEFINITION_ALWAYS_FACE_CAMERA = 0x1B5D;
        internal const int T_DEFINITION_SHADOWS_FACE_SUN = 0x1B5E;

        internal const int T_SCHEMA_MGR = 0x2CEC;
        internal const int T_SCHEMA_LIST = 0x2CED;
        internal const int T_SCHEMA_FLAGS = 0x2CEE;

        internal const int T_MATERIAL_SECTION = 0x30D4;
        internal const int T_MATERIAL_LIST = 0x30D5;
        internal const int T_MATERIAL = 0x32C8;
        internal const int T_MATERIAL_OWNER = 0x32CA;
        internal const int T_MATERIAL_EMPTY = 0x32CB;
        internal const int T_MATERIAL_NAME = 0x32CC;

        internal const int T_LAYER_SECTION = 0x3A98;
        internal const int T_LAYER_LIST = 0x3A99;
        internal const int T_LAYER_ACTIVE = 0x3A9A;
        internal const int T_LAYER_FOLDERS = 0x3A9B;
        internal const int T_LAYER = 0x3C8C;
        internal const int T_LAYER_NAME = 0x3C8D;
        internal const int T_LAYER_HIDDEN = 0x3C8E;
        internal const int T_LAYER_MATERIAL = 0x3C8F;
        internal const int T_LAYER_TAIL = 0x3C90;
        internal const int T_LAYER_FOLDER_ROOT = 0x3E80;
        internal const int T_LAYER_FOLDER_NAME = 0x3E81;
        internal const int T_LAYER_FOLDER_VIS = 0x3E82;
        internal const int T_LAYER_FOLDER_SUBS = 0x3E83;
        internal const int T_LAYER_FOLDER_ITEMS = 0x3E84;
        internal const int T_LAYER_FOLDER_TAIL = 0x3E85;

        internal const int T_ATTR_EMPTY = 0x36B0;
        internal const int T_ATTR_LIST = 0x36B1;
        internal const int T_ATTR_SET = 0x36B2;
        internal const int T_ATTR_DICT = 0x36B3;
        internal const int T_ATTR_NAME = 0x36B4;
        internal const int T_ATTR_ENTRIES = 0x36B5;
        internal const int T_ATTR_KEY = 0x36B6;
        internal const int T_ATTR_TRAILER = 0x36B7;

        internal const int T_VALUE = 0x38A4;
        internal const int T_VALUE_INT = 0x38A7;
        internal const int T_VALUE_DOUBLE = 0x38A9;
        internal const int T_VALUE_BOOL = 0x38AA;
        internal const int T_VALUE_STRING = 0x38AD;

        internal const int T_OPTIONS_MGR = 0x61A8;
        internal const int T_OPTIONS_PROVIDERS = 0x61A9;
        internal const int T_OPTIONS_PROVIDER = 0x61AA;
        internal const int T_OPTIONS_PROV_NAME = 0x61AB;
        internal const int T_OPTIONS_PROV_ENTRIES = 0x61AC;
        internal const int T_OPTIONS_KEY = 0x61AD;

        internal const int T_CAMERA = 0x34BC;
        internal const int T_CAMERA_EYE = 0x34BD;
        internal const int T_CAMERA_TARGET = 0x34BE;
        internal const int T_CAMERA_UP = 0x34BF;
        internal const int T_CAMERA_CLIP_NEAR = 0x34C0;
        internal const int T_CAMERA_CLIP_FAR = 0x34C1;
        internal const int T_CAMERA_PERSPECTIVE = 0x34C2;
        internal const int T_CAMERA_HEIGHT = 0x34C3;
        internal const int T_CAMERA_FOV = 0x34C4;
        internal const int T_CAMERA_ASPECT_RATIO = 0x34C5;
        internal const int T_CAMERA_FOV_IS_HEIGHT = 0x34C6;
        internal const int T_CAMERA_WINDOW_FLAG = 0x34C7;
        internal const int T_CAMERA_DESCRIPTION = 0x34C8;
        internal const int T_CAMERA_IMAGE_WIDTH = 0x34C9;
        internal const int T_CAMERA_IS_2D = 0x34CA;
        internal const int T_CAMERA_SCALE_2D = 0x34CB;
        internal const int T_CAMERA_CENTER_2D_X = 0x34CC;
        internal const int T_CAMERA_CENTER_2D_Y = 0x34CD;
        internal const int T_CAMERA_TAIL_FLAG = 0x34CE;

        private const int T_RO_CONTAINER = 0x733C;
        private const int T_RO_RENDER_MODE = 0x733D;
        private const int T_RO_MODEL_TRANSPARENCY = 0x733E;
        private const int T_RO_MATERIAL_TRANSPARENCY = 0x733F;
        private const int T_RO_TEXTURE = 0x7340;
        private const int T_RO_EDGE_DISPLAY_MODE = 0x7341;
        private const int T_RO_EDGE_TYPE = 0x7342;
        private const int T_RO_DISPLAY_SKETCH_AXES = 0x7343;
        private const int T_RO_DISPLAY_TEXT = 0x7344;
        private const int T_RO_DISPLAY_DIMS = 0x7345;
        private const int T_RO_HIDE_CONSTRUCTION = 0x7346;
        private const int T_RO_DISPLAY_COLOR_BY_LAYER = 0x7347;
        private const int T_RO_EDGE_COLOR_MODE = 0x7348;
        private const int T_RO_DISPLAY_INSTANCE_AXES = 0x7349;
        private const int T_RO_JITTER_EDGES = 0x734B;
        private const int T_RO_EDGE_HALO_FLAG = 0x734C;
        private const int T_RO_EXTEND_LINES = 0x734D;
        private const int T_RO_LINE_EXTENSION = 0x734E;
        private const int T_RO_DRAW_SILHOUETTES = 0x734F;
        private const int T_RO_SILHOUETTE_WIDTH = 0x7350;
        private const int T_RO_DRAW_DEPTH_QUE = 0x7351;
        private const int T_RO_DEPTH_QUE_WIDTH = 0x7352;
        private const int T_RO_DRAW_LINE_ENDS = 0x7353;
        private const int T_RO_LINE_END_WIDTH = 0x7354;
        private const int T_RO_DRAW_PROFILES_ONLY = 0x7355;
        private const int T_RO_DRAW_BACK_EDGES = 0x7356;
        private const int T_RO_BACKGROUND_COLOR = 0x7357;
        private const int T_RO_FOREGROUND_COLOR = 0x7358;
        private const int T_RO_HIGHLIGHT_COLOR = 0x7359;
        private const int T_RO_LOCKED_COLOR = 0x735A;
        private const int T_RO_CONSTRUCTION_COLOR = 0x735B;
        private const int T_RO_FACE_FRONT_COLOR = 0x735C;
        private const int T_RO_FACE_BACK_COLOR = 0x735D;
        private const int T_RO_DISPLAY_WATERMARKS = 0x735E;
        private const int T_RO_DISPLAY_FOG = 0x735F;
        private const int T_RO_FOG_COLOR = 0x7360;
        private const int T_RO_FOG_USE_BK_COLOR = 0x7361;
        private const int T_RO_FOG_START_DIST = 0x7362;
        private const int T_RO_FOG_END_DIST = 0x7363;
        private const int T_RO_STROKE_MODE = 0x7364;
        private const int T_RO_SKY_COLOR = 0x7365;
        private const int T_RO_HORIZON_COLOR = 0x7366;
        private const int T_RO_GROUND_COLOR = 0x7367;
        private const int T_RO_DRAW_HORIZON = 0x7368;
        private const int T_RO_DRAW_GROUND = 0x7369;
        private const int T_RO_DRAW_UNDERGROUND = 0x736A;
        private const int T_RO_GROUND_TRANSPARENCY = 0x736B;
        private const int T_RO_INACTIVE_FADE = 0x736C;
        private const int T_RO_INSTANCE_FADE = 0x736D;
        private const int T_RO_INACTIVE_HIDDEN = 0x736E;
        private const int T_RO_INSTANCE_HIDDEN = 0x736F;
        private const int T_RO_SECTION_ACTIVE_COLOR = 0x7370;
        private const int T_RO_SECTION_INACTIVE_COLOR = 0x7371;
        private const int T_RO_SECTION_DEFAULT_CUT_COLOR = 0x7372;
        private const int T_RO_SECTION_DEFAULT_FILL_COLOR = 0x7373;
        private const int T_RO_SECTION_CUT_WIDTH = 0x7374;
        private const int T_RO_SECTION_DISPLAY_MODE = 0x7375;
        private const int T_RO_SECTION_CUT_FILLED = 0x7376;
        private const int T_RO_TRANSPARENCY_SORT = 0x7377;
        private const int T_RO_TRANSPARENCY_FACTOR = 0x7378;
        private const int T_RO_SECTION_CUT_DRAW_EDGES = 0x7379;
        private const int T_RO_CREASE_ANGLE_RAD = 0x737A;
        private const int T_RO_SHOW_VIEW_NAME = 0x737B;
        private const int T_RO_MATCH_PHOTO_BG_ENABLE = 0x737C;
        private const int T_RO_MATCH_PHOTO_BG_OPACITY = 0x737D;
        private const int T_RO_MATCH_PHOTO_FG_ENABLE = 0x737E;
        private const int T_RO_MATCH_PHOTO_FG_OPACITY = 0x737F;
        private const int T_RO_DRAW_HIDDEN_GEOMETRY = 0x7380;
        private const int T_RO_DRAW_HIDDEN_OBJECTS = 0x7381;
        private const int T_RO_AO_AUTO_DISTANCE = 0x7382;
        private const int T_RO_AMBIENT_OCCLUSION = 0x7383;
        private const int T_RO_AO_DISTANCE = 0x7385;
        private const int T_RO_AO_INTENSITY = 0x7386;

        private const int T_SHADOW_CONTAINER = 0x6590;
        private const int T_SHADOW_TIME = 0x6591;
        private const int T_SHADOW_DAYLIGHT_SAVINGS = 0x6592;
        private const int T_SHADOW_CITY = 0x6593;
        private const int T_SHADOW_COUNTRY = 0x6594;
        private const int T_SHADOW_LONGITUDE = 0x6595;
        private const int T_SHADOW_LATITUDE = 0x6596;
        private const int T_SHADOW_TZ_OFFSET = 0x6597;
        private const int T_SHADOW_NORTH_VEC = 0x6598;
        private const int T_SHADOW_DISPLAY_SHADOWS = 0x6599;
        private const int T_SHADOW_DISPLAY_NORTH = 0x659A;
        private const int T_SHADOW_ON_ALL_FACES = 0x659B;
        private const int T_SHADOW_ON_GROUND = 0x659C;
        private const int T_SHADOW_EDGES_CAST = 0x659D;
        private const int T_SHADOW_LIGHT = 0x659E;
        private const int T_SHADOW_DARK = 0x659F;
        private const int T_SHADOW_SUN_SHADING = 0x65A0;

        private const int T_AXES_CONTAINER = 0x4650;
        private const int T_AXES_ORIGIN = 0x4651;
        private const int T_AXES_X = 0x4652;
        private const int T_AXES_Y = 0x4653;
        private const int T_AXES_Z = 0x4654;

        private const int T_LINESTYLE_MGR = 0x4074;
        private const int T_LINESTYLE_LIST = 0x4075;
        private const int T_LINESTYLE = 0x4076;
        private const int T_LINESTYLE_NAME = 0x4077;
        private const int T_LINESTYLE_PATTERN = 0x4078;
        private const int T_LINESTYLE_WIDTH_SCALE = 0x4079;
        private const int T_LINESTYLE_LENGTH_SCALE = 0x407A;
        private const int T_LINESTYLE_TYPE = 0x407B;
        private const int T_LINESTYLE_USER_FLAG = 0x407C;

        private const int T_FONT_MGR = 0x4E20;
        private const int T_FONT_LIST = 0x4E21;
        private const int T_FONT = 0x5014;
        private const int T_FONT_NAME = 0x5015;
        private const int T_FONT_ITALIC = 0x5016;
        private const int T_FONT_BOLD = 0x5017;
        private const int T_FONT_POINT_SIZE = 0x5018;
        private const int T_FONT_USE_WORLD_SIZE = 0x5019;
        private const int T_FONT_WORLD_SIZE = 0x501A;

        private const int T_TEXT_STYLE_CONTAINER = 0x57E4;
        private const int T_TEXT_STYLE_FONT_A = 0x57E5;
        private const int T_TEXT_STYLE_FONT_B = 0x57E6;
        private const int T_TEXT_STYLE_ARROW = 0x57E7;
        private const int T_TEXT_STYLE_ALIGN = 0x57E8;
        private const int T_TEXT_STYLE_FLAG = 0x57E9;
        private const int T_TEXT_STYLE_LEADER_TYPE = 0x57EA;
        private const int T_TEXT_STYLE_DISPLAY_LEADER = 0x57EB;
        private const int T_TEXT_STYLE_COLOR = 0x57EC;
        private const int T_TEXT_STYLE_LEADER_COLOR = 0x57ED;

        private const int T_DIM_STYLE_CONTAINER = 0x5FB4;
        private const int T_DIM_STYLE_FONT = 0x5FB5;
        private const int T_DIM_STYLE_HAS_3D = 0x5FB6;
        private const int T_DIM_STYLE_SHOW_UNITS = 0x5FB7;
        private const int T_DIM_STYLE_EXT_OFFSET = 0x5FB8;
        private const int T_DIM_STYLE_EXT_OVERSHOOT = 0x5FB9;
        private const int T_DIM_STYLE_LINE_WEIGHT = 0x5FBA;
        private const int T_DIM_STYLE_ARROW_TYPE = 0x5FBB;
        private const int T_DIM_STYLE_ARROW_SIZE = 0x5FBC;
        private const int T_DIM_STYLE_HL_NONASSOC = 0x5FBD;
        private const int T_DIM_STYLE_HL_COLOR = 0x5FBE;
        private const int T_DIM_STYLE_RADIAL_PREFIX = 0x5FBF;
        private const int T_DIM_STYLE_HIDE_OUT_OF_PLANE = 0x5FC0;
        private const int T_DIM_STYLE_HIDE_OOP_VAL = 0x5FC1;
        private const int T_DIM_STYLE_HIDE_SMALL = 0x5FC2;
        private const int T_DIM_STYLE_HIDE_SMALL_VAL = 0x5FC3;
        private const int T_DIM_STYLE_COLOR = 0x5FC4;
        private const int T_DIM_STYLE_TEXT_COLOR = 0x5FC5;
        private const int T_DIM_STYLE_ALIGN_MODE = 0x5FC6;

        private const int T_RELATIONSHIP_GROUP = 0x639F;
        private const int T_RELATIONSHIP_LIST = 0x63A0;

        private const int T_STYLE_MGR = 0x6978;
        private const int T_STYLE_LIST = 0x6979;
        private const int T_STYLE_SELECTED = 0x697A;
        private const int T_STYLE_WORKING = 0x697B;
        private const int T_STYLE_CHANGED = 0x697C;
        private const int T_STYLE = 0x6B6C;
        private const int T_STYLE_GUID = 0x6B6D;
        private const int T_STYLE_PATH = 0x6B6E;
        private const int T_STYLE_NAME = 0x6B6F;
        private const int T_STYLE_DESC = 0x6B70;

        private const int T_PAGE_LIST = 0x6D60;
        private const int T_PAGE_ITEMS = 0x6D61;

        private const int T_OVERLAY_MGR = 0x7918;
        private const int T_OVERLAY_LIST = 0x7919;

        private static readonly int[] WinGuidOrder = { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };

        internal static byte[] UuidToBytesLe(string uuidStr)
        {
            string hex = uuidStr.Replace("-", "");
            if (hex.Length != 32)
            {
                throw new ArgumentException($"invalid UUID string: {uuidStr}", nameof(uuidStr));
            }
            var be = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                if (!byte.TryParse(hex.Substring(i * 2, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out be[i]))
                {
                    throw new ArgumentException($"invalid UUID string: {uuidStr}", nameof(uuidStr));
                }
            }
            var le = new byte[16];
            for (int i = 0; i < 16; i++)
            {
                le[i] = be[WinGuidOrder[i]];
            }
            return le;
        }

        private static byte[] EncodeUtf16Str(string text)
        {
            int codeUnits = text.Length;
            var raw = new byte[codeUnits * 2];
            for (int i = 0; i < codeUnits; i++)
            {
                char ch = text[i];
                raw[i * 2] = (byte)(ch & 0xFF);
                raw[i * 2 + 1] = (byte)((ch >> 8) & 0xFF);
            }
            if (codeUnits < 0xFF)
            {
                return VffTlv.ConcatBytes(Utf16StringMarker, VffTlv.U8(codeUnits), raw);
            }
            if (codeUnits < 0xFFFF)
            {
                return VffTlv.ConcatBytes(Utf16StringMarker, new byte[] { 0xFF }, VffTlv.U16(codeUnits), raw);
            }
            return VffTlv.ConcatBytes(Utf16StringMarker, new byte[] { 0xFF, 0xFF, 0xFF }, VffTlv.U32((uint)codeUnits), raw);
        }

        internal static uint PackRgbaU32(byte r, byte g, byte b, byte a = 255)
        {
            return (uint)r | ((uint)g << 8) | ((uint)b << 16) | ((uint)a << 24);
        }

        internal static int PackRgbaI32(byte r, byte g, byte b, byte a = 255)
        {
            return unchecked((int)PackRgbaU32(r, g, b, a));
        }

        private static byte[] PackRgbaBytes((byte R, byte G, byte B, byte A) rgba)
        {
            return VffTlv.U32(PackRgbaU32(rgba.R, rgba.G, rgba.B, rgba.A));
        }

        internal static string EscapeXmlAttr(string value)
        {
            return value
                .Replace("&", "&amp;")
                .Replace("<", "&lt;")
                .Replace(">", "&gt;")
                .Replace("\"", "&quot;")
                .Replace("'", "&apos;");
        }

        private static string SanitizeArchiveFolder(string name)
        {
            var sb = new StringBuilder(name.Length);
            for (int i = 0; i < name.Length; i++)
            {
                char ch = name[i];
                sb.Append("*<>:|?/\\\"\t\n\r".IndexOf(ch) >= 0 ? '_' : ch);
            }
            return sb.Length > 0 ? sb.ToString() : "_";
        }

        private static uint Adler32(byte[] data)
        {
            uint s1 = 1u;
            uint s2 = 0u;
            for (int i = 0; i < data.Length; i++)
            {
                s1 = (s1 + data[i]) % 65521u;
                s2 = (s2 + s1) % 65521u;
            }
            return (s2 << 16) | s1;
        }

        private static byte[] ZlibCompressLevel9(byte[] data)
        {
            byte[] deflate;
            if (data.Length <= 8)
            {
                // RFC 1951 Section 3.2.6 fixed-Huffman literal stream (canonical level-9
                // encoding for short payloads with no 3-byte LZ77 matches, identical across
                // all runtimes and zlib implementations).
                var outBytes = new List<byte>(data.Length * 2 + 2);
                int bitBuf = 0;
                int bitCount = 0;

                void PutBitsLsb(int value, int count)
                {
                    bitBuf |= value << bitCount;
                    bitCount += count;
                    while (bitCount >= 8)
                    {
                        outBytes.Add((byte)(bitBuf & 0xFF));
                        bitBuf >>= 8;
                        bitCount -= 8;
                    }
                }

                void PutCodeMsb(int code, int bits)
                {
                    for (int shift = bits - 1; shift >= 0; shift--)
                    {
                        PutBitsLsb((code >> shift) & 1, 1);
                    }
                }

                PutBitsLsb(1, 1); // BFINAL = 1
                PutBitsLsb(1, 2); // BTYPE = 01 (fixed Huffman)
                for (int i = 0; i < data.Length; i++)
                {
                    int b = data[i];
                    if (b <= 143)
                    {
                        PutCodeMsb(0x30 + b, 8);
                    }
                    else
                    {
                        PutCodeMsb(0x190 + (b - 144), 9);
                    }
                }
                PutCodeMsb(0, 7); // End-of-block symbol 256
                if (bitCount > 0)
                {
                    outBytes.Add((byte)(bitBuf & 0xFF));
                }
                deflate = outBytes.ToArray();
            }
            else
            {
                using var ms = new MemoryStream();
                using (var ds = new DeflateStream(ms, CompressionLevel.Optimal, leaveOpen: true))
                {
                    ds.Write(data, 0, data.Length);
                }
                deflate = ms.ToArray();
            }

            uint adler = Adler32(data);
            var zlib = new byte[2 + deflate.Length + 4];
            zlib[0] = 0x78;
            zlib[1] = 0xDA;
            Buffer.BlockCopy(deflate, 0, zlib, 2, deflate.Length);
            VffTlv.WriteU32Be(zlib, 2 + deflate.Length, adler);
            return zlib;
        }

        private static byte[] PngChunk(string chunkType, byte[] body)
        {
            byte[] typeBytes = VffTlv.Utf8Encode(chunkType);
            byte[] typeAndBody = VffTlv.ConcatBytes(typeBytes, body);
            uint crc = VffArchive.Crc32Bytes(typeAndBody);
            var output = new byte[4 + typeAndBody.Length + 4];
            VffTlv.WriteU32Be(output, 0, (uint)body.Length);
            Buffer.BlockCopy(typeAndBody, 0, output, 4, typeAndBody.Length);
            VffTlv.WriteU32Be(output, 4 + typeAndBody.Length, crc);
            return output;
        }

        /// <summary>
        /// Build OpenSKP's minimal valid RGBA PNG image in code.
        /// Produces a 1x1 transparent pixel by default with zero bytes from any SketchUp thumbnail.
        /// </summary>
        public static byte[] BuildPlainPng(
            int width = 1,
            int height = 1,
            (byte R, byte G, byte B, byte A)? rgba = null)
        {
            if (width <= 0) throw new ArgumentOutOfRangeException(nameof(width));
            if (height <= 0) throw new ArgumentOutOfRangeException(nameof(height));
            var pxColor = rgba ?? ((byte)255, (byte)255, (byte)255, (byte)0);

            var ihdr = new byte[13];
            VffTlv.WriteU32Be(ihdr, 0, (uint)width);
            VffTlv.WriteU32Be(ihdr, 4, (uint)height);
            ihdr[8] = 8;
            ihdr[9] = 6;
            ihdr[10] = 0;
            ihdr[11] = 0;
            ihdr[12] = 0;

            int rowStride = 1 + width * 4;
            var scanlines = new byte[rowStride * height];
            for (int y = 0; y < height; y++)
            {
                int rowBase = y * rowStride;
                scanlines[rowBase] = 0;
                for (int x = 0; x < width; x++)
                {
                    int px = rowBase + 1 + x * 4;
                    scanlines[px] = pxColor.R;
                    scanlines[px + 1] = pxColor.G;
                    scanlines[px + 2] = pxColor.B;
                    scanlines[px + 3] = pxColor.A;
                }
            }

            byte[] idat = ZlibCompressLevel9(scanlines);
            var sig = new byte[] { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A };
            return VffTlv.ConcatBytes(
                sig,
                PngChunk("IHDR", ihdr),
                PngChunk("IDAT", idat),
                PngChunk("IEND", Array.Empty<byte>()));
        }

        // -- Named setting tables --
        private enum SettingValueType
        {
            Bool,
            Int32,
            UInt32,
            Float32,
            Float64,
            String,
            Rgba,
        }

        private readonly struct NamedSetting
        {
            public readonly string Name;
            public readonly SettingValueType Type;
            public readonly object Value;

            public NamedSetting(string name, SettingValueType type, object value)
            {
                Name = name;
                Type = type;
                Value = value;
            }
        }

        private readonly struct RenderingOptionSetting
        {
            public readonly int Tag;
            public readonly SettingValueType Type;
            public readonly object Value;

            public RenderingOptionSetting(int tag, SettingValueType type, object value)
            {
                Tag = tag;
                Type = type;
                Value = value;
            }
        }

        private const int StyleVarBool = 1;
        private const int StyleVarInt32 = 4;
        private const int StyleVarFloat32 = 6;
        private const int StyleVarFloat64 = 7;
        private const int StyleVarWmList = 13;

        private readonly struct StyleXmlSetting
        {
            public readonly int ItemId;
            public readonly int VarType;
            public readonly object Value;

            public StyleXmlSetting(int itemId, int varType, object value)
            {
                ItemId = itemId;
                VarType = varType;
                Value = value;
            }
        }

        private static readonly NamedSetting[] DefaultModelProperties =
        {
            new NamedSetting("Description", SettingValueType.String, ""),
            new NamedSetting("IsClassified", SettingValueType.Bool, false),
            new NamedSetting("IsDynamic", SettingValueType.Bool, false),
            new NamedSetting("IsLive", SettingValueType.Bool, false),
            new NamedSetting("Name", SettingValueType.String, ""),
        };

        private static readonly (string Name, NamedSetting[] Entries)[] DefaultOptionsProviders =
        {
            (
                "UnitsOptions",
                new[]
                {
                    new NamedSetting("LengthPrecision", SettingValueType.Int32, 3),
                    new NamedSetting("LengthFormat", SettingValueType.Int32, 0),
                    new NamedSetting("LengthUnit", SettingValueType.Int32, 0),
                    new NamedSetting("LengthSnapEnabled", SettingValueType.Bool, false),
                    new NamedSetting("LengthSnapLength", SettingValueType.Float64, 0.1),
                    new NamedSetting("AnglePrecision", SettingValueType.Int32, 1),
                    new NamedSetting("AngleSnapEnabled", SettingValueType.Bool, true),
                    new NamedSetting("SnapAngle", SettingValueType.Float64, 15.0),
                    new NamedSetting("SuppressUnitsDisplay", SettingValueType.Bool, false),
                    new NamedSetting("ForceInchDisplay", SettingValueType.Bool, false),
                    new NamedSetting("AreaUnit", SettingValueType.Int32, 0),
                    new NamedSetting("VolumeUnit", SettingValueType.Int32, 0),
                    new NamedSetting("AreaPrecision", SettingValueType.Int32, 3),
                    new NamedSetting("VolumePrecision", SettingValueType.Int32, 3),
                }
            ),
            (
                "PageOptions",
                new[]
                {
                    new NamedSetting("ShowTransition", SettingValueType.Bool, true),
                    new NamedSetting("TransitionTime", SettingValueType.Float64, 1.0),
                }
            ),
            (
                "SlideshowOptions",
                new[]
                {
                    new NamedSetting("LoopSlideshow", SettingValueType.Bool, true),
                    new NamedSetting("SlideTime", SettingValueType.Float64, 2.0),
                }
            ),
            ("NamedOptions", Array.Empty<NamedSetting>()),
            ("PrintOptions", Array.Empty<NamedSetting>()),
        };

        private static readonly RenderingOptionSetting[] DefaultRenderingOptions =
        {
            new RenderingOptionSetting(T_RO_RENDER_MODE, SettingValueType.UInt32, 2u),
            new RenderingOptionSetting(T_RO_MODEL_TRANSPARENCY, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_MATERIAL_TRANSPARENCY, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_TEXTURE, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_EDGE_DISPLAY_MODE, SettingValueType.UInt32, 1u),
            new RenderingOptionSetting(T_RO_EDGE_TYPE, SettingValueType.UInt32, 0u),
            new RenderingOptionSetting(T_RO_DISPLAY_SKETCH_AXES, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_DISPLAY_TEXT, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_DISPLAY_DIMS, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_HIDE_CONSTRUCTION, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DISPLAY_COLOR_BY_LAYER, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_EDGE_COLOR_MODE, SettingValueType.UInt32, 1u),
            new RenderingOptionSetting(T_RO_DISPLAY_INSTANCE_AXES, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DRAW_HIDDEN_GEOMETRY, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DRAW_HIDDEN_OBJECTS, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_JITTER_EDGES, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_EDGE_HALO_FLAG, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_EXTEND_LINES, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_LINE_EXTENSION, SettingValueType.UInt32, 4u),
            new RenderingOptionSetting(T_RO_DRAW_SILHOUETTES, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_SILHOUETTE_WIDTH, SettingValueType.UInt32, 2u),
            new RenderingOptionSetting(T_RO_DRAW_DEPTH_QUE, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DEPTH_QUE_WIDTH, SettingValueType.UInt32, 3u),
            new RenderingOptionSetting(T_RO_DRAW_LINE_ENDS, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_LINE_END_WIDTH, SettingValueType.UInt32, 4u),
            new RenderingOptionSetting(T_RO_DRAW_PROFILES_ONLY, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DRAW_BACK_EDGES, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_BACKGROUND_COLOR, SettingValueType.Rgba, DefaultBackgroundColor),
            new RenderingOptionSetting(T_RO_FOREGROUND_COLOR, SettingValueType.Rgba, DefaultForegroundColor),
            new RenderingOptionSetting(T_RO_HIGHLIGHT_COLOR, SettingValueType.Rgba, DefaultHighlightColor),
            new RenderingOptionSetting(T_RO_LOCKED_COLOR, SettingValueType.Rgba, DefaultLockedColor),
            new RenderingOptionSetting(T_RO_CONSTRUCTION_COLOR, SettingValueType.Rgba, DefaultConstructionColor),
            new RenderingOptionSetting(T_RO_FACE_FRONT_COLOR, SettingValueType.Rgba, DefaultFaceFrontColor),
            new RenderingOptionSetting(T_RO_FACE_BACK_COLOR, SettingValueType.Rgba, DefaultFaceBackColor),
            new RenderingOptionSetting(T_RO_DISPLAY_WATERMARKS, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DISPLAY_FOG, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_FOG_COLOR, SettingValueType.Rgba, DefaultBackgroundColor),
            new RenderingOptionSetting(T_RO_FOG_USE_BK_COLOR, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_FOG_START_DIST, SettingValueType.Float64, -1.0),
            new RenderingOptionSetting(T_RO_FOG_END_DIST, SettingValueType.Float64, -1.0),
            new RenderingOptionSetting(T_RO_STROKE_MODE, SettingValueType.UInt32, 1u),
            new RenderingOptionSetting(T_RO_SKY_COLOR, SettingValueType.Rgba, DefaultSkyColor),
            new RenderingOptionSetting(T_RO_HORIZON_COLOR, SettingValueType.Rgba, DefaultHorizonColor),
            new RenderingOptionSetting(T_RO_GROUND_COLOR, SettingValueType.Rgba, DefaultGroundColor),
            new RenderingOptionSetting(T_RO_DRAW_HORIZON, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DRAW_GROUND, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_DRAW_UNDERGROUND, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_GROUND_TRANSPARENCY, SettingValueType.UInt32, 50u),
            new RenderingOptionSetting(T_RO_INACTIVE_FADE, SettingValueType.Float64, 0.7),
            new RenderingOptionSetting(T_RO_INSTANCE_FADE, SettingValueType.Float64, 0.5),
            new RenderingOptionSetting(T_RO_INACTIVE_HIDDEN, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_INSTANCE_HIDDEN, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_SECTION_ACTIVE_COLOR, SettingValueType.Rgba, DefaultSectionActiveColor),
            new RenderingOptionSetting(T_RO_SECTION_INACTIVE_COLOR, SettingValueType.Rgba, DefaultSectionInactiveColor),
            new RenderingOptionSetting(T_RO_SECTION_DEFAULT_CUT_COLOR, SettingValueType.Rgba, DefaultSectionCutColor),
            new RenderingOptionSetting(T_RO_SECTION_DEFAULT_FILL_COLOR, SettingValueType.Rgba, DefaultSectionFillColor),
            new RenderingOptionSetting(T_RO_SECTION_CUT_WIDTH, SettingValueType.UInt32, 3u),
            new RenderingOptionSetting(T_RO_SECTION_DISPLAY_MODE, SettingValueType.UInt32, 3u),
            new RenderingOptionSetting(T_RO_SECTION_CUT_FILLED, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_TRANSPARENCY_SORT, SettingValueType.UInt32, 0u),
            new RenderingOptionSetting(T_RO_TRANSPARENCY_FACTOR, SettingValueType.Float64, 0.5),
            new RenderingOptionSetting(T_RO_SECTION_CUT_DRAW_EDGES, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_CREASE_ANGLE_RAD, SettingValueType.Float64, DefaultCreaseAngleRad),
            new RenderingOptionSetting(T_RO_SHOW_VIEW_NAME, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_MATCH_PHOTO_BG_ENABLE, SettingValueType.Bool, true),
            new RenderingOptionSetting(T_RO_MATCH_PHOTO_BG_OPACITY, SettingValueType.Float64, 1.0),
            new RenderingOptionSetting(T_RO_MATCH_PHOTO_FG_ENABLE, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_MATCH_PHOTO_FG_OPACITY, SettingValueType.Float64, 0.5),
            new RenderingOptionSetting(T_RO_AO_AUTO_DISTANCE, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_AMBIENT_OCCLUSION, SettingValueType.Bool, false),
            new RenderingOptionSetting(T_RO_AO_DISTANCE, SettingValueType.Float32, 10.0f),
            new RenderingOptionSetting(T_RO_AO_INTENSITY, SettingValueType.Float32, 0.0f),
        };

        private static readonly (int Id, string Name, string Pattern)[] DefaultLineStyles =
        {
            (5, "Solid Basic", "16.0"),
            (6, "Short dash", "6.0, -6.0"),
            (7, "Dash", "12.0, -6.0"),
            (8, "Dot", "1.0, -6.0"),
            (9, "Dash dot", "12.0, -6.0, 1.0, -6.0"),
            (10, "Dash double-dot", "12.0, -6.0, 1.0, -6.0, 1.0, -6.0"),
            (11, "Dash triple-dot", "12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0"),
            (12, "Double-dash dot", "12.0, -6.0, 12.0, -6.0, 1.0, -6.0"),
            (13, "Double-dash double-dot", "12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0"),
            (14, "Double-dash triple-dot", "12.0, -6.0, 12.0, -6.0, 1.0, -6.0, 1.0, -6.0, 1.0, -6.0"),
            (15, "Long-dash dash", "36.0, -10.0, 12.0, -10.0"),
            (16, "Long-dash double-dash", "36.0, -10.0, 12.0, -10.0, 12.0, -10.0"),
        };

        private const string MaterialNamespace = "http://sketchup.google.com/schemas/sketchup/1.0/material";

        private static readonly NamedSetting[] DefaultLayer0MaterialSettings =
        {
            new NamedSetting("type", SettingValueType.Int32, 0),
            new NamedSetting("workflow", SettingValueType.Int32, 0),
            new NamedSetting("colorRed", SettingValueType.Int32, (int)DefaultVffLayer0ColorRgb.R),
            new NamedSetting("colorGreen", SettingValueType.Int32, (int)DefaultVffLayer0ColorRgb.G),
            new NamedSetting("colorBlue", SettingValueType.Int32, (int)DefaultVffLayer0ColorRgb.B),
            new NamedSetting("colorizeType", SettingValueType.Int32, 0),
            new NamedSetting("trans", SettingValueType.Float64, 1.0),
            new NamedSetting("useTrans", SettingValueType.Bool, false),
            new NamedSetting("pbrPromoState", SettingValueType.Int32, 0),
            new NamedSetting("hasTexture", SettingValueType.Bool, false),
        };

        private static readonly NamedSetting[] DefaultMaterialPbrAttrs =
        {
            new NamedSetting("xScale", SettingValueType.Float64, 1.0),
            new NamedSetting("yScale", SettingValueType.Float64, 1.0),
        };

        private static readonly NamedSetting[] DefaultMaterialPbrSettings =
        {
            new NamedSetting("enable_metalness", SettingValueType.Bool, false),
            new NamedSetting("enable_roughness", SettingValueType.Bool, false),
            new NamedSetting("enable_normal", SettingValueType.Bool, false),
            new NamedSetting("enable_occlusion", SettingValueType.Bool, false),
            new NamedSetting("metallicFactor", SettingValueType.Float64, 1.0),
            new NamedSetting("roughnessFactor", SettingValueType.Float64, 1.0),
            new NamedSetting("normalMapStyle", SettingValueType.Int32, 1),
            new NamedSetting("normalScale", SettingValueType.Float64, 1.0),
            new NamedSetting("occlusionStrength", SettingValueType.Float64, 1.0),
            new NamedSetting("baseColorFactor", SettingValueType.UInt32, PackRgbaU32(255, 255, 255, 255)),
        };

        private const string StyleNamespace = "http://sketchup.google.com/schemas/sketchup/1.0/style";
        private const string TypesNamespace = "http://sketchup.google.com/schemas/1.0/types";
        private const string WmListNamespace = "http://sketchup.google.com/schemas/sketchup/1.0/wmlist";

        private static readonly StyleXmlSetting[] DefaultStyleXmlSettings =
        {
            new StyleXmlSetting(1000, StyleVarInt32, 1),
            new StyleXmlSetting(1001, StyleVarInt32, 0),
            new StyleXmlSetting(1002, StyleVarInt32, 1),
            new StyleXmlSetting(1004, StyleVarBool, false),
            new StyleXmlSetting(1005, StyleVarInt32, 4),
            new StyleXmlSetting(1006, StyleVarBool, true),
            new StyleXmlSetting(1007, StyleVarInt32, 2),
            new StyleXmlSetting(1008, StyleVarBool, false),
            new StyleXmlSetting(1009, StyleVarInt32, 3),
            new StyleXmlSetting(1010, StyleVarBool, false),
            new StyleXmlSetting(1011, StyleVarInt32, 4),
            new StyleXmlSetting(1012, StyleVarBool, false),
            new StyleXmlSetting(1014, StyleVarInt32, DefaultForegroundColor),
            new StyleXmlSetting(1015, StyleVarBool, false),
            new StyleXmlSetting(1016, StyleVarBool, true),
            new StyleXmlSetting(2001, StyleVarInt32, 2),
            new StyleXmlSetting(2002, StyleVarInt32, DefaultFaceFrontColor),
            new StyleXmlSetting(2003, StyleVarInt32, DefaultFaceBackColor),
            new StyleXmlSetting(2004, StyleVarBool, false),
            new StyleXmlSetting(2005, StyleVarBool, true),
            new StyleXmlSetting(2006, StyleVarInt32, 0),
            new StyleXmlSetting(2007, StyleVarBool, true),
            new StyleXmlSetting(2008, StyleVarFloat64, 0.5),
            new StyleXmlSetting(4000, StyleVarInt32, DefaultBackgroundColor),
            new StyleXmlSetting(4001, StyleVarInt32, DefaultSkyColor),
            new StyleXmlSetting(4002, StyleVarBool, false),
            new StyleXmlSetting(4003, StyleVarInt32, DefaultGroundColor),
            new StyleXmlSetting(4004, StyleVarBool, false),
            new StyleXmlSetting(4005, StyleVarInt32, 50),
            new StyleXmlSetting(4006, StyleVarBool, true),
            new StyleXmlSetting(4007, StyleVarInt32, DefaultHorizonColor),
            new StyleXmlSetting(5000, StyleVarBool, false),
            new StyleXmlSetting(5001, StyleVarWmList, 0),
            new StyleXmlSetting(7000, StyleVarInt32, DefaultHighlightColor),
            new StyleXmlSetting(7001, StyleVarInt32, DefaultLockedColor),
            new StyleXmlSetting(7002, StyleVarInt32, DefaultConstructionColor),
            new StyleXmlSetting(7003, StyleVarInt32, DefaultSectionActiveColor),
            new StyleXmlSetting(7004, StyleVarInt32, DefaultSectionInactiveColor),
            new StyleXmlSetting(7005, StyleVarInt32, DefaultSectionCutColor),
            new StyleXmlSetting(7008, StyleVarBool, true),
            new StyleXmlSetting(7010, StyleVarBool, false),
            new StyleXmlSetting(7011, StyleVarBool, false),
            new StyleXmlSetting(7012, StyleVarBool, false),
            new StyleXmlSetting(7013, StyleVarInt32, 3),
            new StyleXmlSetting(7014, StyleVarInt32, 3),
            new StyleXmlSetting(7015, StyleVarBool, false),
            new StyleXmlSetting(7016, StyleVarInt32, DefaultSectionFillColor),
            new StyleXmlSetting(7017, StyleVarBool, false),
            new StyleXmlSetting(7018, StyleVarBool, false),
            new StyleXmlSetting(8000, StyleVarBool, true),
            new StyleXmlSetting(8001, StyleVarFloat64, 1.0),
            new StyleXmlSetting(8002, StyleVarBool, false),
            new StyleXmlSetting(8003, StyleVarFloat64, 0.5),
            new StyleXmlSetting(8100, StyleVarBool, false),
            new StyleXmlSetting(8101, StyleVarBool, true),
            new StyleXmlSetting(8102, StyleVarFloat32, 10.0),
            new StyleXmlSetting(8103, StyleVarFloat32, 0.0),
        };

        private static string FormatGeneralFloat(double value, int precision)
        {
            if (value == 0.0)
            {
                return BitConverter.DoubleToInt64Bits(value) < 0 ? "-0" : "0";
            }
            string sign = value < 0.0 ? "-" : "";
            double abs = Math.Abs(value);
            string expFmt = abs.ToString("e" + (precision - 1).ToString(CultureInfo.InvariantCulture), CultureInfo.InvariantCulture);
            int eIdx = expFmt.IndexOf('e');
            string mantissa = expFmt.Substring(0, eIdx);
            int exp = int.Parse(expFmt.Substring(eIdx + 1), CultureInfo.InvariantCulture);
            string digits = mantissa.Replace(".", "");
            if (exp < -4 || exp >= precision)
            {
                string frac = digits.Substring(1).TrimEnd('0');
                string eSign = exp >= 0 ? "+" : "-";
                string eDigits = Math.Abs(exp).ToString("D2", CultureInfo.InvariantCulture);
                return sign + digits[0] + (frac.Length > 0 ? "." + frac : "") + "e" + eSign + eDigits;
            }
            if (exp >= 0)
            {
                int intLen = exp + 1;
                string intPart = digits.Length >= intLen
                    ? digits.Substring(0, intLen)
                    : digits + new string('0', intLen - digits.Length);
                string frac = digits.Length > intLen ? digits.Substring(intLen).TrimEnd('0') : "";
                return sign + intPart + (frac.Length > 0 ? "." + frac : "");
            }
            string zeros = new string('0', -exp - 1);
            string fracSmall = (zeros + digits).TrimEnd('0');
            return sign + "0." + fracSmall;
        }

        private static string FormatXmlSettingValue(SettingValueType valueType, object value)
        {
            switch (valueType)
            {
                case SettingValueType.Bool:
                    return (bool)value ? "1" : "0";
                case SettingValueType.Int32:
                    return Convert.ToInt32(value, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture);
                case SettingValueType.UInt32:
                    return Convert.ToUInt32(value, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture);
                case SettingValueType.Float32:
                case SettingValueType.Float64:
                    {
                        string text = Convert.ToDouble(value, CultureInfo.InvariantCulture)
                            .ToString("F6", CultureInfo.InvariantCulture)
                            .TrimEnd('0')
                            .TrimEnd('.');
                        return text.Length > 0 ? text : "0";
                    }
                case SettingValueType.String:
                    return EscapeXmlAttr(Convert.ToString(value, CultureInfo.InvariantCulture) ?? "");
                default:
                    throw new InvalidOperationException($"unknown XML setting type: {valueType}");
            }
        }

        private static byte[] SerializeMaterialXmlFromTable(string materialName)
        {
            var matAttrParts = new List<string>(1 + DefaultLayer0MaterialSettings.Length)
            {
                $"name=\"{EscapeXmlAttr(materialName)}\"",
            };
            for (int i = 0; i < DefaultLayer0MaterialSettings.Length; i++)
            {
                var s = DefaultLayer0MaterialSettings[i];
                matAttrParts.Add($"{s.Name}=\"{FormatXmlSettingValue(s.Type, s.Value)}\"");
            }
            var pbrAttrParts = new List<string>(DefaultMaterialPbrAttrs.Length);
            for (int i = 0; i < DefaultMaterialPbrAttrs.Length; i++)
            {
                var s = DefaultMaterialPbrAttrs[i];
                pbrAttrParts.Add($"{s.Name}=\"{FormatXmlSettingValue(s.Type, s.Value)}\"");
            }

            var lines = new List<string>
            {
                "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>",
                $"<materialDocument xmlns=\"{MaterialNamespace}\" xmlns:mat=\"{MaterialNamespace}\">",
                $"  <mat:material {string.Join(" ", matAttrParts)}>",
                $"    <mat:pbrMR {string.Join(" ", pbrAttrParts)}>",
            };
            for (int i = 0; i < DefaultMaterialPbrSettings.Length; i++)
            {
                var s = DefaultMaterialPbrSettings[i];
                lines.Add($"      <mat:{s.Name}>{FormatXmlSettingValue(s.Type, s.Value)}</mat:{s.Name}>");
            }
            lines.Add("    </mat:pbrMR>");
            lines.Add("  </mat:material>");
            lines.Add("</materialDocument>");
            lines.Add("");
            return VffTlv.Utf8Encode(string.Join("\n", lines));
        }

        private static byte[] SerializeStyleXmlFromTable(string styleName, string styleDescription)
        {
            var lines = new List<string>
            {
                "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>",
                $"<styleDocument xmlns=\"{StyleNamespace}\" xmlns:sty=\"{StyleNamespace}\">",
                $"  <sty:style xmlns:t=\"{TypesNamespace}\" name=\"{EscapeXmlAttr(styleName)}\" desc=\"{EscapeXmlAttr(styleDescription)}\">",
            };
            for (int i = 0; i < DefaultStyleXmlSettings.Length; i++)
            {
                var s = DefaultStyleXmlSettings[i];
                lines.Add($"    <sty:item id=\"{s.ItemId.ToString(CultureInfo.InvariantCulture)}\">");
                if (s.VarType == StyleVarWmList)
                {
                    lines.Add($"      <t:variant type=\"{s.VarType.ToString(CultureInfo.InvariantCulture)}\" xmlns:n0=\"{WmListNamespace}\">");
                    lines.Add($"        <n0:wmlist count=\"{Convert.ToInt32(s.Value, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture)}\"/>");
                    lines.Add("      </t:variant>");
                }
                else
                {
                    string formatted;
                    if (s.VarType == StyleVarBool)
                    {
                        formatted = (bool)s.Value ? "1" : "0";
                    }
                    else if (s.VarType == StyleVarInt32)
                    {
                        if (s.Value is ValueTuple<byte, byte, byte, byte> rgba)
                        {
                            formatted = PackRgbaI32(rgba.Item1, rgba.Item2, rgba.Item3, rgba.Item4).ToString(CultureInfo.InvariantCulture);
                        }
                        else
                        {
                            formatted = Convert.ToInt32(s.Value, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture);
                        }
                    }
                    else if (s.VarType == StyleVarFloat32)
                    {
                        formatted = FormatGeneralFloat(Convert.ToDouble(s.Value, CultureInfo.InvariantCulture), 9);
                    }
                    else if (s.VarType == StyleVarFloat64)
                    {
                        formatted = FormatGeneralFloat(Convert.ToDouble(s.Value, CultureInfo.InvariantCulture), 17);
                    }
                    else
                    {
                        throw new InvalidOperationException($"unknown style.xml variant type: {s.VarType}");
                    }
                    lines.Add($"      <t:variant type=\"{s.VarType.ToString(CultureInfo.InvariantCulture)}\">{formatted}</t:variant>");
                }
                lines.Add("    </sty:item>");
            }
            lines.Add("  </sty:style>");
            lines.Add("</styleDocument>");
            lines.Add("");
            return VffTlv.Utf8Encode(string.Join("\n", lines));
        }

        private static VffRecord EncodeTypedValue(SettingValueType valueType, object value)
        {
            VffRecord child;
            switch (valueType)
            {
                case SettingValueType.Bool:
                    child = VffTlv.Record(T_VALUE_BOOL, VffTlv.U8((bool)value ? 1 : 0));
                    break;
                case SettingValueType.Int32:
                    child = VffTlv.Record(T_VALUE_INT, VffTlv.I32(Convert.ToInt32(value, CultureInfo.InvariantCulture)));
                    break;
                case SettingValueType.Float64:
                    child = VffTlv.Record(T_VALUE_DOUBLE, VffTlv.F64s(Convert.ToDouble(value, CultureInfo.InvariantCulture)));
                    break;
                case SettingValueType.String:
                    child = VffTlv.Record(T_VALUE_STRING, VffTlv.Utf8Encode((string)value));
                    break;
                default:
                    throw new InvalidOperationException($"unsupported typed value kind: {valueType}");
            }
            return new VffRecord(T_VALUE, null, new List<VffRecord> { child });
        }

        private static VffRecord EncodeAttrDict(string name, NamedSetting[] entries, uint trailer = 0u)
        {
            var pairRecords = new List<VffRecord>(entries.Length * 2);
            for (int i = 0; i < entries.Length; i++)
            {
                pairRecords.Add(VffTlv.Record(T_ATTR_KEY, VffTlv.Utf8Encode(entries[i].Name)));
                pairRecords.Add(EncodeTypedValue(entries[i].Type, entries[i].Value));
            }
            return new VffRecord(T_ATTR_DICT, null, new List<VffRecord>
            {
                VffTlv.Record(T_ATTR_EMPTY),
                VffTlv.Record(T_ATTR_NAME, VffTlv.Utf8Encode(name)),
                new VffRecord(T_ATTR_ENTRIES, null, pairRecords),
                VffTlv.Record(T_ATTR_TRAILER, VffTlv.U32(trailer)),
            });
        }

        private static VffRecord EntityIdRecord(int entityId)
        {
            return new VffRecord(T_ENTITY_BASE, null, new List<VffRecord>
            {
                VffTlv.Record(T_ENTITY_ID, VffTlv.Varint(entityId)),
            });
        }

        private static (byte[] Header, int VffOffset, int IntegrityOffset) WriteHeader(
            string versionString = DefaultVffVersionString,
            int modelRevision = DefaultVffModelRevision,
            uint integrityWordValue = 0u)
        {
            byte[] prefix = VffTlv.ConcatBytes(EncodeUtf16Str(FileMagicText), EncodeUtf16Str(versionString));
            int vffOffset = prefix.Length;
            int integrityOffset = vffOffset + 9;
            var trailerTail = new byte[10];
            VffTlv.WriteU16Le(trailerTail, 0, VffTrailerPayloadBytes);
            VffTlv.WriteU16Le(trailerTail, 2, VffContainerVersion);
            VffTlv.WriteU16Le(trailerTail, 4, (ushort)modelRevision);
            VffTlv.WriteU32Le(trailerTail, 6, integrityWordValue);
            return (VffTlv.ConcatBytes(prefix, VffTrailerMagic, trailerTail), vffOffset, integrityOffset);
        }

        private static VffRecord ThumbnailRefRecord(int outerTag, string archivePath)
        {
            return new VffRecord(outerTag, null, new List<VffRecord>
            {
                new VffRecord(T_META_FILE_REF, null, new List<VffRecord>
                {
                    VffTlv.Record(T_META_FILE_FORMAT, VffTlv.U32(MetaImageFormatPng)),
                    VffTlv.Record(T_META_FILE_PATH, VffTlv.Utf8Encode(archivePath)),
                }),
            });
        }

        private static byte[] WriteMetaDat()
        {
            var historyItem = new VffRecord(T_META_HISTORY_ITEM, null, new List<VffRecord>
            {
                VffTlv.Record(T_META_HISTORY_APP, VffTlv.Utf8Encode(DefaultClientApp)),
                VffTlv.Record(T_META_HISTORY_TIME, VffTlv.U32(DefaultSaveTimestampUnix)),
                VffTlv.Record(T_META_HISTORY_TOKEN, VffTlv.U64(DefaultHistorySessionToken)),
            });
            var root = new VffRecord(T_META, null, new List<VffRecord>
            {
                VffTlv.Record(T_META_APP_VERSION, VffTlv.Utf8Encode(DefaultAppVersion)),
                VffTlv.Record(T_META_RELEASE_YEAR, VffTlv.U16(DefaultReleaseYearCode)),
                VffTlv.Record(T_META_RELEASE_CHANNEL, VffTlv.U16(DefaultReleaseChannel)),
                VffTlv.Record(T_META_CONTAINER_VER, VffTlv.U16(VffContainerVersion)),
                VffTlv.Record(T_META_MODEL_REVISION, VffTlv.U16(DefaultVffModelRevision)),
                VffTlv.Record(T_META_GUID, UuidToBytesLe(DefaultVffModelGuid)),
                ThumbnailRefRecord(T_META_MODEL_THUMBNAIL, ModelThumbnailEntry),
                ThumbnailRefRecord(T_META_PREVIEW_THUMBNAIL, PreviewThumbnailEntry),
                VffTlv.Record(T_META_HAS_THUMBNAIL, VffTlv.U8(1)),
                VffTlv.Record(T_META_MODEL_NAME),
                VffTlv.Record(T_META_MODEL_DESC),
                VffTlv.Record(T_META_AUTHOR),
                VffTlv.Record(T_META_SOURCE),
                VffTlv.Record(T_META_GEOREFERENCED, VffTlv.U8(0)),
                VffTlv.Record(T_META_CLASSIFIED, VffTlv.U8(0)),
                VffTlv.Record(T_META_DYNAMIC_FLAG, VffTlv.U8(0)),
                VffTlv.Record(T_META_UNITS, VffTlv.Utf8Encode(DefaultUnitsName)),
                VffTlv.Record(T_META_SHOW_UNITS, VffTlv.U8(1)),
                VffTlv.Record(T_META_SAVED_PATH, VffTlv.Utf8Encode(DefaultSavedPath)),
                new VffRecord(T_META_HISTORY, null, new List<VffRecord>
                {
                    new VffRecord(T_META_HISTORY_INNER, null, new List<VffRecord>
                    {
                        new VffRecord(T_META_HISTORY_ENTRY, null, new List<VffRecord> { historyItem }),
                    }),
                }),
            });
            return VffTlv.EncodeRecords(new[] { root });
        }

        private static byte[] WriteModelDat(string layerMaterialFolder, string savedStyleFolder, string workingStyleFolder)
        {
            var children = new List<VffRecord>(28);

            // 1-2. Preamble & meta path
            children.Add(VffTlv.Record(T_DOC_ZERO_WORD, VffTlv.U32(0u)));
            children.Add(VffTlv.Record(T_META_PATH, VffTlv.Utf8Encode(MetaDatEntry)));

            // 3. ModelProperties (0x0209)
            var propDict = EncodeAttrDict("ModelProperties", DefaultModelProperties, 0u);
            children.Add(new VffRecord(T_MODEL_PROPS, null, new List<VffRecord>
            {
                new VffRecord(T_ATTR_LIST, null, new List<VffRecord>
                {
                    new VffRecord(T_ATTR_SET, null, new List<VffRecord> { propDict }),
                }),
            }));

            // 4. OptionsManager (0x0200)
            var providerRecords = new List<VffRecord>(DefaultOptionsProviders.Length);
            for (int pIdx = 0; pIdx < DefaultOptionsProviders.Length; pIdx++)
            {
                var (provName, provEntries) = DefaultOptionsProviders[pIdx];
                var entryChildren = new List<VffRecord>(provEntries.Length * 2);
                for (int eIdx = 0; eIdx < provEntries.Length; eIdx++)
                {
                    entryChildren.Add(VffTlv.Record(T_OPTIONS_KEY, VffTlv.Utf8Encode(provEntries[eIdx].Name)));
                    entryChildren.Add(EncodeTypedValue(provEntries[eIdx].Type, provEntries[eIdx].Value));
                }
                providerRecords.Add(new VffRecord(T_OPTIONS_PROVIDER, null, new List<VffRecord>
                {
                    VffTlv.Record(T_OPTIONS_PROV_NAME, VffTlv.Utf8Encode(provName)),
                    new VffRecord(T_OPTIONS_PROV_ENTRIES, null, entryChildren),
                }));
            }
            children.Add(new VffRecord(T_OPTIONS_MODEL, null, new List<VffRecord>
            {
                new VffRecord(T_OPTIONS_MGR, null, new List<VffRecord>
                {
                    new VffRecord(T_OPTIONS_PROVIDERS, null, providerRecords),
                }),
            }));

            // 5. Next persistent ID (0x01F5)
            children.Add(new VffRecord(T_NEXT_ID, null, new List<VffRecord>
            {
                new VffRecord(T_NEXT_ID_WRAP, null, new List<VffRecord>
                {
                    VffTlv.Record(T_NEXT_ID_VAL, VffTlv.Varint(InitialVffNextPersistentId)),
                }),
            }));

            // 6. Model camera (0x01FA)
            var cam = new VffRecord(T_CAMERA, null, new List<VffRecord>
            {
                VffTlv.Record(T_CAMERA_EYE, VffTlv.F64s(DefaultVffCameraEye.X, DefaultVffCameraEye.Y, DefaultVffCameraEye.Z)),
                VffTlv.Record(T_CAMERA_TARGET, VffTlv.F64s(DefaultVffCameraTarget.X, DefaultVffCameraTarget.Y, DefaultVffCameraTarget.Z)),
                VffTlv.Record(T_CAMERA_UP, VffTlv.F64s(DefaultVffCameraUp.X, DefaultVffCameraUp.Y, DefaultVffCameraUp.Z)),
                VffTlv.Record(T_CAMERA_CLIP_NEAR, VffTlv.F64s(DefaultCameraClipNear)),
                VffTlv.Record(T_CAMERA_CLIP_FAR, VffTlv.F64s(DefaultCameraClipFar)),
                VffTlv.Record(T_CAMERA_PERSPECTIVE, VffTlv.U8(DefaultVffCameraPerspective ? 1 : 0)),
                VffTlv.Record(T_CAMERA_FOV, VffTlv.F64s(DefaultVffCameraFov)),
                VffTlv.Record(T_CAMERA_HEIGHT, VffTlv.F64s(DefaultVffCameraOrthoHeight)),
                VffTlv.Record(T_CAMERA_ASPECT_RATIO, VffTlv.F64s(DefaultCameraAspectRatio)),
                VffTlv.Record(T_CAMERA_FOV_IS_HEIGHT, VffTlv.U8(DefaultCameraFovIsHeight ? 1 : 0)),
                VffTlv.Record(T_CAMERA_WINDOW_FLAG, VffTlv.U8(0)),
                VffTlv.Record(T_CAMERA_DESCRIPTION),
                VffTlv.Record(T_CAMERA_IMAGE_WIDTH, VffTlv.F64s(DefaultCameraImageWidth)),
                VffTlv.Record(T_CAMERA_IS_2D, VffTlv.U8(DefaultCameraIs2D ? 1 : 0)),
                VffTlv.Record(T_CAMERA_SCALE_2D, VffTlv.F64s(DefaultCameraScale2D)),
                VffTlv.Record(T_CAMERA_CENTER_2D_X, VffTlv.F64s(DefaultCameraCenter2D.X)),
                VffTlv.Record(T_CAMERA_CENTER_2D_Y, VffTlv.F64s(DefaultCameraCenter2D.Y)),
                VffTlv.Record(T_CAMERA_TAIL_FLAG, VffTlv.U8(0)),
            });
            children.Add(new VffRecord(T_CAMERA_MODEL, null, new List<VffRecord> { cam }));

            // 7. RenderingOptions (0x01FB)
            var roChildren = new List<VffRecord>(DefaultRenderingOptions.Length);
            for (int i = 0; i < DefaultRenderingOptions.Length; i++)
            {
                var opt = DefaultRenderingOptions[i];
                byte[] payload;
                switch (opt.Type)
                {
                    case SettingValueType.Bool:
                        payload = VffTlv.U8((bool)opt.Value ? 1 : 0);
                        break;
                    case SettingValueType.UInt32:
                        payload = VffTlv.U32((uint)opt.Value);
                        break;
                    case SettingValueType.Float32:
                        payload = VffTlv.F32((float)opt.Value);
                        break;
                    case SettingValueType.Float64:
                        payload = VffTlv.F64s((double)opt.Value);
                        break;
                    case SettingValueType.Rgba:
                        payload = PackRgbaBytes(((byte, byte, byte, byte))opt.Value);
                        break;
                    default:
                        throw new InvalidOperationException($"unsupported rendering option type: {opt.Type}");
                }
                roChildren.Add(VffTlv.Record(opt.Tag, payload));
            }
            children.Add(new VffRecord(T_RENDERING, null, new List<VffRecord>
            {
                new VffRecord(T_RO_CONTAINER, null, roChildren),
            }));

            // 8. ShadowInfo (0x0204)
            children.Add(new VffRecord(T_SHADOWS, null, new List<VffRecord>
            {
                new VffRecord(T_SHADOW_CONTAINER, null, new List<VffRecord>
                {
                    VffTlv.Record(T_SHADOW_TIME, VffTlv.U32(DefaultShadowTimeUnix)),
                    VffTlv.Record(T_SHADOW_DAYLIGHT_SAVINGS, VffTlv.U8(0)),
                    VffTlv.Record(T_SHADOW_CITY, VffTlv.Utf8Encode(DefaultCity)),
                    VffTlv.Record(T_SHADOW_COUNTRY, VffTlv.Utf8Encode(DefaultCountry)),
                    VffTlv.Record(T_SHADOW_LONGITUDE, VffTlv.F64s(DefaultLongitude)),
                    VffTlv.Record(T_SHADOW_LATITUDE, VffTlv.F64s(DefaultLatitude)),
                    VffTlv.Record(T_SHADOW_TZ_OFFSET, VffTlv.F64s(DefaultTzOffset)),
                    VffTlv.Record(T_SHADOW_NORTH_VEC, VffTlv.F64s(DefaultNorthVector.X, DefaultNorthVector.Y, DefaultNorthVector.Z)),
                    VffTlv.Record(T_SHADOW_DISPLAY_SHADOWS, VffTlv.U8(0)),
                    VffTlv.Record(T_SHADOW_DISPLAY_NORTH, VffTlv.U8(0)),
                    VffTlv.Record(T_SHADOW_ON_ALL_FACES, VffTlv.U8(1)),
                    VffTlv.Record(T_SHADOW_ON_GROUND, VffTlv.U8(1)),
                    VffTlv.Record(T_SHADOW_EDGES_CAST, VffTlv.U8(0)),
                    VffTlv.Record(T_SHADOW_LIGHT, VffTlv.U32(DefaultShadowLight)),
                    VffTlv.Record(T_SHADOW_DARK, VffTlv.U32(DefaultShadowDark)),
                    VffTlv.Record(T_SHADOW_SUN_SHADING, VffTlv.U8(0)),
                }),
            }));

            // 9. Axes (0x01FC)
            children.Add(new VffRecord(T_AXES, null, new List<VffRecord>
            {
                new VffRecord(T_AXES_CONTAINER, null, new List<VffRecord>
                {
                    new VffRecord(T_DRAWING, null, new List<VffRecord> { VffTlv.Record(T_FLAGS, VffTlv.U8(0x06)) }),
                    VffTlv.Record(T_AXES_ORIGIN, VffTlv.F64s(0.0, 0.0, 0.0)),
                    VffTlv.Record(T_AXES_X, VffTlv.F64s(1.0, 0.0, 0.0)),
                    VffTlv.Record(T_AXES_Y, VffTlv.F64s(0.0, 1.0, 0.0)),
                    VffTlv.Record(T_AXES_Z, VffTlv.F64s(0.0, 0.0, 1.0)),
                }),
            }));

            // 10. LineStyles (0x0208)
            var lineStyleItems = new List<VffRecord>(DefaultLineStyles.Length);
            for (int i = 0; i < DefaultLineStyles.Length; i++)
            {
                var (lsId, lsName, lsPattern) = DefaultLineStyles[i];
                lineStyleItems.Add(new VffRecord(T_LINESTYLE, null, new List<VffRecord>
                {
                    EntityIdRecord(lsId),
                    VffTlv.Record(T_LINESTYLE_NAME, VffTlv.Utf8Encode(lsName)),
                    VffTlv.Record(T_LINESTYLE_PATTERN, VffTlv.Utf8Encode(lsPattern)),
                    VffTlv.Record(T_LINESTYLE_LENGTH_SCALE, VffTlv.F64s(1.0)),
                    VffTlv.Record(T_LINESTYLE_WIDTH_SCALE, VffTlv.F64s(1.0)),
                    VffTlv.Record(T_LINESTYLE_TYPE, VffTlv.U32(0u)),
                    VffTlv.Record(T_LINESTYLE_USER_FLAG, VffTlv.U8(0)),
                }));
            }
            children.Add(new VffRecord(T_LINE_STYLES, null, new List<VffRecord>
            {
                new VffRecord(T_LINESTYLE_MGR, null, new List<VffRecord>
                {
                    new VffRecord(T_LINESTYLE_LIST, null, lineStyleItems),
                }),
            }));

            // 11. Materials (0x01F7)
            children.Add(new VffRecord(T_MATERIALS, null, new List<VffRecord>
            {
                new VffRecord(T_MATERIAL_SECTION, null, new List<VffRecord>
                {
                    new VffRecord(T_MATERIAL_LIST, null, new List<VffRecord>()),
                }),
            }));

            // 12. Layers (0x01F8)
            var layer0Mat = new VffRecord(T_MATERIAL, null, new List<VffRecord>
            {
                EntityIdRecord(DefaultVffLayerMaterialPid),
                VffTlv.Record(T_MATERIAL_NAME, VffTlv.Utf8Encode(layerMaterialFolder)),
                VffTlv.Record(T_MATERIAL_OWNER, VffTlv.U8(1)),
                VffTlv.Record(T_MATERIAL_EMPTY),
            });
            var layer0 = new VffRecord(T_LAYER, null, new List<VffRecord>
            {
                EntityIdRecord(DefaultVffLayerPid),
                VffTlv.Record(T_LAYER_NAME, VffTlv.Utf8Encode(DefaultVffLayerName)),
                VffTlv.Record(T_LAYER_HIDDEN, VffTlv.U8(0)),
                new VffRecord(T_LAYER_MATERIAL, null, new List<VffRecord> { layer0Mat }),
                VffTlv.Record(T_LAYER_TAIL, VffTlv.U32(0u)),
            });
            var folderRoot = new VffRecord(T_LAYER_FOLDER_ROOT, null, new List<VffRecord>
            {
                VffTlv.Record(T_LAYER_FOLDER_NAME),
                VffTlv.Record(T_LAYER_FOLDER_SUBS),
                VffTlv.Record(T_LAYER_FOLDER_ITEMS),
                VffTlv.Record(T_LAYER_FOLDER_VIS, VffTlv.U8(0)),
                VffTlv.Record(T_LAYER_FOLDER_TAIL, VffTlv.U8(0)),
            });
            children.Add(new VffRecord(T_LAYERS, null, new List<VffRecord>
            {
                new VffRecord(T_LAYER_SECTION, null, new List<VffRecord>
                {
                    new VffRecord(T_LAYER_LIST, null, new List<VffRecord> { layer0 }),
                    VffTlv.Record(T_LAYER_ACTIVE, VffTlv.Varint(DefaultVffLayerPid)),
                    new VffRecord(T_LAYER_FOLDERS, null, new List<VffRecord> { folderRoot }),
                }),
            }));

            // 13. Fonts (0x01FD)
            var font = new VffRecord(T_FONT, null, new List<VffRecord>
            {
                EntityIdRecord(DefaultVffFontPid),
                VffTlv.Record(T_FONT_NAME, VffTlv.Utf8Encode(DefaultVffFontName)),
                VffTlv.Record(T_FONT_ITALIC, VffTlv.U8(0)),
                VffTlv.Record(T_FONT_BOLD, VffTlv.U8(0)),
                VffTlv.Record(T_FONT_POINT_SIZE, VffTlv.U32(DefaultFontPointSize)),
                VffTlv.Record(T_FONT_USE_WORLD_SIZE, VffTlv.U8(0)),
                VffTlv.Record(T_FONT_WORLD_SIZE, VffTlv.F64s(DefaultFontWorldSize)),
            });
            children.Add(new VffRecord(T_FONTS, null, new List<VffRecord>
            {
                new VffRecord(T_FONT_MGR, null, new List<VffRecord>
                {
                    new VffRecord(T_FONT_LIST, null, new List<VffRecord> { font }),
                }),
            }));

            // 14. TextStyle (0x01FE)
            children.Add(new VffRecord(T_TEXT_STYLE, null, new List<VffRecord>
            {
                new VffRecord(T_TEXT_STYLE_CONTAINER, null, new List<VffRecord>
                {
                    VffTlv.Record(T_TEXT_STYLE_FONT_A, VffTlv.Varint(DefaultVffFontPid)),
                    VffTlv.Record(T_TEXT_STYLE_FONT_B, VffTlv.Varint(DefaultVffFontPid)),
                    VffTlv.Record(T_TEXT_STYLE_ARROW, VffTlv.U32(3u)),
                    VffTlv.Record(T_TEXT_STYLE_ALIGN, VffTlv.U32(1u)),
                    VffTlv.Record(T_TEXT_STYLE_FLAG, VffTlv.U8(0)),
                    VffTlv.Record(T_TEXT_STYLE_LEADER_TYPE, VffTlv.U32(2u)),
                    VffTlv.Record(T_TEXT_STYLE_DISPLAY_LEADER, VffTlv.U8(1)),
                    VffTlv.Record(T_TEXT_STYLE_COLOR, PackRgbaBytes(DefaultTextColor)),
                    VffTlv.Record(T_TEXT_STYLE_LEADER_COLOR, PackRgbaBytes(DefaultTextColor)),
                }),
            }));

            // 15. DimensionStyle (0x01FF)
            children.Add(new VffRecord(T_DIMENSION_STYLE, null, new List<VffRecord>
            {
                new VffRecord(T_DIM_STYLE_CONTAINER, null, new List<VffRecord>
                {
                    VffTlv.Record(T_DIM_STYLE_FONT, VffTlv.Varint(DefaultVffFontPid)),
                    VffTlv.Record(T_DIM_STYLE_HAS_3D, VffTlv.U8(0)),
                    VffTlv.Record(T_DIM_STYLE_SHOW_UNITS, VffTlv.U8(1)),
                    VffTlv.Record(T_DIM_STYLE_EXT_OFFSET, VffTlv.U32(4u)),
                    VffTlv.Record(T_DIM_STYLE_EXT_OVERSHOOT, VffTlv.U32(8u)),
                    VffTlv.Record(T_DIM_STYLE_LINE_WEIGHT, VffTlv.U32(1u)),
                    VffTlv.Record(T_DIM_STYLE_ARROW_TYPE, VffTlv.U32(3u)),
                    VffTlv.Record(T_DIM_STYLE_ARROW_SIZE, VffTlv.U32(8u)),
                    VffTlv.Record(T_DIM_STYLE_HL_NONASSOC, VffTlv.U8(0)),
                    VffTlv.Record(T_DIM_STYLE_HL_COLOR, PackRgbaBytes(DefaultLockedColor)),
                    VffTlv.Record(T_DIM_STYLE_RADIAL_PREFIX, VffTlv.U8(1)),
                    VffTlv.Record(T_DIM_STYLE_HIDE_OUT_OF_PLANE, VffTlv.U8(0)),
                    VffTlv.Record(T_DIM_STYLE_HIDE_OOP_VAL, VffTlv.F64s(0.5)),
                    VffTlv.Record(T_DIM_STYLE_HIDE_SMALL, VffTlv.U8(0)),
                    VffTlv.Record(T_DIM_STYLE_HIDE_SMALL_VAL, VffTlv.F64s(8.0)),
                    VffTlv.Record(T_DIM_STYLE_COLOR, PackRgbaBytes(DefaultDimColor)),
                    VffTlv.Record(T_DIM_STYLE_TEXT_COLOR, PackRgbaBytes(DefaultTextColor)),
                    VffTlv.Record(T_DIM_STYLE_ALIGN_MODE, VffTlv.U32(3u)),
                }),
            }));

            // 16-18. Preview DIB, Classifications, Definitions
            children.Add(VffTlv.Record(T_PREVIEW_DIB));
            children.Add(new VffRecord(T_CLASSIFICATIONS, null, new List<VffRecord>
            {
                new VffRecord(T_SCHEMA_MGR, null, new List<VffRecord>
                {
                    VffTlv.Record(T_SCHEMA_LIST),
                    VffTlv.Record(T_SCHEMA_FLAGS, VffTlv.U32(0u)),
                }),
            }));
            children.Add(new VffRecord(T_DEFINITIONS, null, new List<VffRecord>
            {
                VffTlv.Record(T_DOC_ZERO_WORD, VffTlv.U32(0u)),
                new VffRecord(T_DEFINITION_SECTION, null, new List<VffRecord>
                {
                    VffTlv.Record(T_DOC_ZERO_WORD, VffTlv.U32(0u)),
                    new VffRecord(T_DEFINITION_LIST, null, new List<VffRecord>
                    {
                        VffTlv.Record(T_DOC_ZERO_WORD, VffTlv.U32(0u)),
                    }),
                }),
            }));

            // 19. Root entities (0x01F6)
            var drawing = new VffRecord(T_DRAWING, null, new List<VffRecord>
            {
                new VffRecord(T_ENTITY_BASE, null, new List<VffRecord>()),
                VffTlv.Record(T_FLAGS, VffTlv.U8(0x06)),
            });
            var relationships = new VffRecord(T_RELATIONSHIPS, null, new List<VffRecord>
            {
                new VffRecord(T_RELATIONSHIP_GROUP, null, new List<VffRecord>
                {
                    VffTlv.Record(T_RELATIONSHIP_LIST),
                }),
            });
            var rootContainer = new VffRecord(T_DEFINITION_CONTAINER, null, new List<VffRecord>
            {
                drawing,
                VffTlv.Record(T_EMPTY),
                relationships,
                VffTlv.Record(T_FLAGS_CONTAINER, VffTlv.U8(0)),
            });
            children.Add(new VffRecord(T_ENTITIES, null, new List<VffRecord> { rootContainer }));

            // 20-22. Model flags & Styles (0x0206)
            var savedStyle = new VffRecord(T_STYLE, null, new List<VffRecord>
            {
                EntityIdRecord(DefaultVffStylePid),
                VffTlv.Record(T_STYLE_GUID, UuidToBytesLe(DefaultStyleGuid)),
                VffTlv.Record(T_STYLE_PATH),
                VffTlv.Record(T_STYLE_NAME, VffTlv.Utf8Encode(savedStyleFolder)),
                VffTlv.Record(T_STYLE_DESC),
            });
            var workingStyle = new VffRecord(T_STYLE, null, new List<VffRecord>
            {
                VffTlv.Record(T_STYLE_GUID, UuidToBytesLe(DefaultWorkingStyleGuid)),
                VffTlv.Record(T_STYLE_PATH),
                VffTlv.Record(T_STYLE_NAME, VffTlv.Utf8Encode(workingStyleFolder)),
            });
            children.Add(VffTlv.Record(T_MODEL_FLAG_BYTE, VffTlv.U8(1)));
            children.Add(VffTlv.Record(T_MODEL_FEATURE_MASK, VffTlv.U32(1u)));
            children.Add(new VffRecord(T_STYLES, null, new List<VffRecord>
            {
                new VffRecord(T_STYLE_MGR, null, new List<VffRecord>
                {
                    new VffRecord(T_STYLE_LIST, null, new List<VffRecord> { savedStyle }),
                    VffTlv.Record(T_STYLE_SELECTED, VffTlv.Varint(DefaultVffStylePid)),
                    new VffRecord(T_STYLE_WORKING, null, new List<VffRecord> { workingStyle }),
                    VffTlv.Record(T_STYLE_CHANGED, VffTlv.U8(0)),
                }),
            }));

            // 23-25. Overlays, Pages, Watermarks
            children.Add(new VffRecord(T_OVERLAYS, null, new List<VffRecord>
            {
                new VffRecord(T_OVERLAY_MGR, null, new List<VffRecord>
                {
                    VffTlv.Record(T_OVERLAY_LIST),
                }),
            }));
            children.Add(new VffRecord(T_PAGES_MODEL, null, new List<VffRecord>
            {
                new VffRecord(T_PAGE_LIST, null, new List<VffRecord>
                {
                    VffTlv.Record(T_PAGE_ITEMS),
                }),
            }));
            children.Add(VffTlv.Record(T_WATERMARKS));

            // 26-27. Model behaviour & trailer
            children.Add(new VffRecord(T_MODEL_BEHAVIOUR, null, new List<VffRecord>
            {
                new VffRecord(T_DEFINITION_BEHAVIOUR, null, new List<VffRecord>
                {
                    VffTlv.Record(T_BEHAVIOUR_SNAP_TO, VffTlv.U32(0u)),
                    VffTlv.Record(T_BEHAVIOUR_NO_SCALE, VffTlv.U32(0u)),
                    VffTlv.Record(T_BEHAVIOUR_CUTS_OPENING, VffTlv.U8(0)),
                    VffTlv.Record(T_BEHAVIOUR_IS_2D, VffTlv.U8(0)),
                    VffTlv.Record(T_DEFINITION_ALWAYS_FACE_CAMERA, VffTlv.U8(0)),
                    VffTlv.Record(T_DEFINITION_SHADOWS_FACE_SUN, VffTlv.U8(0)),
                }),
            }));
            children.Add(VffTlv.Record(T_MODEL_TRAILER, VffTlv.U32(0u)));

            return new VffRecord(T_DOCUMENT, null, children).Encode();
        }

        /// <summary>Construct and return OpenSKP's complete empty 2021+ VFF <c>.skp</c> document in code.</summary>
        public static BlankDocumentVff BuildBlankVff()
        {
            string layerMaterialName = $"Layer_{DefaultVffLayerName}";
            string layerMaterialFolder = SanitizeArchiveFolder(layerMaterialName);
            string savedStyleFolder = SanitizeArchiveFolder(DefaultVffStyleName);
            string workingStyleFolder = $"{savedStyleFolder}_1";

            byte[] metaDat = WriteMetaDat();
            byte[] layer0MaterialXml = SerializeMaterialXmlFromTable(layerMaterialName);
            byte[] styleXml = SerializeStyleXmlFromTable(DefaultVffStyleName, DefaultStyleDescription);
            byte[] thumbnailPng = BuildPlainPng();
            byte[] modelDat = WriteModelDat(layerMaterialFolder, savedStyleFolder, workingStyleFolder);

            var entries = new[]
            {
                new VffZipEntry(ModelThumbnailEntry, thumbnailPng, 0x0000),
                new VffZipEntry(PreviewThumbnailEntry, thumbnailPng, 0x0000),
                new VffZipEntry(MetaDatEntry, metaDat, 0x0006),
                new VffZipEntry($"materials/{layerMaterialFolder}/material.xml", layer0MaterialXml, 0x0006),
                new VffZipEntry($"styles/{savedStyleFolder}/style.xml", styleXml, 0x0006),
                new VffZipEntry($"styles/{workingStyleFolder}/style.xml", styleXml, 0x0006),
                new VffZipEntry(ModelDatEntry, modelDat, 0x0006),
            };

            var (rawHeader, vffOffset, integrityOffset) = WriteHeader();
            byte[] fullSkp = VffArchive.BuildSkp(rawHeader, entries);
            int zipOffset = rawHeader.Length;
            var finalHeader = new byte[zipOffset];
            Buffer.BlockCopy(fullSkp, 0, finalHeader, 0, zipOffset);

            var lineStyleIds = new (string Name, int Id)[DefaultLineStyles.Length];
            for (int i = 0; i < DefaultLineStyles.Length; i++)
            {
                lineStyleIds[i] = (DefaultLineStyles[i].Name, DefaultLineStyles[i].Id);
            }

            return new BlankDocumentVff(
                data: fullSkp,
                header: finalHeader,
                headerVffOffset: vffOffset,
                integrityWordOffset: integrityOffset,
                zipOffset: zipOffset,
                versionString: DefaultVffVersionString,
                modelRevision: DefaultVffModelRevision,
                initialNextId: InitialVffNextPersistentId,
                defaultLayerName: DefaultVffLayerName,
                defaultLayerId: DefaultVffLayerPid,
                defaultLayerMaterialId: DefaultVffLayerMaterialPid,
                defaultLayerMaterialFolder: layerMaterialFolder,
                defaultNewLayerRgb: DefaultVffNewLayerColorRgb,
                defaultFontName: DefaultVffFontName,
                defaultFontId: DefaultVffFontPid,
                defaultStyleName: DefaultVffStyleName,
                defaultStyleId: DefaultVffStylePid,
                savedStyleFolder: savedStyleFolder,
                workingStyleFolder: workingStyleFolder,
                lineStyleIds: lineStyleIds,
                defaultCameraEye: DefaultVffCameraEye,
                defaultCameraTarget: DefaultVffCameraTarget,
                defaultCameraUp: DefaultVffCameraUp,
                defaultCameraPerspective: DefaultVffCameraPerspective,
                defaultCameraFov: DefaultVffCameraFov,
                defaultCameraOrthoHeight: DefaultVffCameraOrthoHeight,
                metaDat: metaDat,
                layer0MaterialXml: layer0MaterialXml,
                styleXml: styleXml,
                thumbnailPng: thumbnailPng,
                modelDat: modelDat,
                entries: entries);
        }
    }
}
