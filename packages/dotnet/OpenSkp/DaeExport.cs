using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace OpenSkp
{
    /// <summary>A COLLADA 1.4.1 document and the companion texture files it references.</summary>
    public sealed class DaeDocument
    {
        /// <summary>The COLLADA 1.4.1 XML document text (UTF-8 when written).</summary>
        public string Xml { get; set; } = "";

        /// <summary>Relative path (as referenced from the document) mapped to raw image bytes.</summary>
        public Dictionary<string, byte[]> Textures { get; set; } = new Dictionary<string, byte[]>();

        /// <summary>Total number of triangles written into the document.</summary>
        public int TriangleCount { get; set; }

        /// <summary><c>((MinX, MinY, MinZ), (MaxX, MaxY, MaxZ))</c> bounds in Z-up metres, or <c>null</c> when empty.</summary>
        public ((double X, double Y, double Z) Min, (double X, double Y, double Z) Max)? Bounds { get; set; }
    }

    /// <summary>COLLADA 1.4.1 (<c>.dae</c>) exporter for baked <see cref="Scene"/> objects.</summary>
    public static class DaeExport
    {
        private const string FixedTimestamp = "1970-01-01T00:00:00Z";

        private static readonly (int Lo, int Hi)[] NcNameStartRanges = new (int, int)[]
        {
            (0x41, 0x5A),
            (0x5F, 0x5F),
            (0x61, 0x7A),
            (0xC0, 0xD6),
            (0xD8, 0xF6),
            (0xF8, 0xFF),
            (0x0401, 0x040C),
            (0x040E, 0x044F),
            (0x0451, 0x045C),
            (0x045E, 0x045F),
            (0x3041, 0x3094),
            (0x30A1, 0x30FA),
            (0x4E00, 0x9FA5),
            (0xAC00, 0xD7A3),
        };

        private static readonly (int Lo, int Hi)[] NcNameContExtraRanges = new (int, int)[]
        {
            (0x2D, 0x2E),
            (0x30, 0x39),
            (0xB7, 0xB7),
            (0x30FC, 0x30FE),
        };

        private static bool InRanges(int cp, (int Lo, int Hi)[] ranges)
        {
            for (int i = 0; i < ranges.Length; i++)
            {
                if (cp >= ranges[i].Lo && cp <= ranges[i].Hi)
                {
                    return true;
                }
            }
            return false;
        }

        private static string StripInvalidXml(string input)
        {
            var sb = new StringBuilder(input.Length);
            for (int i = 0; i < input.Length; i++)
            {
                char ch = input[i];
                if (char.IsHighSurrogate(ch) && i + 1 < input.Length && char.IsLowSurrogate(input[i + 1]))
                {
                    sb.Append(ch);
                    sb.Append(input[i + 1]);
                    i++;
                    continue;
                }
                if (ch <= 0x1F && ch != 0x09 && ch != 0x0A && ch != 0x0D)
                {
                    continue;
                }
                sb.Append(ch);
            }
            return sb.ToString();
        }

        /// <summary>Escapes element text for XML 1.0, stripping forbidden C0 control characters.</summary>
        /// <param name="value">Value to convert and escape.</param>
        /// <returns>XML-safe element text.</returns>
        public static string XmlText(object? value)
        {
            string text = StripInvalidXml(value?.ToString() ?? "");
            return text.Replace("&", "&amp;").Replace("<", "&lt;").Replace(">", "&gt;");
        }

        /// <summary>Escapes an attribute value for XML 1.0, stripping forbidden C0 control characters.</summary>
        /// <param name="value">Value to convert and escape.</param>
        /// <returns>XML-safe attribute text.</returns>
        public static string XmlAttr(object? value)
        {
            return XmlText(value)
                .Replace("\"", "&quot;")
                .Replace("\n", "&#10;")
                .Replace("\r", "&#13;")
                .Replace("\t", "&#9;");
        }

        /// <summary>Sanitizes a COLLADA <c>name</c> attribute to a valid XML Schema 1.0 <c>xs:NCName</c>.</summary>
        /// <param name="value">Raw name value.</param>
        /// <param name="fallback">Fallback identifier when the sanitized result is empty.</param>
        /// <returns>A schema-valid <c>NCName</c>.</returns>
        public static string NcName(object? value, string fallback = "_")
        {
            string text = StripInvalidXml(value?.ToString() ?? "");
            if (text.Length == 0)
            {
                return fallback;
            }
            var codepoints = new List<int>(text.Length);
            for (int i = 0; i < text.Length; i++)
            {
                int cp;
                if (char.IsHighSurrogate(text[i]) && i + 1 < text.Length && char.IsLowSurrogate(text[i + 1]))
                {
                    cp = char.ConvertToUtf32(text[i], text[i + 1]);
                    i++;
                }
                else
                {
                    cp = text[i];
                }
                bool valid = InRanges(cp, NcNameStartRanges) || InRanges(cp, NcNameContExtraRanges);
                codepoints.Add(valid ? cp : '_');
            }
            if (!InRanges(codepoints[0], NcNameStartRanges))
            {
                codepoints.Insert(0, '_');
            }
            var sb = new StringBuilder(codepoints.Count);
            for (int i = 0; i < codepoints.Count; i++)
            {
                sb.Append(char.ConvertFromUtf32(codepoints[i]));
            }
            return sb.ToString();
        }

        private static string FormatFloat(double v)
        {
            if (v == 0.0)
            {
                return "0";
            }
            double r = Curves.Round6(v);
            if (r == 0.0)
            {
                return "0";
            }
            string s = r.ToString("F6", CultureInfo.InvariantCulture).TrimEnd('0').TrimEnd('.');
            return (s.Length == 0 || s == "-0") ? "0" : s;
        }

        private static string FormatFloats(IReadOnlyList<double> values)
        {
            var sb = new StringBuilder(values.Count * 8);
            for (int i = 0; i < values.Count; i++)
            {
                if (i > 0)
                {
                    sb.Append(' ');
                }
                sb.Append(FormatFloat(values[i]));
            }
            return sb.ToString();
        }

        private static string EffectXml(string mid, Dictionary<string, object>? mat, string? imageId)
        {
            double r = 0.8, g = 0.8, b = 0.8, a = 1.0;
            if (mat != null &&
                mat.TryGetValue("pbrMetallicRoughness", out object? pbrObj) &&
                pbrObj is Dictionary<string, object> pbr &&
                pbr.TryGetValue("baseColorFactor", out object? colObj) &&
                colObj is System.Collections.IEnumerable colEnum &&
                colObj is not string)
            {
                var channels = new List<double>(4);
                foreach (var item in colEnum)
                {
                    channels.Add(Convert.ToDouble(item, CultureInfo.InvariantCulture));
                }
                if (channels.Count >= 1) r = channels[0];
                if (channels.Count >= 2) g = channels[1];
                if (channels.Count >= 3) b = channels[2];
                if (channels.Count >= 4) a = channels[3];
            }

            string prms = "";
            string diffuse;
            if (imageId != null)
            {
                prms =
                    $"<newparam sid=\"{imageId}-surface\"><surface type=\"2D\">" +
                    $"<init_from>{imageId}</init_from></surface></newparam>" +
                    $"<newparam sid=\"{imageId}-sampler\"><sampler2D>" +
                    $"<source>{imageId}-surface</source></sampler2D></newparam>";
                diffuse = $"<texture texture=\"{imageId}-sampler\" texcoord=\"UVSET0\"/>";
            }
            else
            {
                diffuse = $"<color>{FormatFloats(new double[] { r, g, b })} 1</color>";
            }

            string transparent = a < 0.999
                ? $"<transparent opaque=\"A_ONE\"><color>1 1 1 {FormatFloat(a)}</color></transparent>" +
                  "<transparency><float>1</float></transparency>"
                : "";

            bool isDoubleSided = mat != null &&
                mat.TryGetValue("doubleSided", out object? dsObj) &&
                dsObj is bool ds &&
                ds;
            string doubleSided = isDoubleSided
                ? "<extra><technique profile=\"GOOGLEEARTH\"><double_sided>1</double_sided></technique></extra>"
                : "";

            return
                $"<effect id=\"{mid}-fx\"><profile_COMMON>{prms}<technique sid=\"COMMON\"><lambert>" +
                $"<diffuse>{diffuse}</diffuse>{transparent}</lambert></technique>" +
                $"</profile_COMMON>{doubleSided}</effect>";
        }

        private sealed class MaterialGroup
        {
            public List<double> Pos { get; } = new List<double>();
            public List<double> Nor { get; } = new List<double>();
            public List<double> Uv { get; } = new List<double>();
            public List<long> Idx { get; } = new List<long>();
        }

        /// <summary>Builds a COLLADA 1.4.1 document for a baked <see cref="Scene"/>: one <c>&lt;geometry&gt;</c>
        /// per material, Z-up, in metres, with per-vertex normals and texture coordinates.</summary>
        /// <param name="scene">Baked scene returned by <see cref="SkpFile.BuildScene(string, SkpParseOptions?)"/>.</param>
        /// <param name="textureDir">Directory relative to the document where textures are referenced (<c>""</c> for adjacent).</param>
        /// <param name="include">Optional filter deciding which baked primitives are written.</param>
        /// <param name="name">Name of the document's visual scene.</param>
        /// <returns>A <see cref="DaeDocument"/> holding the XML text, texture map, triangle count, and bounds.</returns>
        public static DaeDocument ToDae(
            Scene scene,
            string textureDir = "textures",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null,
            string name = "SketchUp model")
        {
            if (scene == null) throw new ArgumentNullException(nameof(scene));

            var groups = new SortedDictionary<int, MaterialGroup>();
            foreach (var prim in scene.GlbPrimitives)
            {
                if (include != null)
                {
                    scene.MeshIndex.TryGetValue(prim.GeomName, out MeshMetadata? meta);
                    if (!include(prim, meta))
                    {
                        continue;
                    }
                }
                int count = prim.Positions != null ? prim.Positions.Length / 3 : 0;
                if (prim.Indices == null || prim.Indices.Length == 0 || count == 0)
                {
                    continue;
                }
                if (!groups.TryGetValue(prim.MaterialIndex, out MaterialGroup? group))
                {
                    group = new MaterialGroup();
                    groups[prim.MaterialIndex] = group;
                }
                long baseVert = group.Pos.Count / 3;
                double[] pos = Scene.WorldPositions(prim);
                float[]? nor = prim.Normals;
                float[]? uv = prim.Uvs;
                bool hasNor = nor != null && nor.Length == pos.Length;
                bool hasUv = uv != null && uv.Length == 2 * count;

                for (int i = 0; i < count; i++)
                {
                    double x = pos[3 * i];
                    double y = pos[3 * i + 1];
                    double z = pos[3 * i + 2];
                    group.Pos.Add(x);
                    group.Pos.Add(-z);
                    group.Pos.Add(y);

                    if (hasNor)
                    {
                        double nx = nor![3 * i];
                        double ny = nor[3 * i + 1];
                        double nz = nor[3 * i + 2];
                        group.Nor.Add(nx);
                        group.Nor.Add(-nz);
                        group.Nor.Add(ny);
                    }
                    else
                    {
                        group.Nor.Add(0.0);
                        group.Nor.Add(0.0);
                        group.Nor.Add(1.0);
                    }

                    if (hasUv)
                    {
                        group.Uv.Add(uv![2 * i]);
                        group.Uv.Add(uv[2 * i + 1]);
                    }
                    else
                    {
                        group.Uv.Add(0.0);
                        group.Uv.Add(0.0);
                    }
                }

                for (int i = 0; i < prim.Indices.Length; i++)
                {
                    group.Idx.Add(baseVert + prim.Indices[i]);
                }
            }

            string trimmedDir = (textureDir ?? "").Trim('/');
            string prefix = trimmedDir.Length > 0 ? trimmedDir + "/" : "";
            var images = new SortedDictionary<int, string>();
            var textures = new Dictionary<string, byte[]>();
            var effects = new List<string>();
            var materials = new List<string>();
            var geometries = new List<string>();
            var nodes = new List<string>();
            int triangles = 0;
            double loX = double.PositiveInfinity, loY = double.PositiveInfinity, loZ = double.PositiveInfinity;
            double hiX = double.NegativeInfinity, hiY = double.NegativeInfinity, hiZ = double.NegativeInfinity;

            foreach (var kv in groups)
            {
                int mi = kv.Key;
                MaterialGroup group = kv.Value;
                var mat = (mi >= 0 && mi < scene.GltfMaterials.Count)
                    ? scene.GltfMaterials[mi] as Dictionary<string, object>
                    : null;
                string mid = $"material{mi}";
                string rawMatName = mat != null && mat.TryGetValue("name", out object? nObj) && nObj != null && nObj.ToString()!.Length > 0
                    ? nObj.ToString()!
                    : mid;
                string label = NcName(rawMatName, mid);

                string? imageId = null;
                if (mat != null &&
                    mat.TryGetValue("pbrMetallicRoughness", out object? pbrObj) &&
                    pbrObj is Dictionary<string, object> pbr &&
                    pbr.TryGetValue("baseColorTexture", out object? texObj) &&
                    texObj is Dictionary<string, object> texDict &&
                    texDict.TryGetValue("index", out object? idxObj) &&
                    idxObj != null)
                {
                    int ti = Convert.ToInt32(idxObj, CultureInfo.InvariantCulture);
                    if (ti >= 0 && ti < scene.Textures.Count)
                    {
                        SceneTexture texture = scene.Textures[ti];
                        string ext;
                        if (texture.MimeType == "image/png")
                        {
                            ext = "png";
                        }
                        else if (texture.MimeType == "image/jpeg")
                        {
                            ext = "jpg";
                        }
                        else
                        {
                            int slash = texture.MimeType.LastIndexOf('/');
                            ext = slash >= 0 ? texture.MimeType.Substring(slash + 1) : texture.MimeType;
                        }
                        imageId = $"image{ti}";
                        if (!images.ContainsKey(ti))
                        {
                            string relPath = $"{prefix}texture{ti}.{ext}";
                            textures[relPath] = texture.Data;
                            images[ti] = $"<image id=\"{imageId}\"><init_from>{XmlText(relPath)}</init_from></image>";
                        }
                    }
                }

                effects.Add(EffectXml(mid, mat, imageId));
                materials.Add($"<material id=\"{mid}\" name=\"{label}\"><instance_effect url=\"#{mid}-fx\"/></material>");

                for (int i = 0; i < group.Pos.Count; i += 3)
                {
                    double px = group.Pos[i];
                    double py = group.Pos[i + 1];
                    double pz = group.Pos[i + 2];
                    if (px < loX) loX = px;
                    if (px > hiX) hiX = px;
                    if (py < loY) loY = py;
                    if (py > hiY) hiY = py;
                    if (pz < loZ) loZ = pz;
                    if (pz > hiZ) hiZ = pz;
                }

                int nVert = group.Pos.Count / 3;
                int nTri = group.Idx.Count / 3;
                triangles += nTri;
                string gid = $"geometry{mi}";
                const string xyz = "<param name=\"X\" type=\"float\"/><param name=\"Y\" type=\"float\"/><param name=\"Z\" type=\"float\"/>";
                string uvSource = "";
                string uvInput = "";
                if (imageId != null)
                {
                    uvSource =
                        $"<source id=\"{gid}-uv\"><float_array id=\"{gid}-uv-array\" count=\"{group.Uv.Count}\">" +
                        $"{FormatFloats(group.Uv)}</float_array><technique_common>" +
                        $"<accessor source=\"#{gid}-uv-array\" count=\"{nVert}\" stride=\"2\">" +
                        "<param name=\"S\" type=\"float\"/><param name=\"T\" type=\"float\"/>" +
                        "</accessor></technique_common></source>";
                    uvInput = $"<input semantic=\"TEXCOORD\" source=\"#{gid}-uv\" offset=\"0\" set=\"0\"/>";
                }

                var idxSb = new StringBuilder(group.Idx.Count * 4);
                for (int i = 0; i < group.Idx.Count; i++)
                {
                    if (i > 0) idxSb.Append(' ');
                    idxSb.Append(group.Idx[i].ToString(CultureInfo.InvariantCulture));
                }

                geometries.Add(
                    $"<geometry id=\"{gid}\" name=\"{label}\"><mesh>" +
                    $"<source id=\"{gid}-position\"><float_array id=\"{gid}-position-array\" count=\"{group.Pos.Count}\">" +
                    $"{FormatFloats(group.Pos)}</float_array><technique_common>" +
                    $"<accessor source=\"#{gid}-position-array\" count=\"{nVert}\" stride=\"3\">{xyz}" +
                    "</accessor></technique_common></source>" +
                    $"<source id=\"{gid}-normal\"><float_array id=\"{gid}-normal-array\" count=\"{group.Nor.Count}\">" +
                    $"{FormatFloats(group.Nor)}</float_array><technique_common>" +
                    $"<accessor source=\"#{gid}-normal-array\" count=\"{nVert}\" stride=\"3\">{xyz}" +
                    "</accessor></technique_common></source>" +
                    $"{uvSource}" +
                    $"<vertices id=\"{gid}-vertices\"><input semantic=\"POSITION\" source=\"#{gid}-position\"/></vertices>" +
                    $"<triangles material=\"{mid}\" count=\"{nTri}\">" +
                    $"<input semantic=\"VERTEX\" source=\"#{gid}-vertices\" offset=\"0\"/>" +
                    $"<input semantic=\"NORMAL\" source=\"#{gid}-normal\" offset=\"0\"/>{uvInput}" +
                    $"<p>{idxSb}</p></triangles></mesh></geometry>");

                string bindUv = imageId != null
                    ? "<bind_vertex_input semantic=\"UVSET0\" input_semantic=\"TEXCOORD\" input_set=\"0\"/>"
                    : "";
                nodes.Add(
                    $"<node id=\"node{mi}\" name=\"{label}\"><instance_geometry url=\"#{gid}\">" +
                    "<bind_material><technique_common>" +
                    $"<instance_material symbol=\"{mid}\" target=\"#{mid}\">{bindUv}</instance_material>" +
                    "</technique_common></bind_material></instance_geometry></node>");
            }

            string imagesXml = images.Count > 0
                ? $"<library_images>{string.Concat(images.Values)}</library_images>"
                : "";
            string sceneBody = nodes.Count > 0
                ? $"<library_effects>{string.Concat(effects)}</library_effects>" +
                  $"<library_materials>{string.Concat(materials)}</library_materials>" +
                  $"<library_geometries>{string.Concat(geometries)}</library_geometries>" +
                  $"<library_visual_scenes><visual_scene id=\"scene\" name=\"{NcName(name ?? "SketchUp model")}\">" +
                  $"{string.Concat(nodes)}</visual_scene></library_visual_scenes>" +
                  "<scene><instance_visual_scene url=\"#scene\"/></scene>"
                : "";

            string xml =
                "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
                "<COLLADA xmlns=\"http://www.collada.org/2005/11/COLLADASchema\" version=\"1.4.1\">" +
                "<asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor>" +
                $"<created>{FixedTimestamp}</created><modified>{FixedTimestamp}</modified>" +
                "<unit name=\"meter\" meter=\"1\"/><up_axis>Z_UP</up_axis></asset>" +
                $"{imagesXml}{sceneBody}</COLLADA>\n";

            ((double, double, double), (double, double, double))? bounds = triangles > 0
                ? ((loX, loY, loZ), (hiX, hiY, hiZ))
                : null;

            return new DaeDocument
            {
                Xml = xml,
                Textures = textures,
                TriangleCount = triangles,
                Bounds = bounds,
            };
        }

        /// <summary>Writes a baked <see cref="Scene"/> to a COLLADA <c>.dae</c> file and its companion textures.</summary>
        /// <param name="scene">Baked scene returned by <see cref="SkpFile.BuildScene(string, SkpParseOptions?)"/>.</param>
        /// <param name="outputPath">Destination <c>.dae</c> file path.</param>
        /// <param name="textureDir">Directory relative to the document where textures are written.</param>
        /// <param name="include">Optional filter deciding which baked primitives are written.</param>
        /// <returns>The written <see cref="DaeDocument"/>.</returns>
        public static DaeDocument ExportDae(
            Scene scene,
            string outputPath,
            string textureDir = "textures",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null)
        {
            if (string.IsNullOrEmpty(outputPath))
            {
                throw new ArgumentException("Output path cannot be null or empty.", nameof(outputPath));
            }
            string stem = Path.GetFileNameWithoutExtension(outputPath);
            if (string.IsNullOrEmpty(stem))
            {
                stem = "model";
            }
            DaeDocument doc = ToDae(scene, textureDir: textureDir, include: include, name: stem);
            string? outDir = Path.GetDirectoryName(outputPath);
            if (!string.IsNullOrEmpty(outDir) && !Directory.Exists(outDir))
            {
                Directory.CreateDirectory(outDir);
            }
            File.WriteAllText(outputPath, doc.Xml, new UTF8Encoding(false));
            string baseDir = string.IsNullOrEmpty(outDir) ? "." : outDir!;
            foreach (var kv in doc.Textures)
            {
                string target = Path.Combine(baseDir, kv.Key.Replace('/', Path.DirectorySeparatorChar));
                string? targetDir = Path.GetDirectoryName(target);
                if (!string.IsNullOrEmpty(targetDir) && !Directory.Exists(targetDir))
                {
                    Directory.CreateDirectory(targetDir);
                }
                File.WriteAllBytes(target, kv.Value);
            }
            return doc;
        }

        /// <summary>Alias for <see cref="ExportDae"/> matching Python's <c>dae.export</c>.</summary>
        /// <param name="scene">Baked scene returned by <see cref="SkpFile.BuildScene(string, SkpParseOptions?)"/>.</param>
        /// <param name="outputPath">Destination <c>.dae</c> file path.</param>
        /// <param name="textureDir">Directory relative to the document where textures are written.</param>
        /// <param name="include">Optional filter deciding which baked primitives are written.</param>
        /// <returns>The written <see cref="DaeDocument"/>.</returns>
        public static DaeDocument Export(
            Scene scene,
            string outputPath,
            string textureDir = "textures",
            Func<GlbPrimitive, MeshMetadata?, bool>? include = null)
        {
            return ExportDae(scene, outputPath, textureDir, include);
        }
    }
}
