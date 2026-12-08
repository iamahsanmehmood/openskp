using System;
using System.Collections.Generic;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace OpenSkp
{
    internal sealed class GeometryBuilderFace
    {
        public List<List<(long EdgeId, long Orientation)>> Loops = new List<List<(long, long)>>();
        public (double X, double Y, double Z) Normal = (0.0, 0.0, 1.0);
        public long? MaterialId;
        public long? BackMaterialId;
        public double[]? UvTransform;
        public double[]? UvTransformBack;
        public bool UvProjected;
        public bool UvProjectedBack;
        public bool Hidden;
        public long PersistentId;
        public long? LayerId;
        public Dictionary<string, Dictionary<string, object?>> AttributeDicts =
            new Dictionary<string, Dictionary<string, object?>>();
        public List<AttributeDict> TypedAttributeDicts = new List<AttributeDict>();
    }

    internal sealed class GeometryBuilderInstance
    {
        public string PersistentId = "";
        public long Offset;
        public long? Id;
        public string? RefGuid;
        public long? RefIdx;
        public string? Name;
        public List<double> Matrix = new List<double>();
        public long? MaterialId;
        public bool Hidden;
        public bool IsGroup;
        public List<TlvNode> Children = new List<TlvNode>();
        /// <summary>This instance's own explicit layer override (unresolved
        /// numeric TLV ID), or null when it has none - an instance without
        /// one inherits its *placement's* layer, only resolvable once the
        /// scene graph is flattened (see Scene.cs's InstanceNode.Layer).</summary>
        public long? LayerId;
        /// <summary>Dynamic Component key/value properties attached directly
        /// to this instance - populated eagerly for both legacy (pre-2021
        /// MFC, via Legacy.ExtractLegacyDynamicProperties) and VFF instances
        /// (via ExtractDynamicProperties on this instance's own D007/DC05
        /// children).</summary>
        public Dictionary<string, string>? Properties;

        /// <summary>Every attribute dictionary attached to this instance
        /// (both legacy MFC and VFF), keyed by the dictionary's own declared
        /// name, not just the one "dynamic_attributes" dictionary Properties
        /// above covers - see Geometry.ExtractAttributeDictionaries and
        /// LegacyReaders.ExtractLegacyAttributeDictionaries.</summary>
        public Dictionary<string, Dictionary<string, object?>>? AttributeDicts;
        public List<AttributeDict> TypedAttributeDicts = new List<AttributeDict>();
    }

    /// <summary>Accumulates the raw geometry extracted for one component
    /// definition (or the implicit ROOT definition). Mirrors Python's
    /// _GeometryBuilder in _core.py.</summary>
    /// <summary>The analytic frame of a Curve that is one arc: the points
    /// <c>Center + cos(t) * XAxis + sin(t) * YAxis</c> for <c>t</c> from <c>StartAngle</c> to
    /// <c>EndAngle</c>.</summary>
    internal sealed class ArcFrame
    {
        public (double X, double Y, double Z) Center;
        public (double X, double Y, double Z) Normal;
        public (double X, double Y, double Z) XAxis;
        public (double X, double Y, double Z) YAxis;
        public double StartAngle;
        public double EndAngle;
    }

    internal sealed class GeometryBuilder
    {
        public Dictionary<long, (double X, double Y, double Z)> Vertices = new Dictionary<long, (double, double, double)>();
        public Dictionary<long, (long? V1, long? V2)> Edges = new Dictionary<long, (long?, long?)>();
        public Dictionary<long, int> EdgeFlags = new Dictionary<long, int>();
        public Dictionary<long, long> EdgeLayers = new Dictionary<long, long>();
        /// <summary>Edge id -> entity id of the Curve the edge belongs to (SketchUp's <c>Edge#curve</c>).</summary>
        public Dictionary<long, long> EdgeCurves = new Dictionary<long, long>();
        /// <summary>Legacy edge slot -> persistent id (null for VFF, where edge id is already persistent).</summary>
        public Dictionary<long, long>? EdgePids;
        /// <summary>Curve id -> its analytic arc, for the curves that are arcs.</summary>
        public Dictionary<long, ArcFrame> ArcCurves = new Dictionary<long, ArcFrame>();
        public Dictionary<long, GeometryBuilderFace> Faces = new Dictionary<long, GeometryBuilderFace>();
        public List<GeometryBuilderInstance> Instances = new List<GeometryBuilderInstance>();
        public List<SectionPlane> SectionPlanes = new List<SectionPlane>();
        public List<TextEntity> Texts = new List<TextEntity>();
        public List<Dimension> Dimensions = new List<Dimension>();
        public List<ConstructionLine> ConstructionLines = new List<ConstructionLine>();
        public List<ConstructionPoint> ConstructionPoints = new List<ConstructionPoint>();
    }

    internal static class Geometry
    {
        private static readonly int[] WindowsGuidOrder =
            { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };

        /// <summary>Convert 16 Windows-order GUID bytes into canonical uppercase 32-hex UUID order.</summary>
        public static string GuidFromWindowsBytes(byte[] bytes)
        {
            if (bytes == null || bytes.Length != 16)
            {
                throw new ArgumentException("GUID must contain exactly 16 bytes", nameof(bytes));
            }
            const string hex = "0123456789ABCDEF";
            var chars = new char[32];
            for (int idx = 0; idx < 16; idx++)
            {
                byte b = bytes[WindowsGuidOrder[idx]];
                chars[idx * 2] = hex[b >> 4];
                chars[idx * 2 + 1] = hex[b & 0x0F];
            }
            return new string(chars);
        }

        public static Dictionary<string, Dictionary<string, object?>> EntityAttributeDictionaries(List<TlvNode> nodes)
        {
            var entity = nodes.FirstOrDefault(n => n.Tag == "8813");
            if (entity == null) return new Dictionary<string, Dictionary<string, object?>>();
            var d007 = entity.Children.FirstOrDefault(c => c.Tag == "D007");
            if (d007 == null) return new Dictionary<string, Dictionary<string, object?>>();
            return ExtractAttributeDictionaries(d007);
        }

        public static TlvNode? FindChildTag(List<TlvNode> nodes, string target)
        {
            foreach (var n in nodes)
            {
                if (n.Tag == target) return n;
                var res = FindChildTag(n.Children, target);
                if (res != null) return res;
            }
            return null;
        }

        public static void FindAllNodesRec(List<TlvNode> nodes, string targetTag, List<TlvNode> results)
        {
            foreach (var n in nodes)
            {
                if (n.Tag == targetTag) results.Add(n);
                FindAllNodesRec(n.Children, targetTag, results);
            }
        }

        /// <summary>Mirrors Python's extract_entity_id exactly: only DE05 and
        /// a DE05-prefixed DC05 resolve an ID here (unlike collect_layers /
        /// collect_material_ids, which also fall back to a bare var-int read
        /// when the DC05 payload lacks the DE05 marker).</summary>
        public static long? ExtractEntityId(TlvNode node)
        {
            foreach (var child in node.Children)
            {
                if (child.Tag == "DE05")
                {
                    return Tlv.ParseVarInt(child.Payload, 0, child.Payload.Length);
                }
                if (child.Tag == "DC05")
                {
                    var payload = child.Payload;
                    if (payload.Length >= 2 && payload[0] == 0xDE && payload[1] == 0x05)
                    {
                        uint de05Len = Tlv.ReadU32(payload, 2);
                        return Tlv.ParseVarInt(payload, 6, (int)de05Len);
                    }
                }
            }
            foreach (var child in node.Children)
            {
                var res = ExtractEntityId(child);
                if (res != null) return res;
            }
            return null;
        }

        /// <summary>Entity-ID resolution used by collect_layers /
        /// collect_material_ids: falls back to a raw var-int read of the
        /// whole DC05 payload when it doesn't start with the DE05 marker.</summary>
        private static long ParseIdFromDc05(byte[] payload)
        {
            if (payload.Length >= 2 && payload[0] == 0xDE && payload[1] == 0x05)
            {
                uint de05Len = Tlv.ReadU32(payload, 2);
                return Tlv.ParseVarInt(payload, 6, (int)de05Len);
            }
            return Tlv.ParseVarInt(payload, 0, payload.Length);
        }

        public static (double[]? Front, double[]? Back) ExtractUvTransforms(byte[] dc05Payload)
        {
            var dd05 = Tlv.FindFlat(Tlv.ParseFlat(dc05Payload), "DD05");
            if (dd05 == null) return (null, null);
            var b136 = Tlv.FindFlat(Tlv.ParseFlat(dd05), "B136");
            if (b136 == null) return (null, null);
            var b236 = Tlv.FindFlat(Tlv.ParseFlat(b136), "B236");
            if (b236 == null) return (null, null);
            var t1027 = Tlv.FindFlat(Tlv.ParseFlat(b236), "1027");
            if (t1027 == null) return (null, null);

            var sides = Tlv.ParseFlat(t1027);
            double[]? front = ExtractUvSide(sides, "1127");
            double[]? back = ExtractUvSide(sides, "1227");
            return (front, back);
        }

        private static double[]? ExtractUvSide(List<(string Tag, byte[] Body)> sides, string sideTag)
        {
            var side = Tlv.FindFlat(sides, sideTag);
            if (side == null) return null;
            var t1327 = Tlv.FindFlat(Tlv.ParseFlat(side), "1327");
            if (t1327 == null) return null;
            var t1527 = Tlv.FindFlat(Tlv.ParseFlat(t1327), "1527");
            if (t1527 == null || t1527.Length != 72) return null;
            var mat = new double[9];
            for (int i = 0; i < 9; i++) mat[i] = Tlv.ReadF64(t1527, i * 8);
            return mat;
        }

        /// <summary>Dynamic Component key/value pairs from an instance's D007
        /// attribute container. Mirrors Python's _core.extract_dynamic_properties
        /// and TypeScript's extractDynamicProperties: DC05's payload isn't part
        /// of the main model.dat TLV tree (DC05 isn't a top-level container
        /// tag), so it's re-parsed here with its own, more specific
        /// container-tag set - within that tree, a B636 tag carries a property
        /// key and the AD38 tag immediately after it carries that property's
        /// value.</summary>
        private static readonly HashSet<string> PropContainerTags = new HashSet<string>
        {
            // AE38 (array-of-values wrapper) added alongside the VFF
            // multi-value-type decode below (openskp#285) - without it,
            // Tlv.ParseRecursive never descends into an array attribute's
            // own elements, so ExtractAttributeDictionaries has nothing to
            // recurse into regardless of DecodeVffAttrValue's own AE38
            // handling. Matches Python's own _PROP_CONTAINER_TAGS exactly.
            "DD05", "B536", "B136", "B236", "B336", "B036", "A438", "AE38",
        };

        // Attribute value type tags found inside an A438 wrapper - the
        // VFF-format counterpart of legacy's own type table, verified the
        // same way (real bytes, not guessed): AD38 string, AF38 Length,
        // A938 plain double - SketchUp genuinely uses two different tags
        // for the same 8-byte float64 encoding depending on whether the
        // value is a Length or a plain Float - A738 int32, B438 Point3d,
        // B538 Vector3d (each 3 x f64, 24 bytes flat, no per-component
        // tags), AA38 bool (one byte), AC38 time (u32 Unix seconds) -
        // matching Python's own _decode_vff_attr_value exactly.
        private static readonly HashSet<string> VffAttrDoubleTags = new HashSet<string> { "AF38", "A938" };

        /// <summary>Decode one A438-wrapped attribute value node into a
        /// native .NET value. A438 with no children is null; otherwise it
        /// has exactly one child holding the value's own type tag. An
        /// unrecognized type tag (or a payload of the wrong size for its
        /// tag) is left undecoded (returns null) rather than guessed at -
        /// matching this project's standing rule to never assume an
        /// unverified binary layout. Mirrors Python's
        /// <c>_decode_vff_attr_value</c> exactly.</summary>
        private static object? DecodeVffAttrValue(TlvNode a438Node)
        {
            if (a438Node.Children.Count == 0) return null;
            var child = a438Node.Children[0];
            var tag = child.Tag;
            var payload = child.Payload;
            if (tag == "AD38") return Encoding.UTF8.GetString(payload);
            if (tag == "AA38" && payload.Length == 1) return payload[0] != 0;
            if (VffAttrDoubleTags.Contains(tag) && payload.Length == 8) return Tlv.ReadF64(payload, 0);
            if (tag == "A738" && payload.Length == 4) return Tlv.ReadI32(payload, 0);
            // a time: Unix seconds, unsigned as in classic files
            if (tag == "AC38" && payload.Length == 4) return Tlv.ReadU32(payload, 0);
            if ((tag == "B438" || tag == "B538") && payload.Length == 24)
            {
                return new double[] { Tlv.ReadF64(payload, 0), Tlv.ReadF64(payload, 8), Tlv.ReadF64(payload, 16) };
            }
            if (tag == "AE38")
            {
                return child.Children.Select(DecodeVffAttrValue).ToList();
            }
            return null;
        }

        /// <summary>Render an already-typed VFF attribute value as a
        /// string, matching <see cref="ExtractDynamicProperties"/>'s
        /// pre-existing <c>Dictionary&lt;string, string&gt;</c> contract -
        /// mirrors Python's <c>_stringify_vff_attr_value</c> exactly.</summary>
        public static string StringifyVffAttrValue(object? value)
        {
            if (value == null) return "";
            if (value is bool b) return b ? "1" : "0";
            if (value is System.Collections.IEnumerable enumerable && value is not string)
            {
                var parts = new List<string>();
                foreach (var v in enumerable) parts.Add(StringifyVffAttrValue(v));
                return string.Join(",", parts);
            }
            return Convert.ToString(value, System.Globalization.CultureInfo.InvariantCulture) ?? "";
        }

        /// <summary>Extract EVERY attribute dictionary attached to a D007
        /// container node, keyed by the dictionary's own declared name (tag
        /// B436) rather than merged into one flat dict - mirrors Python's
        /// <c>_core.extract_attribute_dictionaries</c> exactly (openskp#254),
        /// decoding every value type the format carries rather than only
        /// strings (openskp#255) - see <see cref="DecodeVffAttrValue"/> for
        /// the full type table this project has ground-truthed.
        ///
        /// Each dictionary is a B436 (name) node immediately followed by a
        /// sibling entries container (typically B536) holding that
        /// dictionary's own B636 (key name) / A438 (type-tagged value)
        /// pairs. Returns an empty dict when the entity carries no DC05
        /// subtree at all.</summary>
        public static Dictionary<string, Dictionary<string, object?>> ExtractAttributeDictionaries(TlvNode d007)
        {
            var dictionaries = new Dictionary<string, Dictionary<string, object?>>();
            var dc05 = d007.Children.FirstOrDefault(c => c.Tag == "DC05");
            if (dc05 == null) return dictionaries;
            var buffer = ChunkedBuffer.FromArray(dc05.Payload);
            var propElements = Tlv.ParseRecursive(buffer, 0, buffer.Length, PropContainerTags);

            // currentKey lives OUTSIDE ExtractEntries (reset per dictionary
            // by Walk below, right before each call) rather than as a local
            // inside it, mirroring ExtractDynamicProperties's own
            // ExtractProps - a still-in-scope-across-recursion requirement,
            // even though B636/A438 are direct siblings here (unlike that
            // function's B636/AD38, which can be split across a recursion
            // level) - kept for the same defensive reason: a real file's
            // exact nesting isn't something to assume beyond what's been
            // ground-truthed.
            string? currentKey = null;
            void ExtractEntries(List<TlvNode> nodes, Dictionary<string, object?> entries)
            {
                foreach (var n in nodes)
                {
                    if (n.Tag == "B636")
                    {
                        // Property key name (UTF-8 string)
                        currentKey = Encoding.UTF8.GetString(n.Payload);
                    }
                    else if (n.Tag == "A438" && currentKey != null)
                    {
                        // Type-tagged property value matching preceding key
                        entries[currentKey] = DecodeVffAttrValue(n);
                        currentKey = null;
                    }
                    else
                    {
                        ExtractEntries(n.Children, entries);
                    }
                }
            }

            void Walk(List<TlvNode> nodes)
            {
                for (int i = 0; i < nodes.Count; i++)
                {
                    if (nodes[i].Tag == "B436")
                    {
                        var name = Encoding.UTF8.GetString(nodes[i].Payload);
                        var entries = new Dictionary<string, object?>();
                        currentKey = null;
                        if (i + 1 < nodes.Count)
                        {
                            ExtractEntries(nodes[i + 1].Children, entries);
                        }
                        dictionaries[name] = entries;
                    }
                    else
                    {
                        Walk(nodes[i].Children);
                    }
                }
            }

            Walk(propElements);
            return dictionaries;
        }

        /// <summary>Extracts every B636 (key)/AD38 (string value) pair
        /// found anywhere under a D007 node's DC05 subtree, merged into one
        /// flat dict regardless of which named attribute dictionary (if
        /// any) each pair belongs to - this is InstancedNode.Properties'/
        /// Instance.Properties' own established contract (real-fixture
        /// tests depend on it seeing entries from plugin-authored
        /// dictionaries too, e.g. a SteelFramer-authored "generator" key
        /// living under that plugin's own named dictionary, not
        /// SketchUp's "dynamic_attributes"). NOT the same view as Python's
        /// like-named extract_dynamic_properties, which isolates just
        /// "dynamic_attributes" - seeing every dictionary's entries here
        /// unfiltered predates this project's own dictionary-name-aware
        /// ExtractAttributeDictionaries (below) and changing it now would
        /// be a real behavior break for existing callers, not a fix.</summary>
        public static Dictionary<string, string> ExtractDynamicProperties(TlvNode d007)
        {
            var dc05 = d007.Children.FirstOrDefault(c => c.Tag == "DC05");
            if (dc05 == null) return new Dictionary<string, string>();
            var buffer = ChunkedBuffer.FromArray(dc05.Payload);
            var propElements = Tlv.ParseRecursive(buffer, 0, buffer.Length, PropContainerTags);
            var properties = new Dictionary<string, string>();
            string? currentKey = null;
            void ExtractProps(List<TlvNode> nodes)
            {
                foreach (var n in nodes)
                {
                    if (n.Tag == "B636")
                    {
                        // Property key name (UTF-8 string)
                        currentKey = Encoding.UTF8.GetString(n.Payload);
                    }
                    else if (n.Tag == "AD38" && currentKey != null)
                    {
                        // Property value (UTF-8 string) matching preceding key
                        properties[currentKey] = Encoding.UTF8.GetString(n.Payload);
                        currentKey = null;
                    }
                    ExtractProps(n.Children);
                }
            }
            ExtractProps(propElements);
            return properties;
        }

        // Matches SketchUp's own auto-generated placeholder definition names
        // ("Group#1", "Component#12"), which carry no more meaning than the
        // internal index they'd otherwise fall back to - mirrors Python's
        // _is_generic_definition_name()/C++'s is_generic_definition_name()
        // exactly (same pattern, same purpose). Shared by Scene.cs's and
        // InstancedScene.cs's own display-name resolution.
        private static readonly Regex GenericDefinitionNamePattern =
            new Regex(@"^(?:Group|Component)\d*#\d+$", RegexOptions.Compiled);

        public static bool IsGenericDefinitionName(string name) =>
            GenericDefinitionNamePattern.IsMatch(name);

        // "name"/"label"/"code" checked in this order, first dictionary
        // (other than dynamic_attributes/SU_InstanceSet) and first key found
        // wins - mirrors Python's/C++'s own name_override_keys default.
        private static readonly string[] NameOverrideKeys = { "name", "label", "code" };

        /// <summary>Look for a display-name override in any attribute
        /// dictionary the instance carries OTHER than "dynamic_attributes"
        /// (SketchUp's own Dynamic Components dictionary, already surfaced
        /// separately as Properties) or "SU_InstanceSet" - whichever
        /// third-party plugin wrote it (FrameBuilder's "name", TechSteel's
        /// "label", etc.), same fallback order and exclusions as Python's/
        /// C++'s own instanced_scene/scene name-resolution. Returns null
        /// when no override is present.</summary>
        public static string? FindNameOverride(Dictionary<string, Dictionary<string, object?>>? attributeDicts)
        {
            if (attributeDicts == null) return null;
            foreach (var pair in attributeDicts)
            {
                if (pair.Key == "dynamic_attributes" || pair.Key == "SU_InstanceSet") continue;
                foreach (var key in NameOverrideKeys)
                {
                    if (pair.Value.TryGetValue(key, out var raw) && raw != null)
                    {
                        // A real override is always a string in practice
                        // (SketchUp attribute-dictionary name/label/code
                        // entries), but stringify whatever's there anyway -
                        // matches Python's own `str(val)` on the override,
                        // rather than assuming the type.
                        var val = StringifyVffAttrValue(raw);
                        if (!string.IsNullOrEmpty(val)) return val;
                    }
                }
            }
            return null;
        }

        public static void ExtractGeometryFromNodes(List<TlvNode> elements, GeometryBuilder builder)
        {
            foreach (var el in elements)
            {
                string tag = el.Tag;

                if (tag == "C409")
                {
                    var vId = ExtractEntityId(el);
                    var c509 = FindChildTag(el.Children, "C509");
                    if (vId != null && c509 != null && c509.Payload.Length >= 24)
                    {
                        double x = Tlv.ReadF64(c509.Payload, 0);
                        double y = Tlv.ReadF64(c509.Payload, 8);
                        double z = Tlv.ReadF64(c509.Payload, 16);
                        builder.Vertices[vId.Value] = (x, y, z);
                    }
                }
                else if (tag == "B80B")
                {
                    var eId = ExtractEntityId(el);
                    if (eId != null)
                    {
                        var v1Node = FindChildTag(el.Children, "B90B");
                        var v2Node = FindChildTag(el.Children, "BA0B");
                        long? v1 = v1Node != null ? Tlv.ParseVarInt(v1Node.Payload, 0, v1Node.Payload.Length) : (long?)null;
                        long? v2 = v2Node != null ? Tlv.ParseVarInt(v2Node.Payload, 0, v2Node.Payload.Length) : (long?)null;
                        builder.Edges[eId.Value] = (v1, v2);

                        var d007 = el.Children.FirstOrDefault(c => c.Tag == "D007");
                        if (d007 != null)
                        {
                            var d307 = d007.Children.FirstOrDefault(c => c.Tag == "D307");
                            if (d307 != null && d307.Payload.Length > 0)
                            {
                                builder.EdgeFlags[eId.Value] = d307.Payload[0];
                            }
                            var d207 = d007.Children.FirstOrDefault(c => c.Tag == "D207");
                            if (d207 != null && d207.Payload.Length > 0)
                            {
                                builder.EdgeLayers[eId.Value] = Tlv.ParseVarInt(d207.Payload, 0, d207.Payload.Length);
                            }
                        }

                        // BB0B = the parent Curve's entity id (Edge#curve).
                        var bb0b = FindChildTag(el.Children, "BB0B");
                        if (bb0b != null && bb0b.Payload.Length > 0)
                        {
                            long curveId = Tlv.ParseVarInt(bb0b.Payload, 0, bb0b.Payload.Length);
                            if (curveId != 0) builder.EdgeCurves[eId.Value] = curveId;
                        }
                    }
                }
                else if (tag == "2C4C")
                {
                    // A Curve (384A: its entity id and edge count) and, when the curve is an arc,
                    // 2D4C: 16 doubles - center, normal, the plane constant, x axis, y axis,
                    // radius, start angle, end angle. Checked against SketchUp 2025's own
                    // SUArcCurve getters.
                    var curve = FindChildTag(el.Children, "384A");
                    var arc = FindChildTag(el.Children, "2D4C");
                    if (curve != null && arc != null && arc.Payload.Length == 128)
                    {
                        var curveId = ExtractEntityId(curve);
                        if (curveId != null)
                        {
                            double F(int i) => Tlv.ReadF64(arc.Payload, i * 8);
                            builder.ArcCurves[curveId.Value] = new ArcFrame
                            {
                                Center = (F(0), F(1), F(2)),
                                Normal = (F(3), F(4), F(5)),
                                XAxis = (F(7), F(8), F(9)),
                                YAxis = (F(10), F(11), F(12)),
                                StartAngle = F(14),
                                EndAngle = F(15),
                            };
                        }
                    }
                }
                else if (tag == "AC0D")
                {
                    var fId = ExtractEntityId(el);
                    if (fId != null)
                    {
                        var normal = (0.0, 0.0, 1.0);
                        var ad0d = FindChildTag(el.Children, "AD0D");
                        if (ad0d != null && ad0d.Payload.Length >= 24)
                        {
                            normal = (Tlv.ReadF64(ad0d.Payload, 0), Tlv.ReadF64(ad0d.Payload, 8), Tlv.ReadF64(ad0d.Payload, 16));
                        }

                        var ae0d = FindChildTag(el.Children, "AE0D");
                        var loops = new List<List<(long, long)>>();
                        if (ae0d != null)
                        {
                            var loopNodes = new List<TlvNode>();
                            FindAllNodesRec(ae0d.Children, "9411", loopNodes);
                            foreach (var ln in loopNodes)
                            {
                                var coEdges = new List<(long, long)>();
                                var coNodes = new List<TlvNode>();
                                FindAllNodesRec(ln.Children, "A00F", coNodes);
                                foreach (var cn in coNodes)
                                {
                                    var payload = cn.Payload;
                                    long? edgeId = null;
                                    long? orient = null;
                                    int subPos = 0;
                                    while (subPos < payload.Length - 6)
                                    {
                                        byte b0 = payload[subPos];
                                        byte b1 = payload[subPos + 1];
                                        uint subSize = Tlv.ReadU32(payload, subPos + 2);
                                        if (subPos + 6 + subSize <= payload.Length)
                                        {
                                            long val = Tlv.ParseVarInt(payload, subPos + 6, (int)subSize);
                                            if (b0 == 0xA1 && b1 == 0x0F) edgeId = val;
                                            else if (b0 == 0xA2 && b1 == 0x0F) orient = val;
                                        }
                                        subPos += 6 + (int)subSize;
                                    }
                                    if (edgeId != null && orient != null)
                                    {
                                        // Normalize to the documented CoEdge contract (+1 = same
                                        // direction as the edge, -1 = reversed) - the raw A20F
                                        // value is SketchUp's own bit (0 = forward, 1 = reversed).
                                        coEdges.Add((edgeId.Value, orient.Value == 0 ? 1 : -1));
                                    }
                                }
                                if (coEdges.Count > 0) loops.Add(coEdges);
                            }
                        }

                        long? faceMatId = null;
                        long? faceLayerId = null;
                        double[]? uvFront = null;
                        double[]? uvBack = null;
                        bool faceHidden = false;
                        Dictionary<string, Dictionary<string, object?>>? faceAttrDicts = null;
                        var d007 = el.Children.FirstOrDefault(c => c.Tag == "D007");
                        if (d007 != null)
                        {
                            var d107 = d007.Children.FirstOrDefault(c => c.Tag == "D107");
                            if (d107 != null)
                            {
                                faceMatId = Tlv.ParseVarInt(d107.Payload, 0, d107.Payload.Length);
                            }
                            var d207 = d007.Children.FirstOrDefault(c => c.Tag == "D207");
                            if (d207 != null && d207.Payload.Length > 0)
                            {
                                faceLayerId = Tlv.ParseVarInt(d207.Payload, 0, d207.Payload.Length);
                            }
                            var dc05 = d007.Children.FirstOrDefault(c => c.Tag == "DC05");
                            if (dc05 != null)
                            {
                                (uvFront, uvBack) = ExtractUvTransforms(dc05.Payload);
                            }
                            faceAttrDicts = ExtractAttributeDictionaries(d007);
                            // D307 = display flags, same record edges already
                            // read (base 0x06, +0x01 hidden) - faces carry the
                            // identical tag under their own D007 container.
                            var d307 = d007.Children.FirstOrDefault(c => c.Tag == "D307");
                            if (d307 != null && d307.Payload.Length > 0)
                            {
                                faceHidden = (d307.Payload[0] & 0x01) != 0;
                            }
                        }

                        long? backMatId = null;
                        var af0d = el.Children.FirstOrDefault(c => c.Tag == "AF0D");
                        if (af0d != null && af0d.Payload.Length > 0)
                        {
                            backMatId = Tlv.ParseVarInt(af0d.Payload, 0, af0d.Payload.Length);
                        }

                        builder.Faces[fId.Value] = new GeometryBuilderFace
                        {
                            Loops = loops,
                            Normal = normal,
                            MaterialId = faceMatId,
                            BackMaterialId = backMatId,
                            UvTransform = uvFront,
                            UvTransformBack = uvBack,
                            Hidden = faceHidden,
                            LayerId = faceLayerId,
                            AttributeDicts = faceAttrDicts ?? new Dictionary<string, Dictionary<string, object?>>(),
                        };
                    }
                }
                else if (tag == "6419")
                {
                    var nodesToSearch = el.Children.Count > 0 ? el.Children : new List<TlvNode> { el };
                    string? guid = null;
                    long? defIdx = null;
                    string? name = null;
                    var matrix = new List<double>();

                    var guidNode = FindChildTag(nodesToSearch, "6819");
                    if (guidNode != null && guidNode.Payload.Length == 16)
                    {
                        guid = GuidFromWindowsBytes(guidNode.Payload);
                    }
                    var defIdxNode = FindChildTag(nodesToSearch, "6719");
                    if (defIdxNode != null)
                    {
                        defIdx = Tlv.ParseVarInt(defIdxNode.Payload, 0, defIdxNode.Payload.Length);
                    }
                    var nameNode = FindChildTag(nodesToSearch, "6519");
                    if (nameNode != null)
                    {
                        name = Encoding.UTF8.GetString(nameNode.Payload);
                    }
                    var matNode = FindChildTag(nodesToSearch, "6619");
                    if (matNode != null && matNode.Payload.Length >= 104)
                    {
                        for (int idx = 0; idx < 13; idx++)
                        {
                            matrix.Add(Tlv.ReadF64(matNode.Payload, idx * 8));
                        }
                    }

                    long? instMatId = null;
                    bool instHidden = false;
                    long? instLayerId = null;
                    string instPid = "";
                    Dictionary<string, string>? instProperties = null;
                    Dictionary<string, Dictionary<string, object?>>? instAttributeDicts = null;
                    var instD007 = el.Children.FirstOrDefault(c => c.Tag == "D007");
                    if (instD007 != null)
                    {
                        var dc05 = instD007.Children.FirstOrDefault(c => c.Tag == "DC05");
                        if (dc05 != null && dc05.Payload.Length > 0)
                        {
                            byte[] idb = dc05.Payload;
                            if (idb.Length >= 6 && idb[0] == 0xDE && idb[1] == 0x05)
                            {
                                uint z = Tlv.ReadU32(idb, 2);
                                if (z <= idb.Length - 6)
                                {
                                    var sub = new byte[z];
                                    Array.Copy(idb, 6, sub, 0, (int)z);
                                    idb = sub;
                                }
                            }
                            instPid = Tlv.ToHexUpper(idb);
                        }
                        var d107 = instD007.Children.FirstOrDefault(c => c.Tag == "D107");
                        if (d107 != null)
                        {
                            instMatId = Tlv.ParseVarInt(d107.Payload, 0, d107.Payload.Length);
                        }
                        var d207 = instD007.Children.FirstOrDefault(c => c.Tag == "D207");
                        if (d207 != null && d207.Payload.Length > 0)
                        {
                            instLayerId = Tlv.ParseVarInt(d207.Payload, 0, d207.Payload.Length);
                        }
                        instProperties = ExtractDynamicProperties(instD007);
                        instAttributeDicts = ExtractAttributeDictionaries(instD007);
                        // D307 = display flags, same record edges/faces already
                        // read (base 0x06, +0x01 hidden).
                        var instD307 = instD007.Children.FirstOrDefault(c => c.Tag == "D307");
                        if (instD307 != null && instD307.Payload.Length > 0)
                        {
                            instHidden = (instD307.Payload[0] & 0x01) != 0;
                        }
                    }

                    builder.Instances.Add(new GeometryBuilderInstance
                    {
                        PersistentId = instPid,
                        Offset = el.Offset,
                        Id = ExtractEntityId(el),
                        RefGuid = guid,
                        RefIdx = defIdx,
                        Name = name,
                        Matrix = matrix,
                        MaterialId = instMatId,
                        Hidden = instHidden,
                        LayerId = instLayerId,
                        Properties = instProperties,
                        AttributeDicts = instAttributeDicts,
                        Children = el.Children,
                    });
                }
                else if (tag == "6942")
                {
                    // VFF construction line: 6A42 contains point/direction and
                    // start/end distance parameters, eight little-endian doubles;
                    // 6842 -> D007 holds D307 (display flags, +0x01 hidden) and D207 (layer id).
                    var body = FindChildTag(el.Children, "6A42");
                    if (body != null && body.Payload.Length >= 64)
                    {
                        var p = body.Payload;
                        var point = (X: Tlv.ReadF64(p, 0), Y: Tlv.ReadF64(p, 8), Z: Tlv.ReadF64(p, 16));
                        var direction = (X: Tlv.ReadF64(p, 24), Y: Tlv.ReadF64(p, 32), Z: Tlv.ReadF64(p, 40));
                        (double X, double Y, double Z)? Endpoint(double distance)
                        {
                            return Math.Abs(distance) < 1e20
                                ? (point.X + direction.X * distance, point.Y + direction.Y * distance, point.Z + direction.Z * distance)
                                : null;
                        }
                        var flagsNode = FindChildTag(el.Children, "D307");
                        bool clHidden = flagsNode != null && flagsNode.Payload.Length > 0 && (flagsNode.Payload[0] & 0x01) != 0;
                        var layerNode = FindChildTag(el.Children, "D207");
                        long? clLayerId = layerNode != null && layerNode.Payload.Length > 0
                            ? Tlv.ParseVarInt(layerNode.Payload, 0, layerNode.Payload.Length)
                            : (long?)null;
                        builder.ConstructionLines.Add(new ConstructionLine
                        {
                            Point = point,
                            Direction = direction,
                            Start = Endpoint(Tlv.ReadF64(p, 48)),
                            End = Endpoint(Tlv.ReadF64(p, 56)),
                            Layer = clLayerId?.ToString() ?? "",
                            LayerId = clLayerId,
                            Hidden = clHidden,
                        });
                    }
                }
                else if (tag == "6C42")
                {
                    // VFF construction point: 6D42 stores its 3D position;
                    // 6842 -> D007 holds D307 (display flags) and D207 (layer id).
                    var pos = FindChildTag(el.Children, "6D42");
                    if (pos != null && pos.Payload.Length >= 24)
                    {
                        var flagsNode = FindChildTag(el.Children, "D307");
                        bool cpHidden = flagsNode != null && flagsNode.Payload.Length > 0 && (flagsNode.Payload[0] & 0x01) != 0;
                        var layerNode = FindChildTag(el.Children, "D207");
                        long? cpLayerId = layerNode != null && layerNode.Payload.Length > 0
                            ? Tlv.ParseVarInt(layerNode.Payload, 0, layerNode.Payload.Length)
                            : (long?)null;
                        builder.ConstructionPoints.Add(new ConstructionPoint
                        {
                            Position = (Tlv.ReadF64(pos.Payload, 0), Tlv.ReadF64(pos.Payload, 8), Tlv.ReadF64(pos.Payload, 16)),
                            Layer = cpLayerId?.ToString() ?? "",
                            LayerId = cpLayerId,
                            Hidden = cpHidden,
                        });
                    }
                }
                else if (tag == "5C44")
                {
                    // VFF section plane (9313 -> 5C44 -> 5D44 plane, 5E44 name, 5F44 symbol, D007 drawbase).
                    var planeNode = FindChildTag(el.Children, "5D44");
                    var nameNode = FindChildTag(el.Children, "5E44");
                    var symbolNode = FindChildTag(el.Children, "5F44");
                    var flagsNode = FindChildTag(el.Children, "D307");
                    bool spHidden = flagsNode != null && flagsNode.Payload.Length > 0 && (flagsNode.Payload[0] & 0x01) != 0;
                    var layerNode = FindChildTag(el.Children, "D207");
                    long? spLayerId = layerNode != null && layerNode.Payload.Length > 0
                        ? Tlv.ParseVarInt(layerNode.Payload, 0, layerNode.Payload.Length)
                        : (long?)null;
                    double[] plane = (planeNode != null && planeNode.Payload.Length == 32)
                        ? new double[]
                        {
                            Tlv.ReadF64(planeNode.Payload, 0),
                            Tlv.ReadF64(planeNode.Payload, 8),
                            Tlv.ReadF64(planeNode.Payload, 16),
                            Tlv.ReadF64(planeNode.Payload, 24),
                        }
                        : new double[] { 0.0, 0.0, 1.0, 0.0 };
                    builder.SectionPlanes.Add(new SectionPlane
                    {
                        Plane = plane,
                        Name = nameNode != null ? Encoding.UTF8.GetString(nameNode.Payload) : "",
                        Label = symbolNode != null ? Encoding.UTF8.GetString(symbolNode.Payload) : "",
                        Hidden = spHidden,
                        Layer = spLayerId?.ToString() ?? "",
                    });
                }
                else if (el.Children.Count > 0)
                {
                    ExtractGeometryFromNodes(el.Children, builder);
                }
            }
        }

        // ── Layer / material ID lookups (used by Core.FullParse) ──────────

        public static void CollectLayers(
            List<TlvNode> nodes,
            Dictionary<long, string> layerIdToName,
            Dictionary<string, bool>? layerHidden = null,
            Dictionary<string, long>? layerStyles = null,
            Dictionary<string, string>? layerFolderToName = null)
        {
            foreach (var el in nodes)
            {
                if (el.Tag == "993A")
                {
                    foreach (var child in el.Children)
                    {
                        if (child.Tag == "8C3C")
                        {
                            var dc05 = FindChildTag(child.Children, "DC05");
                            var nameNode = FindChildTag(child.Children, "8D3C");
                            if (dc05 != null && nameNode != null)
                            {
                                long lId = ParseIdFromDc05(dc05.Payload);
                                string lName = Encoding.UTF8.GetString(nameNode.Payload);
                                layerIdToName[lId] = lName;

                                if (layerFolderToName != null)
                                {
                                    var matWrap = FindChildTag(child.Children, "8F3C");
                                    if (matWrap != null && matWrap.Payload.Length >= 6)
                                    {
                                        var pl = matWrap.Payload;
                                        int pos = 0;
                                        while (pos <= pl.Length - 6)
                                        {
                                            uint subSize = Tlv.ReadU32(pl, pos + 2);
                                            if (pos + 6 + subSize > pl.Length) break;
                                            if (pl[pos] == 0xC8 && pl[pos + 1] == 0x32)
                                            {
                                                int ip = pos + 6;
                                                int iend = pos + 6 + (int)subSize;
                                                while (ip <= iend - 6)
                                                {
                                                    uint iSize = Tlv.ReadU32(pl, ip + 2);
                                                    if (ip + 6 + iSize > iend) break;
                                                    if (pl[ip] == 0xCC && pl[ip + 1] == 0x32)
                                                    {
                                                        string folder = Encoding.UTF8.GetString(pl, ip + 6, (int)iSize);
                                                        layerFolderToName[folder] = lName;
                                                    }
                                                    ip += 6 + (int)iSize;
                                                }
                                            }
                                            pos += 6 + (int)subSize;
                                        }
                                    }
                                }

                                // 8E3C: a single byte, 1 = hidden / 0 = visible -
                                // confirmed byte-for-byte against a real
                                // production file's own Tags panel (openskp
                                // FrameSmart pipeline report, 2026-09-08): every
                                // layer showing a hollow (hidden) eye icon had
                                // 8E3C=01, every visible one had 8E3C=00. Mirrors
                                // Python's own collect_layers exactly
                                // (openskp#285) - the VFF-format counterpart of
                                // the legacy format's already-known layer-hidden
                                // flag (see LegacyReaders' own LayerRec.Hidden).
                                if (layerHidden != null)
                                {
                                    var hiddenNode = FindChildTag(child.Children, "8E3C");
                                    if (hiddenNode != null && hiddenNode.Payload.Length > 0)
                                    {
                                        layerHidden[lName] = hiddenNode.Payload[0] == 1;
                                    }
                                }
                                if (layerStyles != null)
                                {
                                    var styleNode = FindChildTag(child.Children, "913C");
                                    if (styleNode != null && styleNode.Payload.Length > 0)
                                    {
                                        long sid = ParseIdFromDc05(styleNode.Payload);
                                        if (sid != 0)
                                        {
                                            layerStyles[lName] = sid;
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                CollectLayers(el.Children, layerIdToName, layerHidden, layerStyles, layerFolderToName);
            }
        }

        private static void CollectLineStylesBuf(byte[] payload, Dictionary<long, string> lineStyles)
        {
            foreach (var (rtag, rbody) in Tlv.ParseFlat(payload))
            {
                if (rtag == "7640")
                {
                    long id = 0;
                    string name = "";
                    foreach (var (ctag, cbody) in Tlv.ParseFlat(rbody))
                    {
                        if (ctag == "DC05" && cbody.Length > 0)
                        {
                            id = ParseIdFromDc05(cbody);
                        }
                        else if (ctag == "7740")
                        {
                            name = Encoding.UTF8.GetString(cbody);
                        }
                    }
                    if (id != 0 && name.Length > 0)
                    {
                        lineStyles[id] = name;
                    }
                }
                else if (rbody.Length > 0)
                {
                    CollectLineStylesBuf(rbody, lineStyles);
                }
            }
        }

        public static void CollectLineStyles(List<TlvNode> nodes, Dictionary<long, string> lineStyles)
        {
            foreach (var el in nodes)
            {
                if (el.Tag == "0802" && el.Payload.Length > 0)
                {
                    CollectLineStylesBuf(el.Payload, lineStyles);
                }
                else if (el.Children.Count > 0)
                {
                    CollectLineStyles(el.Children, lineStyles);
                }
            }
        }

        public static void CollectMaterialIds(List<TlvNode> nodes, Dictionary<long, string> materialIdToName)
        {
            foreach (var el in nodes)
            {
                if (el.Tag == "C832")
                {
                    var dc05 = FindChildTag(el.Children, "DC05");
                    var nameNode = FindChildTag(el.Children, "CC32");
                    if (dc05 != null && nameNode != null)
                    {
                        long mId = ParseIdFromDc05(dc05.Payload);
                        string mName = Encoding.UTF8.GetString(nameNode.Payload);
                        materialIdToName[mId] = mName;
                    }
                }
                CollectMaterialIds(el.Children, materialIdToName);
            }
        }

        internal sealed class RawDefinition
        {
            public string? Guid;
            public string? Name;
            public bool AlwaysFacesCamera;
            public bool ShadowsFaceSun;
            public bool IsImage;
            public bool IsGroup;
            public Dictionary<string, Dictionary<string, object?>> AttributeDictionaries =
                new Dictionary<string, Dictionary<string, object?>>();
            public List<AttributeDict> TypedAttributeDictionaries = new List<AttributeDict>();
            public GeometryBuilder Builder = new GeometryBuilder();
        }

        public static void CollectDefs(List<TlvNode> nodes, Dictionary<long, RawDefinition> defsDict)
        {
            foreach (var el in nodes)
            {
                if (el.Tag == "7C15")
                {
                    string? guid = null;
                    string? name = null;
                    bool facesCamera = false;
                    bool shadowsFaceSun = false;
                    bool isImage = false;
                    bool isGroup = false;
                    foreach (var child in el.Children)
                    {
                        if (child.Tag == "7D15" && child.Payload.Length == 16)
                        {
                            guid = GuidFromWindowsBytes(child.Payload);
                        }
                        else if (child.Tag == "7E15")
                        {
                            name = Encoding.UTF8.GetString(child.Payload);
                        }
                        else if (child.Tag == "581B")
                        {
                            int pos = 0;
                            var pl = child.Payload;
                            while (pos <= pl.Length - 6)
                            {
                                string subTag = pl[pos].ToString("X2") + pl[pos + 1].ToString("X2");
                                uint subSize = Tlv.ReadU32(pl, pos + 2);
                                if (pos + 6 + subSize > pl.Length) break;
                                if (subTag == "5D1B" && subSize >= 1)
                                {
                                    facesCamera = Tlv.ParseVarInt(pl, pos + 6, (int)subSize) == 1;
                                }
                                else if (subTag == "5E1B" && subSize >= 1)
                                {
                                    shadowsFaceSun = Tlv.ParseVarInt(pl, pos + 6, (int)subSize) == 1;
                                }
                                pos += 6 + (int)subSize;
                            }
                        }
                        else if (child.Tag == "8315" && child.Payload.Length > 0)
                        {
                            // Definition kind: 0 for a component, 1 for a group (what
                            // SketchUp's own API reports too), 2 for the quad definition
                            // backing an Image entity.
                            long kind = Tlv.ParseVarInt(child.Payload, 0, child.Payload.Length);
                            isImage = kind == 2;
                            isGroup = kind == 1;
                        }
                    }
                    long? entId = ExtractEntityId(el);
                    var builder = new GeometryBuilder();
                    ExtractGeometryFromNodes(el.Children, builder);
                    if (entId != null)
                    {
                        defsDict[entId.Value] = new RawDefinition
                        {
                            Guid = guid,
                            Name = name,
                            AlwaysFacesCamera = facesCamera,
                            ShadowsFaceSun = shadowsFaceSun,
                            IsImage = isImage,
                            IsGroup = isGroup,
                            AttributeDictionaries = EntityAttributeDictionaries(el.Children),
                            Builder = builder,
                        };
                    }
                }
                CollectDefs(el.Children, defsDict);
            }
        }

        // ── material.xml / style.xml parsing ──────────────────────────────

        internal sealed class RawTexture
        {
            public string Filename = "";
            public double XScale;
            public double YScale;
            public byte[]? Data;
            public (byte R, byte G, byte B, byte A)? AvgColor;
        }

        internal sealed class RawMaterial
        {
            public string Name = "";
            public int R = 128, G = 128, B = 128;
            /// <summary>The raw RGBA color record's alpha byte, 0-255
            /// (255 = fully opaque). Independent of Transparency, which
            /// carries the newer XML material definition's own
            /// trans/useTrans opacity - a real material only ever
            /// populates one of the two, and callers combine them (see
            /// FaceGroups.ResolveTransparency).</summary>
            public int A = 255;
            public double Transparency = 1.0;
            public bool Colorized;
            public int ColorizeType;
            public RawTexture? Texture;
            public Dictionary<string, Dictionary<string, object?>> AttributeDictionaries =
                new Dictionary<string, Dictionary<string, object?>>();
            public List<AttributeDict> TypedAttributeDictionaries = new List<AttributeDict>();
        }

        internal sealed class RawStyle
        {
            public string Name = "";
            public string Description = "";
            public (int R, int G, int B)? FrontColor;
            public (int R, int G, int B)? BackColor;
            public Dictionary<int, StyleItem> Items = new Dictionary<int, StyleItem>();
            public string Folder = "";
            public bool Active;
            public bool WorkingCopy;
            public bool Modified;
        }

        private static readonly XNamespace MatNs = "http://sketchup.google.com/schemas/sketchup/1.0/material";
        private static readonly XNamespace StyleNs = "http://sketchup.google.com/schemas/sketchup/1.0/style";
        private static readonly XNamespace TypesNs = "http://sketchup.google.com/schemas/1.0/types";

        private static readonly Regex MaterialOpenTagRegex =
            new Regex(@"<(?:[A-Za-z_][\w.-]*:)?material\b([^>]*)>", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex MaterialNameAttrRegex =
            new Regex(@"(?:^|\s)name\s*=\s*(?:""([^""]*)""|'([^']*)')", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex XmlEntityRegex =
            new Regex(@"&(lt|gt|amp|apos|quot|#\d+|#x[0-9a-fA-F]+);", RegexOptions.Compiled);

        internal static string? ExtractRawMaterialXmlName(string xmlText)
        {
            var tm = MaterialOpenTagRegex.Match(xmlText);
            if (!tm.Success) return null;
            var am = MaterialNameAttrRegex.Match(tm.Groups[1].Value);
            if (!am.Success) return null;
            string raw = am.Groups[1].Success ? am.Groups[1].Value : am.Groups[2].Value;
            string eolNormalized = raw.Replace("\r\n", "\n").Replace("\r", "\n");
            return XmlEntityRegex.Replace(eolNormalized, m =>
            {
                string ent = m.Groups[1].Value;
                switch (ent)
                {
                    case "lt": return "<";
                    case "gt": return ">";
                    case "amp": return "&";
                    case "apos": return "'";
                    case "quot": return "\"";
                    default:
                        if (ent.Length > 1 && ent[0] == '#')
                        {
                            bool hex = ent.Length > 2 && (ent[1] == 'x' || ent[1] == 'X');
                            var style = hex ? System.Globalization.NumberStyles.HexNumber : System.Globalization.NumberStyles.Integer;
                            if (int.TryParse(ent.Substring(hex ? 2 : 1), style, System.Globalization.CultureInfo.InvariantCulture, out int cp)
                                && cp >= 0 && cp <= 0x10FFFF)
                            {
                                return char.ConvertFromUtf32(cp);
                            }
                        }
                        return m.Value;
                }
            });
        }

        /// <summary>Parse one materials/&lt;folder&gt;/material.xml entry.
        /// xmlName is the archive path (e.g. "materials/Wood/material.xml"),
        /// used to resolve sibling texture image files.</summary>
        public static RawMaterial? ParseMaterialXml(ZipArchive zip, string xmlName, byte[] xmlData, SkpParseOptions? options = null)
        {
            string xmlText = Encoding.UTF8.GetString(xmlData);
            XElement root;
            try
            {
                root = XDocument.Parse(xmlText).Root!;
            }
            catch (Exception e)
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse material.xml {xmlName}: {e.Message}");
                return null;
            }

            var matElem = root.Descendants(MatNs + "material").FirstOrDefault();
            if (matElem == null) return null;

            string matName = ExtractRawMaterialXmlName(xmlText) ?? (string?)matElem.Attribute("name") ?? "unknown";
            int r = (int?)matElem.Attribute("colorRed") ?? 128;
            int g = (int?)matElem.Attribute("colorGreen") ?? 128;
            int b = (int?)matElem.Attribute("colorBlue") ?? 128;

            double trans;
            if ((string?)matElem.Attribute("useTrans") == "1")
            {
                double raw = ParseDoubleOr((string?)matElem.Attribute("trans"), 0.0);
                trans = Math.Min(Math.Max(1.0 - raw, 0.0), 1.0);
            }
            else
            {
                trans = 1.0;
            }

            bool colorized = (string?)matElem.Attribute("type") == "2";
            int colorizeType = (int?)matElem.Attribute("colorizeType") ?? 0;

            var mat = new RawMaterial
            {
                Name = matName,
                R = r,
                G = g,
                B = b,
                Transparency = trans,
                Colorized = colorized,
                ColorizeType = colorizeType,
            };

            mat.Texture = ExtractTexture(zip, xmlName, matElem);
            mat.AttributeDictionaries = ParseMaterialXmlAttributeDictionaries(matElem);
            return mat;
        }

        private static object? DecodeMaterialXmlAttrValue(XElement el, int depth = 0)
        {
            if (depth > 64) return null;
            string vtype = ((string?)el.Attribute("type") ?? "").Trim();
            if (vtype == "0") return null;
            if (vtype == "11")
            {
                var list = new List<object?>();
                foreach (var ch in el.Elements())
                {
                    list.Add(DecodeMaterialXmlAttrValue(ch, depth + 1));
                }
                return list;
            }
            if (vtype == "17" || vtype == "18")
            {
                foreach (var ch in el.Elements())
                {
                    string local = ch.Name.LocalName;
                    if (local == "point" || local == "vector")
                    {
                        if (double.TryParse((string?)ch.Attribute("x") ?? "0", System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out double x)
                            && double.TryParse((string?)ch.Attribute("y") ?? "0", System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out double y)
                            && double.TryParse((string?)ch.Attribute("z") ?? "0", System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out double z))
                        {
                            return new double[] { x, y, z };
                        }
                        return null;
                    }
                }
                return null;
            }
            string txt = el.Value;
            if (vtype == "10" || vtype.Length == 0) return txt;
            if (vtype == "7")
            {
                string s = txt.Trim().ToLowerInvariant();
                return s != "0" && s != "false" && s.Length > 0;
            }
            if (vtype == "2" || vtype == "3" || vtype == "4")
            {
                return int.TryParse(txt.Trim(), System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out int iv)
                    ? (object)iv
                    : null;
            }
            if (vtype == "9")
            {
                return uint.TryParse(txt.Trim(), System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out uint uv)
                    ? (object)uv
                    : null;
            }
            if (vtype == "5" || vtype == "6" || vtype == "12")
            {
                return double.TryParse(txt.Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out double dv)
                    ? (object)dv
                    : null;
            }
            if (vtype == "8")
            {
                if (long.TryParse(txt.Trim(), System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out long rawColor))
                {
                    uint packed = unchecked((uint)rawColor);
                    return new byte[]
                    {
                        (byte)(packed & 0xFFu),
                        (byte)((packed >> 8) & 0xFFu),
                        (byte)((packed >> 16) & 0xFFu),
                        (byte)((packed >> 24) & 0xFFu),
                    };
                }
                return null;
            }
            return txt;
        }

        private static Dictionary<string, Dictionary<string, object?>> ParseMaterialXmlAttributeDictionaries(XElement matElem)
        {
            var result = new Dictionary<string, Dictionary<string, object?>>();
            var dictsElem = matElem.Elements().FirstOrDefault(e => e.Name.LocalName == "AttributeDictionaries");
            if (dictsElem == null) return result;
            foreach (var ad in dictsElem.Elements())
            {
                if (ad.Name.LocalName != "AttributeDictionary") continue;
                string? dictName = (string?)ad.Attribute("name");
                if (dictName == null) continue;
                var entries = new Dictionary<string, object?>();
                foreach (var attr in ad.Elements())
                {
                    if (attr.Name.LocalName != "Attribute") continue;
                    string? key = (string?)attr.Attribute("key");
                    if (key == null) continue;
                    entries[key] = DecodeMaterialXmlAttrValue(attr, 0);
                }
                result[dictName] = entries;
            }
            return result;
        }

        private static double ParseDoubleOr(string? s, double fallback)
        {
            if (string.IsNullOrEmpty(s)) return fallback;
            return double.TryParse(s, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var v) ? v : fallback;
        }

        private static RawTexture? ExtractTexture(ZipArchive zip, string xmlName, XElement matElem)
        {
            var texElem = matElem.Element(MatNs + "texture");
            if (texElem == null) return null;

            string filename = (string?)texElem.Attribute("textureFilename") ?? "";
            double xScale = ParseDoubleOr((string?)texElem.Attribute("xScale"), 0.0);
            double yScale = ParseDoubleOr((string?)texElem.Attribute("yScale"), 0.0);
            (byte R, byte G, byte B, byte A)? avgColor = null;
            string avgRaw = ((string?)texElem.Attribute("avgColor") ?? "").Trim();
            if (avgRaw.Length > 0 && uint.TryParse(avgRaw, System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out uint packedAvg))
            {
                avgColor = (
                    (byte)(packedAvg & 0xFFu),
                    (byte)((packedAvg >> 8) & 0xFFu),
                    (byte)((packedAvg >> 16) & 0xFFu),
                    (byte)((packedAvg >> 24) & 0xFFu));
            }

            int lastSlash = xmlName.LastIndexOf('/');
            string folder = lastSlash >= 0 ? xmlName.Substring(0, lastSlash) : "";

            byte[]? data = null;
            var entryNames = new List<string>(zip.Entries.Count);
            var entrySet = new HashSet<string>(StringComparer.Ordinal);
            foreach (var e in zip.Entries)
            {
                entryNames.Add(e.FullName);
                entrySet.Add(e.FullName);
            }

            // 1. Image named by textureFilename.
            if (filename.Length > 0)
            {
                string fnClean = StripLeadingRelPrefix(filename);
                string[] fnCandidates =
                {
                    folder.Length > 0 ? folder + "/" + filename : filename,
                    folder.Length > 0 && fnClean.Length > 0 ? folder + "/" + fnClean : fnClean,
                    fnClean,
                };
                foreach (var cand in fnCandidates)
                {
                    if (cand.Length > 0 && entrySet.Contains(cand))
                    {
                        data = ReadEntry(zip, cand);
                        break;
                    }
                }
            }

            // 2. <mat:images><mat:image path="..."> (same folder or another material's folder).
            if (data == null)
            {
                var imagesElem = texElem.Element(MatNs + "images");
                if (imagesElem != null)
                {
                    foreach (var imgElem in imagesElem.Elements(MatNs + "image"))
                    {
                        string imgPath = StripLeadingRelPrefix((string?)imgElem.Attribute("path") ?? "");
                        if (imgPath.Length == 0) continue;
                        string[] candidates =
                        {
                            folder.Length > 0 ? folder + "/" + imgPath : imgPath,
                            imgPath,
                        };
                        foreach (var cand in candidates)
                        {
                            if (cand.Length > 0 && entrySet.Contains(cand))
                            {
                                data = ReadEntry(zip, cand);
                                if (filename.Length == 0)
                                {
                                    int s = cand.LastIndexOf('/');
                                    filename = s >= 0 ? cand.Substring(s + 1) : cand;
                                }
                                break;
                            }
                        }
                        if (data != null) break;
                    }
                }
            }

            // 3. Folder fallback — never pick a file listed by <mat:pbrMR> or thumbnail.*.
            if (data == null)
            {
                var excluded = new HashSet<string>(StringComparer.Ordinal);
                var pbrElem = matElem.Element(MatNs + "pbrMR");
                if (pbrElem != null)
                {
                    foreach (var sub in pbrElem.Descendants())
                    {
                        foreach (string attrName in new[] { "path", "file_name" })
                        {
                            string rel = StripLeadingRelPrefix((string?)sub.Attribute(attrName) ?? "");
                            if (rel.Length > 0)
                            {
                                excluded.Add(rel);
                                if (folder.Length > 0) excluded.Add(folder + "/" + rel);
                            }
                        }
                    }
                }

                string prefix = folder.Length > 0 ? folder + "/" : "";
                foreach (var entry in entryNames)
                {
                    if (!entry.StartsWith(prefix, StringComparison.Ordinal) || entry == xmlName || entry.EndsWith("/", StringComparison.Ordinal))
                    {
                        continue;
                    }
                    int s = entry.LastIndexOf('/');
                    string baseName = s >= 0 ? entry.Substring(s + 1) : entry;
                    string baseLow = baseName.ToLowerInvariant();
                    if (baseLow.EndsWith(".xml", StringComparison.Ordinal) || baseLow == "thumbnail" || baseLow.StartsWith("thumbnail.", StringComparison.Ordinal))
                    {
                        continue;
                    }
                    if (excluded.Contains(entry) || excluded.Contains(baseName))
                    {
                        continue;
                    }
                    data = ReadEntry(zip, entry);
                    if (filename.Length == 0)
                    {
                        filename = baseName;
                    }
                    break;
                }
            }

            return new RawTexture { Filename = filename, XScale = xScale, YScale = yScale, Data = data, AvgColor = avgColor };
        }

        /// <summary>Normalises backslashes and strips leading <c>./</c> or <c>/</c> prefixes
        /// without consuming a dot-prefixed basename such as <c>.png</c>.</summary>
        private static string StripLeadingRelPrefix(string raw)
        {
            string s = raw.Replace('\\', '/').Trim();
            while (true)
            {
                if (s.StartsWith("./", StringComparison.Ordinal)) s = s.Substring(2);
                else if (s.StartsWith("/", StringComparison.Ordinal)) s = s.Substring(1);
                else break;
            }
            return s;
        }

        private static byte[] ReadEntry(ZipArchive zip, string name)
        {
            var entry = zip.GetEntry(name)!;
            Vff.ValidateEntrySize(entry);
            using var stream = entry.Open();
            using var ms = new System.IO.MemoryStream();
            stream.CopyTo(ms);
            return ms.ToArray();
        }

        private static readonly Regex StyleOpenTagRegex =
            new Regex(@"<(?:[A-Za-z_][\w.-]*:)?style\b([^>]*)>", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex StyleItemRegex =
            new Regex(@"<(?:[A-Za-z_][\w.-]*:)?item\b([^>]*)>([\s\S]*?)</(?:[A-Za-z_][\w.-]*:)?item>", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex StyleVariantRegex =
            new Regex(@"<(?:[A-Za-z_][\w.-]*:)?variant\b([^>]*)>([\s\S]*?)</(?:[A-Za-z_][\w.-]*:)?variant>", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static string DecodeXmlEntitiesRaw(string raw)
        {
            return XmlEntityRegex.Replace(raw, m =>
            {
                string ent = m.Groups[1].Value;
                switch (ent)
                {
                    case "lt": return "<";
                    case "gt": return ">";
                    case "amp": return "&";
                    case "apos": return "'";
                    case "quot": return "\"";
                    default:
                        if (ent.Length > 1 && ent[0] == '#')
                        {
                            bool hex = ent.Length > 2 && (ent[1] == 'x' || ent[1] == 'X');
                            var st = hex ? System.Globalization.NumberStyles.HexNumber : System.Globalization.NumberStyles.Integer;
                            if (int.TryParse(ent.Substring(hex ? 2 : 1), st, System.Globalization.CultureInfo.InvariantCulture, out int cp)
                                && cp >= 0 && cp <= 0x10FFFF)
                            {
                                return char.ConvertFromUtf32(cp);
                            }
                        }
                        return m.Value;
                }
            });
        }

        private static string GetXmlAttr(string attrs, string attrName)
        {
            var m = Regex.Match(attrs, $@"(?:^|\s){Regex.Escape(attrName)}\s*=\s*(?:""([^""]*)""|'([^']*)')", RegexOptions.IgnoreCase);
            if (!m.Success) return "";
            string raw = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value;
            return DecodeXmlEntitiesRaw(raw);
        }

        public static RawStyle? ParseStyleXml(byte[] xmlData, string xmlName = "", SkpParseOptions? options = null)
        {
            string xmlText;
            try
            {
                xmlText = Encoding.UTF8.GetString(xmlData);
                _ = XDocument.Parse(xmlText);
            }
            catch (Exception e)
            {
                Observability.Log(options, SkpLogLevel.Debug, $"Failed to parse style.xml {xmlName}: {e.Message}");
                return null;
            }

            var sm = StyleOpenTagRegex.Match(xmlText);
            if (!sm.Success) return null;

            string sAttrs = sm.Groups[1].Value;
            string name = GetXmlAttr(sAttrs, "name");
            string description = GetXmlAttr(sAttrs, "desc");
            string folder = xmlName.Length > 17 ? xmlName.Substring(7, xmlName.Length - 17) : "";

            var colors = new Dictionary<int, (int, int, int)>();
            var items = new Dictionary<int, StyleItem>();
            foreach (Match im in StyleItemRegex.Matches(xmlText))
            {
                string idStr = GetXmlAttr(im.Groups[1].Value, "id");
                if (!int.TryParse(idStr, System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out int iid) || iid < 0)
                {
                    continue;
                }
                var vm = StyleVariantRegex.Match(im.Groups[2].Value);
                if (!vm.Success) continue;
                string typeStr = GetXmlAttr(vm.Groups[1].Value, "type");
                int vtype = int.TryParse(typeStr, System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out int tp) ? tp : 0;
                string vval = vm.Groups[2].Value.Trim(' ', '\t', '\r', '\n');
                if (iid == 2002 || iid == 2003)
                {
                    if (long.TryParse(vval, System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out long signed))
                    {
                        uint v = unchecked((uint)signed);
                        colors[iid] = ((int)(v & 255), (int)((v >> 8) & 255), (int)((v >> 16) & 255));
                    }
                }
                items[iid] = new StyleItem { Type = vtype, Value = vval };
            }

            return new RawStyle
            {
                Name = name,
                Description = description,
                FrontColor = colors.TryGetValue(2002, out var fc) ? fc : ((int, int, int)?)null,
                BackColor = colors.TryGetValue(2003, out var bc) ? bc : ((int, int, int)?)null,
                Items = items,
                Folder = folder,
            };
        }

        public static (string? UniformLayer, bool HasUntaggedFace) SummarizeFaceLayers(
            GeometryBuilder builder,
            Dictionary<long, string> layerIdToName)
        {
            if (builder.Faces.Count == 0) return (null, false);
            bool allSame = true;
            bool hasUntagged = false;
            string? commonName = null;
            foreach (var f in builder.Faces.Values)
            {
                string fname = "";
                if (f.LayerId is long lid && lid != 0 && layerIdToName.TryGetValue(lid, out var resolved) && resolved != "Layer0")
                {
                    fname = resolved;
                }
                if (!string.IsNullOrEmpty(fname))
                {
                    if (commonName == null) commonName = fname;
                    else if (commonName != fname) allSame = false;
                }
                else
                {
                    allSame = false;
                    hasUntagged = true;
                }
            }
            return (allSame ? commonName : null, hasUntagged);
        }
    }
}
