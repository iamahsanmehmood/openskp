import 'dart:io';
import 'dart:typed_data';

import 'core.dart';
import 'errors.dart';
import 'face_groups.dart';
import 'geometry.dart';
import 'instanced_scene.dart';
import 'observability.dart';
import 'model.dart';
import 'scene.dart';

/// High-level entry point for opening and parsing .skp files.
///
/// ```dart
/// final model = SkpFile.open('house.skp').parse();
/// print(model.version);
/// for (final layer in model.layers) print(layer.name);
/// ```
class SkpFile {
  final String path;
  final Uint8List? _bytes;

  SkpFile._(this.path, this._bytes);

  /// Open a SketchUp file for parsing.
  factory SkpFile.open(String filepath) {
    final f = File(filepath);
    if (!f.existsSync()) {
      throw FileSystemException('File not found', filepath);
    }
    if (!filepath.toLowerCase().endsWith('.skp')) {
      throw ArgumentError('Expected a .skp file, got: $filepath');
    }
    return SkpFile._(filepath, null);
  }

  /// Parse directly from an in-memory buffer (no file I/O).
  factory SkpFile.fromBuffer(Uint8List bytes) {
    return SkpFile._('<memory>', bytes);
  }

  RawParsed _parseToRaw([ParseOptions? options]) {
    final bytes = _bytes ?? File(path).readAsBytesSync();
    return Core.fullParse(bytes, options);
  }

  /// Bake every instance actually placed in the model into world-space,
  /// triangulated mesh data - SketchUp's own component/group nesting fully
  /// resolved and flattened, ready for a GLB export or any other renderer.
  ///
  /// A separate, opt-in step from [parse]: it re-parses independently
  /// rather than reusing a prior [parse] call's data, so a plain [parse]
  /// call never pays for the heavier instancing + triangulation work here.
  /// For a file that reuses a handful of definitions across many thousands
  /// of instances, the baked output can be far larger than the file's raw
  /// geometry - that's the reason this isn't part of [parse].
  ///
  /// [options] - optional progress/log callbacks (see [ParseOptions]).
  Scene buildScene([ParseOptions? options]) {
    final parsed = _parseToRaw(options);
    unpaintedStyleColors(parsed, options?.unpaintedFaces);
    try {
      return SceneBuilder.build(parsed, options);
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      throw SkpParseException('Failed while building scene: $e',
          stage: 'build_scene', cause: e);
    }
  }

  /// Build the placed scene graph with SketchUp's component/group
  /// instancing PRESERVED, instead of baked into world-space vertex data.
  ///
  /// Use this instead of [buildScene] when the model reuses components:
  /// that grows with `definition geometry x placement count`, while this
  /// grows with `unique geometry + instance transforms`. A component
  /// placed 1,000 times costs one copy of its geometry here.
  ///
  /// Same separate, opt-in re-parse as [buildScene] - see that method's
  /// docs.
  ///
  /// [options] - optional progress/log callbacks (see [ParseOptions]).
  InstancedScene buildInstancedScene([ParseOptions? options]) {
    final parsed = _parseToRaw(options);
    unpaintedStyleColors(parsed, options?.unpaintedFaces);
    try {
      return InstancedSceneBuilder.build(parsed, options);
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      throw SkpParseException('Failed while building scene: $e',
          stage: 'build_scene', cause: e);
    }
  }

  /// [options] - optional progress/log callbacks (see [ParseOptions]).
  SkpModel parse([ParseOptions? options]) {
    final parsed = _parseToRaw(options);

    try {
      return _buildModel(parsed);
    } on SkpParseException {
      rethrow;
    } on OutOfMemoryError {
      rethrow;
    } on StackOverflowError {
      rethrow;
    } catch (e) {
      throw SkpParseException('Failed while assembling model: $e',
          stage: 'tlv_walk', cause: e);
    }
  }

  static SkpModel _buildModel(RawParsed parsed) {
    final model = SkpModel()
      ..version = parsed.version
      ..units = parsed.units
      ..unreadRootEntities = parsed.unreadRootEntities;

    for (final entry in parsed.defsDict.entries) {
      model.definitions[entry.key] =
          _buildDefinition(entry.key, entry.value, parsed.layerIdToName);
    }
    model.root = _buildDefinition(0, parsed.root, parsed.layerIdToName);

    for (final entry in parsed.layerColors.entries) {
      final (r, g, b) = entry.value;
      final hidden = parsed.layerHidden[entry.key] ?? false;
      final lineStyle = parsed.layerLineStyles[entry.key] ?? '';
      model.layers.add(Layer(
          name: entry.key,
          colorR: r,
          colorG: g,
          colorB: b,
          hidden: hidden,
          lineStyle: lineStyle,
          attributeDictionaries:
              parsed.layerAttributeDictionaries[entry.key] ?? const {},
          typedAttributeDictionaries:
              parsed.layerTypedAttributeDictionaries[entry.key] ?? const []));
    }

    // Convert pages (saved scenes) - hidden layer ids resolve to names;
    // unknown ids (stale refs) are dropped.
    model.pages.addAll(buildPagesFromRaw(parsed));
    model.camera = parsed.camera;

    // Convert model-level linear dimensions (VFF; world space).
    for (final dm in parsed.dimensions) {
      model.dimensions.add(Dimension(
        a: dm.a,
        b: dm.b,
        offset: dm.offset,
        planeX: dm.planeX,
        normal: dm.normal,
        offsetVector: dm.offsetVector,
        text: dm.text,
        hidden: dm.hidden,
        layer: _resolveAnnotationLayer(dm.layer, parsed.layerIdToName),
        materialId: dm.materialId,
      ));
    }

    final matForData = <RawMaterial, Material>{};
    for (final rawMat in parsed.materials.values) {
      Texture? texture;
      final rawTex = rawMat.texture;
      if (rawTex != null) {
        texture = Texture(
            filename: rawTex.filename,
            width: rawTex.xScale,
            height: rawTex.yScale,
            data: rawTex.data);
      }
      final mat = Material(
        name: rawMat.name,
        color: (rawMat.r, rawMat.g, rawMat.b, rawMat.a),
        transparency: rawMat.transparency,
        texture: texture,
        colorized: rawMat.colorized,
        colorizeType: rawMat.colorizeType,
        attributeDictionaries: rawMat.attributeDictionaries,
        typedAttributeDictionaries: rawMat.typedAttributeDictionaries,
      );
      model.materials.add(mat);
      matForData[rawMat] = mat;
    }

    for (final entry in parsed.materialIdToName.entries) {
      final mId = entry.key;
      final mName = entry.value;
      final rawMat = parsed.materials[mName] ?? parsed.materialsByFolder[mName];
      if (rawMat == null) continue;
      final mat = matForData[rawMat];
      if (mat == null) continue;
      mat.id ??= mId;
      model.materialsById[mId] = mat;
    }

    for (final st in parsed.styles) {
      model.styles.add(Style(
        name: st.name,
        description: st.description,
        frontColor: st.frontColor,
        backColor: st.backColor,
        items: Map<int, StyleItem>.unmodifiable(st.items),
        folder: st.folder,
        active: st.active,
        workingCopy: st.workingCopy,
        modified: st.modified,
      ));
    }

    final faceColors = parsed.faceColors;
    if (faceColors != null) {
      model.faceFrontColor = faceColors.$1;
      model.faceBackColor = faceColors.$2;
    }
    model.colorByTag = parsed.colorByTag;
    model.attributeDictionaries = parsed.modelAttributeDictionaries;
    model.typedAttributeDictionaries = parsed.modelTypedAttributeDictionaries;

    return model;
  }

  static Definition _buildDefinition(
      int defId, RawDefinition d, Map<int, String> layerIdToName) {
    final defn = Definition(
      id: defId,
      guid: d.guid ?? '',
      name: d.name ?? '',
      alwaysFacesCamera: d.alwaysFacesCamera,
      shadowsFaceSun: d.shadowsFaceSun,
      isImage: d.isImage,
      isGroup: d.isGroup,
      attributeDictionaries: d.attributeDictionaries,
      typedAttributeDictionaries: d.typedAttributeDictionaries,
    );

    for (final entry in d.builder.vertices.entries) {
      final (x, y, z) = entry.value;
      defn.vertices[entry.key] = Vertex(id: entry.key, x: x, y: y, z: z);
    }

    final edgePids = d.builder.edgePids;
    for (final entry in d.builder.edges.entries) {
      final (v1, v2) = entry.value;
      final rawFlags = d.builder.edgeFlags[entry.key];
      final flags = rawFlags ?? 0;
      final edgeLayerId = d.builder.edgeLayers[entry.key];
      defn.edges[entry.key] = Edge(
        id: entry.key,
        v1Id: v1 ?? 0,
        v2Id: v2 ?? 0,
        soft: (flags & 0x08) != 0,
        smooth: (flags & 0x10) != 0,
        hidden: (flags & 0x01) != 0,
        castsShadows: rawFlags != null ? (flags & 0x02) != 0 : true,
        curveId: d.builder.edgeCurves[entry.key],
        persistentId: edgePids != null ? (edgePids[entry.key] ?? 0) : entry.key,
        layer: edgeLayerId != null
            ? (layerIdToName[edgeLayerId] ?? edgeLayerId.toString())
            : '',
      );
    }

    for (final entry in d.builder.arcCurves.entries) {
      final f = entry.value;
      defn.arcs[entry.key] = ArcCurve(
        center: f.center,
        normal: f.normal,
        xAxis: f.xAxis,
        yAxis: f.yAxis,
        startAngle: f.startAngle,
        endAngle: f.endAngle,
      );
    }

    for (final entry in d.builder.faces.entries) {
      final f = entry.value;
      final faceLayerId = f.layerId;
      defn.faces[entry.key] = Face(
        id: entry.key,
        loops: f.loops,
        normal: f.normal,
        materialId: f.materialId,
        backMaterialId: f.backMaterialId,
        uvTransform: f.uvTransform,
        uvTransformBack: f.uvTransformBack,
        uvProjected: f.uvProjected,
        uvProjectedBack: f.uvProjectedBack,
        hidden: f.hidden,
        persistentId: edgePids != null ? f.persistentId : entry.key,
        layer: faceLayerId != null
            ? (layerIdToName[faceLayerId] ?? faceLayerId.toString())
            : '',
        attributeDictionaries: f.attributeDicts ?? const {},
        typedAttributeDictionaries: f.typedAttributeDicts ?? const [],
      );
    }

    for (final inst in d.builder.instances) {
      final layerId = inst.layerId;
      Map<String, Map<String, Object?>> instAttrDicts =
          inst.attributeDicts ?? const {};
      if (inst.attributeDicts == null && inst.children.isNotEmpty) {
        final d007 = inst.children.where((c) => c.tag == 'D007').firstOrNull;
        if (d007 != null) {
          instAttrDicts = Geometry.extractAttributeDictionaries(d007);
        }
      }
      defn.instances.add(Instance(
        id: inst.id,
        name: inst.name ?? '',
        refIdx: inst.refIdx,
        guid: inst.refGuid ?? '',
        matrix: inst.matrix,
        materialId: inst.materialId,
        hidden: inst.hidden,
        isGroup: inst.isGroup,
        layer: layerId != null ? (layerIdToName[layerId] ?? '') : '',
        properties: inst.properties ?? const {},
        attributeDictionaries: instAttrDicts,
        typedAttributeDictionaries: inst.typedAttributeDicts ?? const [],
      ));
    }

    for (final sp in d.builder.sectionPlanes) {
      defn.sectionPlanes.add(SectionPlane(
        plane: sp.plane,
        name: sp.name,
        label: sp.label,
        hidden: sp.hidden,
        layer: _resolveAnnotationLayer(sp.layer, layerIdToName),
      ));
    }
    for (final txt in d.builder.texts) {
      defn.texts.add(TextEntity(
        text: txt.text,
        hidden: txt.hidden,
        layer: _resolveAnnotationLayer(txt.layer, layerIdToName),
        point: txt.point,
        labelPoint: txt.labelPoint,
        leader: txt.leader ?? txt.labelPoint,
        screenPosition: txt.screenPosition,
        leaderType: txt.leaderType,
        arrowType: txt.arrowType,
        displayLeader: txt.displayLeader,
        materialId: txt.materialId,
      ));
    }
    for (final dim in d.builder.dimensions) {
      defn.dimensions.add(Dimension(
        text: dim.text,
        hidden: dim.hidden,
        a: dim.a,
        b: dim.b,
        offset: dim.offset,
        planeX: dim.planeX,
        normal: dim.normal,
        offsetVector: dim.offsetVector,
        layer: _resolveAnnotationLayer(dim.layer, layerIdToName),
        materialId: dim.materialId,
      ));
    }
    for (final cl in d.builder.constructionLines) {
      final parsedId = cl.layer.isNotEmpty ? int.tryParse(cl.layer) : null;
      final resolvedLayer = parsedId != null ? (layerIdToName[parsedId] ?? '') : cl.layer;
      defn.constructionLines.add(ConstructionLine(
        point: cl.point,
        direction: cl.direction,
        start: cl.start,
        end: cl.end,
        layer: resolvedLayer,
        hidden: cl.hidden,
      ));
    }
    for (final cp in d.builder.constructionPoints) {
      final parsedId = cp.layer.isNotEmpty ? int.tryParse(cp.layer) : null;
      final resolvedLayer = parsedId != null ? (layerIdToName[parsedId] ?? '') : cp.layer;
      defn.constructionPoints.add(ConstructionPoint(
        position: cp.position,
        layer: resolvedLayer,
        hidden: cp.hidden,
      ));
    }

    return defn;
  }

  static String _resolveAnnotationLayer(
      String rawLayer, Map<int, String> layerIdToName) {
    if (rawLayer.isEmpty) return '';
    final lid = int.tryParse(rawLayer);
    if (lid != null) {
      if (lid == 0) return '';
      return layerIdToName[lid] ?? rawLayer;
    }
    return rawLayer;
  }
}

List<Page> buildPagesFromRaw(RawParsed parsed) {
  return [
    for (final pg in parsed.pages)
      Page(
        name: pg.name,
        eye: pg.eye,
        target: pg.target,
        up: pg.up,
        fov: pg.fov,
        parallel: pg.parallel,
        orthoHeight: pg.orthoHeight,
        hiddenLayers: [
          for (final id in pg.hiddenLayerIds)
            if (parsed.layerIdToName[id] != null) parsed.layerIdToName[id]!
        ],
        hiddenEntityIds: List<int>.from(pg.hiddenEntityIds),
        selected: pg.selected,
        captureFlags: pg.captureFlags,
      ),
  ];
}
