import 'dart:collection';
import 'dart:io';
import 'dart:typed_data';

import 'curves.dart';
import 'scene.dart';

/// Filter deciding whether a baked primitive is written.
/// `meshMetadata` is `scene.meshIndex[primitive.geomName]`.
typedef PrimitiveFilter = bool Function(
  GlbPrimitive primitive,
  MeshMetadata? meshMetadata,
);

/// A COLLADA 1.4.1 document and the companion texture files it references.
class DaeDocument {
  /// The COLLADA 1.4.1 XML document text (UTF-8 when written).
  final String xml;

  /// Relative path (as referenced from the document) -> raw image bytes.
  final Map<String, Uint8List> textures;

  /// Total number of triangles written.
  final int triangleCount;

  /// `((minX, minY, minZ), (maxX, maxY, maxZ))` in Z-up metres, or `null` when empty.
  final ((double, double, double), (double, double, double))? bounds;

  const DaeDocument({
    required this.xml,
    required this.textures,
    required this.triangleCount,
    this.bounds,
  });
}

const Map<String, String> _extensions = <String, String>{
  'image/png': 'png',
  'image/jpeg': 'jpg',
};

const String _fixedTimestamp = '1970-01-01T00:00:00Z';

const List<(int, int)> _ncNameStartRanges = <(int, int)>[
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
];

const List<(int, int)> _ncNameContExtraRanges = <(int, int)>[
  (0x2D, 0x2E),
  (0x30, 0x39),
  (0xB7, 0xB7),
  (0x30FC, 0x30FE),
];

final ByteData _f32Bd = ByteData(4);

double _f32(double v) {
  _f32Bd.setFloat32(0, v, Endian.little);
  return _f32Bd.getFloat32(0, Endian.little);
}

bool _inRanges(int cp, List<(int, int)> ranges) {
  for (final (lo, hi) in ranges) {
    if (cp >= lo && cp <= hi) return true;
  }
  return false;
}

String _stripInvalidXml(String input) {
  final codes = <int>[];
  for (final cp in input.runes) {
    if (cp <= 0x1F && cp != 0x09 && cp != 0x0A && cp != 0x0D) continue;
    codes.add(cp);
  }
  return String.fromCharCodes(codes);
}

/// Escapes element text for XML 1.0, stripping forbidden C0 control characters.
String daeXmlText(Object? value) {
  final text = _stripInvalidXml(value?.toString() ?? '');
  return text
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;');
}

/// Escapes an attribute value for XML 1.0, stripping forbidden C0 control characters.
String daeXmlAttr(Object? value) {
  return daeXmlText(value)
      .replaceAll('"', '&quot;')
      .replaceAll('\n', '&#10;')
      .replaceAll('\r', '&#13;')
      .replaceAll('\t', '&#9;');
}

/// Sanitizes a COLLADA `name` attribute to a valid XML Schema 1.0 `xs:NCName`.
String daeNcName(Object? value, [String fallback = '_']) {
  final text = _stripInvalidXml(value?.toString() ?? '');
  if (text.isEmpty) return fallback;
  final cps = <int>[];
  for (final cp in text.runes) {
    final valid = _inRanges(cp, _ncNameStartRanges) ||
        _inRanges(cp, _ncNameContExtraRanges);
    cps.add(valid ? cp : 0x5F);
  }
  if (!_inRanges(cps.first, _ncNameStartRanges)) {
    cps.insert(0, 0x5F);
  }
  return String.fromCharCodes(cps);
}

String _fmtFloat(double v) {
  if (v == 0.0) return '0';
  final r = round6(v);
  if (r == 0.0) return '0';
  var s = r.toStringAsFixed(6);
  var end = s.length;
  while (end > 0 && s.codeUnitAt(end - 1) == 0x30) {
    end--;
  }
  if (end > 0 && s.codeUnitAt(end - 1) == 0x2E) {
    end--;
  }
  s = s.substring(0, end);
  return (s.isEmpty || s == '-0') ? '0' : s;
}

String _floats(List<double> values) {
  final sb = StringBuffer();
  for (var i = 0; i < values.length; i++) {
    if (i > 0) sb.write(' ');
    sb.write(_fmtFloat(values[i]));
  }
  return sb.toString();
}

String _effectXml(String mid, Map<String, dynamic> mat, String? imageId) {
  var r = 0.8, g = 0.8, b = 0.8, a = 1.0;
  final pbr = mat['pbrMetallicRoughness'];
  if (pbr is Map) {
    final factor = pbr['baseColorFactor'];
    if (factor is List && factor.isNotEmpty) {
      if (factor.isNotEmpty && factor[0] is num)
        r = (factor[0] as num).toDouble();
      if (factor.length >= 2 && factor[1] is num)
        g = (factor[1] as num).toDouble();
      if (factor.length >= 3 && factor[2] is num)
        b = (factor[2] as num).toDouble();
      if (factor.length >= 4 && factor[3] is num)
        a = (factor[3] as num).toDouble();
    }
  }

  var params = '';
  String diffuse;
  if (imageId != null) {
    params = '<newparam sid="$imageId-surface"><surface type="2D">'
        '<init_from>$imageId</init_from></surface></newparam>'
        '<newparam sid="$imageId-sampler"><sampler2D>'
        '<source>$imageId-surface</source></sampler2D></newparam>';
    diffuse = '<texture texture="$imageId-sampler" texcoord="UVSET0"/>';
  } else {
    diffuse = '<color>${_floats(<double>[r, g, b])} 1</color>';
  }

  final transparent = a < 0.999
      ? '<transparent opaque="A_ONE"><color>1 1 1 ${_fmtFloat(a)}</color></transparent>'
          '<transparency><float>1</float></transparency>'
      : '';

  final doubleSided = mat['doubleSided'] == true
      ? '<extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided></technique></extra>'
      : '';

  return '<effect id="$mid-fx"><profile_COMMON>$params<technique sid="COMMON"><lambert>'
      '<diffuse>$diffuse</diffuse>$transparent</lambert></technique>'
      '</profile_COMMON>$doubleSided</effect>';
}

class _MaterialGroup {
  final List<double> pos = <double>[];
  final List<double> nor = <double>[];
  final List<double> uv = <double>[];
  final List<int> idx = <int>[];
}

/// Builds a COLLADA 1.4.1 document for a baked [Scene]: one `<geometry>` per
/// material, Z-up, in metres, with per-vertex normals and texture coordinates.
DaeDocument toDae(
  Scene scene, {
  String textureDir = 'textures',
  PrimitiveFilter? include,
  String name = 'SketchUp model',
}) {
  final groups = SplayTreeMap<int, _MaterialGroup>();
  for (final prim in scene.glbPrimitives) {
    if (include != null && !include(prim, scene.meshIndex[prim.geomName])) {
      continue;
    }
    final count = prim.positions.length ~/ 3;
    if (prim.indices.isEmpty || count == 0) continue;
    final group = groups.putIfAbsent(prim.materialIndex, _MaterialGroup.new);
    final base = group.pos.length ~/ 3;
    final pos = prim.positions;
    final nor = prim.normals;
    final uv = prim.uvs;
    final hasNor = nor.length == pos.length;
    final hasUv = uv.length == 2 * count;

    final (ox, oy, oz) = prim.origin;
    for (var i = 0; i < count; i++) {
      final x = _f32(pos[3 * i]) + ox;
      final y = _f32(pos[3 * i + 1]) + oy;
      final z = _f32(pos[3 * i + 2]) + oz;
      group.pos
        ..add(x)
        ..add(-z)
        ..add(y);

      if (hasNor) {
        final nx = _f32(nor[3 * i]);
        final ny = _f32(nor[3 * i + 1]);
        final nz = _f32(nor[3 * i + 2]);
        group.nor
          ..add(nx)
          ..add(-nz)
          ..add(ny);
      } else {
        group.nor
          ..add(0.0)
          ..add(0.0)
          ..add(1.0);
      }

      if (hasUv) {
        group.uv
          ..add(_f32(uv[2 * i]))
          ..add(_f32(uv[2 * i + 1]));
      } else {
        group.uv
          ..add(0.0)
          ..add(0.0);
      }
    }

    for (var i = 0; i < prim.indices.length; i++) {
      group.idx.add(base + prim.indices[i]);
    }
  }

  final stripped = textureDir.replaceAll(RegExp(r'^/+|/+$'), '');
  final prefix = stripped.isNotEmpty ? '$stripped/' : '';
  final images = SplayTreeMap<int, String>();
  final textures = <String, Uint8List>{};
  final effects = <String>[];
  final materials = <String>[];
  final geometries = <String>[];
  final nodes = <String>[];
  var triangles = 0;
  var loX = double.infinity, loY = double.infinity, loZ = double.infinity;
  var hiX = double.negativeInfinity,
      hiY = double.negativeInfinity,
      hiZ = double.negativeInfinity;

  for (final entry in groups.entries) {
    final mi = entry.key;
    final group = entry.value;
    final mat = (mi >= 0 && mi < scene.gltfMaterials.length)
        ? scene.gltfMaterials[mi]
        : const <String, dynamic>{};
    final mid = 'material$mi';
    final rawName = mat['name'];
    final label = daeNcName(
      (rawName is String && rawName.isNotEmpty) ? rawName : mid,
      mid,
    );

    String? imageId;
    final pbr = mat['pbrMetallicRoughness'];
    final tex = pbr is Map ? pbr['baseColorTexture'] : null;
    final tiObj = tex is Map ? tex['index'] : null;
    if (tiObj is int && tiObj >= 0 && tiObj < scene.textures.length) {
      final texture = scene.textures[tiObj];
      final slash = texture.mimeType.lastIndexOf('/');
      final fallbackExt =
          slash >= 0 ? texture.mimeType.substring(slash + 1) : texture.mimeType;
      final ext = _extensions[texture.mimeType] ?? fallbackExt;
      imageId = 'image$tiObj';
      if (!images.containsKey(tiObj)) {
        final relPath = '${prefix}texture$tiObj.$ext';
        textures[relPath] = texture.data is Uint8List
            ? texture.data as Uint8List
            : Uint8List.fromList(texture.data);
        images[tiObj] =
            '<image id="$imageId"><init_from>${daeXmlText(relPath)}</init_from></image>';
      }
    }

    effects.add(_effectXml(mid, mat, imageId));
    materials.add(
      '<material id="$mid" name="$label"><instance_effect url="#$mid-fx"/></material>',
    );

    for (var i = 0; i < group.pos.length; i += 3) {
      final px = group.pos[i];
      final py = group.pos[i + 1];
      final pz = group.pos[i + 2];
      if (px < loX) loX = px;
      if (px > hiX) hiX = px;
      if (py < loY) loY = py;
      if (py > hiY) hiY = py;
      if (pz < loZ) loZ = pz;
      if (pz > hiZ) hiZ = pz;
    }

    final nVert = group.pos.length ~/ 3;
    final nTri = group.idx.length ~/ 3;
    triangles += nTri;
    final gid = 'geometry$mi';
    const xyz =
        '<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>';
    var uvSource = '';
    var uvInput = '';
    if (imageId != null) {
      uvSource =
          '<source id="$gid-uv"><float_array id="$gid-uv-array" count="${group.uv.length}">'
          '${_floats(group.uv)}</float_array><technique_common>'
          '<accessor source="#$gid-uv-array" count="$nVert" stride="2">'
          '<param name="S" type="float"/><param name="T" type="float"/>'
          '</accessor></technique_common></source>';
      uvInput =
          '<input semantic="TEXCOORD" source="#$gid-uv" offset="0" set="0"/>';
    }

    geometries.add(
      '<geometry id="$gid" name="$label"><mesh>'
      '<source id="$gid-position"><float_array id="$gid-position-array" count="${group.pos.length}">'
      '${_floats(group.pos)}</float_array><technique_common>'
      '<accessor source="#$gid-position-array" count="$nVert" stride="3">$xyz'
      '</accessor></technique_common></source>'
      '<source id="$gid-normal"><float_array id="$gid-normal-array" count="${group.nor.length}">'
      '${_floats(group.nor)}</float_array><technique_common>'
      '<accessor source="#$gid-normal-array" count="$nVert" stride="3">$xyz'
      '</accessor></technique_common></source>'
      '$uvSource'
      '<vertices id="$gid-vertices"><input semantic="POSITION" source="#$gid-position"/></vertices>'
      '<triangles material="$mid" count="$nTri">'
      '<input semantic="VERTEX" source="#$gid-vertices" offset="0"/>'
      '<input semantic="NORMAL" source="#$gid-normal" offset="0"/>$uvInput'
      '<p>${group.idx.join(' ')}</p></triangles></mesh></geometry>',
    );

    final bindUv = imageId != null
        ? '<bind_vertex_input semantic="UVSET0" input_semantic="TEXCOORD" input_set="0"/>'
        : '';
    nodes.add(
      '<node id="node$mi" name="$label"><instance_geometry url="#$gid">'
      '<bind_material><technique_common>'
      '<instance_material symbol="$mid" target="#$mid">$bindUv</instance_material>'
      '</technique_common></bind_material></instance_geometry></node>',
    );
  }

  final imagesXml = images.isNotEmpty
      ? '<library_images>${images.values.join()}</library_images>'
      : '';
  final sceneBody = nodes.isNotEmpty
      ? '<library_effects>${effects.join()}</library_effects>'
          '<library_materials>${materials.join()}</library_materials>'
          '<library_geometries>${geometries.join()}</library_geometries>'
          '<library_visual_scenes><visual_scene id="scene" name="${daeNcName(name)}">'
          '${nodes.join()}</visual_scene></library_visual_scenes>'
          '<scene><instance_visual_scene url="#scene"/></scene>'
      : '';

  final xml = '<?xml version="1.0" encoding="utf-8"?>\n'
      '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">'
      '<asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor>'
      '<created>$_fixedTimestamp</created><modified>$_fixedTimestamp</modified>'
      '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>'
      '$imagesXml$sceneBody</COLLADA>\n';

  final bounds = triangles > 0 ? ((loX, loY, loZ), (hiX, hiY, hiZ)) : null;
  return DaeDocument(
    xml: xml,
    textures: textures,
    triangleCount: triangles,
    bounds: bounds,
  );
}

String _stemOfPath(String filePath) {
  final base = filePath.replaceAll(RegExp(r'^.*[/\\]'), '');
  final dot = base.lastIndexOf('.');
  final stem = dot > 0 ? base.substring(0, dot) : base;
  return stem.isNotEmpty ? stem : 'model';
}

/// Writes a baked [Scene] to a COLLADA `.dae` file and its companion textures.
DaeDocument exportDae(
  Scene scene,
  String outputPath, {
  String textureDir = 'textures',
  PrimitiveFilter? include,
}) {
  final doc = toDae(
    scene,
    textureDir: textureDir,
    include: include,
    name: _stemOfPath(outputPath),
  );
  final outFile = File(outputPath);
  outFile.parent.createSync(recursive: true);
  outFile.writeAsStringSync(doc.xml);
  final parentDir = outFile.parent.path;
  for (final entry in doc.textures.entries) {
    final target = File('$parentDir/${entry.key}');
    target.parent.createSync(recursive: true);
    target.writeAsBytesSync(entry.value);
  }
  return doc;
}
