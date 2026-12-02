using System;
using System.Collections.Generic;
using System.IO.Compression;
using System.Linq;
using System.Text;

namespace OpenSkp
{
    /// <summary>Orchestrates the full parsing pipeline for both container
    /// eras, producing a shape-identical RawParsed regardless of which path
    /// ran. Mirrors Python's _core.full_parse() / legacy.full_parse_legacy().</summary>
    internal static class Core
    {
        internal sealed class RawParsed
        {
            public string Version = "unknown";
            /// <summary>The model's unit-system string (e.g. "Millimeter"),
            /// read from meta/meta.dat. Null for legacy files or when the
            /// tag isn't found.</summary>
            public string? Units = null;
            public Dictionary<string, (int R, int G, int B)> LayerColors = new Dictionary<string, (int, int, int)>();
            // Modern (VFF) files derive layers from Layer_<name>-prefixed
            // materials, which carry no visibility flag of their own -
            // unlike legacy MFC files, there is currently no known tag
            // exposing a VFF layer's hidden state, so every VFF layer
            // defaults to visible.
            public Dictionary<string, bool> LayerHidden = new Dictionary<string, bool>();
            public Dictionary<string, string> LayerLineStyles = new Dictionary<string, string>();
            public Dictionary<string, Dictionary<string, Dictionary<string, object?>>> LayerAttributeDictionaries =
                new Dictionary<string, Dictionary<string, Dictionary<string, object?>>>();
            public Dictionary<string, List<AttributeDict>> LayerTypedAttributeDictionaries =
                new Dictionary<string, List<AttributeDict>>();
            public Dictionary<long, string> LayerIdToName = new Dictionary<long, string>();
            public List<RawPage> Pages = new List<RawPage>();
            public ViewCamera? Camera = null;
            public List<RawDimension> Dimensions = new List<RawDimension>();
            public Dictionary<long, string> MaterialIdToName = new Dictionary<long, string>();
            public Dictionary<string, Geometry.RawMaterial> Materials = new Dictionary<string, Geometry.RawMaterial>();
            public Dictionary<string, Geometry.RawMaterial> MaterialsByFolder = new Dictionary<string, Geometry.RawMaterial>();
            public List<Geometry.RawStyle> Styles = new List<Geometry.RawStyle>();
            public ((int R, int G, int B) Front, (int R, int G, int B) Back)? FaceColors = null;
            public bool ColorByTag = false;
            public Dictionary<string, Dictionary<string, object?>> ModelAttributeDictionaries =
                new Dictionary<string, Dictionary<string, object?>>();
            public List<AttributeDict> ModelTypedAttributeDictionaries = new List<AttributeDict>();
            public Dictionary<long, Geometry.RawDefinition> DefsDict = new Dictionary<long, Geometry.RawDefinition>();
            public Geometry.RawDefinition Root = new Geometry.RawDefinition { Guid = "ROOT", Name = "ROOT_MODEL" };
            public int UnreadRootEntities = 0;
        }

        public static RawParsed FullParse(byte[] data, SkpParseOptions? options = null)
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            Observability.Log(options, SkpLogLevel.Information, $"Parsing buffer ({data.Length} bytes)");

            int headerLen = Math.Min(512, data.Length);
            var header = new byte[headerLen];
            Array.Copy(data, header, headerLen);

            if (!Vff.HasValidHeader(header))
            {
                throw new SkpParseException("Not a valid SketchUp file (bad header magic)", stage: "header");
            }

            if (Legacy.IsLegacy(data))
            {
                Observability.Log(options, SkpLogLevel.Debug, "Detected legacy MFC container; routing to legacy walker");
                return Legacy.FullParseLegacy(data, options);
            }

            string version = Vff.ExtractVersion(header);
            Observability.Log(options, SkpLogLevel.Debug, $"Detected version {version} (VFF/ZIP container)");

            int pkPos = Vff.FindZipOffset(data);
            if (pkPos < 0)
            {
                throw new SkpParseException("No ZIP container found", stage: "zip_extract");
            }

            var layerColors = new Dictionary<string, (int, int, int)>();
            var layerHidden = new Dictionary<string, bool>();
            var materials = new Dictionary<string, Geometry.RawMaterial>();
            var materialsByFolder = new Dictionary<string, Geometry.RawMaterial>();
            List<(string Folder, Geometry.RawMaterial Mat)> rawMaterialEntries;
            List<Geometry.RawStyle> styles;
            ChunkedBuffer modelDat;
            string? units;
            try
            {
                (rawMaterialEntries, styles, modelDat, units) = ReadVffZip(data, pkPos, materials.Count, options);
            }
            catch (Exception e) when (!(e is SkpParseException) && !(e is OutOfMemoryException))
            {
                throw new SkpParseException($"Invalid or damaged ZIP container: {e.Message}", stage: "zip_extract", innerException: e);
            }
            Observability.Log(options, SkpLogLevel.Debug, $"Read model.dat: {modelDat.Length} bytes");

            // Walk the TLV tree one top-level record at a time (instead of
            // building the whole file's tree at once) so peak memory is
            // bounded by the single largest definition/layer-manager/
            // material-manager/root block, not by the file's total node
            // count. Real production files can have 100k+ separate
            // component definitions; materializing all of them
            // simultaneously is what actually exhausts memory on large
            // files - not the (comparatively modest, ~1x) cost of
            // decompressing model.dat itself.
            var layerIdToName = new Dictionary<long, string>();
            var layerStyles = new Dictionary<string, long>();
            var lineStyles = new Dictionary<long, string>();
            var layerFolderToName = new Dictionary<string, string>(StringComparer.Ordinal);
            var materialIdToName = new Dictionary<long, string>();
            var defsDictRaw = new Dictionary<long, Geometry.RawDefinition>();
            var rootBuilder = new GeometryBuilder();
            var vertexPositions = new Dictionary<string, (double X, double Y, double Z)>();
            TlvNode? pageNode = null;
            ViewCamera? camera = null;
            (string Folder, string WorkingCopy, bool Modified) currentStyle = ("", "", false);
            var modelAttributeDicts = new Dictionary<string, Dictionary<string, object?>>();

            foreach (var rec in Tlv.IterTopLevelLazy(modelDat, 0, modelDat.Length, Tlv.ContainerTags))
            {
                var el = rec.Node;
                try
                {
                    var single = new List<TlvNode> { el };
                    Geometry.CollectLayers(single, layerIdToName, layerHidden, layerStyles, layerFolderToName);
                    Geometry.CollectLineStyles(single, lineStyles);
                    Geometry.CollectMaterialIds(single, materialIdToName);
                    Geometry.CollectDefs(single, defsDictRaw);
                    PagesDimensions.ScanVertexPositions(el, vertexPositions);
                    if (pageNode == null)
                    {
                        pageNode = PagesDimensions.FindPageNode(el);
                    }
                    if (el.Tag == "FA01")
                    {
                        var cam = PagesDimensions.ParseViewCamera(el.Payload);
                        if (cam != null) camera = cam;
                    }
                    if (el.Tag == "0602")
                    {
                        foreach (var (ctag, cbody) in Tlv.ParseFlat(el.Payload))
                        {
                            if (ctag == "7869") currentStyle = ParseCurrentStyle(cbody);
                        }
                    }
                    if (el.Tag == "F601")
                    {
                        Geometry.ExtractGeometryFromNodes(el.Children, rootBuilder);
                        modelAttributeDicts = Geometry.EntityAttributeDictionaries(el.Children);
                    }
                }
                catch (Exception e) when (!(e is SkpParseException) && !(e is OutOfMemoryException))
                {
                    throw new SkpParseException(
                        $"Failed while processing top-level record: {e.Message}",
                        stage: "tlv_walk", recordIndex: rec.Index, totalRecords: rec.Total, tag: el.Tag,
                        innerException: e);
                }
                // `el` (and its whole subtree) is now unreferenced and
                // eligible for garbage collection before the next top-level
                // record is built.
                if (rec.Index % ParseTuning.ProgressInterval == 0 || rec.Index == rec.Total - 1)
                {
                    Observability.Progress(options, "tlv_walk", rec.Index + 1, rec.Total);
                    Observability.Log(options, SkpLogLevel.Debug, $"Processed {rec.Index + 1}/{rec.Total} top-level records");
                }
            }

            Observability.Log(
                options, SkpLogLevel.Information,
                $"Parse complete: {defsDictRaw.Count} defs ({sw.Elapsed.TotalSeconds:F2}s)");

            foreach (var s in styles)
            {
                s.Active = currentStyle.Folder.Length > 0 && s.Folder == currentStyle.Folder;
                s.Modified = s.Active && currentStyle.Modified;
                s.WorkingCopy = currentStyle.WorkingCopy.Length > 0 && s.Folder == currentStyle.WorkingCopy;
            }

            var layerLineStyles = new Dictionary<string, string>();
            foreach (var kv in layerStyles)
            {
                if (lineStyles.TryGetValue(kv.Value, out var lsName))
                {
                    layerLineStyles[kv.Key] = lsName;
                }
            }

            var realMaterialFolders = new HashSet<string>(materialIdToName.Values, StringComparer.Ordinal);
            foreach (var (folderName, mat) in rawMaterialEntries)
            {
                bool hasExactLayer = layerFolderToName.TryGetValue(folderName, out var exactLayerName);
                if ((hasExactLayer || mat.Name.StartsWith("Layer_", StringComparison.Ordinal))
                    && !realMaterialFolders.Contains(folderName))
                {
                    string tagName = hasExactLayer ? exactLayerName! : mat.Name.Substring(6);
                    layerColors[tagName] = (mat.R, mat.G, mat.B);
                    if (!layerHidden.ContainsKey(tagName))
                    {
                        layerHidden[tagName] = false;
                    }
                }
                else
                {
                    materials[mat.Name] = mat;
                    if (folderName.Length > 0)
                    {
                        materialsByFolder[folderName] = mat;
                    }
                }
            }

            if (!layerIdToName.ContainsKey(1))
            {
                layerIdToName[1] = "Layer0";
            }
            if (!layerColors.ContainsKey("Layer0"))
            {
                layerColors["Layer0"] = (136, 136, 136);
            }
            if (!layerHidden.ContainsKey("Layer0"))
            {
                layerHidden["Layer0"] = false;
            }

            List<RawPage> pages;
            try
            {
                pages = PagesDimensions.ParsePages(pageNode);
            }
            catch (Exception e) when (!(e is OutOfMemoryException))
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse pages: {e.Message}");
                pages = new List<RawPage>();
            }

            var dimensions = new List<RawDimension>();
            try
            {
                PagesDimensions.AssignVffAnnotations(modelDat, vertexPositions, rootBuilder, defsDictRaw, dimensions);
            }
            catch (Exception e) when (!(e is OutOfMemoryException))
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse annotations: {e.Message}");
                dimensions.Clear();
            }

            ((int R, int G, int B) Front, (int R, int G, int B) Back)? faceColors;
            try
            {
                faceColors = ModelFaceColors(modelDat);
            }
            catch (Exception e) when (!(e is OutOfMemoryException))
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse model face colours: {e.Message}");
                faceColors = null;
            }

            bool colorByTag;
            try
            {
                colorByTag = ModelColorByTag(modelDat);
            }
            catch (Exception e) when (!(e is OutOfMemoryException))
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse model ColorByTag: {e.Message}");
                colorByTag = false;
            }

            return new RawParsed
            {
                Version = version,
                Units = units,
                LayerColors = layerColors,
                LayerHidden = layerHidden,
                LayerLineStyles = layerLineStyles,
                LayerIdToName = layerIdToName,
                Pages = pages,
                Camera = camera,
                Dimensions = dimensions,
                MaterialIdToName = materialIdToName,
                Materials = materials,
                MaterialsByFolder = materialsByFolder,
                Styles = styles,
                FaceColors = faceColors,
                ColorByTag = colorByTag,
                ModelAttributeDictionaries = modelAttributeDicts,
                DefsDict = defsDictRaw,
                Root = new Geometry.RawDefinition
                {
                    Guid = "ROOT",
                    Name = "ROOT_MODEL",
                    AttributeDictionaries = modelAttributeDicts,
                    Builder = rootBuilder,
                },
            };
        }

        private static (List<(string Folder, Geometry.RawMaterial Mat)> RawMaterials, List<Geometry.RawStyle> Styles, ChunkedBuffer ModelDat, string? Units)
            ReadVffZip(byte[] data, int pkPos, int initialMaterialCount, SkpParseOptions? options)
        {
            using var zip = Vff.OpenZip(data, pkPos);
            var rawMaterialEntries = new List<(string Folder, Geometry.RawMaterial Mat)>();

            foreach (var entry in zip.Entries)
            {
                string name = entry.FullName;
                if (name.EndsWith("material.xml", StringComparison.Ordinal) && name.StartsWith("materials/", StringComparison.Ordinal))
                {
                    Vff.ValidateEntrySize(entry);
                    byte[] xmlData;
                    using (var s = entry.Open())
                    using (var ms = new System.IO.MemoryStream())
                    {
                        s.CopyTo(ms);
                        xmlData = ms.ToArray();
                    }
                    Geometry.RawMaterial? mat;
                    try
                    {
                        mat = Geometry.ParseMaterialXml(zip, name, xmlData, options);
                    }
                    catch (Exception e)
                    {
                        mat = null;
                        Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse material.xml {name}: {e.Message}");
                    }
                    if (mat != null)
                    {
                        var parts = name.Split('/');
                        string folderName = parts.Length > 1 ? parts[1] : "";
                        rawMaterialEntries.Add((folderName, mat));
                    }
                }
            }

            var styles = new List<Geometry.RawStyle>();
            foreach (var entry in zip.Entries)
            {
                string name = entry.FullName;
                if (!(name.StartsWith("styles/", StringComparison.Ordinal) && name.EndsWith("style.xml", StringComparison.Ordinal)))
                {
                    continue;
                }
                Vff.ValidateEntrySize(entry);
                byte[] xmlData;
                using (var s = entry.Open())
                using (var ms = new System.IO.MemoryStream())
                {
                    s.CopyTo(ms);
                    xmlData = ms.ToArray();
                }
                var style = Geometry.ParseStyleXml(xmlData, name, options);
                if (style != null)
                {
                    styles.Add(style);
                }
            }

            Observability.Log(options, SkpLogLevel.Debug, $"Parsed {initialMaterialCount} materials, {styles.Count} styles");

            // Units (meta/meta.dat) - VFF-only; legacy files carry no
            // equivalent container.
            string? units = null;
            var metaDatEntry = zip.GetEntry("meta/meta.dat");
            if (metaDatEntry != null)
            {
                try
                {
                    Vff.ValidateEntrySize(metaDatEntry);
                    byte[] metaData;
                    using (var s = metaDatEntry.Open())
                    using (var ms = new System.IO.MemoryStream())
                    {
                        s.CopyTo(ms);
                        metaData = ms.ToArray();
                    }
                    units = Vff.ReadMetaUnits(metaData);
                }
                catch (Exception e)
                {
                    units = null;
                    Observability.Log(options, SkpLogLevel.Debug, $"Failed to read units from meta/meta.dat: {e.Message}");
                }
            }

            var modelDatEntry = zip.GetEntry("model.dat");
            if (modelDatEntry == null)
            {
                throw new SkpParseException("model.dat not found in ZIP container", stage: "zip_extract");
            }
            Vff.ValidateEntrySize(modelDatEntry);
            // model.dat routinely decompresses to several GB on real
            // production files (SketchUp's binary format has been observed
            // compressing at ~10x) - well past .NET's ~2.1GB single-array
            // limit. Read it into a ChunkedBuffer (multiple bounded
            // segments) instead of one MemoryStream, using the ZIP entry's
            // own recorded uncompressed length so each segment is allocated
            // once at its exact final size.
            ChunkedBuffer modelDat;
            using (var s = modelDatEntry.Open())
            {
                modelDat = ChunkedBuffer.FromStream(s, modelDatEntry.Length);
            }

            return (rawMaterialEntries, styles, modelDat, units);
        }

        private static (string Folder, string WorkingCopy, bool Modified) ParseCurrentStyle(byte[] catalog)
        {
            var listed = new List<(byte[] Id, string Name)>();
            byte[]? currentId = null;
            string folder = "";
            string workingCopy = "";
            bool modified = false;
            foreach (var (tag, value) in Tlv.ParseFlat(catalog))
            {
                if (tag == "7969")
                {
                    foreach (var (t, entry) in Tlv.ParseFlat(value))
                    {
                        if (t != "6C6B") continue;
                        var nm = Tlv.FindFlat(Tlv.ParseFlat(entry), "6F6B");
                        var ids = Tlv.FindFlat(Tlv.ParseFlat(entry), "DC05");
                        var eid = ids != null ? Tlv.FindFlat(Tlv.ParseFlat(ids), "DE05") : null;
                        if (nm != null && eid != null)
                        {
                            listed.Add((eid, System.Text.Encoding.UTF8.GetString(nm)));
                        }
                    }
                }
                else if (tag == "7A69")
                {
                    currentId = value;
                }
                else if (tag == "7C69")
                {
                    modified = value.Length > 0 && value[0] != 0;
                }
                else if (tag == "7B69")
                {
                    foreach (var (t, entry) in Tlv.ParseFlat(value))
                    {
                        if (t == "6C6B")
                        {
                            var nm = Tlv.FindFlat(Tlv.ParseFlat(entry), "6F6B");
                            if (nm != null) workingCopy = System.Text.Encoding.UTF8.GetString(nm);
                        }
                    }
                }
            }
            if (currentId != null)
            {
                foreach (var (eid, name) in listed)
                {
                    if (eid.Length == currentId.Length)
                    {
                        bool eq = true;
                        for (int idx = 0; idx < eid.Length; idx++)
                        {
                            if (eid[idx] != currentId[idx]) { eq = false; break; }
                        }
                        if (eq) folder = name;
                    }
                }
            }
            return (folder, workingCopy, modified);
        }

        private static readonly byte[] FaceFrontTag = { 0x5C, 0x73, 0x04, 0x00, 0x00, 0x00 };
        private static readonly byte[] FaceBackTag = { 0x5D, 0x73, 0x04, 0x00, 0x00, 0x00 };

        private static ((int R, int G, int B) Front, (int R, int G, int B) Back)? ModelFaceColors(ChunkedBuffer modelDat)
        {
            long at = 0;
            while (at >= 0 && at + 20 <= modelDat.Length)
            {
                at = modelDat.IndexOf(FaceFrontTag, at);
                if (at < 0 || at + 20 > modelDat.Length) break;
                byte[] tail = modelDat.Slice(at + 6, 14);
                if (tail[4] == FaceBackTag[0]
                    && tail[5] == FaceBackTag[1]
                    && tail[6] == FaceBackTag[2]
                    && tail[7] == FaceBackTag[3]
                    && tail[8] == FaceBackTag[4]
                    && tail[9] == FaceBackTag[5])
                {
                    return (
                        (tail[0], tail[1], tail[2]),
                        (tail[10], tail[11], tail[12])
                    );
                }
                at += 1;
            }
            return null;
        }

        private static readonly byte[] RenderingOptionsOuterTag = { 0xFB, 0x01 };

        private static bool ModelColorByTag(ChunkedBuffer modelDat)
        {
            long at = 0;
            while (at >= 0 && at + 12 <= modelDat.Length)
            {
                at = modelDat.IndexOf(RenderingOptionsOuterTag, at);
                if (at < 0 || at + 12 > modelDat.Length) break;
                if (modelDat[at + 6] == 0x3C && modelDat[at + 7] == 0x73)
                {
                    uint outerLen = modelDat.ReadU32(at + 2);
                    uint innerLen = modelDat.ReadU32(at + 8);
                    if (outerLen >= 6
                        && outerLen - 6 == innerLen
                        && innerLen <= 65536
                        && at + 12 + innerLen <= modelDat.Length)
                    {
                        byte[] body = modelDat.Slice(at + 12, (int)innerLen);
                        int p = 0;
                        while (p + 6 <= body.Length)
                        {
                            ushort tag = Tlv.ReadU16(body, p);
                            uint sz = Tlv.ReadU32(body, p + 2);
                            p += 6;
                            if (sz > (uint)(body.Length - p)) break;
                            if (tag == 0x7347 && sz == 1 && body[p] <= 1)
                            {
                                return body[p] == 1;
                            }
                            p += (int)sz;
                        }
                    }
                }
                at += 1;
            }
            return false;
        }
    }
}
