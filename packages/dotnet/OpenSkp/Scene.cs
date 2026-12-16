using System;
using System.Collections.Generic;
using System.Linq;

namespace OpenSkp
{
    /// <summary>One node in the baked, world-space instance tree.</summary>
    public sealed class InstanceNode
    {
        /// <summary>Resolved display name for this placed instance.</summary>
        public string Name { get; set; } = "";

        /// <summary>Whether <see cref="Name"/> is a synthetic fallback
        /// (SketchUp's own internal index, e.g. "Component_5") rather than a
        /// real name from the source file - see InstancedNode.NameIsGenerated
        /// (InstancedScene.cs) for the full fallback-order rationale; both
        /// resolve a node's display name identically.</summary>
        public bool NameIsGenerated { get; set; }

        /// <summary>Name of the component or group definition this node instantiates.</summary>
        public string DefinitionName { get; set; } = "";
        /// <summary>Effective SketchUp layer/tag name resolved down the placement chain.</summary>
        public string Layer { get; set; } = "";
        /// <summary>World-space origin of this placement in millimetres on glTF's Y-up axes.</summary>
        public (double X, double Y, double Z) PositionMm { get; set; }
        /// <summary>Dynamic Component key/value properties (<c>dynamic_attributes</c>) on this instance.</summary>
        public Dictionary<string, string> Properties { get; set; } = new Dictionary<string, string>();

        /// <summary>Every OTHER attribute dictionary this instance carries,
        /// keyed by the dictionary's own name, values stringified the same
        /// way <see cref="Properties"/> already is - <see cref="Properties"/>
        /// stays exactly SketchUp's own Dynamic Components data
        /// ("dynamic_attributes") for backward compatibility; third-party
        /// plugins (BIM/steel-detailing tools, etc.) commonly attach their
        /// own richer per-instance data under their own dictionary name
        /// instead, which this project never surfaced before (openskp#285).
        /// Mirrors Python's InstanceNode.attribute_dictionaries exactly.</summary>
        public Dictionary<string, Dictionary<string, string>> AttributeDictionaries { get; set; } = new Dictionary<string, Dictionary<string, string>>();

        /// <summary>Every attribute dictionary on the <see cref="Definition"/>
        /// this node places, stringified (including <c>"dynamic_attributes"</c>,
        /// where Dynamic Component formulas and option definitions live).
        /// Empty on the synthetic <c>ROOT</c> node.</summary>
        public Dictionary<string, Dictionary<string, string>> DefinitionAttributeDictionaries { get; set; } =
            new Dictionary<string, Dictionary<string, string>>();

        /// <summary>Real SketchUp instance GUID (VFF/2021+ files only), or
        /// "" when the source file has none - see
        /// InstancedNode.Guid (InstancedScene.cs).</summary>
        public string Guid { get; set; } = "";

        /// <summary>Child instances nested inside this placement.</summary>
        public List<InstanceNode> Children { get; set; } = new List<InstanceNode>();
    }

    /// <summary>Metadata for one baked mesh, keyed the same as its
    /// GlbPrimitive's GeomName in Scene.MeshIndex.</summary>
    public sealed class MeshMetadata
    {
        /// <summary>Resolved display name of the owning placement.</summary>
        public string Name { get; set; } = "";
        /// <summary>Name of the source component or group definition.</summary>
        public string DefinitionName { get; set; } = "";
        /// <summary>Effective SketchUp layer/tag name for this mesh.</summary>
        public string Layer { get; set; } = "";
        /// <summary>World-space origin of the owning placement in millimetres (Y-up).</summary>
        public (double X, double Y, double Z) PositionMm { get; set; }
        /// <summary>Dynamic Component key/value properties (<c>dynamic_attributes</c>) inherited from the owning placement.</summary>
        public Dictionary<string, string> Properties { get; set; } = new Dictionary<string, string>();

        /// <summary>See InstanceNode.AttributeDictionaries.</summary>
        public Dictionary<string, Dictionary<string, string>> AttributeDictionaries { get; set; } = new Dictionary<string, Dictionary<string, string>>();

        /// <summary>Slash-separated scene-graph path from the model root to this mesh.</summary>
        public string Path { get; set; } = "";

        /// <summary>Per-mesh origin in world-space metres (Y-up, float64) that
        /// the corresponding <see cref="GlbPrimitive.Positions"/> are stored
        /// relative to; <c>(0, 0, 0)</c> for meshes within
        /// <see cref="Scene.MeshOriginThresholdM"/> of the origin.</summary>
        public (double X, double Y, double Z) Origin { get; set; }
    }

    /// <summary>One triangulated, world-space mesh: all faces sharing a
    /// single resolved color from one flattened scene-graph position.
    /// Ready to hand straight to a GLB/glTF exporter or any other
    /// renderer.</summary>
    public sealed class GlbPrimitive
    {
        /// <summary>Flat [x, y, z, x, y, z, ...] vertex positions, in
        /// metres, Y-up, relative to <see cref="Origin"/>. Add <see cref="Origin"/>
        /// (or call <see cref="Scene.WorldPositions"/>) for world coordinates.</summary>
        public float[] Positions { get; set; } = Array.Empty<float>();

        /// <summary>Flat [x, y, z, ...] vertex normals, matching Positions
        /// 1:1.</summary>
        public float[] Normals { get; set; } = Array.Empty<float>();

        /// <summary>Flat [u, v, u, v, ...] texture coordinates, matching
        /// Positions 1:1. Computed from each source face's UvTransform (or
        /// the default face-plane projection when a face has none) - see
        /// Face.UvTransform's docs for the formula. A vertex shared by two
        /// faces that disagree on UV is split, since indexed glTF meshes
        /// need position/normal/uv aligned per vertex. Faces with
        /// UvProjected set (terrain drape textures) still use the
        /// face-plane formula here, since the real projection-plane basis
        /// isn't captured in the parsed data - their UVs will be
        /// approximate.</summary>
        public float[] Uvs { get; set; } = Array.Empty<float>();

        /// <summary>Triangle vertex indices into Positions/Normals/Uvs (3
        /// per triangle).</summary>
        public uint[] Indices { get; set; } = Array.Empty<uint>();

        /// <summary>Triangle offsets for separately emitted back sides. A
        /// primitive can mix front and back triangles when they share a
        /// material; their front counterparts are still present.</summary>
        public uint[] BackTriangles { get; set; } = Array.Empty<uint>();

        /// <summary>Index into Scene.GltfMaterials for this primitive's
        /// resolved color.</summary>
        public int MaterialIndex { get; set; }

        /// <summary>Matches the corresponding key in Scene.MeshIndex.</summary>
        public string GeomName { get; set; } = "";

        /// <summary><c>true</c> for the back copies of faces with no paint on
        /// either side; see <see cref="Scene.SurfacePrimitives"/>.</summary>
        public bool UnpaintedBack { get; set; }

        /// <summary>Per-mesh origin in world-space metres (Y-up, float64) that
        /// <see cref="Positions"/> are stored relative to. Zero for meshes near
        /// the world origin; non-zero when a mesh's bounds centre exceeds
        /// <see cref="Scene.MeshOriginThresholdM"/> so float32 positions keep
        /// millimetre precision.</summary>
        public (double X, double Y, double Z) Origin { get; set; }
    }

    /// <summary>One texture image referenced by Scene.GltfMaterials.</summary>
    public sealed class SceneTexture
    {
        /// <summary>The image file's raw bytes, exactly as stored in the .skp.</summary>
        public byte[] Data { get; set; } = Array.Empty<byte>();

        /// <summary>Sniffed from the bytes, not from Filename: SketchUp
        /// records the authoring machine's path, whose extension can
        /// disagree with the content.</summary>
        public string MimeType { get; set; } = "";

        /// <summary>Original texture filename stored in the SketchUp material.</summary>
        public string Filename { get; set; } = "";
    }

    /// <summary>Metadata for one run of *loose* edges (edges no face uses), in
    /// world-space metres in glTF's Y-up frame.</summary>
    public sealed class CurveSetMetadata
    {
        /// <summary>Resolved display name of the owning placement.</summary>
        public string Name { get; set; } = "";
        /// <summary>Name of the source component or group definition.</summary>
        public string DefinitionName { get; set; } = "";
        /// <summary>Effective SketchUp layer/tag name for this curve run.</summary>
        public string Layer { get; set; } = "";
        /// <summary>Slash-separated scene-graph path from the model root to this curve run.</summary>
        public string Path { get; set; } = "";
        /// <summary>Whether <see cref="Name"/> was synthesized rather than authored in the source file.</summary>
        public bool NameIsGenerated { get; set; }
        /// <summary>Ordered world-space polyline vertices in metres on glTF's Y-up axes.</summary>
        public List<(double X, double Y, double Z)> PointsM { get; set; } = new List<(double X, double Y, double Z)>();
        /// <summary>Whether the curve run forms a closed loop.</summary>
        public bool Closed { get; set; }
        /// <summary>Analytic circular arc segmentation when the run is a whole circular arc, or <c>null</c>.</summary>
        public CurveArc? Arc { get; set; }
        /// <summary>Non-Dynamic-Component attribute dictionaries inherited from the owning placement.</summary>
        public Dictionary<string, Dictionary<string, string>> AttributeDictionaries { get; set; } = new Dictionary<string, Dictionary<string, string>>();
    }

    /// <summary>The result of baking a parsed file's placed instances into
    /// a flat, world-space 3D scene.</summary>
    public sealed class Scene
    {
        /// <summary>Root node of the resolved instance hierarchy.</summary>
        public InstanceNode SceneHierarchy { get; set; } = new InstanceNode();
        /// <summary>Per-primitive metadata keyed by <see cref="GlbPrimitive.GeomName"/>.</summary>
        public Dictionary<string, MeshMetadata> MeshIndex { get; set; } = new Dictionary<string, MeshMetadata>();
        /// <summary>Triangulated world-space mesh primitives ready for rendering or export.</summary>
        public List<GlbPrimitive> GlbPrimitives { get; set; } = new List<GlbPrimitive>();
        /// <summary>Baked world-space loose-edge polyline and arc runs.</summary>
        public List<CurveSetMetadata> CurveSets { get; set; } = new List<CurveSetMetadata>();
        /// <summary>glTF PBR material definitions indexed by <see cref="GlbPrimitive.MaterialIndex"/>.</summary>
        /// <remarks>
        /// <c>pbrMetallicRoughness.baseColorFactor</c> is the SketchUp colour divided by 255:
        /// sRGB, 0 to 1, not glTF's linear values, although the key has glTF's name. Convert
        /// red, green and blue to linear before handing them to a renderer that expects linear
        /// colours; alpha stays as it is. The GLB exporters do that conversion themselves, so
        /// the files they write hold linear colours.
        /// </remarks>
        public List<object> GltfMaterials { get; set; } = new List<object>();

        /// <summary>Distinct texture images the placed materials use,
        /// deduplicated by source bytes. Empty when nothing placed in the
        /// scene is textured.</summary>
        public List<SceneTexture> Textures { get; set; } = new List<SceneTexture>();

        /// <summary>Number of top-level entities dropped when a classic
        /// (pre-2021) root entity walk stopped early (0 for complete classic
        /// files and VFF files).</summary>
        public int UnreadRootEntities { get; set; }

        /// <summary>Saved scenes (SketchUp's "Scenes" tabs), identical to
        /// <see cref="SkpModel.Pages"/>. Camera Eye/Target/Up and OrthoHeight
        /// stay in SketchUp's native Z-up frame and inches (unlike
        /// GlbPrimitives, which are Y-up metres).</summary>
        public List<Page> Pages { get; set; } = new List<Page>();

        /// <summary>Each layer's hidden/visible state by layer name, read from
        /// the parsed file (<c>true</c> when hidden, <c>false</c> when visible).</summary>
        public Dictionary<string, bool> LayerHidden { get; set; } = new Dictionary<string, bool>();

        /// <summary>Distance (metres along any axis) past which a mesh's
        /// float32 positions are stored relative to a float64 per-mesh origin
        /// so far-from-origin coordinates keep millimetre precision.</summary>
        public const double MeshOriginThresholdM = 100.0;

        /// <summary>Returns a primitive's vertex positions in float64 world
        /// metres (Y-up), adding <see cref="GlbPrimitive.Origin"/> back to
        /// <see cref="GlbPrimitive.Positions"/>.</summary>
        public static double[] WorldPositions(GlbPrimitive primitive)
        {
            if (primitive == null) throw new ArgumentNullException(nameof(primitive));
            var positions = primitive.Positions;
            if (positions == null || positions.Length == 0) return Array.Empty<double>();
            var (ox, oy, oz) = primitive.Origin;
            var world = new double[positions.Length];
            if (ox == 0.0 && oy == 0.0 && oz == 0.0)
            {
                for (int i = 0; i < positions.Length; i++) world[i] = positions[i];
                return world;
            }
            for (int i = 0; i + 2 < positions.Length; i += 3)
            {
                world[i] = positions[i] + ox;
                world[i + 1] = positions[i + 1] + oy;
                world[i + 2] = positions[i + 2] + oz;
            }
            return world;
        }

        /// <summary><see cref="GlbPrimitives"/> without the back copies of
        /// faces that have no paint on either side, for formats and callers
        /// that emit one surface per face.</summary>
        public IReadOnlyList<GlbPrimitive> SurfacePrimitives =>
            GlbPrimitives.Where(p => !p.UnpaintedBack).ToList();
    }

    /// <summary>Bakes every instance actually placed in a parsed model into
    /// world-space, triangulated mesh data - SketchUp's own component/group
    /// nesting fully resolved and flattened. See SkpFile.BuildScene() for
    /// why this is a separate, opt-in step from Parse().
    ///
    /// Ported from the TypeScript reference implementation
    /// (model.ts's buildSceneFromParsed).</summary>
    internal static class SceneBuilder
    {
        private const double InchesToMm = 25.4;
        private const double InchesToM = 0.0254;

        internal static bool IsNonZeroOrigin((double X, double Y, double Z) origin) =>
            origin.X != 0.0 || origin.Y != 0.0 || origin.Z != 0.0;

        internal static (double X, double Y, double Z) ComputeMeshOriginFromBounds(
            double minX, double maxX, double minY, double maxY, double minZ, double maxZ)
        {
            if (double.IsPositiveInfinity(minX)) return (0.0, 0.0, 0.0);
            double cx = (minX + maxX) * 0.5;
            double cy = (minY + maxY) * 0.5;
            double cz = (minZ + maxZ) * 0.5;
            if (Math.Max(Math.Abs(cx), Math.Max(Math.Abs(cy), Math.Abs(cz))) <= Scene.MeshOriginThresholdM)
            {
                return (0.0, 0.0, 0.0);
            }
            double rx = Math.Round(cx, MidpointRounding.ToEven);
            double ry = Math.Round(cy, MidpointRounding.ToEven);
            double rz = Math.Round(cz, MidpointRounding.ToEven);
            return (rx == 0.0 ? 0.0 : rx, ry == 0.0 ? 0.0 : ry, rz == 0.0 ? 0.0 : rz);
        }

        public static Scene Build(Core.RawParsed parsed, SkpParseOptions? options = null)
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            var defsDict = parsed.DefsDict;
            var layerColors = parsed.LayerColors;
            var layerIdToName = parsed.LayerIdToName;
            var materialIdToName = parsed.MaterialIdToName;
            var materials = parsed.Materials;
            var materialsByFolder = parsed.MaterialsByFolder;

            Observability.Log(options, SkpLogLevel.Information, $"Building scene: {defsDict.Count} definitions available");
            long instanceCounter = 0;

            int meshCounter = 0;
            var meshIndex = new Dictionary<string, MeshMetadata>();
            var glbPrimitives = new List<GlbPrimitive>();

            // Instance path -> (Properties, Name) updates, collected in O(1) per
            // instance and applied once after instantiation (see the prefix-walk
            // loop below). Replaces the previous per-instance full meshIndex
            // scan, which was O(instances x meshes) and dominated BuildScene on
            // models with tens or hundreds of thousands of placed instances.
            var pathUpdates = new Dictionary<string, (Dictionary<string, string> Props, string Name, Dictionary<string, Dictionary<string, string>> AttrDicts)>();

            // Textures deduplicated by full content (with an object-identity
            // fast path per face): the same image routinely backs several
            // materials, while equal-size PNGs/TIFFs share their 16-byte header
            // and must stay distinct.
            var textures = new List<SceneTexture>();
            var textureIndexFor = FaceGroups.CreateTextureIndexFor(textures, options);

            var colorToMaterialIndex = new Dictionary<((int, int, int) Color, bool DoubleSided, int? TextureIndex, double Transparency, bool Colorized, int ColorizeType, (int, int, int)? AvgRgb, string MaterialName), int>();
            var gltfMaterials = new List<object>();
            var curveSets = new List<CurveSetMetadata>();
            var curveSeq = new Dictionary<string, int>();
            bool includeCurveSets = options?.IncludeCurveSets ?? true;
            var preparedCurvesCache = new Dictionary<long, PreparedDefCurves>();

            // Definitions currently being instantiated on the active
            // recursion path (not "ever visited" - the same definition
            // legitimately reused by sibling instances is fine). Guards
            // against a component that directly or transitively instances
            // itself, which would otherwise recurse until the stack
            // overflows.
            var activeDefinitions = new HashSet<long>();

            (int R, int G, int B) GetLayerColor(string name)
            {
                return layerColors.TryGetValue(name, out var c) ? c : (136, 136, 136);
            }

            var styleColors = FaceGroups.UnpaintedStyleColors(parsed, options?.UnpaintedFaces);

            int GetMaterialIndex(
                (int R, int G, int B) color,
                bool doubleSided,
                int? textureIndex,
                double transparency = 1.0,
                bool colorized = false,
                int colorizeType = 0,
                string? materialName = null,
                (int R, int G, int B)? avgRgb = null)
            {
                // The texture is part of the identity, not just the color:
                // two different images can average to the same RGB (real
                // files do this), and keying on color alone would merge
                // them into one material and lose one of the images.
                bool effectiveColorized = colorized && textureIndex.HasValue;
                int effectiveColorizeType = effectiveColorized ? colorizeType : 0;
                (int R, int G, int B)? effectiveAvgRgb = effectiveColorized ? avgRgb : null;
                string matNameKey = !string.IsNullOrEmpty(materialName) ? materialName! : "";
                var key = (color, doubleSided, textureIndex, transparency, effectiveColorized, effectiveColorizeType, effectiveAvgRgb, matNameKey);
                if (colorToMaterialIndex.TryGetValue(key, out var existing)) return existing;
                int idx = gltfMaterials.Count;
                var pbr = new Dictionary<string, object>
                {
                    ["baseColorFactor"] = new[] { color.R / 255.0, color.G / 255.0, color.B / 255.0, transparency },
                    ["metallicFactor"] = 0.0,
                    ["roughnessFactor"] = 0.8,
                };
                // baseColorFactor stays as the resolved color even with a
                // texture attached: glTF multiplies the two, and
                // SketchUp's own colorized materials rely on exactly that
                // tint.
                if (textureIndex.HasValue)
                {
                    pbr["baseColorTexture"] = new Dictionary<string, object> { ["index"] = textureIndex.Value };
                }
                var material = new Dictionary<string, object> { ["pbrMetallicRoughness"] = pbr };
                if (matNameKey.Length > 0)
                {
                    material["name"] = matNameKey;
                }
                if (effectiveColorized)
                {
                    var skpExtras = new Dictionary<string, object>
                    {
                        ["colorized"] = true,
                        ["colorize_type"] = effectiveColorizeType,
                    };
                    if (effectiveAvgRgb.HasValue)
                    {
                        var ac = effectiveAvgRgb.Value;
                        skpExtras["avg_color"] = new[] { ac.R, ac.G, ac.B };
                    }
                    material["extras"] = new Dictionary<string, object>
                    {
                        ["sketchup"] = skpExtras,
                    };
                }
                if (doubleSided) material["doubleSided"] = true;
                // glTF's default alphaMode is OPAQUE, which tells a
                // conformant renderer to ignore alpha entirely - both the
                // material's own opacity and any texture's alpha channel.
                // Genuinely translucent materials (glass, water) need
                // BLEND so baseColorFactor's alpha (and the texture's, if
                // any) actually takes effect. A textured-but-otherwise-
                // opaque material gets MASK instead: many SketchUp
                // Warehouse assets (tree foliage, fences, signage) rely on
                // the image's own alpha channel to cut a shape out of an
                // otherwise flat quad, and without MASK a renderer would
                // show the full rectangle. MASK is a no-op for a texture
                // with no real cutout - a fully-opaque alpha channel (or
                // none, as in JPEG) stays above the cutoff everywhere - so
                // this is safe to set unconditionally rather than trying
                // to detect which textures need it.
                if (transparency < 1.0)
                {
                    material["alphaMode"] = "BLEND";
                }
                else if (textureIndex.HasValue)
                {
                    material["alphaMode"] = "MASK";
                }
                gltfMaterials.Add(material);
                colorToMaterialIndex[key] = idx;
                return idx;
            }

            (Geometry.RawMaterial? Mat, (int R, int G, int B)? Color) ResolveMaterial(long? matId) =>
                ResolveMaterialFromDicts(matId, materialIdToName, materials, materialsByFolder);

            List<InstanceNode> Instantiate(
                long defId, bool isRoot, List<double> currentMatrix,
                string parentLayer, string pathName, (int R, int G, int B)? inheritedColor,
                Geometry.RawMaterial? inheritedMaterial = null)
            {
                if (!defsDict.TryGetValue(defId, out var d))
                {
                    return new List<InstanceNode>();
                }
                if (!activeDefinitions.Add(defId))
                {
                    throw new SkpParseException(
                        "Recursive component definition",
                        stage: "build_scene", definitionId: defId);
                }
                try
                {
                    return InstantiateBuilder(d.Builder, d.Name ?? "", defId, currentMatrix, parentLayer, pathName, inheritedColor, inheritedMaterial);
                }
                finally
                {
                    activeDefinitions.Remove(defId);
                }
            }

            (int R, int G, int B)? ResolveFaceTagColor(long? layerId)
            {
                if (layerId is long lid && lid != 0 && layerIdToName.TryGetValue(lid, out var fname) &&
                    !string.IsNullOrEmpty(fname) && fname != "Layer0")
                {
                    return GetLayerColor(fname);
                }
                return null;
            }

            var faceLayerCache = new Dictionary<long, (string? UniformLayer, bool HasUntaggedFace)>();
            (string? UniformLayer, bool HasUntaggedFace) GetFaceLayerSummary(long? defId, GeometryBuilder builder)
            {
                long key = defId ?? -1L;
                if (faceLayerCache.TryGetValue(key, out var hit)) return hit;
                hit = Geometry.SummarizeFaceLayers(builder, layerIdToName);
                faceLayerCache[key] = hit;
                return hit;
            }

            var definitionDictsCache = new Dictionary<long, Dictionary<string, Dictionary<string, string>>>();
            Dictionary<string, Dictionary<string, string>> GetDefinitionDictionaries(long? refIdx)
            {
                if (!refIdx.HasValue) return new Dictionary<string, Dictionary<string, string>>();
                if (definitionDictsCache.TryGetValue(refIdx.Value, out var cached)) return cached;
                var result = new Dictionary<string, Dictionary<string, string>>();
                if (defsDict.TryGetValue(refIdx.Value, out var defn) && defn.AttributeDictionaries != null)
                {
                    foreach (var kv in defn.AttributeDictionaries)
                    {
                        var stringified = new Dictionary<string, string>();
                        foreach (var entry in kv.Value)
                        {
                            stringified[entry.Key] = Geometry.StringifyVffAttrValue(entry.Value);
                        }
                        result[kv.Key] = stringified;
                    }
                }
                definitionDictsCache[refIdx.Value] = result;
                return result;
            }

            List<InstanceNode> InstantiateRoot(GeometryBuilder rootBuilder, List<double> currentMatrix)
            {
                return InstantiateBuilder(rootBuilder, "ROOT_MODEL", null, currentMatrix, "Layer0", "ROOT", null, null);
            }

            List<InstanceNode> InstantiateBuilder(
                GeometryBuilder builder, string defName, long? defId, List<double> currentMatrix,
                string parentLayer, string pathName, (int R, int G, int B)? inheritedColor,
                Geometry.RawMaterial? inheritedMaterial = null)
            {
                var summary = GetFaceLayerSummary(defId, builder);
                string meshLayer = parentLayer == "Layer0"
                    ? (summary.UniformLayer ?? parentLayer)
                    : parentLayer;
                if (builder.Faces.Count > 0)
                {
                    (int R, int G, int B) fallbackColor, fallbackBackColor;
                    Func<long?, (int R, int G, int B)?>? faceTagColor = null;
                    if (inheritedColor.HasValue)
                    {
                        fallbackColor = fallbackBackColor = inheritedColor.Value;
                    }
                    else if (styleColors.HasValue)
                    {
                        (fallbackColor, fallbackBackColor) = styleColors.Value;
                    }
                    else
                    {
                        fallbackColor = fallbackBackColor = GetLayerColor(parentLayer);
                        if (inheritedMaterial == null)
                        {
                            faceTagColor = ResolveFaceTagColor;
                        }
                    }
                    var faceGroups = FaceGroups.BuildLocalFaceGroups(builder, new FaceGroups.Context
                    {
                        ResolveMaterial = matId =>
                        {
                            var resolved = ResolveMaterial(matId);
                            return resolved.Mat != null || inheritedMaterial == null
                                ? resolved
                                : (inheritedMaterial, (inheritedMaterial.R, inheritedMaterial.G, inheritedMaterial.B));
                        },
                        TextureIndexFor = textureIndexFor,
                        FallbackColor = fallbackColor,
                        FallbackBackColor = fallbackBackColor,
                        FaceTagColor = faceTagColor,
                        DefinitionId = defId,
                        IncludeHidden = options?.IncludeHidden == true,
                    });

                    bool isRootPath = pathName == "ROOT";
                    bool multiGroup = faceGroups.Count > 1;

                    foreach (var groupKv in faceGroups)
                    {
                        var color = groupKv.Key.Color;
                        var texIndex = groupKv.Key.TextureIndex;
                        var group = groupKv.Value;
                        if (group.LocalFaces.Count == 0) continue;

                        double tx = isRootPath ? 0.0 : (currentMatrix.Count > 9 ? currentMatrix[9] : 0.0) * InchesToMm;
                        double ty = isRootPath ? 0.0 : (currentMatrix.Count > 10 ? currentMatrix[10] : 0.0) * InchesToMm;
                        double tz = isRootPath ? 0.0 : (currentMatrix.Count > 11 ? currentMatrix[11] : 0.0) * InchesToMm;

                        string safePath = pathName.Replace(" / ", "__").Replace(" ", "_");
                        if (safePath.Length > 80) safePath = safePath.Substring(0, 80);
                        string colorSuffix = multiGroup ? $"_{color.Item1}_{color.Item2}_{color.Item3}_{(group.DoubleSided ? "ds" : "ss")}" : "";
                        string geomName = $"mesh_{meshCounter}_{safePath}_{meshLayer}{colorSuffix}";
                        meshCounter++;

                        int vertCount = group.LocalVerts.Count;
                        var worldX = new double[vertCount];
                        var worldY = new double[vertCount];
                        var worldZ = new double[vertCount];
                        double minX = double.PositiveInfinity, minY = double.PositiveInfinity, minZ = double.PositiveInfinity;
                        double maxX = double.NegativeInfinity, maxY = double.NegativeInfinity, maxZ = double.NegativeInfinity;
                        var currentMatrixArr = currentMatrix.ToArray();
                        for (int i = 0; i < vertCount; i++)
                        {
                            var v = group.LocalVerts[i];
                            var pt = Transforms.TransformPoint(currentMatrixArr, v);
                            double wx = pt.X * InchesToM;
                            double wy = pt.Z * InchesToM;
                            double wz = -pt.Y * InchesToM;
                            worldX[i] = wx;
                            worldY[i] = wy;
                            worldZ[i] = wz;
                            if (wx < minX) minX = wx; if (wx > maxX) maxX = wx;
                            if (wy < minY) minY = wy; if (wy > maxY) maxY = wy;
                            if (wz < minZ) minZ = wz; if (wz > maxZ) maxZ = wz;
                        }
                        var origin = ComputeMeshOriginFromBounds(minX, maxX, minY, maxY, minZ, maxZ);

                        meshIndex[geomName] = new MeshMetadata
                        {
                            Name = isRootPath ? "ROOT" : (pathName.Split(new[] { " / " }, StringSplitOptions.None).LastOrDefault() ?? ""),
                            DefinitionName = defName ?? "",
                            Layer = meshLayer,
                            PositionMm = (Math.Round(tx, 2), Math.Round(ty, 2), Math.Round(tz, 2)),
                            Properties = new Dictionary<string, string>(),
                            Path = pathName,
                            Origin = origin,
                        };

                        var positions = new float[vertCount * 3];
                        var normals = new float[vertCount * 3];
                        var uvs = new float[vertCount * 2];
                        var vertexNormalsAccum = group.NormalsAccum;

                        double m0 = currentMatrix.Count > 0 ? currentMatrix[0] : 1, m1 = currentMatrix.Count > 1 ? currentMatrix[1] : 0, m2 = currentMatrix.Count > 2 ? currentMatrix[2] : 0;
                        double m3 = currentMatrix.Count > 3 ? currentMatrix[3] : 0, m4 = currentMatrix.Count > 4 ? currentMatrix[4] : 1, m5 = currentMatrix.Count > 5 ? currentMatrix[5] : 0;
                        double m6 = currentMatrix.Count > 6 ? currentMatrix[6] : 0, m7 = currentMatrix.Count > 7 ? currentMatrix[7] : 0, m8 = currentMatrix.Count > 8 ? currentMatrix[8] : 1;
                        double matDet = m0 * (m4 * m8 - m5 * m7) - m1 * (m3 * m8 - m5 * m6) + m2 * (m3 * m7 - m4 * m6);
                        bool mirrored = matDet < 0.0;
                        double normSign = mirrored ? -1.0 : 1.0;

                        for (int i = 0; i < vertCount; i++)
                        {
                            positions[i * 3] = (float)(worldX[i] - origin.X);
                            positions[i * 3 + 1] = (float)(worldY[i] - origin.Y);
                            positions[i * 3 + 2] = (float)(worldZ[i] - origin.Z);

                            uvs[i * 2] = (float)group.LocalUvs[i].U;
                            uvs[i * 2 + 1] = (float)group.LocalUvs[i].V;

                            var raw = vertexNormalsAccum[i];
                            double normLen = Math.Sqrt(raw[0] * raw[0] + raw[1] * raw[1] + raw[2] * raw[2]);
                            double nx0, ny0, nz0;
                            if (normLen > 1e-6)
                            {
                                nx0 = raw[0] / normLen; ny0 = raw[1] / normLen; nz0 = raw[2] / normLen;
                            }
                            else
                            {
                                nx0 = 0; ny0 = 0; nz0 = 1;
                            }

                            // Use the cofactor matrix signed by det(M) (inverse-transpose,
                            // matching C++ scene.cpp / Rust scene_build.rs / TypeScript
                            // model.ts / Python scene.py) so non-uniformly scaled and
                            // mirrored components keep outward surface normals.
                            double nx, ny, nz;
                            if (matDet != 0.0)
                            {
                                nx = normSign * ((m4 * m8 - m5 * m7) * nx0 + (m5 * m6 - m3 * m8) * ny0 + (m3 * m7 - m4 * m6) * nz0);
                                ny = normSign * ((m2 * m7 - m1 * m8) * nx0 + (m0 * m8 - m2 * m6) * ny0 + (m1 * m6 - m0 * m7) * nz0);
                                nz = normSign * ((m1 * m5 - m2 * m4) * nx0 + (m2 * m3 - m0 * m5) * ny0 + (m0 * m4 - m1 * m3) * nz0);
                            }
                            else
                            {
                                nx = m0 * nx0 + m1 * ny0 + m2 * nz0;
                                ny = m3 * nx0 + m4 * ny0 + m5 * nz0;
                                nz = m6 * nx0 + m7 * ny0 + m8 * nz0;
                            }
                            double length = Math.Sqrt(nx * nx + ny * ny + nz * nz);
                            if (length > 1e-6)
                            {
                                normals[i * 3] = (float)(nx / length);
                                normals[i * 3 + 1] = (float)(nz / length);
                                normals[i * 3 + 2] = (float)(-ny / length);
                            }
                            else
                            {
                                normals[i * 3] = 0; normals[i * 3 + 1] = 1; normals[i * 3 + 2] = 0;
                            }
                        }

                        // Flip triangle winding for mirrored instances (det < 0) so
                        // single-sided front faces stay CCW-outward after baking.
                        var indices = new uint[group.LocalFaces.Count * 3];
                        for (int i = 0; i < group.LocalFaces.Count; i++)
                        {
                            indices[i * 3] = (uint)group.LocalFaces[i][0];
                            indices[i * 3 + 1] = (uint)group.LocalFaces[i][mirrored ? 2 : 1];
                            indices[i * 3 + 2] = (uint)group.LocalFaces[i][mirrored ? 1 : 2];
                        }

                        int materialIndex = GetMaterialIndex(
                            color,
                            group.DoubleSided,
                            texIndex,
                            group.Transparency,
                            group.Colorized,
                            group.ColorizeType,
                            group.MaterialName,
                            group.AvgRgb);
                        glbPrimitives.Add(new GlbPrimitive
                        {
                            Positions = positions,
                            Normals = normals,
                            Uvs = uvs,
                            Indices = indices,
                            BackTriangles = group.BackTriangles.Count == 0 ? Array.Empty<uint>() : group.BackTriangles.ToArray(),
                            MaterialIndex = materialIndex,
                            GeomName = geomName,
                            UnpaintedBack = group.UnpaintedBack,
                            Origin = origin,
                        });
                    }
                }

                if (includeCurveSets)
                {
                    long prepKey = defId ?? -1L;
                    if (!preparedCurvesCache.TryGetValue(prepKey, out var prepared))
                    {
                        prepared = Curves.PrepareDefinitionCurves(
                            builder, layerIdToName, includeHidden: options?.IncludeHidden == true);
                        preparedCurvesCache[prepKey] = prepared;
                    }
                    if (prepared.Runs.Count > 0)
                    {
                        double[]? fm = currentMatrix.Count >= 12
                            ? Transforms.FoldScale(currentMatrix.ToArray())
                            : null;
                        string defNameStr = defName ?? "";
                        string compName = pathName == "ROOT"
                            ? ""
                            : (pathName.Split(new[] { " / " }, StringSplitOptions.None).LastOrDefault() ?? "");

                        foreach (var run in prepared.Runs)
                        {
                            var pts = new List<(double X, double Y, double Z)>(run.LocalVerts.Count);
                            if (fm == null)
                            {
                                foreach (var v in run.LocalVerts)
                                {
                                    pts.Add((
                                        Curves.Round6(v.X * InchesToM),
                                        Curves.Round6(v.Z * InchesToM),
                                        Curves.Round6(-v.Y * InchesToM)));
                                }
                            }
                            else
                            {
                                foreach (var v in run.LocalVerts)
                                {
                                    double px = fm[0] * v.X + fm[1] * v.Y + fm[2] * v.Z + fm[9];
                                    double py = fm[3] * v.X + fm[4] * v.Y + fm[5] * v.Z + fm[10];
                                    double pz = fm[6] * v.X + fm[7] * v.Y + fm[8] * v.Z + fm[11];
                                    pts.Add((
                                        Curves.Round6(px * InchesToM),
                                        Curves.Round6(pz * InchesToM),
                                        Curves.Round6(-py * InchesToM)));
                                }
                            }

                            string runLayer = run.ExplicitLayer ?? meshLayer;
                            string cname;
                            bool cgen;
                            if (pathName == "ROOT")
                            {
                                int seq = (curveSeq.TryGetValue(runLayer, out var s) ? s : 0) + 1;
                                curveSeq[runLayer] = seq;
                                cname = $"{runLayer}_{seq}";
                                cgen = true;
                            }
                            else
                            {
                                cname = compName;
                                cgen = false;
                            }

                            curveSets.Add(new CurveSetMetadata
                            {
                                Name = cname,
                                NameIsGenerated = cgen,
                                DefinitionName = defNameStr,
                                Layer = runLayer,
                                Path = pathName,
                                PointsM = pts,
                                Closed = run.Closed,
                                Arc = Curves.SolveRunArc(builder, run.EdgeIds, fm, pts, run.Closed, prepared.CurveEdgeCounts),
                                AttributeDictionaries = new Dictionary<string, Dictionary<string, string>>(),
                            });
                        }
                    }
                }

                var childInstancesInfo = new List<InstanceNode>();
                foreach (var inst in builder.Instances)
                {
                    if (options?.IncludeHidden != true && inst.Hidden) continue;
                    long? refIdx = inst.RefIdx;
                    var newMatrix = Transforms.MultiplyMatrices(currentMatrix, inst.Matrix);

                    string lName = parentLayer;
                    (int R, int G, int B)? instColor = inheritedColor;
                    Geometry.RawMaterial? instMaterial = inheritedMaterial;
                    // Legacy (pre-2021 MFC) instances carry a precomputed
                    // Properties dict (see Legacy.ExtractLegacyDynamicProperties)
                    // - VFF instances don't set this, so this stays {} for
                    // them and gets overwritten below via the D007/DC05 TLV
                    // walk instead.
                    var properties = inst.Properties != null
                        ? new Dictionary<string, string>(inst.Properties)
                        : new Dictionary<string, string>();

                    // A classic (pre-2021) instance has no D007: its own tag
                    // and paint were read with it.
                    if (inst.LayerId is long ownLayerId && layerIdToName.TryGetValue(ownLayerId, out var ownLayerName))
                    {
                        lName = ownLayerName;
                    }
                    var (paintedMat, paintedColor) = ResolveMaterial(inst.MaterialId);
                    if (paintedMat != null)
                    {
                        instColor = paintedColor;
                        instMaterial = paintedMat;
                    }

                    // Layer/material resolution mirrors
                    // Geometry.ExtractGeometryFromNodes's D007 handling;
                    // re-derived here (from inst.Children) to match the
                    // Python/TS reference exactly rather than needing a
                    // new field threaded through GeometryBuilderInstance.
                    var d007 = inst.Children.FirstOrDefault(c => c.Tag == "D007");
                    var rawAttrDicts = inst.AttributeDicts;
                    if (d007 != null)
                    {
                        var d207 = d007.Children.FirstOrDefault(c => c.Tag == "D207");
                        if (d207 != null && d207.Payload.Length > 0)
                        {
                            var p = d207.Payload;
                            long lId = p.Length == 1 ? p[0] : Tlv.ParseVarInt(p, 0, p.Length);
                            lName = layerIdToName.TryGetValue(lId, out var ln) ? ln : parentLayer;
                        }
                        var d107 = d007.Children.FirstOrDefault(c => c.Tag == "D107");
                        if (d107 != null)
                        {
                            long instMatId = Tlv.ParseVarInt(d107.Payload, 0, d107.Payload.Length);
                            if (materialIdToName.TryGetValue(instMatId, out var matName))
                            {
                                var mat = materials.TryGetValue(matName, out var m1) ? m1
                                    : materialsByFolder.TryGetValue(matName, out var m2) ? m2 : null;
                                if (mat != null)
                                {
                                    instColor = (mat.R, mat.G, mat.B);
                                    instMaterial = mat;
                                }
                            }
                        }
                        try
                        {
                            rawAttrDicts ??= Geometry.ExtractAttributeDictionaries(d007);
                            properties = new Dictionary<string, string>();
                            if (rawAttrDicts.TryGetValue("dynamic_attributes", out var dynamicAttrs))
                            {
                                foreach (var entry in dynamicAttrs)
                                {
                                    properties[entry.Key] = Geometry.StringifyVffAttrValue(entry.Value);
                                }
                            }
                        }
                        catch (Exception e)
                        {
                            properties = new Dictionary<string, string>();
                            rawAttrDicts = null;
                            Observability.Log(
                                options, SkpLogLevel.Debug,
                                $"Failed to extract dynamic properties for instance {inst.Name} (refIdx={refIdx}): {e.Message}");
                        }
                    }

                    string childDefName = "";
                    if (refIdx.HasValue && defsDict.TryGetValue(refIdx.Value, out var childDef))
                    {
                        childDefName = childDef.Name ?? "";
                    }

                    // Fallback order: an attribute-dict name/label/code
                    // override, then the instance's own explicit name, then
                    // the definition's own name IF it's not itself just
                    // SketchUp's auto-generated "Group#1"/"Component#12"
                    // placeholder, then finally the internal index - the
                    // only case with no real name anywhere in the source
                    // file. Mirrors InstancedScene.cs's identical resolution
                    // (and Python's/C++'s own scene.py/instanced_scene.py) -
                    // see ResolvesTheSameLayersAndDynamicPropertiesPerNode in
                    // OpenSkp.Tests, which depends on both trees resolving
                    // display names identically.
                    bool defNameIsReal = !string.IsNullOrEmpty(childDefName) && !Geometry.IsGenericDefinitionName(childDefName);
                    string? nameOverride = Geometry.FindNameOverride(rawAttrDicts);
                    bool instNameNonEmpty = !string.IsNullOrEmpty(inst.Name);
                    string instName = instNameNonEmpty ? inst.Name! : (defNameIsReal ? childDefName : $"Component_{refIdx}");
                    string displayName = nameOverride ?? instName;
                    bool nameIsGenerated = nameOverride == null && !instNameNonEmpty && !defNameIsReal;

                    string fullPathName = $"{pathName} / {instName}";
                    instanceCounter++;
                    if (instanceCounter % ParseTuning.ProgressInterval == 0)
                    {
                        Observability.Progress(options, "build_scene", instanceCounter, instanceCounter);
                        Observability.Log(options, SkpLogLevel.Debug, $"Processed {instanceCounter} placed instances");
                    }
                    var childNodes = refIdx.HasValue
                        ? Instantiate(refIdx.Value, false, newMatrix, lName, fullPathName, instColor, instMaterial)
                        : new List<InstanceNode>();

                    double itx = newMatrix.Count > 9 ? newMatrix[9] * InchesToMm : 0.0;
                    double ity = newMatrix.Count > 10 ? newMatrix[10] * InchesToMm : 0.0;
                    double itz = newMatrix.Count > 11 ? newMatrix[11] * InchesToMm : 0.0;

                    // Every OTHER attribute dictionary this instance carries -
                    // dynamic_attributes is already surfaced separately as
                    // Properties above, and SU_InstanceSet is SketchUp's own
                    // always-present, always-empty Owner/Status boilerplate,
                    // not worth surfacing. Mirrors Python's own
                    // attribute_dictionaries construction in scene.py exactly
                    // (openskp#285).
                    var attributeDictionaries = new Dictionary<string, Dictionary<string, string>>();
                    if (rawAttrDicts != null)
                    {
                        foreach (var kv in rawAttrDicts)
                        {
                            if (kv.Key == "dynamic_attributes" || kv.Key == "SU_InstanceSet") continue;
                            var stringified = new Dictionary<string, string>();
                            foreach (var entry in kv.Value) stringified[entry.Key] = Geometry.StringifyVffAttrValue(entry.Value);
                            attributeDictionaries[kv.Key] = stringified;
                        }
                    }

                    string nodeLayer = lName;
                    if (lName == "Layer0" && childNodes.Count == 0 && refIdx.HasValue && defsDict.TryGetValue(refIdx.Value, out var leafDef))
                    {
                        nodeLayer = GetFaceLayerSummary(refIdx.Value, leafDef.Builder).UniformLayer ?? lName;
                    }

                    var instInfo = new InstanceNode
                    {
                        Name = displayName,
                        NameIsGenerated = nameIsGenerated,
                        DefinitionName = childDefName,
                        Layer = nodeLayer,
                        PositionMm = (Math.Round(itx, 2), Math.Round(ity, 2), Math.Round(itz, 2)),
                        Properties = properties,
                        AttributeDictionaries = attributeDictionaries,
                        DefinitionAttributeDictionaries = GetDefinitionDictionaries(refIdx),
                        Guid = inst.RefGuid ?? "",
                        Children = childNodes,
                    };
                    childInstancesInfo.Add(instInfo);

                    // Record this instance's (Properties, Name, AttributeDictionaries)
                    // for the deferred mesh back-fill below. The scan this
                    // replaces iterated the entire meshIndex per placed
                    // instance (string Contains per mesh), i.e. O(instances x
                    // meshes); with hundreds of thousands of both this alone
                    // took tens of minutes on real production files. The final
                    // state is identical: an instance's update is applied to
                    // every mesh under its path, and the outermost (most
                    // shallow) ancestor's update wins.
                    pathUpdates[fullPathName] = (properties, displayName, attributeDictionaries);
                }

                return childInstancesInfo;
            }

            var identityMat = new List<double> { 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1.0 };
            var rootChildren = InstantiateRoot(parsed.Root.Builder, identityMat);

            // Deferred mesh back-fill: each mesh's own Path was recorded
            // verbatim as a pathUpdates key by the exact instance that placed
            // the definition that mesh's own faces belong to (never an
            // ancestor's), so a direct O(1) lookup per mesh is enough - no
            // cascading from an ancestor down to its descendants' own meshes.
            // Properties/Name are per-instance, not inherited by nested
            // sub-parts, matching how the instance tree above already builds
            // each InstanceNode from that same instance's own Name/properties
            // directly. An earlier version of this loop walked from each
            // mesh's Path up toward the root and let the outermost ancestor
            // with a recorded update win - which, for a genuinely nested
            // structure, meant every mesh under an assembly ended up with
            // that assembly's own name instead of its own (openskp#240).
            foreach (var meshKv2 in meshIndex)
            {
                var mesh = meshKv2.Value;
                if (pathUpdates.TryGetValue(mesh.Path ?? "", out var u))
                {
                    mesh.Properties = u.Props;
                    mesh.Name = u.Name;
                    mesh.AttributeDictionaries = u.AttrDicts;
                }
            }

            foreach (var meshKv3 in meshIndex)
            {
                var existing = meshKv3.Value;
                if (existing.Path == "ROOT")
                {
                    if (string.IsNullOrEmpty(existing.Name)) existing.Name = "ROOT";
                    if (string.IsNullOrEmpty(existing.DefinitionName)) existing.DefinitionName = "ROOT_MODEL";
                    if (string.IsNullOrEmpty(existing.Layer)) existing.Layer = "Layer0";
                    existing.PositionMm = (0, 0, 0);
                    existing.Properties ??= new Dictionary<string, string>();
                    existing.AttributeDictionaries ??= new Dictionary<string, Dictionary<string, string>>();
                }
            }

            var sceneHierarchy = new InstanceNode
            {
                Name = "ROOT",
                DefinitionName = "ROOT_MODEL",
                Layer = "Layer0",
                PositionMm = (0, 0, 0),
                Properties = new Dictionary<string, string>(),
                AttributeDictionaries = new Dictionary<string, Dictionary<string, string>>(),
                Children = rootChildren,
            };

            (textures, gltfMaterials) = GlbTextures.BakeSceneTextures(
                textures,
                gltfMaterials,
                options?.OnLog,
                options?.ImageCodec);

            Observability.Log(
                options, SkpLogLevel.Information,
                $"Scene build complete: {instanceCounter} instances, {meshIndex.Count} meshes, " +
                $"{glbPrimitives.Count} primitives ({sw.Elapsed.TotalSeconds:F2}s)");

            return new Scene
            {
                SceneHierarchy = sceneHierarchy,
                MeshIndex = meshIndex,
                GlbPrimitives = glbPrimitives,
                CurveSets = curveSets,
                GltfMaterials = gltfMaterials,
                Textures = textures,
                UnreadRootEntities = parsed.UnreadRootEntities,
                Pages = SkpFile.BuildPages(parsed),
                LayerHidden = parsed.LayerHidden != null
                    ? new Dictionary<string, bool>(parsed.LayerHidden)
                    : new Dictionary<string, bool>(),
            };
        }

        /// <summary>Internal (not private) so Edit.cs can reuse this same
        /// loop-walk when replaying a source face's boundary/hole loops
        /// into the point lists SkpBuilder.AddFace expects.</summary>
        internal static List<long> ReconstructLoopVertices(List<(long EdgeId, long Orientation)> loop, Dictionary<long, (long? V1, long? V2)> edges)
        {
            var loopVerts = new List<long>();
            foreach (var (edgeId, orient) in loop)
            {
                if (edges.TryGetValue(edgeId, out var ends))
                {
                    long? vStart = orient == 1 ? ends.V1 : ends.V2;
                    if (vStart.HasValue && (loopVerts.Count == 0 || loopVerts[loopVerts.Count - 1] != vStart.Value))
                    {
                        loopVerts.Add(vStart.Value);
                    }
                }
            }
            if (loopVerts.Count > 1 && loopVerts[0] == loopVerts[loopVerts.Count - 1])
            {
                loopVerts.RemoveAt(loopVerts.Count - 1);
            }
            return loopVerts;
        }

        private static (Geometry.RawMaterial? Mat, (int R, int G, int B)? Color) ResolveMaterialFromDicts(
            long? matId,
            Dictionary<long, string> materialIdToName,
            Dictionary<string, Geometry.RawMaterial> materials,
            Dictionary<string, Geometry.RawMaterial> materialsByFolder)
        {
            if (matId is long id && materialIdToName.TryGetValue(id, out var matName))
            {
                var m = materials.TryGetValue(matName, out var m1) ? m1
                    : materialsByFolder.TryGetValue(matName, out var m2) ? m2 : null;
                if (m != null) return (m, (m.R, m.G, m.B));
            }
            return (null, null);
        }
    }
}
