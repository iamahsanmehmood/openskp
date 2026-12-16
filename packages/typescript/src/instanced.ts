import { foldScale, multiplyMatrices } from './transforms';
import { extractAttributeDictionaries, isGenericDefinitionName, findNameOverride, stringifyVffAttrValue, summarizeFaceLayers, FaceLayerSummary, VffAttrValue } from './geometry';
import { ParseOptions, PROGRESS_INTERVAL, emitLog, emitProgress } from './observability';
import { SkpParseError } from './errors';
import {
  buildLocalFaceGroups,
  createByteContentKeyer,
  createTextureIndexFor,
  unpaintedStyleColors,
} from './face-groups';
import { bakeSceneTextures } from './glb-textures';
import {
  CurveArc,
  PreparedDefCurves,
  INCHES_TO_M,
  prepareDefinitionCurves,
  round6,
  solveRunArc,
} from './curves';
import {
  Material,
  Page,
  SceneTexture,
  SceneOptions,
  SceneBounds,
  ParsedRawData,
  MESH_ORIGIN_THRESHOLD_M,
  roundHalfEven,
  buildPagesFromRaw,
  resolveMaterialFromMaps,
} from './model';

/**
 * One reusable, DEFINITION-LOCAL triangulated mesh: the instanced
 * counterpart of {@link GlbPrimitive}, minus the world transform.
 *
 * Positions and normals stay in the definition's own local frame, so N
 * placements of the same definition share this one buffer set instead of
 * getting N transformed copies of it.
 *
 * Coordinates here are already converted to glTF conventions - metres,
 * Y-up - exactly like {@link GlbPrimitive}, so a consumer applies
 * {@link InstancedNode.matrix} (also glTF-space) and nothing else. The
 * SketchUp-space (inches, Z-up) values are never exposed on this type.
 */
export interface LocalPrimitive {
  /** Flat [x, y, z, ...] positions in DEFINITION-LOCAL space, metres, Y-up, relative to
   * the owning {@link InstancedMeshResource.origin} (already folded into placing nodes' matrices). */
  positions: Float32Array;
  /** Flat [x, y, z, ...] local-space vertex normals, matching `positions` 1:1.
   *
   * Local, i.e. NOT transformed by any instance matrix: normal
   * transformation is deferred to the consumer/renderer, which derives it
   * from the node transform the same way glTF requires (inverse-transpose
   * of the upper-left 3x3). That is what keeps non-uniform and mirrored
   * scales correct without baking a per-instance copy of the buffer. */
  normals: Float32Array;
  /** Flat [u, v, ...] texture coordinates, matching `positions` 1:1.
   * Identical to the baked path's, since UVs are computed in local space
   * and an instance transform never changes them. */
  uvs: Float32Array;
  /** Triangle vertex indices (3 per triangle). */
  indices: Uint32Array;
  /** Triangle offsets for separately emitted back sides. */
  backTriangles?: Uint32Array;
  /** Index into {@link InstancedScene.gltfMaterials}. */
  materialIndex: number;
  /** `true` for the back copies of faces with no paint on either side; see
   * {@link GlbPrimitive.unpaintedBack}. */
  unpaintedBack?: boolean;
}

/**
 * A definition's geometry, resolved for one specific rendering context and
 * ready to be referenced by any number of {@link InstancedNode}s.
 *
 * One SketchUp definition can yield MORE than one resource: the same
 * component painted with two different materials, or placed on two layers
 * with different fallback colours, renders differently and therefore needs
 * a separate variant. See {@link InstancedMeshResource.variantKey}.
 */
export interface InstancedMeshResource {
  /** Stable, deterministic id (`mesh_<n>`), assigned in first-encounter
   * order of the scene walk. Referenced by {@link InstancedNode.meshResourceId}. */
  id: string;
  /** The source definition's key in the parsed model (`'ROOT'` for
   * top-level loose geometry). */
  definitionId: number | string;
  definitionName: string;
  /** The rendering context that produced this variant - the effective
   * inherited material and layer fallback colour. Two placements sharing
   * this key share the resource; two that differ get separate variants.
   * Exposed for debugging and for callers that want to reason about why a
   * definition produced more than one resource. */
  variantKey: string;
  /** One entry per resolved material within the definition, mirroring the
   * baked path's per-(definition, colour) primitive split. */
  primitives: LocalPrimitive[];
  /** Metres, Y-up, float64: the offset this resource's stored positions are
   * relative to. Nodes placing it carry the same value in
   * {@link InstancedNode.meshOrigin}, and their matrix already includes it
   * (openskp#834). */
  origin?: [number, number, number];
}

/** One loose-edge run in definition-local space (metres, glTF Y-up). */
export interface LocalCurve {
  pointsM: [number, number, number][];
  closed: boolean;
  layer: string;
  arc: CurveArc | null;
}

/** A definition's loose edges, ready to be referenced by any number of
 * {@link InstancedNode}s - the loose-edge counterpart of
 * {@link InstancedMeshResource}. */
export interface InstancedCurveResource {
  id: string;
  definitionId: number | string;
  definitionName: string;
  curves: LocalCurve[];
  /** Metres, Y-up, float64: the offset the points (and arc points) are
   * relative to. Always the origin of the same definition's mesh resource,
   * because both are placed by one node matrix, which includes it. */
  origin?: [number, number, number];
}

/**
 * One placed node in the instanced scene graph.
 *
 * Carries the transform that places its {@link meshResourceId} (and its
 * whole subtree) into the scene, instead of that transform having been
 * baked into vertex data.
 */
export interface InstancedNode {
  /** The instance's own name, `''` when unnamed (`'ROOT'` for the root). */
  name: string;
  /** Whether `name` is a synthetic fallback (SketchUp's own internal
   * index, e.g. "Component_5") rather than a real name from the source
   * file - no attribute-dictionary name/label/code override, no explicit
   * instance name, and no non-generic definition name were found. Lets a
   * consumer (e.g. Fragments export) avoid presenting a placeholder as if
   * it were real data. Mirrors Python's/C++'s own field of the same name. */
  nameIsGenerated: boolean;
  definitionName: string;
  /** Effective layer, with SketchUp's inheritance already resolved. */
  layer: string;
  /** The layer the instance carries itself, absent when it has none and
   * {@link layer} is inherited from its parent. Tells apart a child that
   * inherits its parent's layer from one explicitly assigned the same
   * layer, which `layer` alone cannot. */
  ownLayer?: string;
  /**
   * This node's transform RELATIVE TO ITS PARENT, as a 16-element
   * column-major glTF matrix (metres, Y-up) - directly usable as a glTF
   * node `matrix`, or as THREE.Matrix4.fromArray().
   *
   * Relative, not absolute: a consumer composes the chain by walking the
   * tree, exactly as glTF and every scene graph already do. The root node's
   * matrix is the identity.
   *
   * This is the ONLY place an instance's placement lives - the geometry it
   * points at stays in definition-local space.
   */
  matrix: number[];
  /** Absolute world position in millimetres, SketchUp axes (Z-up), rounded
   * to 2 decimals - the same value, in the same frame, that the baked
   * path's `InstanceNode.positionMm` reports, so metadata comparisons
   * between the two APIs line up. */
  positionMm: [number, number, number];
  /** Dynamic Component attributes attached to this instance, or `{}`. */
  properties: Record<string, string>;
  /** See model.ts's InstanceNode.attributeDictionaries - every OTHER
   * attribute dictionary this instance carries, keyed by the dictionary's
   * own name (openskp#285). */
  attributeDictionaries: Record<string, Record<string, string>>;
  /** Real SketchUp instance GUID (VFF/2021+ files only - legacy pre-2021
   * files carry no per-instance GUID here), or `''` when the source file
   * has none. Mirrors Python's/C++'s own field; a consumer keying on this
   * (e.g. Fragments export) is responsible for its own collision handling -
   * see openskp#290's rationale in fragments.ts for why a duplicated real
   * GUID needs the same synthetic-fallback treatment as a missing one. */
  guid: string;
  /** Whether the instance itself is hidden (SketchUp's "Hide" on this
   * placement, not a layer/tag visibility toggle) - the same flag the baked
   * path's `Instance.hidden` reports. `false` for the root. Absent on a
   * scene read back with `fromFragments`, whose format carries no
   * per-instance visibility. */
  hidden?: boolean;
  /** The mesh resource this node renders, or undefined for a node that
   * only groups children. */
  meshResourceId?: string;
  /** The loose-edge curve resource this node places, or undefined when its
   * definition has no loose edges. */
  curveResourceId?: string;
  /** Metres, Y-up: the per-mesh origin the referenced resource's positions
   * are relative to. Zero for a resource near its definition origin. */
  meshOrigin?: [number, number, number];
  children: InstancedNode[];
}

/**
 * The result of {@link buildInstancedScene}: the placed scene graph with
 * SketchUp's instancing PRESERVED rather than baked out.
 *
 * Where {@link SkpScene} emits one world-space vertex buffer per placement,
 * this emits each distinct definition+context once ({@link meshResources})
 * and refers to it from every placement ({@link sceneHierarchy}). Scene
 * size therefore scales with *unique geometry + instance transforms*
 * instead of *definition geometry x placement count*.
 *
 * This is lossless: no decimation, quantisation or geometry approximation
 * of any kind. The triangles are the same triangles the baked path
 * produces, just stored once and referenced N times.
 */
export interface InstancedScene {
  /**
   * Axis-aligned bounds of the scene as PLACED, metres and Y-up, or `null`
   * when nothing is placed.
   *
   * Computed by walking the node tree and transforming each referenced
   * resource's corners, so it describes where the model actually sits -
   * not the union of the local-space resources, which would be meaningless
   * as a model size. Matches {@link SkpScene.bounds} for the same file.
   */
  bounds: SceneBounds | null;
  /** Root of the placed instance tree (identity transform). */
  sceneHierarchy: InstancedNode;
  /** Every distinct (definition, rendering-context) mesh actually placed,
   * in deterministic first-encounter order. */
  meshResources: InstancedMeshResource[];
  /** Loose-edge resources, one per (definition, effective layer). Always
   * populated by {@link buildInstancedScene} (empty for a model whose geometry
   * is all face-bounded or when `includeCurveSets` is `false`); optional so
   * hand-constructed scene literals and `fromFragments` scenes do not need to
   * supply it. */
  curveResources?: InstancedCurveResource[];
  /** glTF PBR materials referenced by {@link LocalPrimitive.materialIndex}.
   * Same shape and construction as {@link SkpScene.gltfMaterials}, so
   * `baseColorFactor` is sRGB (SketchUp colour / 255), not linear. */
  gltfMaterials: unknown[];
  /** Distinct texture images, deduplicated by source bytes - same as
   * {@link SkpScene.textures}. */
  textures: SceneTexture[];
  /** The source file's own per-layer visibility (VFF/2021+ only - see
   * `ParsedRawData.layerHidden`'s own comment on why legacy files default
   * every layer to visible), read straight from the raw parse. Mirrors
   * Python's/C++'s own field of the same name. */
  layerHidden: Record<string, boolean>;
  /** Every layer the file defines - used by a placement or not - with its
   * RGB colour (0-255), read straight from the raw parse. Lets a consumer
   * rebuild the file's tag list next to {@link InstancedNode.layer} and
   * {@link layerHidden} without a second, full `parseSkp` pass. Absent on
   * a scene read back with `fromFragments`, whose format carries no layer
   * colours. */
  layerColors?: Record<string, [number, number, number]>;
  /** Number of top-level entities dropped when a classic (pre-2021) root
   * entity walk stopped early (`0` for complete classic files, VFF files, and
   * scenes read back from `.frag`). Always populated by
   * {@link buildInstancedScene} and `fromFragments`; optional so
   * hand-constructed scene literals for exporters do not need to supply it. */
  unreadRootEntities?: number;
  /** Saved scenes (SketchUp's "Scenes" tabs), identical to {@link SkpModel.pages}.
   * Camera `eye`, `target`, `up` and `orthoHeight` stay in SketchUp's native
   * Z-up frame and inches (unlike `meshResources` and `matrix`, which are Y-up
   * metres). Always populated by {@link buildInstancedScene} (`[]` on scenes
   * read back from `.frag`); optional so hand-constructed scene literals for
   * exporters do not need to supply it. */
  pages?: Page[];
}

/**
 * Build an instanced scene from already-parsed raw data.
 *
 * Walks the same placed scene graph as {@link buildSceneFromParsed} and
 * resolves layers, instance materials and dynamic properties identically -
 * but emits each definition's triangulated geometry ONCE per distinct
 * rendering context, with the placement kept on the node.
 */
export function buildInstancedSceneFromParsed(
  parsed: ParsedRawData,
  options?: ParseOptions & SceneOptions
): InstancedScene {
  const t0 = Date.now();
  const { layerColors, layerIdToName, materialIdToName, materialsMap, materialsByFolder, defsDict, layerHidden } =
    parsed;

  emitLog(options, 'info', `Building instanced scene: ${defsDict.size} definitions available`);
  const instanceCounter = { count: 0 };

  const getLayerColor = (name: string) => {
    const c = layerColors.get(name) || [136, 136, 136];
    return { r: c[0], g: c[1], b: c[2] };
  };

  const styleColors = unpaintedStyleColors(parsed.faceColors, options?.unpaintedFaces);

  // Textures deduplicated by full content, matching model.ts.
  const textures: SceneTexture[] = [];
  const textureIndexFor = createTextureIndexFor(textures, options);
  const byteContentKey = createByteContentKeyer();

  const colorToMaterialIndex = new Map<string, number>();
  const gltfMaterials: any[] = [];

  function getMaterialIndex(
    color: { r: number; g: number; b: number },
    doubleSided: boolean,
    textureIndex: number | null,
    transparency: number = 1.0,
    colorized: boolean = false,
    colorizeType: number = 0,
    materialName?: string,
    avgRgb?: [number, number, number] | null
  ) {
    const effectiveColorized = colorized && textureIndex !== null;
    const effectiveColorizeType = effectiveColorized ? colorizeType : 0;
    const effectiveAvg = effectiveColorized && avgRgb ? avgRgb : null;
    const avgKey = effectiveAvg ? `${effectiveAvg[0]},${effectiveAvg[1]},${effectiveAvg[2]}` : '';
    const key = `${color.r},${color.g},${color.b},${doubleSided},${textureIndex ?? -1},${transparency},${effectiveColorized ? 1 : 0},${effectiveColorizeType},${avgKey}\0${materialName ?? ''}`;
    if (colorToMaterialIndex.has(key)) {
      return colorToMaterialIndex.get(key)!;
    }
    const idx = gltfMaterials.length;
    const pbr: any = {
      baseColorFactor: [color.r / 255, color.g / 255, color.b / 255, transparency],
      metallicFactor: 0.0,
      roughnessFactor: 0.8,
    };
    if (textureIndex !== null) {
      pbr.baseColorTexture = { index: textureIndex };
    }
    const material: any = { pbrMetallicRoughness: pbr };
    if (materialName) material.name = materialName;
    if (effectiveColorized) {
      const skpExtras: Record<string, unknown> = {
        colorized: true,
        colorize_type: effectiveColorizeType,
      };
      if (effectiveAvg) {
        skpExtras.avg_color = [effectiveAvg[0], effectiveAvg[1], effectiveAvg[2]];
      }
      material.extras = { sketchup: skpExtras };
    }
    if (doubleSided) material.doubleSided = true;
    // See model.ts's getMaterialIndex for why: BLEND for genuinely
    // translucent materials, MASK (safe no-op on an opaque-alpha texture)
    // for textured ones, otherwise glTF's default OPAQUE.
    if (transparency < 1.0) {
      material.alphaMode = 'BLEND';
    } else if (textureIndex !== null) {
      material.alphaMode = 'MASK';
    }
    gltfMaterials.push(material);
    colorToMaterialIndex.set(key, idx);
    return idx;
  }

  const meshResources: InstancedMeshResource[] = [];
  const resourceIdByKey = new Map<string, string>();
  const curveResources: InstancedCurveResource[] = [];
  const curveResourceIdByKey = new Map<string, string | undefined>();
  const preparedCurvesCache = new Map<number | string, PreparedDefCurves>();
  const includeCurveSets = options?.includeCurveSets !== false;
  const respectEdgeVis = options?.respectEdgeVisibility === true;
  const includeHidden = options?.includeHidden === true;

  /**
   * Identity of a mesh resource. Caching on the definition id ALONE would
   * be wrong: the same definition renders differently depending on the
   * context it is placed in, and merging those would silently repaint
   * geometry. Everything that can change the rendered result is in the key:
   *
   * - the definition itself;
   * - the effective inherited (instance-painted) material, which decides
   *   both the colour of unpainted faces and, via its texture's tile size,
   *   their UVs - keyed by material name plus texture identity, since two
   *   different images can average to the same RGB;
   * - the effective layer, whose colour is the fallback for a face with no
   *   material anywhere in the chain.
   *
   * Front/back material resolution, per-face textures, UV mapping and
   * double-sided-vs-split geometry all derive deterministically from the
   * definition's own face data plus these two inputs, so they need no
   * separate key component - the same (definition, material, layer) always
   * produces byte-identical buffers.
   */
  const resolveFaceTagColor = (layerId: number | null | undefined) => {
    const fname = layerId ? (layerIdToName.get(layerId) ?? '') : '';
    return fname && fname !== 'Layer0' ? getLayerColor(fname) : null;
  };

  function resourceVariantKey(
    defId: number | string,
    inheritedMaterial: Material | undefined,
    layer: string,
    summary: FaceLayerSummary
  ): string {
    const tex = inheritedMaterial?.texture;
    const tileW = tex && tex.width > 1e-9 ? tex.width : 1;
    const tileH = tex && tex.height > 1e-9 ? tex.height : 1;
    const texDataKey = tex && tex.data && tex.data.length > 0 ? String(byteContentKey(tex.data)) : '-';
    const rawAvg = tex?.avgColor;
    const avgPart = rawAvg && rawAvg.length >= 3 ? `${rawAvg[0]},${rawAvg[1]},${rawAvg[2]}` : '-';
    const texKey = tex ? `${texDataKey}:${tileW}x${tileH}:${avgPart}` : '-';
    const matOpacity = inheritedMaterial
      ? ((inheritedMaterial.color.a ?? 255) / 255) * (inheritedMaterial.transparency ?? 1.0)
      : 1;
    const matKey = inheritedMaterial
      ? `${inheritedMaterial.name}|${inheritedMaterial.color.r},${inheritedMaterial.color.g},${inheritedMaterial.color.b}|${matOpacity}|${inheritedMaterial.colorized ? 1 : 0}:${inheritedMaterial.colorizeType}|${texKey}`
      : '-';
    if (!inheritedMaterial && !styleColors && !summary.hasUntaggedFace && summary.uniformLayer === null) {
      return `${String(defId)}|${matKey}|tags`;
    }
    const colorLayer = summary.uniformLayer ?? layer;
    const fallbackColor = inheritedMaterial
      ? inheritedMaterial.color
      : styleColors
        ? styleColors[0]
        : getLayerColor(colorLayer);
    const fallbackBackColor = inheritedMaterial
      ? inheritedMaterial.color
      : styleColors
        ? styleColors[1]
        : getLayerColor(colorLayer);
    const backPart =
      fallbackBackColor.r !== fallbackColor.r ||
      fallbackBackColor.g !== fallbackColor.g ||
      fallbackBackColor.b !== fallbackColor.b
        ? `/${fallbackBackColor.r},${fallbackBackColor.g},${fallbackBackColor.b}`
        : '';
    return `${String(defId)}|${matKey}|${fallbackColor.r},${fallbackColor.g},${fallbackColor.b}${backPart}`;
  }

  const faceLayerCache = new Map<number | string, FaceLayerSummary>();
  function getFaceLayerSummary(defId: number | string): FaceLayerSummary {
    let hit = faceLayerCache.get(defId);
    if (hit !== undefined) return hit;
    const d = defsDict.get(defId);
    hit = d ? summarizeFaceLayers(d.builder, layerIdToName) : { uniformLayer: null, hasUntaggedFace: false };
    faceLayerCache.set(defId, hit);
    return hit;
  }

  /** `meshOrigin` is the origin of the definition's mesh resource. It depends
   * only on the definition, so it isn't part of the cache key. */
  function curveResourceFor(
    defId: number | string,
    layer: string,
    meshOrigin: [number, number, number]
  ): string | undefined {
    if (!includeCurveSets) return undefined;
    const d = defsDict.get(defId);
    if (!d) return undefined;

    const effectiveLayer =
      layer === 'Layer0' ? (getFaceLayerSummary(defId).uniformLayer ?? layer) : layer;
    const key = `${String(defId)}|${effectiveLayer}`;
    if (curveResourceIdByKey.has(key)) return curveResourceIdByKey.get(key);

    let prepared = preparedCurvesCache.get(defId);
    if (prepared === undefined) {
      prepared = prepareDefinitionCurves(d.builder, layerIdToName, respectEdgeVis, includeHidden);
      preparedCurvesCache.set(defId, prepared);
    }
    if (prepared.runs.length === 0) {
      curveResourceIdByKey.set(key, undefined);
      return undefined;
    }

    const relative = (points: [number, number, number][]): [number, number, number][] =>
      points.map((p) => [
        round6(p[0] - meshOrigin[0]),
        round6(p[1] - meshOrigin[1]),
        round6(p[2] - meshOrigin[2]),
      ]);
    const shifted = hasOrigin(meshOrigin);
    const curves: LocalCurve[] = [];
    for (const run of prepared.runs) {
      const pts: [number, number, number][] = new Array(run.localVerts.length);
      for (let i = 0; i < run.localVerts.length; i++) {
        const v = run.localVerts[i];
        pts[i] = [
          round6(v[0] * INCHES_TO_M),
          round6(v[2] * INCHES_TO_M),
          round6(-v[1] * INCHES_TO_M),
        ];
      }
      const runLayer = run.explicitLayer ?? effectiveLayer;
      const arc = solveRunArc(
        d.builder,
        run.edgeIds,
        null,
        pts,
        run.closed,
        prepared.curveEdgeCounts
      );
      curves.push({
        pointsM: shifted ? relative(pts) : pts,
        closed: run.closed,
        layer: runLayer,
        arc: shifted && arc ? { ...arc, points: relative(arc.points) } : arc,
      });
    }
    if (curves.length === 0) {
      curveResourceIdByKey.set(key, undefined);
      return undefined;
    }

    const id = `curve_${curveResources.length}`;
    curveResources.push({
      id,
      definitionId: defId,
      definitionName: d.name || '',
      curves,
      origin: meshOrigin,
    });
    curveResourceIdByKey.set(key, id);
    return id;
  }

  /** Build (or reuse) the local-space mesh resource for a definition
   * rendered in the given context. Returns undefined when the definition
   * has no face geometry of its own. */
  function meshResourceFor(
    defId: number | string,
    inheritedMaterial: Material | undefined,
    layer: string
  ): string | undefined {
    const d = defsDict.get(defId);
    if (!d || d.builder.faces.size === 0) return undefined;

    const summary = getFaceLayerSummary(defId);
    const colorLayer =
      !inheritedMaterial && !styleColors
        ? (summary.uniformLayer ?? layer)
        : layer;
    const key = resourceVariantKey(defId, inheritedMaterial, layer, summary);
    const hit = resourceIdByKey.get(key);
    if (hit !== undefined) return hit;

    const [fallbackColor, fallbackBackColor] = styleColors ?? [
      getLayerColor(colorLayer),
      getLayerColor(colorLayer),
    ];
    const faceGroups = buildLocalFaceGroups(d.builder, {
      resolveMaterial: (matId) =>
        resolveMaterialFromMaps(matId, materialIdToName, materialsMap, materialsByFolder),
      textureIndexFor,
      inheritedMaterial,
      fallbackLayerColor: fallbackColor,
      fallbackBackColor,
      faceTagColor: !inheritedMaterial && !styleColors ? resolveFaceTagColor : undefined,
      definitionId: defId,
      includeHidden: options?.includeHidden === true,
      frontSideOnly: options?.frontSideOnly,
    });

    const primitives: LocalPrimitive[] = [];
    const scale = 0.0254;

    // A definition's own geometry can sit far from its own origin, where
    // float32 positions lose millimetres. Compute one float64 per-resource
    // origin from all local vertices in the definition (openskp#834).
    let loX = Infinity, loY = Infinity, loZ = Infinity;
    let hiX = -Infinity, hiY = -Infinity, hiZ = -Infinity;
    let seenVert = false;
    for (const group of faceGroups.values()) {
      if (group.localFaces.length === 0) continue;
      for (let i = 0; i < group.localVerts.length; i++) {
        seenVert = true;
        const v = group.localVerts[i];
        const x = v[0] * scale;
        const y = v[2] * scale;
        const z = -v[1] * scale;
        if (x < loX) loX = x;
        if (x > hiX) hiX = x;
        if (y < loY) loY = y;
        if (y > hiY) hiY = y;
        if (z < loZ) loZ = z;
        if (z > hiZ) hiZ = z;
      }
    }
    let resourceOrigin: [number, number, number] = [0, 0, 0];
    if (seenVert) {
      const cx = (loX + hiX) / 2.0;
      const cy = (loY + hiY) / 2.0;
      const cz = (loZ + hiZ) / 2.0;
      if (Math.max(Math.abs(cx), Math.abs(cy), Math.abs(cz)) > MESH_ORIGIN_THRESHOLD_M) {
        resourceOrigin = [roundHalfEven(cx), roundHalfEven(cy), roundHalfEven(cz)];
      }
    }
    const [rox, roy, roz] = resourceOrigin;

    for (const group of faceGroups.values()) {
      if (group.localFaces.length === 0) continue;

      const positions = new Float32Array(group.localVerts.length * 3);
      const normals = new Float32Array(group.localVerts.length * 3);
      const uvs = new Float32Array(group.localVerts.length * 2);

      for (let i = 0; i < group.localVerts.length; i++) {
        const v = group.localVerts[i];
        // Local space, so no instance matrix is applied - only the
        // inches->metres scale and SketchUp Z-up -> glTF Y-up axis swap,
        // minus the float64 per-resource origin.
        positions[i * 3] = v[0] * scale - rox;
        positions[i * 3 + 1] = v[2] * scale - roy;
        positions[i * 3 + 2] = -v[1] * scale - roz;

        uvs[i * 2] = group.localUvs[i][0];
        uvs[i * 2 + 1] = group.localUvs[i][1];

        const rawNorm = group.normalsAccum[i];
        const normLen = Math.sqrt(rawNorm[0] ** 2 + rawNorm[1] ** 2 + rawNorm[2] ** 2);
        const n = normLen > 1e-6
          ? [rawNorm[0] / normLen, rawNorm[1] / normLen, rawNorm[2] / normLen]
          : [0, 0, 1];
        // Same axis swap as positions. No instance-matrix normal transform
        // here: that belongs to the node, and deferring it is precisely
        // what keeps mirrored/non-uniform scales correct per placement.
        normals[i * 3] = n[0];
        normals[i * 3 + 1] = n[2];
        normals[i * 3 + 2] = -n[1];
      }

      const indices = new Uint32Array(group.localFaces.length * 3);
      for (let i = 0; i < group.localFaces.length; i++) {
        indices[i * 3] = group.localFaces[i][0];
        indices[i * 3 + 1] = group.localFaces[i][1];
        indices[i * 3 + 2] = group.localFaces[i][2];
      }

      primitives.push({
        positions,
        normals,
        uvs,
        indices,
        backTriangles: new Uint32Array(group.backTriangles),
        materialIndex: getMaterialIndex(
          group.color,
          group.doubleSided,
          group.textureIndex,
          group.transparency,
          group.colorized,
          group.colorizeType,
          group.materialName,
          group.avgRgb
        ),
        unpaintedBack: group.unpaintedBack,
      });
    }

    if (primitives.length === 0) return undefined;

    const id = `mesh_${meshResources.length}`;
    meshResources.push({
      id,
      definitionId: defId,
      definitionName: d.name || '',
      variantKey: key,
      primitives,
      origin: resourceOrigin,
    });
    resourceOriginById.set(id, resourceOrigin);
    resourceIdByKey.set(key, id);
    return id;
  }

  // Definitions on the ACTIVE recursion path, guarding self-instancing -
  // same rule as the baked path.
  const activeDefinitions = new Set<number | string>();

  /**
   * Convert one instance's 13-element SketchUp matrix (inches, Z-up) into a
   * 16-element column-major glTF matrix (metres, Y-up).
   *
   * The axis change is the similarity transform C * M * C^-1 with
   * C: (x, y, z) -> (x, z, -y), so it composes correctly through nesting:
   * converting each level and multiplying gives the same result as
   * converting the fully-composed SketchUp matrix. Translation is scaled to
   * metres; the rotation/scale block is unitless and is not.
   */
  function toGltfMatrix(raw: number[]): number[] {
    const scale = 0.0254;
    // Fold the matrix's scale term (index 12, SketchUp's homogeneous 1/w) into
    // the rotation and translation first, so an instance scaled through it is
    // placed and sized correctly (openskp#444).
    const m = foldScale(raw);
    // SketchUp basis (row-major 3x3 in elements 0..8, translation in 9..11).
    const a = m[0], b = m[1], c = m[2];
    const d = m[3], e = m[4], f = m[5];
    const g = m[6], h = m[7], i = m[8];
    const tx = m[9] ?? 0, ty = m[10] ?? 0, tz = m[11] ?? 0;

    // C * M * C^-1 where C maps (x,y,z) -> (x,z,-y).
    const r00 = a,  r01 = c,   r02 = -b;
    const r10 = g,  r11 = i,   r12 = -h;
    const r20 = -d, r21 = -f,  r22 = e;

    // glTF wants column-major: [col0(3), 0, col1(3), 0, col2(3), 0, t(3), 1]
    return [
      r00, r10, r20, 0,
      r01, r11, r21, 0,
      r02, r12, r22, 0,
      tx * scale, tz * scale, -ty * scale, 1,
    ];
  }

  const IDENTITY_GLTF = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  const resourceOriginById = new Map<string, [number, number, number]>();

  const mul4 = (a: number[], b: number[]): number[] => {
    const out = new Array(16).fill(0);
    for (let col = 0; col < 4; col++) {
      for (let row = 0; row < 4; row++) {
        let acc = 0;
        for (let k = 0; k < 4; k++) acc += a[k * 4 + row] * b[col * 4 + k];
        out[col * 4 + row] = acc;
      }
    }
    return out;
  };

  const translation4 = (t: [number, number, number]): number[] => [
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    t[0], t[1], t[2], 1,
  ];

  const hasOrigin = (o: [number, number, number]): boolean =>
    o[0] !== 0 || o[1] !== 0 || o[2] !== 0;

  /**
   * Walk a definition's placed instances, emitting one node each.
   *
   * `currentMatrix` is the accumulated SketchUp-space matrix and is used
   * ONLY to report each node's absolute `positionMm` (matching the baked
   * path's metadata); the geometry itself never sees it.
   */
  function walk(
    defId: number | string,
    currentMatrix: number[],
    parentLayer: string,
    inheritedMaterial: Material | undefined
  ): InstancedNode[] {
    const d = defsDict.get(defId);
    if (!d) return [];

    const nodes: InstancedNode[] = [];

    for (const inst of d.builder.instances) {
      const refIdx = inst.refIdx;
      const newMatrix = multiplyMatrices(currentMatrix, inst.matrix);

      let lName = parentLayer;
      let ownLayer: string | undefined;
      let instMaterial = inheritedMaterial;
      let properties: Record<string, string> = { ...(inst.properties || {}) };

      if (inst.layerId !== null && inst.layerId !== undefined) {
        ownLayer = layerIdToName.get(inst.layerId);
        lName = ownLayer || parentLayer;
      }

      if (inst.materialId !== null && inst.materialId !== undefined) {
        const matName = materialIdToName.get(inst.materialId);
        if (matName !== undefined) {
          const mat = materialsMap.get(matName) ?? materialsByFolder.get(matName);
          if (mat) {
            instMaterial = mat;
          }
        }
      }

      // D007/DC05 TLV walk (VFF only); a no-op for legacy instances, whose
      // precomputed `properties` seeded above survives unchanged.
      const d007 = inst.children.find((c) => c.tag === 'D007');
      let attributeDicts: Record<string, Record<string, VffAttrValue>> | null = inst.attributeDicts ?? null;
      if (d007) {
        try {
          attributeDicts = extractAttributeDictionaries(d007, options);
          const dynamic = attributeDicts['dynamic_attributes'];
          properties = {};
          if (dynamic) {
            for (const key of Object.keys(dynamic)) {
              properties[key] = stringifyVffAttrValue(dynamic[key]);
            }
          }
        } catch (e) {
          properties = {};
          attributeDicts = null;
          emitLog(
            options, 'debug',
            `Failed to extract dynamic properties for instance ${inst.name ?? ''} (refIdx=${refIdx}): ${(e as Error).message}`
          );
        }
      }

      instanceCounter.count++;
      if (instanceCounter.count % PROGRESS_INTERVAL === 0) {
        emitProgress(options, 'build_scene', instanceCounter.count, instanceCounter.count);
        emitLog(options, 'debug', `Processed ${instanceCounter.count} placed instances`);
      }

      if (activeDefinitions.has(refIdx)) {
        throw new SkpParseError('Recursive component definition', {
          stage: 'build_scene',
          definitionId: refIdx,
        });
      }
      activeDefinitions.add(refIdx);
      const children = walk(refIdx, newMatrix, lName, instMaterial);
      activeDefinitions.delete(refIdx);

      const tx = (newMatrix[9] ?? 0) * 25.4;
      const ty = (newMatrix[10] ?? 0) * 25.4;
      const tz = (newMatrix[11] ?? 0) * 25.4;

      // Fallback order: an attribute-dict name/label/code override, then
      // the instance's own explicit name, then the definition's own name
      // IF it's not itself just SketchUp's auto-generated
      // "Group#1"/"Component#12" placeholder, then finally the internal
      // index - the only case with no real name anywhere in the source
      // file. Mirrors Python's/C++'s own instanced_scene name resolution
      // exactly, and model.ts's buildSceneFromParsed's identical
      // resolution - see instanced-fixture-parity.test.ts, which depends
      // on both trees resolving display names identically.
      const childDefName = defsDict.get(refIdx)?.name || '';
      const defNameIsReal = !!childDefName && !isGenericDefinitionName(childDefName);
      const nameOverride = findNameOverride(attributeDicts);
      const instNameNonEmpty = !!inst.name;
      const fallbackName = instNameNonEmpty ? inst.name : (defNameIsReal ? childDefName : `Component_${refIdx}`);
      const displayName = nameOverride ?? fallbackName;
      const nameIsGenerated = nameOverride === null && !instNameNonEmpty && !defNameIsReal;

      // Every OTHER attribute dictionary this instance carries -
      // dynamic_attributes is already surfaced separately as `properties`
      // above, and SU_InstanceSet is SketchUp's own always-present,
      // always-empty Owner/Status boilerplate, not worth surfacing.
      // Mirrors model.ts's InstanceNode (and Python's own
      // attribute_dictionaries) exactly (openskp#285).
      const attributeDictionaries: Record<string, Record<string, string>> = {};
      if (attributeDicts) {
        for (const dictName of Object.keys(attributeDicts)) {
          if (dictName === 'dynamic_attributes' || dictName === 'SU_InstanceSet') continue;
          const entries = attributeDicts[dictName];
          const stringified: Record<string, string> = {};
          for (const key of Object.keys(entries)) stringified[key] = stringifyVffAttrValue(entries[key]);
          attributeDictionaries[dictName] = stringified;
        }
      }

      const nodeLayer =
        lName === 'Layer0' && children.length === 0 && defsDict.has(refIdx)
          ? (getFaceLayerSummary(refIdx).uniformLayer ?? lName)
          : lName;

      const meshRid = meshResourceFor(refIdx, instMaterial, lName);
      const meshOrigin: [number, number, number] =
        (meshRid !== undefined ? resourceOriginById.get(meshRid) : undefined) ?? [0, 0, 0];
      let nodeMatrix = toGltfMatrix(inst.matrix);
      if (hasOrigin(meshOrigin)) {
        // The resource's positions are relative to meshOrigin, so the node
        // translates by it before its own placement transform. Children
        // inherit nodeMatrix, so undo that shift on each direct child first
        // so nested components stay in place (openskp#903).
        nodeMatrix = mul4(nodeMatrix, translation4(meshOrigin));
        if (children.length > 0) {
          const undo = translation4([-meshOrigin[0], -meshOrigin[1], -meshOrigin[2]]);
          for (const child of children) {
            child.matrix = mul4(undo, child.matrix);
          }
        }
      }

      nodes.push({
        name: displayName,
        nameIsGenerated,
        definitionName: childDefName,
        layer: nodeLayer,
        ...(ownLayer ? { ownLayer } : {}),
        matrix: nodeMatrix,
        positionMm: [
          Math.round(tx * 100) / 100,
          Math.round(ty * 100) / 100,
          Math.round(tz * 100) / 100,
        ],
        properties,
        attributeDictionaries,
        guid: inst.refGuid || '',
        hidden: inst.hidden ?? false,
        meshResourceId: meshRid,
        ...((): { curveResourceId?: string } => {
          const cid = curveResourceFor(refIdx, lName, meshOrigin);
          return cid !== undefined ? { curveResourceId: cid } : {};
        })(),
        meshOrigin,
        children,
      });
    }

    return nodes;
  }

  const identityMat = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1.0];
  const rootChildren = walk('ROOT', identityMat, 'Layer0', undefined);

  // Loose geometry drawn straight into the model (not inside any
  // component/group) is kept, as the baked path keeps it: it becomes the
  // root node's own mesh resource.
  const rootMeshResourceId = meshResourceFor('ROOT', undefined, 'Layer0');
  const rootMeshOrigin: [number, number, number] =
    (rootMeshResourceId !== undefined ? resourceOriginById.get(rootMeshResourceId) : undefined) ?? [0, 0, 0];
  const rootCurveResourceId = curveResourceFor('ROOT', 'Layer0', rootMeshOrigin);

  if (hasOrigin(rootMeshOrigin) && rootChildren.length > 0) {
    const undo = translation4([-rootMeshOrigin[0], -rootMeshOrigin[1], -rootMeshOrigin[2]]);
    for (const child of rootChildren) {
      child.matrix = mul4(undo, child.matrix);
    }
  }

  const sceneHierarchy: InstancedNode = {
    name: 'ROOT',
    nameIsGenerated: false,
    definitionName: 'ROOT_MODEL',
    layer: 'Layer0',
    matrix: hasOrigin(rootMeshOrigin) ? translation4(rootMeshOrigin) : [...IDENTITY_GLTF],
    positionMm: [0, 0, 0],
    properties: {},
    attributeDictionaries: {},
    guid: '',
    hidden: false,
    meshResourceId: rootMeshResourceId,
    ...(rootCurveResourceId !== undefined ? { curveResourceId: rootCurveResourceId } : {}),
    meshOrigin: rootMeshOrigin,
    children: rootChildren,
  };

  // Bounds of the scene AS PLACED: walk the tree, transform each
  // resource's local corners by the accumulated node matrix. Only the 8
  // corners of each resource's local box are transformed rather than every
  // vertex - an affine transform maps the box's corners to the corners of
  // the transformed box, so the result is exact for the axis-aligned
  // bounds, at a fraction of the cost.
  const bMin: [number, number, number] = [Infinity, Infinity, Infinity];
  const bMax: [number, number, number] = [-Infinity, -Infinity, -Infinity];
  const resourceById = new Map(meshResources.map((r) => [r.id, r]));
  const localBoxCache = new Map<string, { min: number[]; max: number[] } | null>();

  const localBox = (id: string) => {
    const cached = localBoxCache.get(id);
    if (cached !== undefined) return cached;
    const res = resourceById.get(id);
    let box: { min: number[]; max: number[] } | null = null;
    if (res) {
      const lo = [Infinity, Infinity, Infinity];
      const hi = [-Infinity, -Infinity, -Infinity];
      for (const prim of res.primitives) {
        for (let i = 0; i < prim.positions.length; i += 3) {
          for (let k = 0; k < 3; k++) {
            const v = prim.positions[i + k];
            if (v < lo[k]) lo[k] = v;
            if (v > hi[k]) hi[k] = v;
          }
        }
      }
      if (Number.isFinite(lo[0])) box = { min: lo, max: hi };
    }
    localBoxCache.set(id, box);
    return box;
  };

  const accumulate = (node: InstancedNode, parent: number[]) => {
    const world = mul4(parent, node.matrix);
    if (node.meshResourceId !== undefined) {
      const box = localBox(node.meshResourceId);
      if (box) {
        for (let c = 0; c < 8; c++) {
          const x = c & 1 ? box.max[0] : box.min[0];
          const y = c & 2 ? box.max[1] : box.min[1];
          const z = c & 4 ? box.max[2] : box.min[2];
          const wx = world[0] * x + world[4] * y + world[8] * z + world[12];
          const wy = world[1] * x + world[5] * y + world[9] * z + world[13];
          const wz = world[2] * x + world[6] * y + world[10] * z + world[14];
          if (wx < bMin[0]) bMin[0] = wx;
          if (wy < bMin[1]) bMin[1] = wy;
          if (wz < bMin[2]) bMin[2] = wz;
          if (wx > bMax[0]) bMax[0] = wx;
          if (wy > bMax[1]) bMax[1] = wy;
          if (wz > bMax[2]) bMax[2] = wz;
        }
      }
    }
    for (const child of node.children) accumulate(child, world);
  };
  accumulate(sceneHierarchy, [...IDENTITY_GLTF]);

  const bounds: SceneBounds | null = Number.isFinite(bMin[0])
    ? {
        min: [bMin[0], bMin[1], bMin[2]],
        max: [bMax[0], bMax[1], bMax[2]],
        size: [bMax[0] - bMin[0], bMax[1] - bMin[1], bMax[2] - bMin[2]],
        center: [(bMin[0] + bMax[0]) / 2, (bMin[1] + bMax[1]) / 2, (bMin[2] + bMax[2]) / 2],
      }
    : null;

  const bakedSceneTextures = bakeSceneTextures(
    textures,
    gltfMaterials,
    options?.onLog,
    options?.imageCodec
  );

  emitLog(
    options,
    'info',
    `Instanced scene build complete: ${instanceCounter.count} instances, ` +
      `${meshResources.length} mesh resources (${((Date.now() - t0) / 1000).toFixed(2)}s)`
  );

  return {
    sceneHierarchy,
    meshResources,
    curveResources,
    gltfMaterials: bakedSceneTextures.materials,
    textures: bakedSceneTextures.textures,
    bounds,
    layerHidden: Object.fromEntries(layerHidden),
    layerColors: Object.fromEntries(layerColors),
    unreadRootEntities: parsed.unreadRootEntities ?? 0,
    pages: buildPagesFromRaw(parsed),
  };
}
