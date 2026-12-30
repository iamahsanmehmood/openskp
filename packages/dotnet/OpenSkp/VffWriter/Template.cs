using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace OpenSkp.VffWriter
{
    internal sealed class VffTemplateInternalOptions
    {
        public int? GuidSeed { get; set; }
        public long? SaveTime { get; set; }
        public long? DefinitionTime { get; set; }
        public byte[]? ModelGuid { get; set; }
    }

    internal sealed class ExistingDefinitionInfo
    {
        public int? Id { get; set; }
        public string Name { get; set; } = "";
        public bool IsGroup { get; set; }
        public double[]? Bounds { get; set; }
    }

    internal sealed class VffCameraState
    {
        public (double X, double Y, double Z) Eye;
        public (double X, double Y, double Z) Target;
        public (double X, double Y, double Z) Up;
        public bool Perspective;
        public double Fov;
        public double OrthoHeight;
    }

    internal sealed class VffSceneState
    {
        public string Name = "";
        public (double X, double Y, double Z) Eye;
        public (double X, double Y, double Z) Target;
        public (double X, double Y, double Z) Up;
        public bool Perspective;
        public double Fov;
        public double OrthoHeight;
        public List<int> HiddenLayers = new List<int>();
    }

    internal readonly struct VffMaterialXmlTextureSpec
    {
        public readonly double Width;
        public readonly double Height;
        public readonly string Filename;
        public readonly string Basename;

        public VffMaterialXmlTextureSpec(double width, double height, string filename, string basename)
        {
            Width = width;
            Height = height;
            Filename = filename;
            Basename = basename;
        }
    }

    /// <summary>
    /// Template document model for the VFF writer.
    /// Parses <c>model.dat</c> into a <see cref="VffRecord"/> tree, edits the sections it owns
    /// (materials, layers, definitions, root entity container, scenes, camera, and next-id counter),
    /// and re-encodes the tree without hard-coded byte offsets.
    /// </summary>
    internal sealed class VffTemplate
    {
        // -- Tags (16-bit values stored little-endian in the file) --
        public const int T_DOCUMENT = 0x01F4;
        public const int T_NEXT_ID = 0x01F5;
        public const int T_ENTITIES = 0x01F6;
        public const int T_MATERIALS = 0x01F7;
        public const int T_LAYERS = 0x01F8;
        public const int T_DEFINITIONS = 0x01F9;

        public const int T_ENTITY_BASE = 0x05DC;
        public const int T_ENTITY_ID = 0x05DE;
        public const int T_DRAWING = 0x07D0;
        public const int T_FRONT_MATERIAL = 0x07D1;
        public const int T_LAYER_REF = 0x07D2;
        public const int T_FLAGS = 0x07D3;

        public const int T_VERTICES = 0x1389;
        public const int T_EDGES = 0x138A;
        public const int T_FACES = 0x138B;
        public const int T_COMPONENTS = 0x138C;
        public const int T_CURVES = 0x1396;
        public const int T_ARC_CURVES = 0x1397;
        public const int T_TEXTS = 0x1398;
        public const int T_DIMENSIONS = 0x1399;
        public const int T_SECTION_PLANES = 0x1393;
        public const int T_GUIDE_LINES = 0x1391;
        public const int T_GUIDE_POINTS = 0x1392;
        public const int T_ACTIVE_SECTION = 0x1394;
        public const int T_ORDER = 0x138E;
        public const int T_RELATIONSHIPS = 0x139B;
        public const int T_FLAGS_CONTAINER = 0x139F;
        public const int T_BOUNDS = 0x13A0;
        public const int T_EMPTY = 0x139E;

        public const int T_VERTEX = 0x09C4;
        public const int T_POINT = 0x09C5;
        public const int T_EDGE = 0x0BB8;
        public const int T_EDGE_START = 0x0BB9;
        public const int T_EDGE_END = 0x0BBA;
        public const int T_EDGE_CURVE = 0x0BBB;
        public const int T_FACE = 0x0DAC;
        public const int T_PLANE = 0x0DAD;
        public const int T_LOOPS = 0x0DAE;
        public const int T_BACK_MATERIAL = 0x0DAF;
        public const int T_LOOP = 0x1194;
        public const int T_LOOP_EDGES = 0x1195;
        public const int T_EDGE_USE = 0x0FA0;
        public const int T_EDGE_USE_ID = 0x0FA1;
        public const int T_EDGE_USE_FORWARD = 0x0FA2;

        public const int T_MATERIAL = 0x32C8;
        public const int T_MATERIAL_OWNER = 0x32CA;
        public const int T_MATERIAL_EMPTY = 0x32CB;
        public const int T_MATERIAL_NAME = 0x32CC;
        public const int T_MATERIAL_LIST = 0x30D5;
        public const int T_MATERIAL_SECTION = 0x30D4;

        public const int T_LAYER = 0x3C8C;
        public const int T_LAYER_NAME = 0x3C8D;
        public const int T_LAYER_HIDDEN = 0x3C8E;
        public const int T_LAYER_MATERIAL = 0x3C8F;
        public const int T_LAYER_TAIL = 0x3C90;
        public const int T_LAYER_LIST = 0x3A99;
        public const int T_LAYER_SECTION = 0x3A98;

        public const int T_GROUPS = 0x138D;
        public const int T_GROUP = 0x1D4C;

        public const int T_CURVE = 0x4A38;
        public const int T_CURVE_COUNT = 0x4A39;
        public const int T_CURVE_FLAG = 0x4A3A;
        public const int T_CURVE_FIRST = 0x4A3B;
        public const int T_CURVE_LAST = 0x4A3C;
        public const int T_ARC_CURVE = 0x4C2C;
        public const int T_ARC_FRAME = 0x4C2D;

        public const int T_TEXT = 0x55F0;
        public const int T_TEXT_STRING = 0x55F1;
        public const int T_TEXT_EMPTY = 0x55FF;
        public const int T_TEXT_ZERO_A = 0x55F2;
        public const int T_TEXT_ZERO_B = 0x55F3;
        public const int T_TEXT_ANCHOR = 0x55F4;
        public const int T_TEXT_VECTOR = 0x55F5;
        public const int T_TEXT_ONE = 0x55F6;
        public const int T_TEXT_UP = 0x55F7;
        public const int T_TEXT_ZERO = 0x55F8;
        public const int T_TEXT_FONT = 0x55F9;
        public const int T_TEXT_ARROW = 0x55FA;
        public const int T_TEXT_LEADER_FLAG_A = 0x55FB;
        public const int T_TEXT_LEADER_FLAG = 0x55FC;
        public const int T_TEXT_LEADER_TYPE = 0x55FD;
        public const int T_TEXT_SCREEN = 0x55FE;

        public const int T_DIMENSION = 0x5BCC;
        public const int T_DIMENSION_HEAD = 0x59D8;
        public const int T_DIMENSION_HEAD_EMPTY = 0x59D9;
        public const int T_DIMENSION_FONT = 0x59DA;
        public const int T_DIMENSION_HEAD_FLAG = 0x59DB;
        public const int T_DIMENSION_HEAD_ARROW = 0x59DC;
        public const int T_DIM_START = 0x5BCD;
        public const int T_DIM_END = 0x5BCE;
        public const int T_DIM_NORMAL = 0x5BCF;
        public const int T_DIM_XAXIS = 0x5BD0;
        public const int T_DIM_AXIS = 0x5BD1;
        public const int T_DIM_OFFSET = 0x5BD2;
        public const int T_DIM_ZERO = 0x5BD3;
        public const int T_DIM_ARROW = 0x5BD4;
        public const int T_CONNECTION = 0x5208;
        public const int T_CONNECTION_TYPE = 0x5209;
        public const int T_CONNECTION_POINT = 0x520A;
        public const int T_CONNECTION_REF_A = 0x520B;
        public const int T_CONNECTION_REF_B = 0x520C;
        public const int T_CONNECTION_REF = 0x53FC;
        public const int T_CONNECTION_VERTEX = 0x53FD;
        public const int T_CONNECTION_PATH = 0x53FE;

        public const int T_SECTION = 0x445C;
        public const int T_SECTION_PLANE = 0x445D;
        public const int T_SECTION_NAME = 0x445E;
        public const int T_SECTION_SYMBOL = 0x445F;

        public const int T_ANNOTATION_BASE = 0x4268;
        public const int T_GUIDE_LINE = 0x4269;
        public const int T_GUIDE_BODY = 0x426A;
        public const int T_GUIDE_STIPPLE = 0x426B;
        public const int T_GUIDE_POINT = 0x426C;
        public const int T_GUIDE_POSITION = 0x426D;
        public const int T_GUIDE_ANCHOR = 0x426E;
        public const int T_GUIDE_TAIL = 0x426F;

        public const int T_RENDERING = 0x01FB;
        public const int T_SHADOWS = 0x0204;
        public const int T_AXES = 0x01FC;
        public const int T_STYLES = 0x0206;
        public const int T_CAMERA_EYE = 0x34BD;
        public const int T_CAMERA_TARGET = 0x34BE;
        public const int T_CAMERA_UP = 0x34BF;
        public const int T_CAMERA_CLIP_NEAR = 0x34C0;
        public const int T_CAMERA_CLIP_FAR = 0x34C1;
        public const int T_CAMERA_PERSPECTIVE = 0x34C2;
        public const int T_CAMERA_HEIGHT = 0x34C3;
        public const int T_CAMERA_FOV = 0x34C4;
        public const int T_CAMERA_ASPECT_RATIO = 0x34C5;
        public const int T_CAMERA_FOV_IS_HEIGHT = 0x34C6;
        public const int T_CAMERA_WINDOW_FLAG = 0x34C7;
        public const int T_CAMERA_DESCRIPTION = 0x34C8;
        public const int T_CAMERA_IMAGE_WIDTH = 0x34C9;
        public const int T_CAMERA_IS_2D = 0x34CA;
        public const int T_CAMERA_SCALE_2D = 0x34CB;
        public const int T_CAMERA_CENTER_2D_X = 0x34CC;
        public const int T_CAMERA_CENTER_2D_Y = 0x34CD;
        public const int T_CAMERA_TAIL_FLAG = 0x34CE;
        public const int T_PAGE_SELECTED = 0x6D62;
        public const int T_PAGE_NAME = 0x6F55;
        public const int T_PAGE_PROPERTIES = 0x7149;
        public const int T_PAGE_CAMERA = 0x714A;
        public const int T_PAGE_STYLE = 0x714C;
        public const int T_PAGE_RENDERING = 0x714D;
        public const int T_PAGE_SHADOWS = 0x714E;
        public const int T_PAGE_AXES = 0x714F;
        public const int T_PAGE_HIDDEN_LAYERS = 0x7150;
        public const int T_PAGE_ANIMATION = 0x7152;
        public const int T_PAGE_DISPLAY_NAME = 0x7153;
        public const int T_PAGE_TRANSITION = 0x7154;
        public const int T_PAGE_DELAY = 0x7155;
        public const int T_PAGE_THUMBNAIL_FLAG = 0x7157;
        public const int T_PAGE_FLAGS_EMPTY = 0x714B;
        public const int T_PAGE_STYLE_FLAGS = 0x715B;
        public const int T_PAGE_EMPTY_A = 0x7159;
        public const int T_PAGE_EMPTY_B = 0x7151;
        public const int T_PAGE_ENV_IBL = 0x7B0F;
        public const int T_PAGE_ENV_DRAW = 0x7B10;
        public const int T_PAGE_ENV_ROTATION = 0x7B11;
        public const int T_PAGE_ENV_REFLECTION = 0x7B12;
        public const int T_PAGE_ENV_SKY_EXPOSURE = 0x7B13;
        public const int T_PAGE_ENV_AO_ENABLE = 0x7B14;
        public const int T_PAGE_ENV_AO_DISTANCE = 0x7B15;
        public const int T_PAGE_ENV_AO_INTENSITY = 0x7B16;

        public const int T_ATTR_BLOCK = 0x05DD;
        public const int T_ATTR_LIST = 0x36B1;
        public const int T_ATTR_SET = 0x36B2;
        public const int T_ATTR_DICT = 0x36B3;
        public const int T_ATTR_EMPTY = 0x36B0;
        public const int T_ATTR_NAME = 0x36B4;
        public const int T_ATTR_ENTRIES = 0x36B5;
        public const int T_ATTR_KEY = 0x36B6;
        public const int T_ATTR_TRAILER = 0x36B7;

        public const int T_VALUE = 0x38A4;
        public const int T_VALUE_INT = 0x38A7;
        public const int T_VALUE_DOUBLE = 0x38A9;
        public const int T_VALUE_BOOL = 0x38AA;
        public const int T_VALUE_TIME = 0x38AC;
        public const int T_VALUE_STRING = 0x38AD;
        public const int T_VALUE_ARRAY = 0x38AE;
        public const int T_VALUE_LENGTH = 0x38AF;
        public const int T_VALUE_POINT3D = 0x38B4;
        public const int T_VALUE_VECTOR3D = 0x38B5;

        public const int T_CAMERA_MODEL = 0x01FA;
        public const int T_PAGES_MODEL = 0x0207;
        public const int T_CAMERA = 0x34BC;
        public const int T_PAGE_LIST = 0x6D60;
        public const int T_PAGE_ITEMS = 0x6D61;
        public const int T_PAGE = 0x7148;
        public const int T_PAGE_BASE = 0x6F54;

        public const int T_DEFINITION = 0x157C;
        public const int T_DEFINITION_CONTAINER = 0x1388;
        public const int T_DEFINITION_GUID = 0x157D;
        public const int T_DEFINITION_NAME = 0x157E;
        public const int T_DEFINITION_DESCRIPTION = 0x157F;
        public const int T_DEFINITION_SOURCE = 0x1580;
        public const int T_DEFINITION_TIMESTAMP = 0x1581;
        public const int T_DEFINITION_FLAG = 0x1582;
        public const int T_DEFINITION_KIND = 0x1583;
        public const int T_DEFINITION_THUMBNAIL = 0x1585;
        public const int T_DEFINITION_BEHAVIOUR = 0x1B58;
        public const int T_DEFINITION_ALWAYS_FACE_CAMERA = 0x1B5D;
        public const int T_DEFINITION_SHADOWS_FACE_SUN = 0x1B5E;
        public const int T_DEFINITION_LIST = 0x1771;
        public const int T_DEFINITION_SECTION = 0x1770;

        public const int T_THUMBNAIL = 0x251C;
        public const int T_THUMBNAIL_CAMERA = 0x251D;
        public const int T_THUMBNAIL_IMAGE = 0x251E;
        public const int T_FILE_REF = 0x2328;
        public const int T_FILE_REF_FORMAT = 0x2329;
        public const int T_FILE_REF_PATH = 0x232A;
        public const int T_FILE_REF_QUALITY = 0x232C;
        public const int T_SCHEMA_ENTRY = 0x6784;
        public const int T_SCHEMA_SOURCE_DIR = 0x6785;
        public const int T_SCHEMA_NAME = 0x6786;
        public const int T_SCHEMA_ARCHIVE_PATH = 0x6787;

        public const int T_INSTANCE = 0x1964;
        public const int T_INSTANCE_NAME = 0x1965;
        public const int T_INSTANCE_TRANSFORM = 0x1966;
        public const int T_INSTANCE_DEFINITION = 0x1967;
        public const int T_INSTANCE_GUID = 0x1968;

        public const int T_RELATIONSHIP_GROUP = 0x639F;
        public const int T_RELATIONSHIP_LIST = 0x63A0;

        public const int T_META = 0x0064;
        public const int T_META_GUID = 0x0066;
        public const int T_META_HISTORY = 0x0078;
        public const int T_META_HISTORY_INNER = 0x00C8;
        public const int T_META_HISTORY_ENTRY = 0x00C9;
        public const int T_META_HISTORY_ITEM = 0x00CA;
        public const int T_META_HISTORY_TIME = 0x00CC;

        public static readonly HashSet<int> ModelContainers = new HashSet<int>
        {
            T_DOCUMENT,
            T_NEXT_ID,
            0x03E8,
            T_ENTITIES,
            T_MATERIALS,
            T_MATERIAL_SECTION,
            T_MATERIAL_LIST,
            T_MATERIAL,
            T_ENTITY_BASE,
            T_LAYERS,
            T_LAYER_SECTION,
            T_LAYER_LIST,
            T_LAYER,
            T_DEFINITIONS,
            T_DEFINITION_SECTION,
            T_DEFINITION_LIST,
            T_DEFINITION_CONTAINER,
            T_CAMERA_MODEL,
            T_CAMERA,
            T_PAGES_MODEL,
            T_PAGE_LIST,
            T_PAGE_ITEMS,
            T_PAGE,
            T_PAGE_BASE,
            T_VERTICES,
            T_EDGES,
            T_FACES,
            T_COMPONENTS,
            T_GROUPS,
            T_CURVES,
            T_ARC_CURVES,
            T_TEXTS,
            T_DIMENSIONS,
            T_SECTION_PLANES,
            T_GUIDE_LINES,
            T_GUIDE_POINTS,
            T_RELATIONSHIPS,
        };

        public static readonly HashSet<int> MetaContainers = new HashSet<int>
        {
            T_META,
            T_META_HISTORY,
            T_META_HISTORY_INNER,
            T_META_HISTORY_ENTRY,
            T_META_HISTORY_ITEM,
        };

        internal static readonly int[] PoolTags =
        {
            T_VERTICES,
            T_CURVES,
            T_ARC_CURVES,
            T_EDGES,
            T_FACES,
            T_COMPONENTS,
            T_GROUPS,
            T_GUIDE_LINES,
            T_GUIDE_POINTS,
            T_SECTION_PLANES,
            T_TEXTS,
            T_DIMENSIONS,
        };

        internal static readonly HashSet<int> PoolTagSet = new HashSet<int>(PoolTags);

        private const int FolderMaxLength = 80;
        private const string FolderUnsafeChars = "*<>:|?/\\\"\t\n\r";
        private static readonly Regex DrivePrefixRegex = new Regex("^[A-Za-z]:", RegexOptions.Compiled);

        public readonly VffTemplateInternalOptions Options;
        private int _guidCounter;

        public byte[] Header { get; private set; } = Array.Empty<byte>();
        public int HeaderOffset { get; private set; }
        public List<VffZipEntry> Entries { get; private set; } = new List<VffZipEntry>();
        private readonly Dictionary<string, VffZipEntry> _byName = new Dictionary<string, VffZipEntry>(StringComparer.Ordinal);
        public VffRecord Document { get; private set; } = null!;
        public readonly Dictionary<int, VffRecord> Sections = new Dictionary<int, VffRecord>();
        public int NextId { get; private set; }

        public readonly Dictionary<string, int> Layers = new Dictionary<string, int>(StringComparer.Ordinal);
        public readonly Dictionary<int, string> LayerIds = new Dictionary<int, string>();
        private readonly Dictionary<string, string> _layerNames = new Dictionary<string, string>(StringComparer.Ordinal);

        public readonly Dictionary<string, int> Materials = new Dictionary<string, int>(StringComparer.Ordinal);
        public readonly Dictionary<int, string> MaterialIds = new Dictionary<int, string>();
        private readonly Dictionary<string, string> _materialNames = new Dictionary<string, string>(StringComparer.Ordinal);
        public readonly Dictionary<int, (double Width, double Height)> TextureSizes = new Dictionary<int, (double, double)>();
        public readonly List<string> MaterialFolders = new List<string>();
        private readonly HashSet<string> _materialFolderKeys = new HashSet<string>(StringComparer.Ordinal);

        public int? DefaultLayerId { get; private set; }
        private (byte R, byte G, byte B) _defaultLayerColor = BlankDocumentVffBuilder.DefaultVffNewLayerColorRgb;
        private byte[]? _thumbnailPng;
        public int? FontId { get; private set; }
        public int? StyleId { get; private set; }
        public readonly List<VffSceneState> Scenes = new List<VffSceneState>();
        public VffCameraState? Camera { get; private set; }
        public readonly List<ExistingDefinitionInfo> Definitions = new List<ExistingDefinitionInfo>();
        public readonly List<VffZipEntry> NewEntries = new List<VffZipEntry>();
        private readonly HashSet<string> _entryNames = new HashSet<string>(StringComparer.Ordinal);

        public VffTemplate(BlankDocumentVff blankDoc, VffTemplateInternalOptions? options = null)
        {
            Options = CloneOptions(options);
            InitFromBlankDocument(blankDoc);
        }

        public VffTemplate(byte[] source, VffTemplateInternalOptions? options = null)
        {
            Options = CloneOptions(options);
            int zipOffset = VffArchive.FindSubarray(source, VffArchive.ZipLocal);
            if (zipOffset < 0)
            {
                throw new InvalidOperationException("not a VFF file: no embedded ZIP archive");
            }
            int hOffset = VffArchive.HeaderOffset(source);
            Header = new byte[zipOffset];
            Buffer.BlockCopy(source, 0, Header, 0, zipOffset);
            Entries = VffArchive.EntriesOf(source);
            for (int i = 0; i < Entries.Count; i++)
            {
                _byName[Entries[i].Name] = Entries[i];
            }
            if (!_byName.TryGetValue("model.dat", out var modelEntry))
            {
                throw new InvalidOperationException("template has no model.dat");
            }
            var top = VffTlv.ParseRecords(modelEntry.Data, ModelContainers);
            if (top.Count != 1 || top[0].Tag != T_DOCUMENT)
            {
                throw new InvalidOperationException("template model.dat is not a single 0x01f4 document");
            }
            Document = top[0];
            if (Document.Children != null)
            {
                for (int i = 0; i < Document.Children.Count; i++)
                {
                    var child = Document.Children[i];
                    if (!Sections.ContainsKey(child.Tag))
                    {
                        Sections[child.Tag] = child;
                    }
                }
            }
            int[] required = { T_NEXT_ID, T_ENTITIES, T_MATERIALS, T_LAYERS, T_DEFINITIONS };
            for (int i = 0; i < required.Length; i++)
            {
                if (!Sections.ContainsKey(required[i]))
                {
                    throw new InvalidOperationException(
                        $"template is missing the 0x{required[i]:x4} section this writer edits");
                }
            }
            HeaderOffset = hOffset;
            NextId = ReadNextId();
            for (int i = 0; i < Entries.Count; i++)
            {
                string name = Entries[i].Name;
                if (name.StartsWith("materials/", StringComparison.Ordinal)
                    && name.EndsWith("/material.xml", StringComparison.Ordinal))
                {
                    string[] parts = name.Split('/');
                    if (parts.Length >= 2)
                    {
                        string folder = parts[1];
                        MaterialFolders.Add(folder);
                        _materialFolderKeys.Add(folder.ToLowerInvariant());
                    }
                }
            }
            ReadLayers();
            ReadMaterials();
            foreach (int lid in Layers.Values)
            {
                DefaultLayerId = lid;
                break;
            }
            FontId = ReadFontId();
            StyleId = ReadStyleId();
            ReadDefinitions();
            foreach (string k in _byName.Keys)
            {
                _entryNames.Add(k);
            }
        }

        private static VffTemplateInternalOptions CloneOptions(VffTemplateInternalOptions? options)
        {
            if (options == null) return new VffTemplateInternalOptions();
            return new VffTemplateInternalOptions
            {
                GuidSeed = options.GuidSeed,
                SaveTime = options.SaveTime,
                DefinitionTime = options.DefinitionTime,
                ModelGuid = options.ModelGuid != null ? (byte[])options.ModelGuid.Clone() : null,
            };
        }

        private void InitFromBlankDocument(BlankDocumentVff doc)
        {
            Header = new byte[doc.Header.Length];
            Buffer.BlockCopy(doc.Header, 0, Header, 0, doc.Header.Length);
            HeaderOffset = doc.HeaderVffOffset;
            Entries = new List<VffZipEntry>(doc.Entries);
            for (int i = 0; i < Entries.Count; i++)
            {
                _byName[Entries[i].Name] = Entries[i];
                _entryNames.Add(Entries[i].Name);
            }
            var top = VffTlv.ParseRecords(doc.ModelDat, ModelContainers);
            Document = top[0];
            if (Document.Children != null)
            {
                for (int i = 0; i < Document.Children.Count; i++)
                {
                    var child = Document.Children[i];
                    if (!Sections.ContainsKey(child.Tag))
                    {
                        Sections[child.Tag] = child;
                    }
                }
            }
            NextId = doc.InitialNextId;
            Layers[doc.DefaultLayerName] = doc.DefaultLayerId;
            LayerIds[doc.DefaultLayerId] = doc.DefaultLayerName;
            _layerNames[doc.DefaultLayerName.ToLowerInvariant()] = doc.DefaultLayerName;
            MaterialFolders.Add(doc.DefaultLayerMaterialFolder);
            _materialFolderKeys.Add(doc.DefaultLayerMaterialFolder.ToLowerInvariant());
            DefaultLayerId = doc.DefaultLayerId;
            _defaultLayerColor = doc.DefaultNewLayerRgb;
            _thumbnailPng = doc.ThumbnailPng;
            FontId = doc.DefaultFontId;
            StyleId = doc.DefaultStyleId;
        }

        // -- Small record constructors --

        internal static VffRecord EntityBase(int? entityId, VffRecord? attributes = null)
        {
            var children = new List<VffRecord>(2);
            if (entityId.HasValue)
            {
                children.Add(VffTlv.Record(T_ENTITY_ID, VffTlv.Varint(entityId.Value)));
            }
            if (attributes != null)
            {
                children.Add(attributes);
            }
            return new VffRecord(T_ENTITY_BASE, null, children);
        }

        internal static VffRecord DrawingRecord(
            int? entityId,
            int? material = null,
            int? layer = null,
            int flags = 0x06,
            VffRecord? attributes = null)
        {
            var children = new List<VffRecord>(4) { EntityBase(entityId, attributes) };
            if (material.HasValue && material.Value != 0)
            {
                children.Add(VffTlv.Record(T_FRONT_MATERIAL, VffTlv.Varint(material.Value)));
            }
            if (layer.HasValue && layer.Value != 0)
            {
                children.Add(VffTlv.Record(T_LAYER_REF, VffTlv.Varint(layer.Value)));
            }
            if (flags != 0)
            {
                children.Add(VffTlv.Record(T_FLAGS, VffTlv.U8(flags)));
            }
            return new VffRecord(T_DRAWING, null, children);
        }

        private static VffRecord MaterialRecord(int entityId, string name, int owner, VffRecord? attributes = null)
        {
            return new VffRecord(T_MATERIAL, null, new List<VffRecord>
            {
                EntityBase(entityId, attributes),
                VffTlv.Record(T_MATERIAL_NAME, VffTlv.Utf8Encode(name)),
                VffTlv.Record(T_MATERIAL_OWNER, VffTlv.U8(owner)),
                VffTlv.Record(T_MATERIAL_EMPTY),
            });
        }

        private static VffRecord DefinitionThumbnail()
        {
            var eye = BlankDocumentVffBuilder.DefaultVffThumbnailCameraEye;
            var target = BlankDocumentVffBuilder.DefaultVffThumbnailCameraTarget;
            var up = BlankDocumentVffBuilder.DefaultVffThumbnailCameraUp;
            var camera = new VffRecord(T_CAMERA, null, new List<VffRecord>
            {
                VffTlv.Record(T_CAMERA_EYE, VffTlv.F64s(eye.X, eye.Y, eye.Z)),
                VffTlv.Record(T_CAMERA_TARGET, VffTlv.F64s(target.X, target.Y, target.Z)),
                VffTlv.Record(T_CAMERA_UP, VffTlv.F64s(up.X, up.Y, up.Z)),
                VffTlv.Record(T_CAMERA_CLIP_NEAR, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_CLIP_FAR, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_PERSPECTIVE, VffTlv.U8(1)),
                VffTlv.Record(T_CAMERA_FOV, VffTlv.F64s(BlankDocumentVffBuilder.DefaultVffThumbnailCameraFov)),
                VffTlv.Record(T_CAMERA_HEIGHT, VffTlv.F64s(BlankDocumentVffBuilder.DefaultVffThumbnailCameraOrthoHeight)),
                VffTlv.Record(T_CAMERA_ASPECT_RATIO, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_FOV_IS_HEIGHT, VffTlv.U8(1)),
                VffTlv.Record(T_CAMERA_WINDOW_FLAG, VffTlv.U8(0)),
                VffTlv.Record(T_CAMERA_DESCRIPTION),
                VffTlv.Record(T_CAMERA_IMAGE_WIDTH, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_IS_2D, VffTlv.U8(0)),
                VffTlv.Record(T_CAMERA_SCALE_2D, VffTlv.F64s(BlankDocumentVffBuilder.DefaultVffThumbnailCameraScale2D)),
                VffTlv.Record(T_CAMERA_CENTER_2D_X, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_CENTER_2D_Y, VffTlv.F64s(0.0)),
                VffTlv.Record(T_CAMERA_TAIL_FLAG, VffTlv.U8(0)),
            });
            return new VffRecord(T_DEFINITION_THUMBNAIL, null, new List<VffRecord>
            {
                new VffRecord(T_THUMBNAIL, null, new List<VffRecord>
                {
                    new VffRecord(T_THUMBNAIL_CAMERA, null, new List<VffRecord> { camera }),
                }),
            });
        }

        private static VffRecord DefinitionRecord(
            VffRecord container,
            string name,
            byte[] guid,
            uint timestamp,
            int kind = 0,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            var behaviour = new VffRecord(T_DEFINITION_BEHAVIOUR, null, new List<VffRecord>
            {
                VffTlv.Record(0x1B59, VffTlv.U32(0u)),
                VffTlv.Record(0x1B5A, VffTlv.U32(0u)),
                VffTlv.Record(0x1B5B, VffTlv.U8(0)),
                VffTlv.Record(0x1B5C, VffTlv.U8(0)),
                VffTlv.Record(T_DEFINITION_ALWAYS_FACE_CAMERA, VffTlv.U8(alwaysFacesCamera ? 1 : 0)),
                VffTlv.Record(T_DEFINITION_SHADOWS_FACE_SUN, VffTlv.U8(shadowsFaceSun ? 1 : 0)),
            });
            return new VffRecord(T_DEFINITION, null, new List<VffRecord>
            {
                container,
                VffTlv.Record(T_DEFINITION_GUID, guid),
                VffTlv.Record(T_DEFINITION_NAME, EncodeStringChecked(name, "definition name")),
                VffTlv.Record(T_DEFINITION_DESCRIPTION),
                VffTlv.Record(T_DEFINITION_SOURCE),
                VffTlv.Record(T_DEFINITION_FLAG, VffTlv.U8(0)),
                VffTlv.Record(T_DEFINITION_KIND, VffTlv.U32((uint)kind)),
                VffTlv.Record(T_DEFINITION_TIMESTAMP, VffTlv.U32(timestamp)),
                behaviour,
                DefinitionThumbnail(),
            });
        }

        internal static VffRecord EmptyRelationships()
        {
            return new VffRecord(T_RELATIONSHIPS, null, new List<VffRecord>
            {
                new VffRecord(T_RELATIONSHIP_GROUP, null, new List<VffRecord>
                {
                    VffTlv.Record(T_RELATIONSHIP_LIST),
                }),
            });
        }

        internal static VffRecord NewIdListTag(IEnumerable<int> ids) => VffTlv.Record(T_ORDER, VffTlv.IdList(ids));

        internal static List<int> DecodeIdList(byte[] payload)
        {
            var ids = new List<int>();
            int pos = 0;
            while (pos < payload.Length)
            {
                int width = payload[pos];
                if (width < 1 || width > 8 || pos + 1 + width > payload.Length)
                {
                    throw new InvalidOperationException("malformed entity order list");
                }
                var slice = new byte[width];
                Buffer.BlockCopy(payload, pos + 1, slice, 0, width);
                ids.Add(VffTlv.ReadVarint(slice));
                pos += 1 + width;
            }
            return ids;
        }

        private static int? IdentityOf(VffRecord rec)
        {
            if (rec.Tag != T_ENTITY_BASE) return null;
            var identifier = rec.Child(T_ENTITY_ID);
            return identifier == null ? (int?)null : VffTlv.ReadVarint(identifier.Payload);
        }

        private static int? FindEntityId(VffRecord rec)
        {
            if (rec.Children == null) return null;
            for (int i = 0; i < rec.Children.Count; i++)
            {
                int? id = IdentityOf(rec.Children[i]);
                if (id.HasValue) return id;
            }
            return null;
        }

        // -- Attribute dictionaries --

        internal static byte[] EncodeStringChecked(string text, string context)
        {
            try
            {
                return VffTlv.Utf8Encode(text);
            }
            catch (ArgumentException)
            {
                throw new SkpWriteException($"{context} contains an unpaired UTF-16 surrogate");
            }
        }

        internal static VffRecord AttributeValueRecord(object? value, int depth = 0)
        {
            if (depth > 64)
            {
                throw new SkpWriteException("attribute array nesting exceeds maximum depth");
            }
            var children = new List<VffRecord>(1);
            if (value == null || value is AttrNull)
            {
                // Empty 0x38A4 container represents null.
            }
            else if (value is bool bVal)
            {
                children.Add(VffTlv.Record(T_VALUE_BOOL, VffTlv.U8(bVal ? 1 : 0)));
            }
            else if (value is AttrBool ab)
            {
                children.Add(VffTlv.Record(T_VALUE_BOOL, VffTlv.U8(ab.Value ? 1 : 0)));
            }
            else if (value is string sVal)
            {
                children.Add(VffTlv.Record(T_VALUE_STRING, EncodeStringChecked(sVal, "attribute string")));
            }
            else if (value is AttrString astr)
            {
                children.Add(VffTlv.Record(T_VALUE_STRING, EncodeStringChecked(astr.Value, "attribute string")));
            }
            else if (value is int iVal)
            {
                children.Add(VffTlv.Record(T_VALUE_INT, VffTlv.I32(iVal)));
            }
            else if (value is AttrInt32 ai)
            {
                children.Add(VffTlv.Record(T_VALUE_INT, VffTlv.I32(ai.Value)));
            }
            else if (value is long lVal)
            {
                if (lVal < int.MinValue || lVal > int.MaxValue)
                {
                    throw new SkpWriteException("attribute integers must fit a signed 32-bit value");
                }
                children.Add(VffTlv.Record(T_VALUE_INT, VffTlv.I32((int)lVal)));
            }
            else if (value is double dVal)
            {
                if (!VffTlv.IsFinite(dVal))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_DOUBLE, VffTlv.F64s(dVal)));
            }
            else if (value is float fVal)
            {
                if (!VffTlv.IsFinite(fVal))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_DOUBLE, VffTlv.F64s(fVal)));
            }
            else if (value is AttrDouble ad)
            {
                if (!VffTlv.IsFinite(ad.Value))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_DOUBLE, VffTlv.F64s(ad.Value)));
            }
            else if (value is AttrTimestamp at)
            {
                children.Add(VffTlv.Record(T_VALUE_TIME, VffTlv.U32(at.Value)));
            }
            else if (value is AttrLength al)
            {
                if (!VffTlv.IsFinite(al.Inches))
                {
                    throw new SkpWriteException("attribute Length values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_LENGTH, VffTlv.F64s(al.Inches)));
            }
            else if (value is AttrPoint3d ap)
            {
                if (!VffTlv.IsFinite(ap.X) || !VffTlv.IsFinite(ap.Y) || !VffTlv.IsFinite(ap.Z))
                {
                    throw new SkpWriteException("attribute Point3d values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_POINT3D, VffTlv.F64s(ap.X, ap.Y, ap.Z)));
            }
            else if (value is AttrVector3d av)
            {
                if (!VffTlv.IsFinite(av.X) || !VffTlv.IsFinite(av.Y) || !VffTlv.IsFinite(av.Z))
                {
                    throw new SkpWriteException("attribute Vector3d values must be finite");
                }
                children.Add(VffTlv.Record(T_VALUE_VECTOR3D, VffTlv.F64s(av.X, av.Y, av.Z)));
            }
            else if (value is AttrArray arr)
            {
                var items = new List<VffRecord>(arr.Items.Count);
                for (int i = 0; i < arr.Items.Count; i++)
                {
                    items.Add(AttributeValueRecord(arr.Items[i], depth + 1));
                }
                children.Add(new VffRecord(T_VALUE_ARRAY, null, items));
            }
            else if (value is IList list)
            {
                var items = new List<VffRecord>(list.Count);
                for (int i = 0; i < list.Count; i++)
                {
                    items.Add(AttributeValueRecord(list[i], depth + 1));
                }
                children.Add(new VffRecord(T_VALUE_ARRAY, null, items));
            }
            else
            {
                throw new SkpWriteException($"unsupported attribute value type: {value.GetType().Name}");
            }
            return new VffRecord(T_VALUE, null, children);
        }

        internal static VffRecord AttributeDictionaryRecord(AttributeDict dict)
        {
            var pairs = new List<VffRecord>();
            foreach (var kv in dict.GetEntries())
            {
                pairs.Add(VffTlv.Record(T_ATTR_KEY, EncodeStringChecked(kv.Key, "attribute key")));
                pairs.Add(AttributeValueRecord(kv.Value, 0));
            }
            return new VffRecord(T_ATTR_DICT, null, new List<VffRecord>
            {
                VffTlv.Record(T_ATTR_EMPTY),
                VffTlv.Record(T_ATTR_NAME, EncodeStringChecked(dict.DictName, "attribute dictionary name")),
                new VffRecord(T_ATTR_ENTRIES, null, pairs),
                VffTlv.Record(T_ATTR_TRAILER, VffTlv.U32(0u)),
            });
        }

        internal static VffRecord? AttributeContainerRecord(
            IReadOnlyList<AttributeDict>? attributeDicts = null,
            VffRecord? uv = null)
        {
            int count = attributeDicts?.Count ?? 0;
            if (uv == null && count == 0) return null;
            var children = new List<VffRecord>(count + (uv != null ? 1 : 0));
            if (attributeDicts != null)
            {
                for (int i = 0; i < attributeDicts.Count; i++)
                {
                    children.Add(AttributeDictionaryRecord(attributeDicts[i]));
                }
            }
            if (uv != null)
            {
                children.Add(uv);
            }
            return new VffRecord(T_ATTR_BLOCK, null, new List<VffRecord>
            {
                new VffRecord(T_ATTR_LIST, null, new List<VffRecord>
                {
                    new VffRecord(T_ATTR_SET, null, children),
                }),
            });
        }

        // -- Material XML & archive folder naming --

        private static string XmlNumber(double value)
        {
            string text = value.ToString("F6", CultureInfo.InvariantCulture).TrimEnd('0').TrimEnd('.');
            return text.Length > 0 ? text : "0";
        }

        private static string PbrBlock(double xScale, double yScale)
        {
            return $"    <mat:pbrMR xScale=\"{XmlNumber(xScale)}\" yScale=\"{XmlNumber(yScale)}\">\n"
                + "      <mat:enable_metalness>0</mat:enable_metalness>\n"
                + "      <mat:enable_roughness>0</mat:enable_roughness>\n"
                + "      <mat:enable_normal>0</mat:enable_normal>\n"
                + "      <mat:enable_occlusion>0</mat:enable_occlusion>\n"
                + "      <mat:metallicFactor>1</mat:metallicFactor>\n"
                + "      <mat:roughnessFactor>1</mat:roughnessFactor>\n"
                + "      <mat:normalMapStyle>1</mat:normalMapStyle>\n"
                + "      <mat:normalScale>1</mat:normalScale>\n"
                + "      <mat:occlusionStrength>1</mat:occlusionStrength>\n"
                + "      <mat:baseColorFactor>4294967295</mat:baseColorFactor>\n"
                + "    </mat:pbrMR>\n";
        }

        public static void ValidateXmlName(string name, string kind)
        {
            for (int i = 0; i < name.Length; i++)
            {
                char ch = name[i];
                if (char.IsHighSurrogate(ch))
                {
                    if (i + 1 >= name.Length || !char.IsLowSurrogate(name[i + 1]))
                    {
                        throw new SkpWriteException($"{kind} name contains a character XML cannot hold: unpaired surrogate");
                    }
                    i++;
                    continue;
                }
                if (char.IsLowSurrogate(ch))
                {
                    throw new SkpWriteException($"{kind} name contains a character XML cannot hold: unpaired surrogate");
                }
                if ((ch < 0x20 && ch != '\t' && ch != '\n' && ch != '\r') || ch == 0xFFFE || ch == 0xFFFF)
                {
                    throw new SkpWriteException($"{kind} name contains a character XML cannot hold: U+{(int)ch:X4}");
                }
            }
        }

        private static uint PackedAverage((byte R, byte G, byte B) rgb)
        {
            return (0xFFu << 24) | ((uint)rgb.B << 16) | ((uint)rgb.G << 8) | rgb.R;
        }

        internal static string XmlDouble(double value)
        {
            if (value == 0.0) return "0";
            string sign = value < 0.0 ? "-" : "";
            string text = Math.Abs(value).ToString("R", CultureInfo.InvariantCulture);
            string mant = text;
            int exp10 = 0;
            int eIdx = text.IndexOfAny(new[] { 'e', 'E' });
            if (eIdx >= 0)
            {
                mant = text.Substring(0, eIdx);
                exp10 = int.Parse(text.Substring(eIdx + 1), CultureInfo.InvariantCulture);
            }
            int dotIdx = mant.IndexOf('.');
            string digits;
            if (dotIdx >= 0)
            {
                digits = mant.Substring(0, dotIdx) + mant.Substring(dotIdx + 1);
                exp10 += dotIdx - 1;
            }
            else
            {
                digits = mant;
                exp10 += mant.Length - 1;
            }
            int leading = 0;
            while (leading < digits.Length && digits[leading] == '0') leading++;
            digits = digits.Substring(leading).TrimEnd('0');
            exp10 -= leading;
            if (digits.Length == 0) return "0";
            if (exp10 >= -4 && exp10 < 16)
            {
                if (exp10 < 0) return $"{sign}0.{new string('0', -exp10 - 1)}{digits}";
                int pos = exp10 + 1;
                if (pos >= digits.Length) return $"{sign}{digits}{new string('0', pos - digits.Length)}";
                return $"{sign}{digits.Substring(0, pos)}.{digits.Substring(pos)}";
            }
            string eSign = exp10 >= 0 ? "+" : "-";
            int eAbs = Math.Abs(exp10);
            if (digits.Length == 1) return $"{sign}{digits}e{eSign}{eAbs.ToString(CultureInfo.InvariantCulture)}";
            return $"{sign}{digits[0]}.{digits.Substring(1)}e{eSign}{eAbs.ToString(CultureInfo.InvariantCulture)}";
        }

        private static string XmlCdata(string value)
        {
            return $"<![CDATA[{value.Replace("]]>", "]]]]><![CDATA[>")}]]>";
        }

        private static string XmlAttrValueLine(
            object? value,
            string tag,
            string keyAttr,
            string indent,
            int depth = 0)
        {
            if (depth > 64)
            {
                throw new SkpWriteException("attribute array nesting exceeds maximum depth");
            }
            if (value == null || value is AttrNull)
            {
                return $"{indent}<{tag}{keyAttr} type=\"0\"/>\n";
            }
            if (value is bool bVal)
            {
                return $"{indent}<{tag}{keyAttr} type=\"7\">{(bVal ? 1 : 0)}</{tag}>\n";
            }
            if (value is AttrBool ab)
            {
                return $"{indent}<{tag}{keyAttr} type=\"7\">{(ab.Value ? 1 : 0)}</{tag}>\n";
            }
            if (value is string sVal)
            {
                ValidateXmlName(sVal, "attribute string");
                return $"{indent}<{tag}{keyAttr} type=\"10\">{XmlCdata(sVal)}</{tag}>\n";
            }
            if (value is AttrString astr)
            {
                ValidateXmlName(astr.Value, "attribute string");
                return $"{indent}<{tag}{keyAttr} type=\"10\">{XmlCdata(astr.Value)}</{tag}>\n";
            }
            if (value is int iVal)
            {
                return $"{indent}<{tag}{keyAttr} type=\"4\">{iVal.ToString(CultureInfo.InvariantCulture)}</{tag}>\n";
            }
            if (value is AttrInt32 ai)
            {
                return $"{indent}<{tag}{keyAttr} type=\"4\">{ai.Value.ToString(CultureInfo.InvariantCulture)}</{tag}>\n";
            }
            if (value is long lVal)
            {
                if (lVal < int.MinValue || lVal > int.MaxValue)
                {
                    throw new SkpWriteException("attribute integers must fit a signed 32-bit value");
                }
                return $"{indent}<{tag}{keyAttr} type=\"4\">{((int)lVal).ToString(CultureInfo.InvariantCulture)}</{tag}>\n";
            }
            if (value is double dVal)
            {
                if (!VffTlv.IsFinite(dVal))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"6\">{XmlDouble(dVal)}</{tag}>\n";
            }
            if (value is float fVal)
            {
                if (!VffTlv.IsFinite(fVal))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"6\">{XmlDouble(fVal)}</{tag}>\n";
            }
            if (value is AttrDouble ad)
            {
                if (!VffTlv.IsFinite(ad.Value))
                {
                    throw new SkpWriteException("attribute Float values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"6\">{XmlDouble(ad.Value)}</{tag}>\n";
            }
            if (value is AttrTimestamp at)
            {
                return $"{indent}<{tag}{keyAttr} type=\"9\">{at.Value.ToString(CultureInfo.InvariantCulture)}</{tag}>\n";
            }
            if (value is AttrLength al)
            {
                if (!VffTlv.IsFinite(al.Inches))
                {
                    throw new SkpWriteException("attribute Length values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"12\">{XmlDouble(al.Inches)}</{tag}>\n";
            }
            if (value is AttrPoint3d ap)
            {
                if (!VffTlv.IsFinite(ap.X) || !VffTlv.IsFinite(ap.Y) || !VffTlv.IsFinite(ap.Z))
                {
                    throw new SkpWriteException("attribute Point3d values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"17\">\n"
                    + $"{indent}  <point x=\"{XmlDouble(ap.X)}\" y=\"{XmlDouble(ap.Y)}\" z=\"{XmlDouble(ap.Z)}\"/>\n"
                    + $"{indent}</{tag}>\n";
            }
            if (value is AttrVector3d av)
            {
                if (!VffTlv.IsFinite(av.X) || !VffTlv.IsFinite(av.Y) || !VffTlv.IsFinite(av.Z))
                {
                    throw new SkpWriteException("attribute Vector3d values must be finite");
                }
                return $"{indent}<{tag}{keyAttr} type=\"18\">\n"
                    + $"{indent}  <vector x=\"{XmlDouble(av.X)}\" y=\"{XmlDouble(av.Y)}\" z=\"{XmlDouble(av.Z)}\"/>\n"
                    + $"{indent}</{tag}>\n";
            }
            if (value is AttrArray arr)
            {
                if (arr.Items.Count == 0)
                {
                    return $"{indent}<{tag}{keyAttr} type=\"11\" count=\"0\"/>\n";
                }
                var sb = new StringBuilder();
                sb.Append($"{indent}<{tag}{keyAttr} type=\"11\" count=\"{arr.Items.Count.ToString(CultureInfo.InvariantCulture)}\">\n");
                for (int i = 0; i < arr.Items.Count; i++)
                {
                    sb.Append(XmlAttrValueLine(arr.Items[i], "value", "", indent + "  ", depth + 1));
                }
                sb.Append($"{indent}</{tag}>\n");
                return sb.ToString();
            }
            if (value is IList list)
            {
                if (list.Count == 0)
                {
                    return $"{indent}<{tag}{keyAttr} type=\"11\" count=\"0\"/>\n";
                }
                var sb = new StringBuilder();
                sb.Append($"{indent}<{tag}{keyAttr} type=\"11\" count=\"{list.Count.ToString(CultureInfo.InvariantCulture)}\">\n");
                for (int i = 0; i < list.Count; i++)
                {
                    sb.Append(XmlAttrValueLine(list[i], "value", "", indent + "  ", depth + 1));
                }
                sb.Append($"{indent}</{tag}>\n");
                return sb.ToString();
            }
            throw new SkpWriteException($"unsupported attribute value type: {value.GetType().Name}");
        }

        private static string MaterialAttributeDictionariesXml(IReadOnlyList<AttributeDict>? attributeDicts)
        {
            if (attributeDicts == null || attributeDicts.Count == 0) return "";
            var sb = new StringBuilder();
            sb.Append($"    <n0:AttributeDictionaries count=\"{attributeDicts.Count.ToString(CultureInfo.InvariantCulture)}\">\n");
            for (int i = 0; i < attributeDicts.Count; i++)
            {
                var dict = attributeDicts[i];
                ValidateXmlName(dict.DictName, "attribute dictionary");
                var pairs = new List<KeyValuePair<string, object>>();
                foreach (var kv in dict.GetEntries())
                {
                    pairs.Add(kv);
                }
                if (pairs.Count == 0)
                {
                    sb.Append($"      <n0:AttributeDictionary name=\"{BlankDocumentVffBuilder.EscapeXmlAttr(dict.DictName)}\" count=\"0\"/>\n");
                    continue;
                }
                sb.Append($"      <n0:AttributeDictionary name=\"{BlankDocumentVffBuilder.EscapeXmlAttr(dict.DictName)}\" count=\"{pairs.Count.ToString(CultureInfo.InvariantCulture)}\">\n");
                for (int j = 0; j < pairs.Count; j++)
                {
                    string keyStr = pairs[j].Key;
                    ValidateXmlName(keyStr, "attribute key");
                    sb.Append(XmlAttrValueLine(
                        pairs[j].Value,
                        "n0:Attribute",
                        $" key=\"{BlankDocumentVffBuilder.EscapeXmlAttr(keyStr)}\"",
                        "        ",
                        0));
                }
                sb.Append("      </n0:AttributeDictionary>\n");
            }
            sb.Append("    </n0:AttributeDictionaries>\n");
            return sb.ToString();
        }

        public static byte[] MaterialXml(
            string name,
            (byte R, byte G, byte B) rgb,
            bool layerColor = false,
            double opacity = 1.0,
            VffMaterialXmlTextureSpec? texture = null,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            ValidateXmlName(name, "material");
            string promo = layerColor ? "0" : "2";
            double clampedOpacity = Math.Min(Math.Max(opacity, 0.0), 1.0);
            string transAttr = clampedOpacity >= 1.0 ? "0.5" : XmlNumber(1.0 - clampedOpacity);
            string useTrans = clampedOpacity >= 1.0 ? "0" : "1";

            string typeAttr;
            string hasTexture;
            string block;
            if (!texture.HasValue)
            {
                typeAttr = "0";
                hasTexture = "0";
                block = PbrBlock(1.0, 1.0);
            }
            else
            {
                var tex = texture.Value;
                ValidateXmlName(tex.Filename, "texture file");
                ValidateXmlName(tex.Basename, "texture file");
                uint packed = PackedAverage(rgb);
                typeAttr = "1";
                hasTexture = "1";
                block =
                    $"    <mat:texture textureFilename=\"{BlankDocumentVffBuilder.EscapeXmlAttr(tex.Filename)}\" "
                    + $"xScale=\"{XmlNumber(tex.Width)}\" yScale=\"{XmlNumber(tex.Height)}\" "
                    + $"avgColor=\"{packed.ToString(CultureInfo.InvariantCulture)}\">\n"
                    + "      <mat:images>\n"
                    + $"        <mat:image id=\"1\" path=\"./{BlankDocumentVffBuilder.EscapeXmlAttr(tex.Basename)}\" "
                    + $"file_name=\"{BlankDocumentVffBuilder.EscapeXmlAttr(tex.Basename)}\"/>\n"
                    + "      </mat:images>\n"
                    + "    </mat:texture>\n"
                    + PbrBlock(tex.Width, tex.Height);
            }

            string attrsBlock = MaterialAttributeDictionariesXml(attributeDicts);
            string typesNs = attrsBlock.Length > 0
                ? " xmlns:n0=\"http://sketchup.google.com/schemas/1.0/types\""
                : "";

            string text =
                "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"no\" ?>\n"
                + "<materialDocument xmlns=\"http://sketchup.google.com/schemas/sketchup/1.0/material\" "
                + "xmlns:mat=\"http://sketchup.google.com/schemas/sketchup/1.0/material\">\n"
                + $"  <mat:material name=\"{BlankDocumentVffBuilder.EscapeXmlAttr(name)}\" type=\"{typeAttr}\" workflow=\"0\" "
                + $"colorRed=\"{rgb.R.ToString(CultureInfo.InvariantCulture)}\" colorGreen=\"{rgb.G.ToString(CultureInfo.InvariantCulture)}\" colorBlue=\"{rgb.B.ToString(CultureInfo.InvariantCulture)}\" "
                + $"colorizeType=\"0\" trans=\"{transAttr}\" useTrans=\"{useTrans}\" "
                + $"pbrPromoState=\"{promo}\" hasTexture=\"{hasTexture}\"{typesNs}>\n"
                + block
                + attrsBlock
                + "  </mat:material>\n"
                + "</materialDocument>\n";
            return VffTlv.Utf8Encode(text);
        }

        private static List<string> SplitCodePoints(string text)
        {
            var cps = new List<string>(text.Length);
            for (int i = 0; i < text.Length; i++)
            {
                if (char.IsHighSurrogate(text[i]) && i + 1 < text.Length && char.IsLowSurrogate(text[i + 1]))
                {
                    cps.Add(text.Substring(i, 2));
                    i++;
                }
                else
                {
                    cps.Add(text.Substring(i, 1));
                }
            }
            return cps;
        }

        public static string SanitizeFolder(string name)
        {
            var cps = SplitCodePoints(name);
            var sb = new StringBuilder(name.Length);
            for (int i = 0; i < cps.Count; i++)
            {
                string cp = cps[i];
                sb.Append(cp.Length == 1 && FolderUnsafeChars.IndexOf(cp[0]) >= 0 ? "_" : cp);
            }
            return sb.Length > 0 ? sb.ToString() : "_";
        }

        private static string TruncateFolder(string folder)
        {
            var cps = SplitCodePoints(folder);
            while (cps.Count > FolderMaxLength)
            {
                int cut = (2 * cps.Count) / 3;
                cps.RemoveRange(cut, cps.Count - cut);
                if (cps.Count == FolderMaxLength)
                {
                    int cut2 = (2 * cps.Count) / 3;
                    cps.RemoveRange(cut2, cps.Count - cut2);
                }
            }
            if (cps.Count == 0) return "_";
            return string.Concat(cps);
        }

        private static string MaterialFolderFor(string name, HashSet<string> taken)
        {
            string baseName = TruncateFolder(SanitizeFolder(name));
            if (!taken.Contains(baseName.ToLowerInvariant()))
            {
                return baseName;
            }
            string stripped = DrivePrefixRegex.Replace(name, "");
            string fallback = TruncateFolder(SanitizeFolder(stripped));
            int counter = 1;
            while (taken.Contains($"{fallback}_{counter.ToString(CultureInfo.InvariantCulture)}".ToLowerInvariant()))
            {
                counter += 1;
            }
            return $"{fallback}_{counter.ToString(CultureInfo.InvariantCulture)}";
        }

        // -- GUID & timestamp helpers --

        public byte[] GuidBytes()
        {
            if (!Options.GuidSeed.HasValue)
            {
                var bytes = new byte[16];
                using (var rng = RandomNumberGenerator.Create())
                {
                    rng.GetBytes(bytes);
                }
                // RFC 4122 v4 in Windows bytes_le order:
                bytes[7] = (byte)((bytes[7] & 0x0F) | 0x40);
                bytes[8] = (byte)((bytes[8] & 0x3F) | 0x80);
                return bytes;
            }
            uint state = unchecked((uint)Options.GuidSeed.Value ^ ((uint)_guidCounter * 0x9E3779B9u));
            _guidCounter += 1;
            var output = new byte[16];
            for (int i = 0; i < 4; i++)
            {
                state ^= state << 13;
                state ^= state >> 17;
                state ^= state << 5;
                VffTlv.WriteU32Le(output, i * 4, state);
            }
            return output;
        }

        public byte[] ModelGuidBytes()
        {
            if (Options.ModelGuid != null)
            {
                var copy = new byte[Options.ModelGuid.Length];
                Buffer.BlockCopy(Options.ModelGuid, 0, copy, 0, Options.ModelGuid.Length);
                return copy;
            }
            return GuidBytes();
        }

        public uint SaveTime()
        {
            long seconds = Options.SaveTime ?? DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            return unchecked((uint)seconds);
        }

        public uint DefinitionTime()
        {
            long seconds = Options.DefinitionTime ?? DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            return unchecked((uint)seconds);
        }

        public int AllocId()
        {
            int value = NextId;
            NextId += 1;
            return value;
        }

        private int ReadNextId()
        {
            var section = Sections[T_NEXT_ID];
            var wrapper = section.Child(0x03E8) ?? throw new InvalidOperationException("template has no next-id record");
            var value = wrapper.Child(0x03E9) ?? throw new InvalidOperationException("template has an empty next-id record");
            return VffTlv.ReadVarint(value.Payload);
        }

        private VffRecord MaterialList()
        {
            var section = Sections[T_MATERIALS];
            var wrapper = section.Child(T_MATERIAL_SECTION);
            if (wrapper == null || wrapper.Children == null)
            {
                throw new InvalidOperationException("template materials section is malformed");
            }
            var entries = wrapper.Child(T_MATERIAL_LIST);
            if (entries == null)
            {
                entries = new VffRecord(T_MATERIAL_LIST, null, new List<VffRecord>());
                wrapper.Children.Add(entries);
            }
            if (entries.Children == null)
            {
                entries.Children = new List<VffRecord>();
            }
            return entries;
        }

        private VffRecord LayerList()
        {
            var section = Sections[T_LAYERS];
            var wrapper = section.Child(T_LAYER_SECTION);
            if (wrapper == null || wrapper.Children == null)
            {
                throw new InvalidOperationException("template layers section is malformed");
            }
            var entries = wrapper.Child(T_LAYER_LIST);
            if (entries == null)
            {
                entries = new VffRecord(T_LAYER_LIST, null, new List<VffRecord>());
                wrapper.Children.Add(entries);
            }
            if (entries.Children == null)
            {
                entries.Children = new List<VffRecord>();
            }
            return entries;
        }

        private VffRecord DefinitionList()
        {
            var section = Sections[T_DEFINITIONS];
            var wrapper = section.Child(T_DEFINITION_SECTION);
            if (wrapper == null || wrapper.Children == null)
            {
                throw new InvalidOperationException("template definitions section is malformed");
            }
            var entries = wrapper.Child(T_DEFINITION_LIST);
            if (entries == null)
            {
                entries = new VffRecord(T_DEFINITION_LIST, null, new List<VffRecord>());
                wrapper.Children.Add(entries);
            }
            if (entries.Children == null)
            {
                entries.Children = new List<VffRecord>();
            }
            return entries;
        }

        private void ReadDefinitions()
        {
            if (!Sections.TryGetValue(T_DEFINITIONS, out var section)) return;
            var wrapper = section.Child(T_DEFINITION_SECTION);
            var listing = wrapper?.Child(T_DEFINITION_LIST);
            if (listing == null || listing.Children == null) return;
            for (int i = 0; i < listing.Children.Count; i++)
            {
                var def = listing.Children[i];
                if (def.Tag != T_DEFINITION) continue;
                List<VffRecord> parts;
                try
                {
                    parts = VffTlv.ParseRecords(def.Payload, new[] { T_DEFINITION_CONTAINER, T_DRAWING, T_ENTITY_BASE });
                }
                catch
                {
                    continue;
                }
                VffRecord? container = null;
                VffRecord? nameNode = null;
                VffRecord? kindNode = null;
                for (int j = 0; j < parts.Count; j++)
                {
                    if (container == null && parts[j].Tag == T_DEFINITION_CONTAINER) container = parts[j];
                    else if (nameNode == null && parts[j].Tag == T_DEFINITION_NAME) nameNode = parts[j];
                    else if (kindNode == null && parts[j].Tag == T_DEFINITION_KIND) kindNode = parts[j];
                }
                var drawing = container?.Children != null ? container.Child(T_DRAWING) : null;
                int? id = drawing != null ? FindEntityId(drawing) : null;
                var boundsNode = container?.Children != null ? container.Child(T_BOUNDS) : null;
                double[]? bounds = null;
                if (boundsNode != null && boundsNode.Payload.Length == 48)
                {
                    bounds = new double[6];
                    for (int k = 0; k < 6; k++) bounds[k] = VffTlv.ReadF64Le(boundsNode.Payload, k * 8);
                }
                Definitions.Add(new ExistingDefinitionInfo
                {
                    Id = id,
                    Name = nameNode != null ? VffTlv.Utf8Decode(nameNode.Payload) : "",
                    IsGroup = kindNode != null && VffTlv.ReadVarint(kindNode.Payload) == 1,
                    Bounds = bounds,
                });
            }
        }

        private void ReadLayers()
        {
            var children = LayerList().Children;
            if (children == null) return;
            for (int i = 0; i < children.Count; i++)
            {
                var layer = children[i];
                if (layer.Tag != T_LAYER) continue;
                int? id = FindEntityId(layer);
                var nameNode = layer.Child(T_LAYER_NAME);
                if (!id.HasValue || nameNode == null) continue;
                string name = VffTlv.Utf8Decode(nameNode.Payload);
                if (!Layers.ContainsKey(name))
                {
                    Layers[name] = id.Value;
                }
                LayerIds[id.Value] = name;
                string lower = name.ToLowerInvariant();
                if (!_layerNames.ContainsKey(lower))
                {
                    _layerNames[lower] = name;
                }
            }
        }

        private static readonly XNamespace MatXmlNs = "http://sketchup.google.com/schemas/sketchup/1.0/material";

        private string MaterialXmlName(string folder)
        {
            if (!_byName.TryGetValue($"materials/{folder}/material.xml", out var entry))
            {
                return folder;
            }
            try
            {
                string xmlText = VffTlv.Utf8Decode(entry.Data, strict: true);
                string? rawName = Geometry.ExtractRawMaterialXmlName(xmlText);
                if (!string.IsNullOrEmpty(rawName) && !string.Equals(rawName, "unknown", StringComparison.Ordinal))
                {
                    return rawName!;
                }
                var doc = XDocument.Parse(xmlText);
                var matElem = doc.Root?.Element(MatXmlNs + "material");
                string? attrName = (string?)matElem?.Attribute("name");
                if (!string.IsNullOrEmpty(attrName) && !string.Equals(attrName, "unknown", StringComparison.Ordinal))
                {
                    return attrName!;
                }
            }
            catch
            {
                // Fall back to folder name on malformed XML.
            }
            return folder;
        }

        private void ReadMaterials()
        {
            var children = MaterialList().Children;
            if (children == null) return;
            for (int i = 0; i < children.Count; i++)
            {
                var mat = children[i];
                if (mat.Tag != T_MATERIAL) continue;
                int? id = FindEntityId(mat);
                var folderNode = mat.Child(T_MATERIAL_NAME);
                if (!id.HasValue || folderNode == null) continue;
                string folder = VffTlv.Utf8Decode(folderNode.Payload);
                string name = MaterialXmlName(folder);
                MaterialIds[id.Value] = name;
                Materials[name] = id.Value;
                string lower = name.ToLowerInvariant();
                if (!_materialNames.ContainsKey(lower))
                {
                    _materialNames[lower] = name;
                }
            }
        }

        private string UniqueMaterialName(string name)
        {
            if (Materials.ContainsKey(name)) return name;
            if (_materialNames.ContainsKey(name.ToLowerInvariant()))
            {
                int counter = 1;
                while (_materialNames.ContainsKey($"{name}{counter.ToString(CultureInfo.InvariantCulture)}".ToLowerInvariant()))
                {
                    counter += 1;
                }
                return $"{name}{counter.ToString(CultureInfo.InvariantCulture)}";
            }
            return name;
        }

        public int AddMaterial(
            string name,
            (byte R, byte G, byte B) rgb,
            double opacity = 1.0,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            ValidateXmlName(name, "material");
            if (Materials.TryGetValue(name, out int existing)) return existing;
            string uniqueName = UniqueMaterialName(name);
            byte[] xml = MaterialXml(uniqueName, rgb, layerColor: false, opacity: opacity, texture: null, attributeDicts: attributeDicts);
            string folder = MaterialFolderFor(uniqueName, _materialFolderKeys);
            int id = AllocId();
            MaterialList().Children!.Add(MaterialRecord(id, folder, 0));
            MaterialIds[id] = uniqueName;
            MaterialFolders.Add(folder);
            _materialFolderKeys.Add(folder.ToLowerInvariant());
            Materials[uniqueName] = id;
            _materialNames[uniqueName.ToLowerInvariant()] = uniqueName;
            AddEntry($"materials/{folder}/material.xml", xml);
            return id;
        }

        public int AddTextureMaterial(
            string name,
            byte[] image,
            string imageName,
            double width,
            double height,
            double opacity,
            (byte R, byte G, byte B) averageRgb,
            string textureFilename,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            ValidateXmlName(name, "material");
            if (Materials.TryGetValue(name, out int existing)) return existing;
            if (width <= 0.0 || height <= 0.0)
            {
                throw new SkpWriteException("a texture's applied size must be positive");
            }
            string uniqueName = UniqueMaterialName(name);
            byte[] xml = MaterialXml(
                uniqueName,
                averageRgb,
                layerColor: false,
                opacity: opacity,
                texture: new VffMaterialXmlTextureSpec(width, height, textureFilename, imageName),
                attributeDicts: attributeDicts);
            string folder = MaterialFolderFor(uniqueName, _materialFolderKeys);
            int id = AllocId();
            MaterialList().Children!.Add(MaterialRecord(id, folder, 0));
            MaterialIds[id] = uniqueName;
            MaterialFolders.Add(folder);
            _materialFolderKeys.Add(folder.ToLowerInvariant());
            Materials[uniqueName] = id;
            _materialNames[uniqueName.ToLowerInvariant()] = uniqueName;
            TextureSizes[id] = (width, height);
            AddEntry($"materials/{folder}/{imageName}", image, 0x0000);
            AddEntry($"materials/{folder}/material.xml", xml);
            return id;
        }

        public int AddLayer(
            string name,
            (byte R, byte G, byte B)? color = null,
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributeDicts = null)
        {
            ValidateXmlName(name, "tag");
            if (Layers.TryGetValue(name, out int exact)) return exact;
            if (_layerNames.TryGetValue(name.ToLowerInvariant(), out string? ciCanonical))
            {
                return Layers[ciCanonical];
            }
            var attrRec = AttributeContainerRecord(attributeDicts);
            var colour = color ?? _defaultLayerColor;
            byte[] xml = MaterialXml($"Layer_{name}", colour, layerColor: true);
            int id = AllocId();
            int materialId = AllocId();
            string folder = MaterialFolderFor($"Layer_{name}", _materialFolderKeys);
            MaterialFolders.Add(folder);
            _materialFolderKeys.Add(folder.ToLowerInvariant());
            var layer = new VffRecord(T_LAYER, null, new List<VffRecord>
            {
                EntityBase(id, attrRec),
                VffTlv.Record(T_LAYER_NAME, VffTlv.Utf8Encode(name)),
                VffTlv.Record(T_LAYER_HIDDEN, VffTlv.U8(hidden ? 1 : 0)),
                new VffRecord(T_LAYER_MATERIAL, null, new List<VffRecord> { MaterialRecord(materialId, folder, 1) }),
                VffTlv.Record(T_LAYER_TAIL, VffTlv.U32(0u)),
            });
            LayerList().Children!.Add(layer);
            Layers[name] = id;
            LayerIds[id] = name;
            _layerNames[name.ToLowerInvariant()] = name;
            AddEntry($"materials/{folder}/material.xml", xml);
            return id;
        }

        public int AddDefinition(
            VffRecord container,
            string name,
            int containerId,
            int kind = 0,
            byte[]? guid = null,
            bool alwaysFacesCamera = false,
            bool shadowsFaceSun = false)
        {
            var def = DefinitionRecord(
                container,
                name,
                guid ?? GuidBytes(),
                DefinitionTime(),
                kind,
                alwaysFacesCamera,
                shadowsFaceSun);
            DefinitionList().Children!.Add(def);
            return containerId;
        }

        private void AddEntry(string name, byte[] data, ushort flag = 0x0006)
        {
            if (!_entryNames.Add(name))
            {
                throw new InvalidOperationException($"archive entry already exists: {name}");
            }
            NewEntries.Add(new VffZipEntry(name, data, flag));
        }

        private byte[] MetaBytes()
        {
            if (!_byName.TryGetValue("meta/meta.dat", out var metaEntry))
            {
                throw new InvalidOperationException("template has no meta/meta.dat");
            }
            var records = VffTlv.ParseRecords(metaEntry.Data, MetaContainers);
            if (records.Count != 1 || records[0].Tag != T_META)
            {
                throw new InvalidOperationException("template meta.dat is not a single 0x0064 record");
            }
            var root = records[0];
            var guid = root.Child(T_META_GUID) ?? throw new InvalidOperationException("template meta.dat has no model GUID");
            guid.Payload = ModelGuidBytes();

            var history = root.Child(T_META_HISTORY);
            if (history != null)
            {
                var wrappers = history.Child(T_META_HISTORY_INNER);
                var entries = wrappers?.Child(T_META_HISTORY_ENTRY);
                var items = entries?.ChildrenWith(T_META_HISTORY_ITEM);
                if (items != null && items.Count > 0)
                {
                    var stamp = items[items.Count - 1].Child(T_META_HISTORY_TIME);
                    if (stamp != null)
                    {
                        stamp.Payload = VffTlv.U32(SaveTime());
                    }
                }
            }
            return VffTlv.EncodeRecords(records);
        }

        public VffRecord RootContainer
        {
            get
            {
                var section = Sections[T_ENTITIES];
                var container = section.Child(T_DEFINITION_CONTAINER);
                if (container == null || container.Children == null)
                {
                    throw new InvalidOperationException("template model has no root entity container");
                }
                return container;
            }
        }

        private int? ReadFontId()
        {
            if (!Sections.TryGetValue(0x01FD, out var section)) return null;
            List<VffRecord> nodes;
            try
            {
                nodes = VffTlv.ParseRecords(section.Payload, new[] { 0x4E20, 0x4E21, 0x5014, T_ENTITY_BASE });
            }
            catch
            {
                return null;
            }
            for (int i = 0; i < nodes.Count; i++)
            {
                var wrapper = nodes[i];
                if (wrapper.Tag != 0x4E20 || wrapper.Children == null) continue;
                for (int j = 0; j < wrapper.Children.Count; j++)
                {
                    var pool = wrapper.Children[j];
                    if (pool.Tag != 0x4E21 || pool.Children == null) continue;
                    for (int k = 0; k < pool.Children.Count; k++)
                    {
                        var font = pool.Children[k];
                        if (font.Tag == 0x5014)
                        {
                            int? id = FindEntityId(font);
                            if (id.HasValue) return id;
                        }
                    }
                }
            }
            return null;
        }

        private int? ReadStyleId()
        {
            if (!Sections.TryGetValue(T_STYLES, out var section)) return null;
            List<VffRecord> nodes;
            try
            {
                nodes = VffTlv.ParseRecords(section.Payload, new[] { 0x6978, 0x6979, 0x6B6C, T_ENTITY_BASE });
            }
            catch
            {
                return null;
            }
            for (int i = 0; i < nodes.Count; i++)
            {
                var wrapper = nodes[i];
                if (wrapper.Tag != 0x6978 || wrapper.Children == null) continue;
                for (int j = 0; j < wrapper.Children.Count; j++)
                {
                    var pool = wrapper.Children[j];
                    if (pool.Tag != 0x6979 || pool.Children == null) continue;
                    for (int k = 0; k < pool.Children.Count; k++)
                    {
                        var style = pool.Children[k];
                        if (style.Tag == 0x6B6C)
                        {
                            return FindEntityId(style);
                        }
                    }
                }
            }
            return null;
        }

        public static (double X, double Y, double Z) OrthogonalUp(
            (double X, double Y, double Z) up,
            (double X, double Y, double Z) direction)
        {
            double length = VffTlv.Hypot3(direction.X, direction.Y, direction.Z);
            if (!VffTlv.IsFinite(length))
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            if (length == 0.0)
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            double dx = direction.X / length;
            double dy = direction.Y / length;
            double dz = direction.Z / length;
            double dot = VffTlv.Sum3(up.X * dx, up.Y * dy, up.Z * dz);
            double px = up.X - dot * dx;
            double py = up.Y - dot * dy;
            double pz = up.Z - dot * dz;
            double plen = VffTlv.Hypot3(px, py, pz);
            if (!VffTlv.IsFinite(plen))
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            if (plen < 1e-9)
            {
                throw new SkpWriteException("scene up vector is zero or parallel to the view direction");
            }
            return (px / plen, py / plen, pz / plen);
        }

        public static (double X, double Y, double Z) DefaultUp(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target)
        {
            var direction = (X: target.X - eye.X, Y: target.Y - eye.Y, Z: target.Z - eye.Z);
            double length = VffTlv.Hypot3(direction.X, direction.Y, direction.Z);
            if (!VffTlv.IsFinite(length) || length == 0.0)
            {
                throw new SkpWriteException("scene camera values must be finite numbers");
            }
            double dz = direction.Z / length;
            var up = Math.Abs(dz) > 0.999 ? (0.0, 1.0, 0.0) : (0.0, 0.0, 1.0);
            return OrthogonalUp(up, direction);
        }

        public void AddScene(
            string name,
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z)? up,
            bool perspective,
            double fov,
            double orthoHeight,
            IReadOnlyList<int> hiddenLayers)
        {
            if (string.IsNullOrEmpty(name))
            {
                throw new SkpWriteException("a scene needs a name");
            }
            for (int i = 0; i < Scenes.Count; i++)
            {
                if (string.Equals(Scenes[i].Name, name, StringComparison.Ordinal))
                {
                    throw new SkpWriteException($"a scene named \"{name}\" already exists");
                }
            }
            if (!(fov > 0.0 && fov < 180.0))
            {
                throw new SkpWriteException("scene field of view must be between 0 and 180 degrees");
            }
            if (orthoHeight <= 0.0)
            {
                throw new SkpWriteException("scene ortho_height must be positive");
            }
            var dedupHidden = new List<int>();
            var seen = new HashSet<int>();
            for (int i = 0; i < hiddenLayers.Count; i++)
            {
                int lid = hiddenLayers[i];
                if (!LayerIds.ContainsKey(lid))
                {
                    throw new SkpWriteException($"unknown layer handle: {lid}");
                }
                if (seen.Add(lid))
                {
                    dedupHidden.Add(lid);
                }
            }
            var direction = (X: target.X - eye.X, Y: target.Y - eye.Y, Z: target.Z - eye.Z);
            if (direction.X == 0.0 && direction.Y == 0.0 && direction.Z == 0.0)
            {
                throw new SkpWriteException("scene camera eye and target coincide");
            }
            var corrected = up.HasValue ? OrthogonalUp(up.Value, direction) : DefaultUp(eye, target);
            Scenes.Add(new VffSceneState
            {
                Name = name,
                Eye = eye,
                Target = target,
                Up = corrected,
                Perspective = perspective,
                Fov = fov,
                OrthoHeight = orthoHeight,
                HiddenLayers = dedupHidden,
            });
        }

        public void SetCamera(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z)? up,
            bool perspective = true,
            double fov = 35.0,
            double orthoHeight = 200.0)
        {
            var direction = (X: target.X - eye.X, Y: target.Y - eye.Y, Z: target.Z - eye.Z);
            var corrected = up.HasValue ? OrthogonalUp(up.Value, direction) : DefaultUp(eye, target);
            Camera = new VffCameraState
            {
                Eye = eye,
                Target = target,
                Up = corrected,
                Perspective = perspective,
                Fov = fov,
                OrthoHeight = orthoHeight,
            };
        }

        private VffRecord CameraTemplate()
        {
            if (!Sections.TryGetValue(T_CAMERA_MODEL, out var section))
            {
                throw new SkpWriteException("the template has no camera section");
            }
            var camera = section.Child(T_CAMERA);
            if (camera == null && section.Payload.Length > 0)
            {
                try
                {
                    var nodes = VffTlv.ParseRecords(section.Payload, new[] { T_CAMERA });
                    for (int i = 0; i < nodes.Count; i++)
                    {
                        if (nodes[i].Tag == T_CAMERA)
                        {
                            camera = nodes[i];
                            break;
                        }
                    }
                }
                catch
                {
                    camera = null;
                }
            }
            if (camera == null || camera.Children == null)
            {
                throw new SkpWriteException("the template camera record is malformed");
            }
            return camera;
        }

        private VffRecord CameraRecord(
            (double X, double Y, double Z) eye,
            (double X, double Y, double Z) target,
            (double X, double Y, double Z) up,
            bool perspective,
            double fov,
            double orthoHeight)
        {
            var tmpl = CameraTemplate();
            var replacements = new Dictionary<int, byte[]>
            {
                [T_CAMERA_EYE] = VffTlv.F64s(eye.X, eye.Y, eye.Z),
                [T_CAMERA_TARGET] = VffTlv.F64s(target.X, target.Y, target.Z),
                [T_CAMERA_UP] = VffTlv.F64s(up.X, up.Y, up.Z),
                [T_CAMERA_PERSPECTIVE] = VffTlv.U8(perspective ? 1 : 0),
                [T_CAMERA_FOV] = VffTlv.F64s(fov),
                [T_CAMERA_HEIGHT] = VffTlv.F64s(orthoHeight),
            };
            var children = new List<VffRecord>(tmpl.Children!.Count);
            for (int i = 0; i < tmpl.Children.Count; i++)
            {
                var child = tmpl.Children[i];
                children.Add(new VffRecord(child.Tag, replacements.TryGetValue(child.Tag, out var repl) ? repl : child.Payload));
            }
            return new VffRecord(T_CAMERA, null, children);
        }

        private void BuildPages()
        {
            if (Scenes.Count == 0) return;
            if (!Sections.TryGetValue(T_PAGES_MODEL, out var section)) return;
            if (section.Children == null)
            {
                try
                {
                    section.Children = VffTlv.ParseRecords(
                        section.Payload,
                        new[] { T_PAGE_LIST, T_PAGE_ITEMS, T_PAGE, T_PAGE_BASE });
                }
                catch
                {
                    section.Children = new List<VffRecord>();
                }
                section.Payload = Array.Empty<byte>();
            }
            var listRecord = section.Child(T_PAGE_LIST);
            if (listRecord == null)
            {
                listRecord = new VffRecord(T_PAGE_LIST, null, new List<VffRecord>
                {
                    new VffRecord(T_PAGE_ITEMS, null, new List<VffRecord>()),
                });
                section.Children.Add(listRecord);
            }
            if (listRecord.Children == null) listRecord.Children = new List<VffRecord>();
            var items = listRecord.Child(T_PAGE_ITEMS);
            if (items == null)
            {
                items = new VffRecord(T_PAGE_ITEMS, null, new List<VffRecord>());
                listRecord.Children.Add(items);
            }
            if (items.Children == null) items.Children = new List<VffRecord>();

            var pageIds = new List<int>();
            for (int i = 0; i < items.Children.Count; i++)
            {
                var baseRec = items.Children[i].Child(T_PAGE_BASE);
                int? id = baseRec != null ? FindEntityId(baseRec) : null;
                if (id.HasValue) pageIds.Add(id.Value);
            }

            byte[] stylePayload = StyleId.HasValue ? VffTlv.Varint(StyleId.Value) : Array.Empty<byte>();
            byte[] renderingPayload = Sections[T_RENDERING].Value();
            byte[] shadowsPayload = Sections[T_SHADOWS].Value();
            byte[] axesPayload = Sections[T_AXES].Value();

            for (int i = 0; i < Scenes.Count; i++)
            {
                var scene = Scenes[i];
                int pageId = AllocId();
                var hiddenParts = new List<byte[]>(scene.HiddenLayers.Count);
                for (int h = 0; h < scene.HiddenLayers.Count; h++)
                {
                    byte[] v = VffTlv.Varint(scene.HiddenLayers[h]);
                    var run = new byte[1 + v.Length];
                    run[0] = (byte)v.Length;
                    Buffer.BlockCopy(v, 0, run, 1, v.Length);
                    hiddenParts.Add(run);
                }
                byte[] hiddenPayload = VffTlv.ConcatBytes(hiddenParts);

                var page = new VffRecord(T_PAGE, null, new List<VffRecord>
                {
                    new VffRecord(T_PAGE_BASE, null, new List<VffRecord>
                    {
                        EntityBase(pageId),
                        VffTlv.Record(T_PAGE_NAME, VffTlv.Utf8Encode(scene.Name)),
                    }),
                    VffTlv.Record(T_PAGE_PROPERTIES, VffTlv.U32(1u | 2u | 4u | 8u | 32u)),
                    new VffRecord(T_PAGE_CAMERA, null, new List<VffRecord>
                    {
                        CameraRecord(scene.Eye, scene.Target, scene.Up, scene.Perspective, scene.Fov, scene.OrthoHeight),
                    }),
                    VffTlv.Record(T_PAGE_FLAGS_EMPTY),
                    VffTlv.Record(T_PAGE_STYLE, stylePayload),
                    VffTlv.Record(T_PAGE_RENDERING, renderingPayload),
                    VffTlv.Record(T_PAGE_SHADOWS, shadowsPayload),
                    new VffRecord(T_PAGE_STYLE_FLAGS, null, new List<VffRecord>
                    {
                        VffTlv.Record(T_PAGE_ENV_IBL, VffTlv.U8(0)),
                        VffTlv.Record(T_PAGE_ENV_DRAW, VffTlv.U8(0)),
                        VffTlv.Record(T_PAGE_ENV_ROTATION, VffTlv.F32(0.0f)),
                        VffTlv.Record(T_PAGE_ENV_REFLECTION, VffTlv.F32(1.0f)),
                        VffTlv.Record(T_PAGE_ENV_SKY_EXPOSURE, VffTlv.F32(1.0f)),
                        VffTlv.Record(T_PAGE_ENV_AO_ENABLE, VffTlv.U8(0)),
                        VffTlv.Record(T_PAGE_ENV_AO_DISTANCE, VffTlv.F32(0.0f)),
                        VffTlv.Record(T_PAGE_ENV_AO_INTENSITY, VffTlv.F32(0.0f)),
                    }),
                    VffTlv.Record(T_PAGE_AXES, axesPayload),
                    VffTlv.Record(T_PAGE_HIDDEN_LAYERS, hiddenPayload),
                    VffTlv.Record(T_PAGE_EMPTY_A),
                    VffTlv.Record(T_PAGE_EMPTY_B),
                    VffTlv.Record(T_PAGE_ANIMATION, VffTlv.U8(1)),
                    VffTlv.Record(T_PAGE_DISPLAY_NAME, VffTlv.Utf8Encode(scene.Name)),
                    VffTlv.Record(T_PAGE_TRANSITION, VffTlv.F64s(-1.0)),
                    VffTlv.Record(T_PAGE_DELAY, VffTlv.F64s(-1.0)),
                    VffTlv.Record(T_PAGE_THUMBNAIL_FLAG, VffTlv.U8(1)),
                });
                items.Children.Add(page);
                pageIds.Add(pageId);
            }

            if (pageIds.Count > 0)
            {
                var selected = listRecord.Child(T_PAGE_SELECTED);
                if (selected == null)
                {
                    listRecord.Children.Add(VffTlv.Record(T_PAGE_SELECTED, VffTlv.Varint(pageIds[0])));
                }
                else
                {
                    selected.Payload = VffTlv.Varint(pageIds[0]);
                }
            }
        }

        private void PatchModelCamera()
        {
            var cam = Camera ?? new VffCameraState
            {
                Eye = BlankDocumentVffBuilder.DefaultVffCameraEye,
                Target = BlankDocumentVffBuilder.DefaultVffCameraTarget,
                Up = BlankDocumentVffBuilder.DefaultVffCameraUp,
                Perspective = BlankDocumentVffBuilder.DefaultVffCameraPerspective,
                Fov = BlankDocumentVffBuilder.DefaultVffCameraFov,
                OrthoHeight = BlankDocumentVffBuilder.DefaultVffCameraOrthoHeight,
            };
            if (!Sections.TryGetValue(T_CAMERA_MODEL, out var section)) return;
            section.Children = new List<VffRecord>
            {
                CameraRecord(cam.Eye, cam.Target, cam.Up, cam.Perspective, cam.Fov, cam.OrthoHeight),
            };
            section.Payload = Array.Empty<byte>();
        }

        public byte[] Build()
        {
            BuildPages();
            if (Camera != null)
            {
                PatchModelCamera();
            }
            var nextSection = Sections[T_NEXT_ID];
            nextSection.Children = new List<VffRecord>
            {
                new VffRecord(0x03E8, null, new List<VffRecord>
                {
                    VffTlv.Record(0x03E9, VffTlv.Varint(NextId)),
                }),
            };
            byte[] modelDat = Document.Encode();
            byte[] meta = MetaBytes();

            var thumbnails = new List<VffZipEntry>(2);
            var materials = new List<VffZipEntry>();
            var others = new List<VffZipEntry>();
            for (int i = 0; i < Entries.Count; i++)
            {
                var entry = Entries[i];
                if (string.Equals(entry.Name, "model.dat", StringComparison.Ordinal)
                    || string.Equals(entry.Name, "meta/meta.dat", StringComparison.Ordinal))
                {
                    continue;
                }
                if (string.Equals(entry.Name, "meta/model_thumbnail.png", StringComparison.Ordinal)
                    || string.Equals(entry.Name, "meta/preview_thumbnail.png", StringComparison.Ordinal))
                {
                    thumbnails.Add(new VffZipEntry(entry.Name, entry.Data, 0x0000));
                }
                else if (entry.Name.StartsWith("materials/", StringComparison.Ordinal))
                {
                    materials.Add(entry);
                }
                else
                {
                    others.Add(entry);
                }
            }

            if (thumbnails.Count < 2)
            {
                byte[] fallbackPng = _thumbnailPng ?? BlankDocumentVffBuilder.BuildPlainPng();
                var existingNames = new HashSet<string>(StringComparer.Ordinal);
                for (int i = 0; i < thumbnails.Count; i++) existingNames.Add(thumbnails[i].Name);
                foreach (string fb in new[] { "meta/model_thumbnail.png", "meta/preview_thumbnail.png" })
                {
                    if (!existingNames.Contains(fb))
                    {
                        thumbnails.Add(new VffZipEntry(fb, fallbackPng, 0x0000));
                    }
                }
            }
            VffZipEntry? modelThumb = null;
            VffZipEntry? previewThumb = null;
            for (int i = 0; i < thumbnails.Count; i++)
            {
                if (string.Equals(thumbnails[i].Name, "meta/model_thumbnail.png", StringComparison.Ordinal))
                {
                    modelThumb = thumbnails[i];
                }
                else if (string.Equals(thumbnails[i].Name, "meta/preview_thumbnail.png", StringComparison.Ordinal))
                {
                    previewThumb = thumbnails[i];
                }
            }

            var outputEntries = new List<VffZipEntry>(2 + 1 + materials.Count + NewEntries.Count + others.Count + 1)
            {
                modelThumb!,
                previewThumb!,
                new VffZipEntry("meta/meta.dat", meta, 0x0006),
            };
            outputEntries.AddRange(materials);
            outputEntries.AddRange(NewEntries);
            outputEntries.AddRange(others);
            outputEntries.Add(new VffZipEntry("model.dat", modelDat, 0x0006));
            return VffArchive.BuildSkp(Header, outputEntries);
        }
    }

    internal sealed class VffEntityEditor
    {
        public readonly VffTemplate Template;
        public readonly bool Fresh;
        public readonly VffRecord Container;
        public readonly int? ContainerId;

        private readonly Dictionary<(double X, double Y, double Z), int> _vertices =
            new Dictionary<(double, double, double), int>();
        private readonly Dictionary<(int Lo, int Hi), (int Id, int Start)> _edges =
            new Dictionary<(int, int), (int, int)>();
        public readonly List<int> Order = new List<int>();
        public double[]? Bounds { get; private set; }
        public int? ActiveSection { get; private set; }
        public readonly Dictionary<int, VffRecord> Pools = new Dictionary<int, VffRecord>();
        private readonly List<int> _existingOrderList;
        private readonly HashSet<int> _existingOrderSet;

        public VffEntityEditor(
            VffTemplate template,
            VffRecord? container = null,
            int? containerId = null,
            IReadOnlyList<AttributeDict>? attributes = null)
        {
            Template = template;
            Fresh = container == null;
            ContainerId = containerId;
            Container = container ?? BlankContainer(containerId, VffTemplate.AttributeContainerRecord(attributes));
            if (Container.Children != null)
            {
                for (int i = 0; i < Container.Children.Count; i++)
                {
                    var child = Container.Children[i];
                    if (VffTemplate.PoolTagSet.Contains(child.Tag) && child.Children != null)
                    {
                        Pools[child.Tag] = child;
                    }
                }
            }
            _existingOrderList = ReadOrder();
            _existingOrderSet = new HashSet<int>(_existingOrderList);
        }

        private static VffRecord BlankContainer(int? containerId, VffRecord? attributes)
        {
            return new VffRecord(VffTemplate.T_DEFINITION_CONTAINER, null, new List<VffRecord>
            {
                VffTemplate.DrawingRecord(containerId, null, null, 0x06, attributes),
                new VffRecord(VffTemplate.T_EMPTY, null, new List<VffRecord>()),
                VffTemplate.EmptyRelationships(),
                VffTlv.Record(VffTemplate.T_FLAGS_CONTAINER, VffTlv.U8(0)),
            });
        }

        private List<int> ReadOrder()
        {
            var order = Container.Child(VffTemplate.T_ORDER);
            if (order == null || order.Children != null) return new List<int>();
            try
            {
                return VffTemplate.DecodeIdList(order.Payload);
            }
            catch
            {
                return new List<int>();
            }
        }

        private VffRecord Pool(int tag)
        {
            if (!Pools.TryGetValue(tag, out var pool))
            {
                pool = new VffRecord(tag, null, new List<VffRecord>());
                Pools[tag] = pool;
            }
            return pool;
        }

        private static (double X, double Y, double Z) NormalizeZero((double X, double Y, double Z) pt)
        {
            return (pt.X == 0.0 ? 0.0 : pt.X, pt.Y == 0.0 ? 0.0 : pt.Y, pt.Z == 0.0 ? 0.0 : pt.Z);
        }

        private static (int Lo, int Hi) EdgeKey(int a, int b) => a <= b ? (a, b) : (b, a);

        private void ExtendBounds((double X, double Y, double Z) point)
        {
            if (Bounds == null)
            {
                Bounds = new[] { point.X, point.Y, point.Z, point.X, point.Y, point.Z };
                return;
            }
            if (point.X < Bounds[0]) Bounds[0] = point.X;
            if (point.Y < Bounds[1]) Bounds[1] = point.Y;
            if (point.Z < Bounds[2]) Bounds[2] = point.Z;
            if (point.X > Bounds[3]) Bounds[3] = point.X;
            if (point.Y > Bounds[4]) Bounds[4] = point.Y;
            if (point.Z > Bounds[5]) Bounds[5] = point.Z;
        }

        private static (double X, double Y, double Z)[] BoxCorners(double[] bounds)
        {
            double minX = bounds[0], minY = bounds[1], minZ = bounds[2];
            double maxX = bounds[3], maxY = bounds[4], maxZ = bounds[5];
            return new[]
            {
                (minX, minY, minZ),
                (minX, minY, maxZ),
                (minX, maxY, minZ),
                (minX, maxY, maxZ),
                (maxX, minY, minZ),
                (maxX, minY, maxZ),
                (maxX, maxY, minZ),
                (maxX, maxY, maxZ),
            };
        }

        private static (double X, double Y, double Z) TransformPoint13((double X, double Y, double Z) pt, double[] m)
        {
            return (
                m[0] * pt.X + m[1] * pt.Y + m[2] * pt.Z + m[9],
                m[3] * pt.X + m[4] * pt.Y + m[5] * pt.Z + m[10],
                m[6] * pt.X + m[7] * pt.Y + m[8] * pt.Z + m[11]);
        }

        public int AddVertex((double X, double Y, double Z) point)
        {
            var key = NormalizeZero(point);
            if (_vertices.TryGetValue(key, out int existing)) return existing;
            int id = Template.AllocId();
            var vertex = new VffRecord(VffTemplate.T_VERTEX, null, new List<VffRecord>
            {
                VffTemplate.EntityBase(id),
                VffTlv.Record(VffTemplate.T_POINT, VffTlv.F64s(point.X, point.Y, point.Z)),
            });
            Pool(VffTemplate.T_VERTICES).Children!.Add(vertex);
            _vertices[key] = id;
            ExtendBounds(point);
            return id;
        }

        public (int EdgeId, bool Forward) AddEdge(int start, int end, int? layer = null, int flags = 0x06, int? curve = null)
        {
            var key = EdgeKey(start, end);
            if (_edges.TryGetValue(key, out var existing))
            {
                return (existing.Id, existing.Start == start);
            }
            int id = Template.AllocId();
            var children = new List<VffRecord>(4)
            {
                VffTemplate.DrawingRecord(id, null, layer, flags),
                VffTlv.Record(VffTemplate.T_EDGE_START, VffTlv.Varint(start)),
                VffTlv.Record(VffTemplate.T_EDGE_END, VffTlv.Varint(end)),
            };
            if (curve.HasValue)
            {
                children.Add(VffTlv.Record(VffTemplate.T_EDGE_CURVE, VffTlv.Varint(curve.Value)));
            }
            Pool(VffTemplate.T_EDGES).Children!.Add(new VffRecord(VffTemplate.T_EDGE, null, children));
            _edges[key] = (id, start);
            Order.Add(id);
            return (id, true);
        }

        private double[] UvPlacement(
            IReadOnlyList<UvCorrespondence> pins,
            int? material,
            (double X, double Y, double Z) normal)
        {
            var size = material.HasValue && Template.TextureSizes.TryGetValue(material.Value, out var s)
                ? s
                : (Width: 1.0, Height: 1.0);
            try
            {
                return VffUv.UvMatrixFromPins(pins, normal, size.Width, size.Height);
            }
            catch (Exception ex) when (!(ex is SkpWriteException))
            {
                throw new SkpWriteException(ex.Message);
            }
        }

        private VffRecord? FaceAttributeBlock(
            IReadOnlyList<AttributeDict>? attributes,
            IReadOnlyList<UvCorrespondence>? frontUv,
            IReadOnlyList<UvCorrespondence>? backUv,
            int? material,
            int? backMaterial,
            (double X, double Y, double Z) normal)
        {
            VffRecord? uvCoords = null;
            if (frontUv != null || backUv != null)
            {
                double[]? frontMatrix = frontUv == null ? null : UvPlacement(frontUv, material, normal);
                double[]? backMatrix = backUv == null ? null : UvPlacement(backUv, backMaterial, normal);
                uvCoords = VffUv.UvAttribute(frontMatrix, backMatrix);
            }
            return VffTemplate.AttributeContainerRecord(attributes, uvCoords);
        }

        public void ValidateFaceAttributes(
            IReadOnlyList<AttributeDict>? attributes,
            IReadOnlyList<UvCorrespondence>? frontUv,
            IReadOnlyList<UvCorrespondence>? backUv,
            int? material,
            int? backMaterial,
            (double X, double Y, double Z) normal)
        {
            _ = FaceAttributeBlock(attributes, frontUv, backUv, material, backMaterial, normal);
        }

        public int AddFace(
            IReadOnlyList<(double X, double Y, double Z)> outer,
            int? material = null,
            int? layer = null,
            int? backMaterial = null,
            bool hidden = false,
            IReadOnlyList<IReadOnlyList<(double X, double Y, double Z)>>? holes = null,
            int edgeFlags = 0x06,
            IReadOnlyList<UvCorrespondence>? frontUv = null,
            IReadOnlyList<UvCorrespondence>? backUv = null,
            IReadOnlyList<AttributeDict>? attributes = null)
        {
            if (outer.Count < 3)
            {
                throw new InvalidOperationException("a face needs at least three points");
            }
            var normal = VffTlv.UnitNormal(VffTlv.NewellNormal(outer));
            double planeD = -(normal.X * outer[0].X + normal.Y * outer[0].Y + normal.Z * outer[0].Z);

            var rings = new List<IReadOnlyList<(double X, double Y, double Z)>> { outer };
            if (holes != null)
            {
                for (int h = 0; h < holes.Count; h++)
                {
                    var ring = holes[h];
                    if (ring.Count < 3)
                    {
                        throw new InvalidOperationException("a hole needs at least three points");
                    }
                    for (int i = 0; i < ring.Count; i++)
                    {
                        var a = ring[i];
                        var b = ring[(i + 1) % ring.Count];
                        if (a.X == b.X && a.Y == b.Y && a.Z == b.Z)
                        {
                            throw new InvalidOperationException("a face ring has a repeated adjacent point");
                        }
                    }
                    var holeNormal = VffTlv.NewellNormal(ring);
                    if (holeNormal.X * normal.X + holeNormal.Y * normal.Y + holeNormal.Z * normal.Z > 0.0)
                    {
                        var rev = new List<(double X, double Y, double Z)>(ring);
                        rev.Reverse();
                        ring = rev;
                    }
                    rings.Add(ring);
                }
            }
            for (int i = 0; i < outer.Count; i++)
            {
                var a = outer[i];
                var b = outer[(i + 1) % outer.Count];
                if (a.X == b.X && a.Y == b.Y && a.Z == b.Z)
                {
                    throw new InvalidOperationException("a face ring has a repeated adjacent point");
                }
            }

            var attributeBlock = FaceAttributeBlock(attributes, frontUv, backUv, material, backMaterial, normal);

            var loops = new List<VffRecord>(rings.Count);
            for (int r = 0; r < rings.Count; r++)
            {
                var ring = rings[r];
                var uses = new List<VffRecord>(ring.Count);
                for (int i = 0; i < ring.Count; i++)
                {
                    int start = AddVertex(ring[i]);
                    int end = AddVertex(ring[(i + 1) % ring.Count]);
                    var (edgeId, forward) = AddEdge(start, end, layer, edgeFlags);
                    uses.Add(new VffRecord(VffTemplate.T_EDGE_USE, null, new List<VffRecord>
                    {
                        VffTlv.Record(VffTemplate.T_EDGE_USE_ID, VffTlv.Varint(edgeId)),
                        VffTlv.Record(VffTemplate.T_EDGE_USE_FORWARD, VffTlv.U8(forward ? 0 : 1)),
                    }));
                }
                loops.Add(new VffRecord(VffTemplate.T_LOOP, null, new List<VffRecord>
                {
                    new VffRecord(VffTemplate.T_LOOP_EDGES, null, uses),
                }));
            }

            int id = Template.AllocId();
            int flags = 0x06 | (hidden ? 0x01 : 0);
            var children = new List<VffRecord>(4)
            {
                VffTemplate.DrawingRecord(id, material, layer, flags, attributeBlock),
                VffTlv.Record(VffTemplate.T_PLANE, VffTlv.F64s(normal.X, normal.Y, normal.Z, planeD)),
                new VffRecord(VffTemplate.T_LOOPS, null, loops),
            };
            if (backMaterial.HasValue && backMaterial.Value != 0)
            {
                children.Add(VffTlv.Record(VffTemplate.T_BACK_MATERIAL, VffTlv.Varint(backMaterial.Value)));
            }
            Pool(VffTemplate.T_FACES).Children!.Add(new VffRecord(VffTemplate.T_FACE, null, children));
            Order.Add(id);
            return id;
        }

        public int AddInstance(
            int definitionContainerId,
            double[] matrix13,
            double[]? definitionBounds = null,
            string name = "",
            int? material = null,
            int? layer = null,
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributes = null)
        {
            var attrRec = VffTemplate.AttributeContainerRecord(attributes);
            byte[] nameBytes = VffTemplate.EncodeStringChecked(name, "instance name");
            int id = Template.AllocId();
            int flags = 0x06 | (hidden ? 0x01 : 0);
            var instance = new VffRecord(VffTemplate.T_INSTANCE, null, new List<VffRecord>
            {
                VffTemplate.DrawingRecord(id, material, layer, flags, attrRec),
                VffTlv.Record(VffTemplate.T_INSTANCE_NAME, nameBytes),
                VffTlv.Record(VffTemplate.T_INSTANCE_TRANSFORM, VffTlv.F64s(matrix13)),
                VffTlv.Record(VffTemplate.T_INSTANCE_DEFINITION, VffTlv.Varint(definitionContainerId)),
                VffTlv.Record(VffTemplate.T_INSTANCE_GUID, Template.GuidBytes()),
            });
            Pool(VffTemplate.T_COMPONENTS).Children!.Add(instance);
            Order.Add(id);
            if (definitionBounds != null)
            {
                var corners = BoxCorners(definitionBounds);
                for (int i = 0; i < corners.Length; i++)
                {
                    ExtendBounds(TransformPoint13(corners[i], matrix13));
                }
            }
            return id;
        }

        public int AddGroup(
            int definitionContainerId,
            double[] matrix13,
            double[]? definitionBounds = null,
            string name = "",
            int? material = null,
            int? layer = null,
            bool hidden = false,
            IReadOnlyList<AttributeDict>? attributes = null)
        {
            var attrRec = VffTemplate.AttributeContainerRecord(attributes);
            byte[] nameBytes = VffTemplate.EncodeStringChecked(name, "group name");
            int id = Template.AllocId();
            int flags = 0x06 | (hidden ? 0x01 : 0);
            var instance = new VffRecord(VffTemplate.T_INSTANCE, null, new List<VffRecord>
            {
                VffTemplate.DrawingRecord(id, material, layer, flags, attrRec),
                VffTlv.Record(VffTemplate.T_INSTANCE_NAME, nameBytes),
                VffTlv.Record(VffTemplate.T_INSTANCE_TRANSFORM, VffTlv.F64s(matrix13)),
                VffTlv.Record(VffTemplate.T_INSTANCE_DEFINITION, VffTlv.Varint(definitionContainerId)),
                VffTlv.Record(VffTemplate.T_INSTANCE_GUID, Template.GuidBytes()),
            });
            Pool(VffTemplate.T_GROUPS).Children!.Add(new VffRecord(VffTemplate.T_GROUP, null, new List<VffRecord> { instance }));
            Order.Add(id);
            if (definitionBounds != null)
            {
                var corners = BoxCorners(definitionBounds);
                for (int i = 0; i < corners.Length; i++)
                {
                    ExtendBounds(TransformPoint13(corners[i], matrix13));
                }
            }
            return id;
        }

        private int FontIdOrThrow()
        {
            if (!Template.FontId.HasValue)
            {
                throw new SkpWriteException("the template has no font record to reference");
            }
            return Template.FontId.Value;
        }

        private static VffRecord ConnectionRecord((double X, double Y, double Z)? point = null, int? vertexId = null)
        {
            if (!vertexId.HasValue)
            {
                if (!point.HasValue)
                {
                    throw new InvalidOperationException("a free connection needs a point");
                }
                var pt = point.Value;
                return new VffRecord(VffTemplate.T_CONNECTION, null, new List<VffRecord>
                {
                    VffTlv.Record(VffTemplate.T_CONNECTION_TYPE, VffTlv.U32(1u)),
                    VffTlv.Record(VffTemplate.T_CONNECTION_POINT, VffTlv.F64s(pt.X, pt.Y, pt.Z)),
                    new VffRecord(VffTemplate.T_CONNECTION_REF_A, null, new List<VffRecord>
                    {
                        new VffRecord(VffTemplate.T_CONNECTION_REF, null, new List<VffRecord>
                        {
                            VffTlv.Record(VffTemplate.T_CONNECTION_PATH),
                        }),
                    }),
                    new VffRecord(VffTemplate.T_CONNECTION_REF_B, null, new List<VffRecord>
                    {
                        new VffRecord(VffTemplate.T_CONNECTION_REF, null, new List<VffRecord>
                        {
                            VffTlv.Record(VffTemplate.T_CONNECTION_PATH),
                        }),
                    }),
                });
            }
            var refRec = new VffRecord(VffTemplate.T_CONNECTION_REF, null, new List<VffRecord>
            {
                VffTlv.Record(VffTemplate.T_CONNECTION_VERTEX, VffTlv.Varint(vertexId.Value)),
                VffTlv.Record(VffTemplate.T_CONNECTION_PATH),
            });
            return new VffRecord(VffTemplate.T_CONNECTION, null, new List<VffRecord>
            {
                VffTlv.Record(VffTemplate.T_CONNECTION_TYPE, VffTlv.U32(2u)),
                VffTlv.Record(VffTemplate.T_CONNECTION_POINT, VffTlv.F64s(0.0, 0.0, 0.0)),
                new VffRecord(VffTemplate.T_CONNECTION_REF_A, null, new List<VffRecord> { refRec }),
                new VffRecord(VffTemplate.T_CONNECTION_REF_B, null, new List<VffRecord>
                {
                    new VffRecord(VffTemplate.T_CONNECTION_REF, null, new List<VffRecord>
                    {
                        VffTlv.Record(VffTemplate.T_CONNECTION_PATH),
                    }),
                }),
            });
        }

        public int AddText(
            string text,
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) labelPoint,
            int leaderType = 2,
            int arrowType = 3,
            (double X, double Y)? screenPosition = null,
            bool displayLeader = true,
            int? layer = null,
            bool hidden = false)
        {
            int fontId = FontIdOrThrow();
            byte[] textBytes = VffTemplate.EncodeStringChecked(text, "addText");
            int id = Template.AllocId();
            var screen = screenPosition ?? (0.0, 0.0);
            var item = new VffRecord(VffTemplate.T_TEXT, null, new List<VffRecord>
            {
                VffTemplate.DrawingRecord(id, null, layer, 0x06 | (hidden ? 0x01 : 0)),
                VffTlv.Record(VffTemplate.T_TEXT_STRING, textBytes),
                VffTlv.Record(VffTemplate.T_TEXT_EMPTY),
                VffTlv.Record(VffTemplate.T_TEXT_ZERO_A, VffTlv.F64s(screen.X)),
                VffTlv.Record(VffTemplate.T_TEXT_ZERO_B, VffTlv.F64s(screen.Y)),
                new VffRecord(VffTemplate.T_TEXT_ANCHOR, null, new List<VffRecord> { ConnectionRecord(point) }),
                VffTlv.Record(VffTemplate.T_TEXT_VECTOR, VffTlv.F64s(labelPoint.X, labelPoint.Y, labelPoint.Z)),
                VffTlv.Record(VffTemplate.T_TEXT_ONE, VffTlv.U8(1)),
                VffTlv.Record(VffTemplate.T_TEXT_UP, VffTlv.F64s(0.0, 0.0, 1.0)),
                VffTlv.Record(VffTemplate.T_TEXT_ZERO, VffTlv.U8(0)),
                VffTlv.Record(VffTemplate.T_TEXT_FONT, VffTlv.Varint(fontId)),
                VffTlv.Record(VffTemplate.T_TEXT_ARROW, VffTlv.U32((uint)arrowType)),
                VffTlv.Record(VffTemplate.T_TEXT_LEADER_FLAG_A, VffTlv.U32(1u)),
                VffTlv.Record(VffTemplate.T_TEXT_LEADER_FLAG, VffTlv.U8(displayLeader ? 1 : 0)),
                VffTlv.Record(VffTemplate.T_TEXT_LEADER_TYPE, VffTlv.U32((uint)leaderType)),
                VffTlv.Record(VffTemplate.T_TEXT_SCREEN, VffTlv.U32(screenPosition.HasValue ? 1u : 0u)),
            });
            Pool(VffTemplate.T_TEXTS).Children!.Add(item);
            Order.Add(id);
            return id;
        }

        public int AddDimension(
            (double X, double Y, double Z) p1,
            (double X, double Y, double Z) p2,
            (double X, double Y, double Z) normal,
            (double X, double Y, double Z) xaxis,
            double offset,
            uint axis,
            int? layer = null,
            bool hidden = false,
            string text = "")
        {
            int fontId = FontIdOrThrow();
            byte[] textBytes = VffTemplate.EncodeStringChecked(text, "addDimension");
            int id = Template.AllocId();
            var item = new VffRecord(VffTemplate.T_DIMENSION, null, new List<VffRecord>
            {
                new VffRecord(VffTemplate.T_DIMENSION_HEAD, null, new List<VffRecord>
                {
                    VffTemplate.DrawingRecord(id, null, layer, 0x06 | (hidden ? 0x01 : 0)),
                    VffTlv.Record(VffTemplate.T_DIMENSION_HEAD_EMPTY, textBytes),
                    VffTlv.Record(VffTemplate.T_DIMENSION_FONT, VffTlv.Varint(fontId)),
                    VffTlv.Record(VffTemplate.T_DIMENSION_HEAD_FLAG, VffTlv.U8(0)),
                    VffTlv.Record(VffTemplate.T_DIMENSION_HEAD_ARROW, VffTlv.U32(3u)),
                }),
                new VffRecord(VffTemplate.T_DIM_START, null, new List<VffRecord> { ConnectionRecord(p1) }),
                new VffRecord(VffTemplate.T_DIM_END, null, new List<VffRecord> { ConnectionRecord(p2) }),
                VffTlv.Record(VffTemplate.T_DIM_NORMAL, VffTlv.F64s(normal.X, normal.Y, normal.Z)),
                VffTlv.Record(VffTemplate.T_DIM_XAXIS, VffTlv.F64s(xaxis.X, xaxis.Y, xaxis.Z)),
                VffTlv.Record(VffTemplate.T_DIM_AXIS, VffTlv.U32(axis)),
                VffTlv.Record(VffTemplate.T_DIM_ZERO, VffTlv.F64s(0.0)),
                VffTlv.Record(VffTemplate.T_DIM_OFFSET, VffTlv.F64s(offset)),
                VffTlv.Record(VffTemplate.T_DIM_ARROW, VffTlv.U32(3u)),
            });
            Pool(VffTemplate.T_DIMENSIONS).Children!.Add(item);
            Order.Add(id);
            return id;
        }

        public int AddGuideLine(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) direction,
            double startParam,
            double endParam,
            int? layer = null,
            bool hidden = false)
        {
            int id = Template.AllocId();
            var item = new VffRecord(VffTemplate.T_GUIDE_LINE, null, new List<VffRecord>
            {
                new VffRecord(VffTemplate.T_ANNOTATION_BASE, null, new List<VffRecord>
                {
                    VffTemplate.DrawingRecord(id, null, layer, 0x06 | (hidden ? 0x01 : 0)),
                }),
                VffTlv.Record(VffTemplate.T_GUIDE_BODY, VffTlv.F64s(
                    point.X, point.Y, point.Z,
                    direction.X, direction.Y, direction.Z,
                    startParam, endParam)),
                VffTlv.Record(VffTemplate.T_GUIDE_STIPPLE, VffTlv.U16(0xFFFF)),
            });
            Pool(VffTemplate.T_GUIDE_LINES).Children!.Add(item);
            Order.Add(id);
            return id;
        }

        public int AddGuidePoint(
            (double X, double Y, double Z) position,
            int? layer = null,
            bool hidden = false)
        {
            int id = Template.AllocId();
            var item = new VffRecord(VffTemplate.T_GUIDE_POINT, null, new List<VffRecord>
            {
                new VffRecord(VffTemplate.T_ANNOTATION_BASE, null, new List<VffRecord>
                {
                    VffTemplate.DrawingRecord(id, null, layer, 0x06 | (hidden ? 0x01 : 0)),
                }),
                VffTlv.Record(VffTemplate.T_GUIDE_POSITION, VffTlv.F64s(position.X, position.Y, position.Z)),
                VffTlv.Record(VffTemplate.T_GUIDE_ANCHOR, VffTlv.F64s(0.0, 0.0, 0.0)),
                VffTlv.Record(VffTemplate.T_GUIDE_TAIL, VffTlv.U8(0)),
            });
            Pool(VffTemplate.T_GUIDE_POINTS).Children!.Add(item);
            Order.Add(id);
            ExtendBounds(position);
            return id;
        }

        public int AddSectionPlane(
            (double X, double Y, double Z) point,
            (double X, double Y, double Z) normal,
            string name = "",
            string symbol = "",
            bool active = false,
            int? layer = null,
            bool hidden = false,
            bool locked = false)
        {
            double nlen = VffTlv.Hypot3(normal.X, normal.Y, normal.Z);
            if (nlen == 0.0)
            {
                throw new SkpWriteException("addSectionPlane: normal must be nonzero");
            }
            double a = normal.X / nlen;
            double b = normal.Y / nlen;
            double c = normal.Z / nlen;
            double d = -(a * point.X + b * point.Y + c * point.Z);
            if (!VffTlv.IsFinite(d))
            {
                throw new SkpWriteException("addSectionPlane: section plane offset must be finite");
            }
            byte[] nameBytes = VffTemplate.EncodeStringChecked(name, "addSectionPlane name");
            byte[] symbolBytes = VffTemplate.EncodeStringChecked(symbol, "addSectionPlane symbol");
            int id = Template.AllocId();
            int flags = 0x06 | (hidden ? 0x01 : 0) | (locked ? 0x20 : 0);
            var item = new VffRecord(VffTemplate.T_SECTION, null, new List<VffRecord>
            {
                VffTemplate.DrawingRecord(id, null, layer, flags),
                VffTlv.Record(VffTemplate.T_SECTION_PLANE, VffTlv.F64s(a, b, c, d)),
                VffTlv.Record(VffTemplate.T_SECTION_NAME, nameBytes),
                VffTlv.Record(VffTemplate.T_SECTION_SYMBOL, symbolBytes),
            });
            Pool(VffTemplate.T_SECTION_PLANES).Children!.Add(item);
            Order.Add(id);
            if (active)
            {
                ActiveSection = id;
            }
            return id;
        }

        public (int FirstCurveId, List<int> EdgeIds) AddCurveEdges(
            IReadOnlyList<(double X, double Y, double Z)> coordinates,
            bool closed = false,
            double[]? arcFrame = null,
            int? layer = null,
            int flags = 0x06)
        {
            if (coordinates.Count < 2)
            {
                throw new InvalidOperationException("a curve needs at least two points");
            }
            int count = closed ? coordinates.Count : coordinates.Count - 1;
            if (count == 1)
            {
                var startPt = coordinates[0];
                var endPt = coordinates[1];
                if (startPt.X == endPt.X && startPt.Y == endPt.Y && startPt.Z == endPt.Z)
                {
                    throw new InvalidOperationException("a curve has a repeated adjacent point");
                }
                int start = AddVertex(startPt);
                int end = AddVertex(endPt);
                var (edgeId, _) = AddEdge(start, end, layer, flags: flags, curve: null);
                return (0, new List<int> { edgeId });
            }
            var tempIds = new Dictionary<(double, double, double), int>();
            int nextTemp = -1;

            int VertexId((double X, double Y, double Z) point)
            {
                var k = NormalizeZero(point);
                if (_vertices.TryGetValue(k, out int existing)) return existing;
                if (!tempIds.TryGetValue(k, out int tmp))
                {
                    tmp = nextTemp;
                    nextTemp -= 1;
                    tempIds[k] = tmp;
                }
                return tmp;
            }

            var added = new HashSet<(int, int)>();
            var segNew = new bool[count];
            for (int i = 0; i < count; i++)
            {
                var start = coordinates[i % coordinates.Count];
                var end = coordinates[(i + 1) % coordinates.Count];
                if (start.X == end.X && start.Y == end.Y && start.Z == end.Z)
                {
                    throw new InvalidOperationException("a curve has a repeated adjacent point");
                }
                var key = EdgeKey(VertexId(start), VertexId(end));
                if (_edges.ContainsKey(key) || !added.Add(key))
                {
                    segNew[i] = false;
                }
                else
                {
                    segNew[i] = true;
                }
            }

            var runs = new List<List<int>>();
            var current = new List<int>();
            for (int i = 0; i < segNew.Length; i++)
            {
                if (segNew[i])
                {
                    current.Add(i);
                }
                else if (current.Count > 0)
                {
                    runs.Add(current);
                    current = new List<int>();
                }
            }
            if (current.Count > 0) runs.Add(current);
            if (closed && runs.Count >= 2 && runs[0][0] == 0
                && runs[runs.Count - 1][runs[runs.Count - 1].Count - 1] == count - 1)
            {
                var merged = new List<int>(runs[runs.Count - 1].Count + runs[0].Count);
                merged.AddRange(runs[runs.Count - 1]);
                merged.AddRange(runs[0]);
                var newRuns = new List<List<int>>(runs.Count - 1) { merged };
                for (int i = 1; i < runs.Count - 1; i++) newRuns.Add(runs[i]);
                runs = newRuns;
            }
            var filteredRuns = new List<List<int>>();
            for (int i = 0; i < runs.Count; i++)
            {
                if (runs[i].Count >= 2) filteredRuns.Add(runs[i]);
            }

            var curveForSeg = new Dictionary<int, int>();
            var runCurves = new List<(int CurveId, List<int> Run, double[]? Frame)>(filteredRuns.Count);
            for (int rIdx = 0; rIdx < filteredRuns.Count; rIdx++)
            {
                var run = filteredRuns[rIdx];
                int curveId = Template.AllocId();
                double[]? frame = arcFrame != null ? (double[])arcFrame.Clone() : null;
                if (frame != null && !(run.Count == count && run[0] == 0))
                {
                    double startAngle = frame[14];
                    double endAngle = frame[15];
                    double sweep = endAngle - startAngle;
                    int first = run[0];
                    double a0 = startAngle + sweep * ((double)first / count);
                    double a1 = startAngle + sweep * ((double)(first + run.Count) / count);
                    if (closed && first + run.Count > count)
                    {
                        a0 -= 2.0 * Math.PI;
                        a1 -= 2.0 * Math.PI;
                    }
                    frame[14] = a0;
                    frame[15] = a1;
                }
                runCurves.Add((curveId, run, frame));
                for (int k = 0; k < run.Count; k++)
                {
                    curveForSeg[run[k]] = curveId;
                }
            }

            var edges = new List<int>(count);
            var runEdges = new Dictionary<int, List<int>>(runCurves.Count);
            for (int rIdx = 0; rIdx < runCurves.Count; rIdx++)
            {
                runEdges[runCurves[rIdx].CurveId] = new List<int>();
            }
            for (int i = 0; i < count; i++)
            {
                int start = AddVertex(coordinates[i % coordinates.Count]);
                int end = AddVertex(coordinates[(i + 1) % coordinates.Count]);
                int? curveId = curveForSeg.TryGetValue(i, out int cid) ? cid : (int?)null;
                var (edgeId, _) = AddEdge(start, end, layer, flags, curveId);
                edges.Add(edgeId);
                if (curveId.HasValue)
                {
                    runEdges[curveId.Value].Add(edgeId);
                }
            }

            int firstCurve = runCurves.Count > 0 ? runCurves[0].CurveId : 0;
            for (int rIdx = 0; rIdx < runCurves.Count; rIdx++)
            {
                var (curveId, _, frame) = runCurves[rIdx];
                var curveEdges = runEdges[curveId];
                var curveRecord = new VffRecord(VffTemplate.T_CURVE, null, new List<VffRecord>
                {
                    VffTemplate.EntityBase(curveId),
                    VffTlv.Record(VffTemplate.T_CURVE_COUNT, VffTlv.U32((uint)curveEdges.Count)),
                    VffTlv.Record(VffTemplate.T_CURVE_FLAG, VffTlv.U8(0)),
                    VffTlv.Record(VffTemplate.T_CURVE_FIRST, VffTlv.Varint(curveEdges[0])),
                    VffTlv.Record(VffTemplate.T_CURVE_LAST, VffTlv.Varint(curveEdges[curveEdges.Count - 1])),
                });
                if (frame != null)
                {
                    Pool(VffTemplate.T_ARC_CURVES).Children!.Add(
                        new VffRecord(VffTemplate.T_ARC_CURVE, null, new List<VffRecord>
                        {
                            curveRecord,
                            VffTlv.Record(VffTemplate.T_ARC_FRAME, VffTlv.F64s(frame)),
                        }));
                }
                else
                {
                    Pool(VffTemplate.T_CURVES).Children!.Add(curveRecord);
                }
            }
            return (firstCurve, edges);
        }

        public void AddModelAttributes(IReadOnlyList<AttributeDict> attributeDicts)
        {
            if (attributeDicts.Count == 0) return;
            VffRecord? drawing = null;
            if (Container.Children != null)
            {
                for (int i = 0; i < Container.Children.Count; i++)
                {
                    if (Container.Children[i].Tag == VffTemplate.T_DRAWING)
                    {
                        drawing = Container.Children[i];
                        break;
                    }
                }
            }
            if (drawing == null)
            {
                throw new InvalidOperationException("the model container has no drawing element");
            }
            var entityRecords = VffTlv.ParseRecords(
                drawing.Value(),
                new[]
                {
                    VffTemplate.T_ENTITY_BASE,
                    VffTemplate.T_ATTR_BLOCK,
                    VffTemplate.T_ATTR_LIST,
                    VffTemplate.T_ATTR_SET,
                    VffTemplate.T_ATTR_DICT,
                });
            VffRecord? entity = null;
            for (int i = 0; i < entityRecords.Count; i++)
            {
                if (entityRecords[i].Tag == VffTemplate.T_ENTITY_BASE)
                {
                    entity = entityRecords[i];
                    break;
                }
            }
            if (entity == null)
            {
                throw new InvalidOperationException("the model drawing element is malformed");
            }
            if (entity.Children == null) entity.Children = new List<VffRecord>();
            var existing = entity.Child(VffTemplate.T_ATTR_BLOCK);
            if (existing == null)
            {
                var created = VffTemplate.AttributeContainerRecord(attributeDicts);
                if (created != null) entity.Children.Add(created);
                drawing.Children = entityRecords;
                drawing.Payload = Array.Empty<byte>();
                return;
            }

            VffRecord? attributeSet = null;
            if (existing.Children != null)
            {
                for (int i = 0; i < existing.Children.Count; i++)
                {
                    if (existing.Children[i].Tag == VffTemplate.T_ATTR_LIST)
                    {
                        attributeSet = existing.Children[i].Child(VffTemplate.T_ATTR_SET);
                        if (attributeSet != null) break;
                    }
                }
            }
            if (attributeSet == null)
            {
                attributeSet = new VffRecord(VffTemplate.T_ATTR_SET, null, new List<VffRecord>());
                var newChildren = new List<VffRecord>
                {
                    new VffRecord(VffTemplate.T_ATTR_LIST, null, new List<VffRecord> { attributeSet }),
                };
                if (existing.Children != null) newChildren.AddRange(existing.Children);
                existing.Children = newChildren;
            }
            var children = attributeSet.Children ?? new List<VffRecord>();
            for (int d = 0; d < attributeDicts.Count; d++)
            {
                var dict = attributeDicts[d];
                var replacement = VffTemplate.AttributeDictionaryRecord(dict);
                byte[] targetName = VffTlv.Utf8Encode(dict.DictName);
                bool replaced = false;
                for (int i = 0; i < children.Count; i++)
                {
                    var current = children[i];
                    if (current.Tag != VffTemplate.T_ATTR_DICT) continue;
                    var nameNode = current.Child(VffTemplate.T_ATTR_NAME);
                    if (nameNode != null && ByteArraysEqual(nameNode.Payload, targetName))
                    {
                        children[i] = replacement;
                        replaced = true;
                        break;
                    }
                }
                if (!replaced)
                {
                    children.Add(replacement);
                }
            }
            attributeSet.Children = children;
            drawing.Children = entityRecords;
            drawing.Payload = Array.Empty<byte>();
        }

        private static bool ByteArraysEqual(byte[] a, byte[] b)
        {
            if (a.Length != b.Length) return false;
            for (int i = 0; i < a.Length; i++)
            {
                if (a[i] != b[i]) return false;
            }
            return true;
        }

        public VffRecord FinalizeContainer()
        {
            var children = new List<VffRecord>();
            var existing = Container.Children ?? new List<VffRecord>();
            VffRecord? drawing = null;
            for (int i = 0; i < existing.Count; i++)
            {
                if (existing[i].Tag == VffTemplate.T_DRAWING)
                {
                    drawing = existing[i];
                    break;
                }
            }
            if (drawing == null)
            {
                drawing = VffTemplate.DrawingRecord(ContainerId);
            }
            children.Add(drawing);
            for (int i = 0; i < VffTemplate.PoolTags.Length; i++)
            {
                if (Pools.TryGetValue(VffTemplate.PoolTags[i], out var pool))
                {
                    children.Add(pool);
                }
            }
            var ahead = new List<VffRecord>();
            var trailing = new List<VffRecord>();
            VffRecord? existingActive = null;
            for (int i = 0; i < existing.Count; i++)
            {
                var child = existing[i];
                if (VffTemplate.PoolTagSet.Contains(child.Tag)
                    || child.Tag == VffTemplate.T_DRAWING
                    || child.Tag == VffTemplate.T_ORDER
                    || child.Tag == VffTemplate.T_FLAGS_CONTAINER
                    || child.Tag == VffTemplate.T_BOUNDS
                    || child.Tag == VffTemplate.T_ACTIVE_SECTION)
                {
                    if (child.Tag == VffTemplate.T_ACTIVE_SECTION)
                    {
                        existingActive = child;
                    }
                    continue;
                }
                if (child.Tag == VffTemplate.T_RELATIONSHIPS)
                {
                    trailing.Add(child);
                }
                else
                {
                    ahead.Add(child);
                }
            }
            children.AddRange(ahead);
            var mergedOrder = new List<int>(_existingOrderList.Count + Order.Count);
            mergedOrder.AddRange(_existingOrderList);
            for (int i = 0; i < Order.Count; i++)
            {
                if (!_existingOrderSet.Contains(Order[i]))
                {
                    mergedOrder.Add(Order[i]);
                }
            }
            if (mergedOrder.Count > 0)
            {
                children.Add(VffTemplate.NewIdListTag(mergedOrder));
            }
            if (ActiveSection.HasValue)
            {
                children.Add(VffTlv.Record(VffTemplate.T_ACTIVE_SECTION, VffTlv.Varint(ActiveSection.Value)));
            }
            else if (existingActive != null)
            {
                children.Add(existingActive);
            }
            children.AddRange(trailing);

            var flagsRecord = Container.Child(VffTemplate.T_FLAGS_CONTAINER);
            if (Fresh)
            {
                children.Add(VffTlv.Record(VffTemplate.T_FLAGS_CONTAINER, VffTlv.U8(1)));
            }
            else if (flagsRecord != null)
            {
                children.Add(flagsRecord);
            }

            var oldBounds = Container.Child(VffTemplate.T_BOUNDS);
            if (Fresh || oldBounds != null)
            {
                double[]? bounds = Bounds;
                if (oldBounds != null && oldBounds.Payload.Length == 48)
                {
                    var values = new double[6];
                    for (int k = 0; k < 6; k++) values[k] = VffTlv.ReadF64Le(oldBounds.Payload, k * 8);
                    if (bounds == null)
                    {
                        bounds = values;
                    }
                    else
                    {
                        bounds = new[]
                        {
                            Math.Min(values[0], bounds[0]),
                            Math.Min(values[1], bounds[1]),
                            Math.Min(values[2], bounds[2]),
                            Math.Max(values[3], bounds[3]),
                            Math.Max(values[4], bounds[4]),
                            Math.Max(values[5], bounds[5]),
                        };
                    }
                }
                if (bounds == null)
                {
                    bounds = new[] { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 };
                }
                children.Add(VffTlv.Record(VffTemplate.T_BOUNDS, VffTlv.F64s(bounds)));
            }
            Container.Children = children;
            return Container;
        }
    }
}
