import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

Uint8List _makeSolidPng(int r, int g, int b, {int width = 2, int height = 2}) {
  final crcTable = Uint32List(256);
  for (var n = 0; n < 256; n++) {
    var c = n;
    for (var k = 0; k < 8; k++) {
      c = (c & 1) != 0 ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    }
    crcTable[n] = c;
  }

  int crc32(Uint8List data) {
    var c = 0xffffffff;
    for (final byte in data) {
      c = crcTable[(c ^ byte) & 0xff] ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) & 0xffffffff;
  }

  Uint8List chunk(String tag, Uint8List payload) {
    final out = Uint8List(12 + payload.length);
    final bd = ByteData.sublistView(out);
    bd.setUint32(0, payload.length, Endian.big);
    for (var i = 0; i < 4; i++) {
      out[4 + i] = tag.codeUnitAt(i);
    }
    out.setRange(8, 8 + payload.length, payload);
    bd.setUint32(
      8 + payload.length,
      crc32(out.sublist(4, 8 + payload.length)),
      Endian.big,
    );
    return out;
  }

  final ihdr = Uint8List(13);
  final ihdrBd = ByteData.sublistView(ihdr);
  ihdrBd.setUint32(0, width, Endian.big);
  ihdrBd.setUint32(4, height, Endian.big);
  ihdr[8] = 8;
  ihdr[9] = 2;

  final raw = Uint8List((1 + width * 3) * height);
  for (var y = 0; y < height; y++) {
    final rowOff = y * (1 + width * 3);
    raw[rowOff] = 0;
    for (var x = 0; x < width; x++) {
      raw[rowOff + 1 + x * 3] = r;
      raw[rowOff + 2 + x * 3] = g;
      raw[rowOff + 3 + x * 3] = b;
    }
  }
  final idat = Uint8List.fromList(zlib.encode(raw));
  final builder = BytesBuilder(copy: false)
    ..add([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
    ..add(chunk('IHDR', ihdr))
    ..add(chunk('IDAT', idat))
    ..add(chunk('IEND', Uint8List(0)));
  return builder.toBytes();
}

(Map<String, dynamic>, Uint8List) _parseGlb(Uint8List bytes) {
  final bd = ByteData.sublistView(bytes);
  expect(ascii.decode(bytes.sublist(0, 4)), equals('glTF'));
  expect(bd.getUint32(4, Endian.little), equals(2));
  expect(bd.getUint32(8, Endian.little), equals(bytes.length));
  final jsonLen = bd.getUint32(12, Endian.little);
  final jsonMap =
      jsonDecode(utf8.decode(bytes.sublist(20, 20 + jsonLen))) as Map<String, dynamic>;
  final binOff = 20 + jsonLen;
  Uint8List binary;
  if (binOff + 8 <= bytes.length) {
    final binLen = bd.getUint32(binOff, Endian.little);
    binary = bytes.sublist(binOff + 8, binOff + 8 + binLen);
  } else {
    binary = Uint8List(0);
  }
  return (jsonMap, binary);
}

List<double> _mat4Mul(List<double> a, List<double> b) {
  final out = List<double>.filled(16, 0.0);
  for (var col = 0; col < 4; col++) {
    for (var row = 0; row < 4; row++) {
      var s = 0.0;
      for (var k = 0; k < 4; k++) {
        s += a[k * 4 + row] * b[col * 4 + k];
      }
      out[col * 4 + row] = s;
    }
  }
  return out;
}

List<double> _nodeLocalMatrix(Map<String, dynamic> node) {
  final m = node['matrix'];
  if (m is List) {
    return [for (final v in m) (v as num).toDouble()];
  }
  final out = <double>[
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    0, 0, 0, 1,
  ];
  final t = node['translation'];
  if (t is List && t.length >= 3) {
    out[12] = (t[0] as num).toDouble();
    out[13] = (t[1] as num).toDouble();
    out[14] = (t[2] as num).toDouble();
  }
  return out;
}

List<double> _readAccessor(Map<String, dynamic> gltf, Uint8List binary, int accIdx) {
  final acc = (gltf['accessors'] as List)[accIdx] as Map<String, dynamic>;
  final bv = (gltf['bufferViews'] as List)[acc['bufferView'] as int] as Map<String, dynamic>;
  final base = ((bv['byteOffset'] as int?) ?? 0) + ((acc['byteOffset'] as int?) ?? 0);
  final count = acc['count'] as int;
  final ctype = acc['componentType'] as int;
  final type = acc['type'] as String;
  final ncomp = type == 'VEC3' ? 3 : (type == 'VEC2' ? 2 : 1);
  final compSize = ctype == 5123 ? 2 : 4;
  final stride = (bv['byteStride'] as int?) ?? (compSize * ncomp);
  final bd = ByteData.sublistView(binary);
  final out = <double>[];
  for (var i = 0; i < count; i++) {
    final off = base + i * stride;
    for (var c = 0; c < ncomp; c++) {
      if (ctype == 5126) {
        out.add(bd.getFloat32(off + c * 4, Endian.little));
      } else if (ctype == 5125) {
        out.add(bd.getUint32(off + c * 4, Endian.little).toDouble());
      } else if (ctype == 5123) {
        out.add(bd.getUint16(off + c * 2, Endian.little).toDouble());
      }
    }
  }
  return out;
}

List<String> _extractWorldTriangles(Uint8List glb) {
  final (gltf, binary) = _parseGlb(glb);
  final nodes = (gltf['nodes'] as List?) ?? const [];
  final meshes = (gltf['meshes'] as List?) ?? const [];
  final scenes = (gltf['scenes'] as List?) ?? const [];
  if (scenes.isEmpty) return [];
  final sceneIdx = (gltf['scene'] as int?) ?? 0;
  final rootNodes =
      ((scenes[sceneIdx] as Map<String, dynamic>)['nodes'] as List?) ?? const [];
  final ident = <double>[
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    0, 0, 0, 1,
  ];
  final tris = <String>[];

  String fmt(double v) {
    var r = (v * 10000.0).round() / 10000.0;
    if (r == 0.0) r = 0.0;
    return r.toStringAsFixed(4);
  }

  void walk(int nodeIdx, List<double> parentM) {
    final node = nodes[nodeIdx] as Map<String, dynamic>;
    final world = _mat4Mul(parentM, _nodeLocalMatrix(node));
    final meshIdx = node['mesh'] as int?;
    if (meshIdx != null) {
      final mesh = meshes[meshIdx] as Map<String, dynamic>;
      for (final rawPrim in (mesh['primitives'] as List?) ?? const []) {
        final prim = rawPrim as Map<String, dynamic>;
        final attrs = prim['attributes'] as Map<String, dynamic>;
        final pos = _readAccessor(gltf, binary, attrs['POSITION'] as int);
        final idxAcc = prim['indices'] as int?;
        final indices = idxAcc != null
            ? [for (final v in _readAccessor(gltf, binary, idxAcc)) v.toInt()]
            : [for (var i = 0; i < pos.length ~/ 3; i++) i];
        final wpts = <String>[];
        for (var i = 0; i < pos.length; i += 3) {
          final x = pos[i], y = pos[i + 1], z = pos[i + 2];
          final wx = world[0] * x + world[4] * y + world[8] * z + world[12];
          final wy = world[1] * x + world[5] * y + world[9] * z + world[13];
          final wz = world[2] * x + world[6] * y + world[10] * z + world[14];
          wpts.add('${fmt(wx)},${fmt(wy)},${fmt(wz)}');
        }
        for (var i = 0; i + 2 < indices.length; i += 3) {
          final a = wpts[indices[i]];
          final b = wpts[indices[i + 1]];
          final c = wpts[indices[i + 2]];
          final rots = ['$a|$b|$c', '$b|$c|$a', '$c|$a|$b']..sort();
          tris.add(rots.first);
        }
      }
    }
    for (final child in (node['children'] as List?) ?? const []) {
      walk(child as int, world);
    }
  }

  for (final rn in rootNodes) {
    walk(rn as int, ident);
  }
  tris.sort();
  return tris;
}

List<String> _collectNames(InstancedNode node) {
  final names = <String>[node.name];
  for (final child in node.children) {
    names.addAll(_collectNames(child));
  }
  return names;
}

void main() {
  group('instanced GLB hidden node filtering', () {
    for (final fixture in ['instanced_hidden_vff.skp', 'instanced_hidden_classic.skp']) {
      test('matches flat GLB triangles and omits hidden meshes on $fixture', () {
        final skp = SkpFile.open('test/fixtures/$fixture');
        final flatGlb = toGlb(skp.buildScene());
        final instScene = skp.buildInstancedScene();

        final sceneNames = _collectNames(instScene.sceneHierarchy);
        expect(sceneNames, contains('HiddenComp'));
        expect(sceneNames, contains('HiddenGroup'));
        expect(sceneNames, contains('NestedHidden'));
        expect(sceneNames, contains('NestedHiddenGroup'));

        final instGlb = toInstancedGlb(instScene);
        final instAllGlb = toInstancedGlb(instScene, includeHidden: true);

        final flatTris = _extractWorldTriangles(flatGlb);
        final instTris = _extractWorldTriangles(instGlb);
        final instAllTris = _extractWorldTriangles(instAllGlb);

        expect(flatTris.length, equals(12));
        expect(instTris, equals(flatTris));
        expect(instAllTris.length, equals(28));

        final (visJson, _) = _parseGlb(instGlb);
        final (allJson, _) = _parseGlb(instAllGlb);
        expect((visJson['meshes'] as List).length, equals(2));
        expect((allJson['meshes'] as List).length, equals(4));

        final visNodes = (visJson['nodes'] as List).cast<Map<String, dynamic>>();
        final visNodeNames = [for (final n in visNodes) n['name'] as String? ?? ''];
        expect(visNodeNames, isNot(contains('HiddenComp')));
        expect(visNodeNames, isNot(contains('HiddenGroup')));
        expect(visNodeNames, isNot(contains('NestedHidden')));
        expect(visNodeNames, isNot(contains('NestedHiddenGroup')));
        for (final n in visNodes) {
          if (n.containsKey('children')) {
            expect((n['children'] as List).isNotEmpty, isTrue);
          }
        }
      });
    }

    test('omits hidden-only meshes, materials, and texture images', () {
      final b = create();
      final visMat = b.addTextureMaterialBytes(
        'VisibleTex',
        _makeSolidPng(30, 180, 60),
        filename: 'visible.png',
      );
      final hidMat = b.addTextureMaterialBytes(
        'HiddenTex',
        _makeSolidPng(220, 40, 40),
        filename: 'hidden.png',
      );
      final visDef = b.addComponentDefinition('VisBox', (def) {
        def.addFace(
          [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
          material: visMat,
          backMaterial: visMat,
        );
      });
      final hidDef = b.addComponentDefinition('HidBox', (def) {
        def.addFace(
          [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)],
          material: hidMat,
          backMaterial: hidMat,
        );
      });
      b.addInstance(visDef, name: 'VisInst');
      b.addInstance(hidDef, name: 'HidInst', translation: (30, 0, 0), hidden: true);

      final skpBytes = b.toBytes();
      final instScene = SkpFile.fromBuffer(skpBytes).buildInstancedScene();
      final glbVis = toInstancedGlb(instScene, textures: true);
      final glbAll = toInstancedGlb(instScene, textures: true, includeHidden: true);
      final glbFlat = toGlb(SkpFile.fromBuffer(skpBytes).buildScene(), textures: true);

      final (jVis, _) = _parseGlb(glbVis);
      final (jAll, _) = _parseGlb(glbAll);
      expect((jVis['meshes'] as List).length, equals(1));
      expect((jAll['meshes'] as List).length, equals(2));
      expect((jVis['materials'] as List).length, equals(1));
      expect((jAll['materials'] as List).length, equals(2));
      expect(((jVis['materials'] as List).first as Map)['name'], equals('VisibleTex'));
      expect((jVis['images'] as List).length, equals(1));
      expect((jAll['images'] as List).length, equals(2));
      expect(_extractWorldTriangles(glbVis), equals(_extractWorldTriangles(glbFlat)));
    });

    test('keeps components on switched-off tags visible like flat GLB', () {
      final b = create();
      final offTag = b.addLayer('OffTag', hidden: true);
      final tile = b.addComponentDefinition('Tile', (def) {
        def.addFace([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]);
      });
      b.addInstance(tile, name: 'OnOffTag', layer: offTag);

      final skpBytes = b.toBytes();
      final flatTris = _extractWorldTriangles(toGlb(SkpFile.fromBuffer(skpBytes).buildScene()));
      final instTris = _extractWorldTriangles(
        toInstancedGlb(SkpFile.fromBuffer(skpBytes).buildInstancedScene()),
      );
      expect(flatTris, isNotEmpty);
      expect(instTris, equals(flatTris));
    });

    test('far_loose_edges_2017.skp is byte-for-byte identical and keeps curve origins', () {
      final skp = SkpFile.open('test/fixtures/far_loose_edges_2017.skp');
      final instScene = skp.buildInstancedScene();

      final meshOriginByDef = <Object?, Point3>{
        for (final r in instScene.meshResources) r.definitionId: r.origin,
      };
      for (final c in instScene.curveResources) {
        if (meshOriginByDef.containsKey(c.definitionId)) {
          expect(c.origin, equals(meshOriginByDef[c.definitionId]));
        }
      }

      final glbDefault = toInstancedGlb(instScene);
      final glbInclude = toInstancedGlb(instScene, includeHidden: true);
      final glbFlat = toGlb(skp.buildScene());

      expect(glbDefault, equals(glbInclude));
      expect(_extractWorldTriangles(glbDefault), equals(_extractWorldTriangles(glbFlat)));
    });
  });
}
