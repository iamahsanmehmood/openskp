import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const double _inchesPerMetre = 1.0 / 0.0254;
const double _boxWIn = 10.0; // 254 mm
const double _boxDIn = 20.0; // 508 mm
const double _boxHIn = 10.0; // 254 mm
const double _farM = 3000000.0; // 3,000 km

void _addBoxFaces(
  void Function(List<Point3> pts) addFace,
  double x0,
  double y0,
  double z0,
  double dx,
  double dy,
  double dz,
) {
  final x1 = x0 + dx, y1 = y0 + dy, z1 = z0 + dz;
  addFace([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)]);
  addFace([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]);
  addFace([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]);
  addFace([(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)]);
  addFace([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]);
  addFace([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]);
}

Uint8List _makeBoxSkp(double offsetXMetres, {bool asComponent = true}) {
  final b = create();
  final offIn = offsetXMetres * _inchesPerMetre;
  if (asComponent) {
    final def = b.addComponentDefinition('Box', (d) {
      _addBoxFaces(d.addFace, 0, 0, 0, _boxWIn, _boxDIn, _boxHIn);
    });
    b.addInstance(def, name: 'Box1', translation: (offIn, 0, 0));
  } else {
    _addBoxFaces(b.addFace, offIn, 0, 0, _boxWIn, _boxDIn, _boxHIn);
  }
  return b.toBytes();
}

(Map<String, dynamic>, ByteData) _parseGlb(Uint8List glb) {
  final view = ByteData.sublistView(glb);
  expect(view.getUint32(0, Endian.little), equals(0x46546C67));
  final jsonLen = view.getUint32(12, Endian.little);
  final jsonMap = jsonDecode(utf8.decode(glb.sublist(20, 20 + jsonLen))) as Map<String, dynamic>;
  final binStart = 20 + jsonLen;
  final binLen = view.getUint32(binStart, Endian.little);
  final bin = ByteData.sublistView(glb, binStart + 8, binStart + 8 + binLen);
  return (jsonMap, bin);
}

List<double> _mul4(List<double> a, List<double> b) {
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

(double, double, double) _transformPt(List<double> m, double x, double y, double z) => (
      m[0] * x + m[4] * y + m[8] * z + m[12],
      m[1] * x + m[5] * y + m[9] * z + m[13],
      m[2] * x + m[6] * y + m[10] * z + m[14],
    );

List<double> _nodeMatrix(Map<String, dynamic> node) {
  final mat = node['matrix'] as List?;
  if (mat != null) {
    return [for (final v in mat) (v as num).toDouble()];
  }
  final m = <double>[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  final tr = node['translation'] as List?;
  if (tr != null) {
    m[12] = (tr[0] as num).toDouble();
    m[13] = (tr[1] as num).toDouble();
    m[14] = (tr[2] as num).toDouble();
  }
  return m;
}

(List<double>, List<double>) _worldBoundsOfGlb(Uint8List glb) {
  final (jsonMap, bin) = _parseGlb(glb);
  final nodes = jsonMap['nodes'] as List;
  final meshes = jsonMap['meshes'] as List;
  final accessors = jsonMap['accessors'] as List;
  final bufferViews = jsonMap['bufferViews'] as List;
  final sceneNodes = (jsonMap['scenes'] as List)[0]['nodes'] as List;

  final lo = [double.infinity, double.infinity, double.infinity];
  final hi = [double.negativeInfinity, double.negativeInfinity, double.negativeInfinity];

  void walk(int nodeIdx, List<double> parent) {
    final node = nodes[nodeIdx] as Map<String, dynamic>;
    final world = _mul4(parent, _nodeMatrix(node));
    final meshIdx = node['mesh'] as int?;
    if (meshIdx != null) {
      final mesh = meshes[meshIdx] as Map<String, dynamic>;
      for (final prim in (mesh['primitives'] as List)) {
        final posIdx = (prim['attributes'] as Map)['POSITION'] as int;
        final acc = accessors[posIdx] as Map<String, dynamic>;
        final bv = bufferViews[acc['bufferView'] as int] as Map<String, dynamic>;
        final offset = ((bv['byteOffset'] as int?) ?? 0) + ((acc['byteOffset'] as int?) ?? 0);
        final count = acc['count'] as int;
        for (var i = 0; i < count; i++) {
          final x = bin.getFloat32(offset + i * 12, Endian.little);
          final y = bin.getFloat32(offset + i * 12 + 4, Endian.little);
          final z = bin.getFloat32(offset + i * 12 + 8, Endian.little);
          final (wx, wy, wz) = _transformPt(world, x, y, z);
          if (wx < lo[0]) lo[0] = wx;
          if (wx > hi[0]) hi[0] = wx;
          if (wy < lo[1]) lo[1] = wy;
          if (wy > hi[1]) hi[1] = wy;
          if (wz < lo[2]) lo[2] = wz;
          if (wz > hi[2]) hi[2] = wz;
        }
      }
    }
    final children = node['children'] as List?;
    if (children != null) {
      for (final ch in children) {
        walk(ch as int, world);
      }
    }
  }

  final identity = <double>[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  for (final n in sceneNodes) {
    walk(n as int, identity);
  }
  return (lo, hi);
}

Map<String, (List<double>, List<double>)> _instancedWorldBoundsByNodeName(InstancedScene scene) {
  final resById = {for (final r in scene.meshResources) r.id: r};
  final out = <String, (List<double>, List<double>)>{};

  void walk(InstancedNode node, List<double> parent) {
    final world = _mul4(parent, node.matrix);
    final res = node.meshResourceId != null ? resById[node.meshResourceId] : null;
    if (res != null) {
      final lo = [double.infinity, double.infinity, double.infinity];
      final hi = [double.negativeInfinity, double.negativeInfinity, double.negativeInfinity];
      for (final p in res.primitives) {
        for (var i = 0; i < p.positions.length; i += 3) {
          final (wx, wy, wz) = _transformPt(world, p.positions[i], p.positions[i + 1], p.positions[i + 2]);
          if (wx < lo[0]) lo[0] = wx;
          if (wx > hi[0]) hi[0] = wx;
          if (wy < lo[1]) lo[1] = wy;
          if (wy > hi[1]) hi[1] = wy;
          if (wz < lo[2]) lo[2] = wz;
          if (wz > hi[2]) hi[2] = wz;
        }
      }
      out[node.name] = (lo, hi);
    }
    for (final ch in node.children) {
      walk(ch, world);
    }
  }

  walk(scene.sceneHierarchy, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  return out;
}

Map<String, (List<double>, List<double>)> _glbBoundsByNodeName(Uint8List glb) {
  final (jsonMap, bin) = _parseGlb(glb);
  final nodes = jsonMap['nodes'] as List;
  final meshes = jsonMap['meshes'] as List;
  final accessors = jsonMap['accessors'] as List;
  final bufferViews = jsonMap['bufferViews'] as List;
  final sceneNodes = (jsonMap['scenes'] as List)[0]['nodes'] as List;
  final out = <String, (List<double>, List<double>)>{};

  void walk(int nodeIdx, List<double> parent) {
    final node = nodes[nodeIdx] as Map<String, dynamic>;
    final world = _mul4(parent, _nodeMatrix(node));
    final meshIdx = node['mesh'] as int?;
    if (meshIdx != null) {
      final mesh = meshes[meshIdx] as Map<String, dynamic>;
      final lo = [double.infinity, double.infinity, double.infinity];
      final hi = [double.negativeInfinity, double.negativeInfinity, double.negativeInfinity];
      for (final prim in (mesh['primitives'] as List)) {
        final posIdx = (prim['attributes'] as Map)['POSITION'] as int;
        final acc = accessors[posIdx] as Map<String, dynamic>;
        final bv = bufferViews[acc['bufferView'] as int] as Map<String, dynamic>;
        final offset = ((bv['byteOffset'] as int?) ?? 0) + ((acc['byteOffset'] as int?) ?? 0);
        final count = acc['count'] as int;
        for (var i = 0; i < count; i++) {
          final x = bin.getFloat32(offset + i * 12, Endian.little);
          final y = bin.getFloat32(offset + i * 12 + 4, Endian.little);
          final z = bin.getFloat32(offset + i * 12 + 8, Endian.little);
          final (wx, wy, wz) = _transformPt(world, x, y, z);
          if (wx < lo[0]) lo[0] = wx;
          if (wx > hi[0]) hi[0] = wx;
          if (wy < lo[1]) lo[1] = wy;
          if (wy > hi[1]) hi[1] = wy;
          if (wz < lo[2]) lo[2] = wz;
          if (wz > hi[2]) hi[2] = wz;
        }
      }
      out[(node['name'] as String?) ?? ''] = (lo, hi);
    }
    final children = node['children'] as List?;
    if (children != null) {
      for (final ch in children) {
        walk(ch as int, world);
      }
    }
  }

  final identity = <double>[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  for (final n in sceneNodes) {
    walk(n as int, identity);
  }
  return out;
}

void main() {
  group('per-mesh origin (#834, #897, #903, #904)', () {
    test('near-origin box keeps zero origin and untranslated GLB node', () {
      final scene = SkpFile.fromBuffer(_makeBoxSkp(0.0)).buildScene();
      expect(scene.surfacePrimitives, isNotEmpty);
      for (final prim in scene.glbPrimitives) {
        expect(prim.origin, equals((0.0, 0.0, 0.0)));
        expect(scene.meshIndex[prim.geomName]!.origin, equals((0.0, 0.0, 0.0)));
      }
      final glb = toGlb(scene);
      final (jsonMap, _) = _parseGlb(glb);
      final nodes = jsonMap['nodes'] as List;
      expect(nodes.length, equals(1));
      expect((nodes[0] as Map).containsKey('translation'), isFalse);
    });

    test('far baked box at 3,000 km keeps millimetre precision in scene and GLB', () {
      final scene = SkpFile.fromBuffer(_makeBoxSkp(_farM)).buildScene();
      expect(scene.surfacePrimitives, isNotEmpty);

      var minX = double.infinity, maxX = double.negativeInfinity;
      var minY = double.infinity, maxY = double.negativeInfinity;
      var minZ = double.infinity, maxZ = double.negativeInfinity;
      for (final prim in scene.surfacePrimitives) {
        expect(prim.origin, equals((_farM, 0.0, 0.0)));
        expect(scene.meshIndex[prim.geomName]!.origin, equals(prim.origin));
        final wp = worldPositions(prim);
        for (var i = 0; i < wp.length; i += 3) {
          if (wp[i] < minX) minX = wp[i];
          if (wp[i] > maxX) maxX = wp[i];
          if (wp[i + 1] < minY) minY = wp[i + 1];
          if (wp[i + 1] > maxY) maxY = wp[i + 1];
          if (wp[i + 2] < minZ) minZ = wp[i + 2];
          if (wp[i + 2] > maxZ) maxZ = wp[i + 2];
        }
      }
      expect(minX, closeTo(_farM, 1e-5));
      expect(maxX - minX, closeTo(0.254, 1e-5));
      expect(maxY - minY, closeTo(0.254, 1e-5));
      expect(maxZ - minZ, closeTo(0.508, 1e-5));

      final glb = toGlb(scene);
      final (jsonMap, _) = _parseGlb(glb);
      final tr = ((jsonMap['nodes'] as List)[0] as Map)['translation'] as List;
      expect((tr[0] as num).toDouble(), closeTo(_farM, 1e-6));
      expect((tr[1] as num).toDouble(), closeTo(0.0, 1e-6));
      expect((tr[2] as num).toDouble(), closeTo(0.0, 1e-6));

      final (gMin, gMax) = _worldBoundsOfGlb(glb);
      expect(gMin[0], closeTo(_farM, 1e-5));
      expect(gMax[0] - gMin[0], closeTo(0.254, 1e-5));
      expect(gMax[1] - gMin[1], closeTo(0.254, 1e-5));
      expect(gMax[2] - gMin[2], closeTo(0.508, 1e-5));
    });

    test('OBJ, STL, PLY, DAE, DXF, IFC add per-mesh origin back at 3,000 km', () {
      final scene = SkpFile.fromBuffer(_makeBoxSkp(_farM)).buildScene();

      void expectSpan(Iterable<double> xs) {
        final list = xs.toList();
        expect(list, isNotEmpty);
        final lo = list.reduce((a, b) => a < b ? a : b);
        final hi = list.reduce((a, b) => a > b ? a : b);
        expect(lo, closeTo(_farM, 1e-4));
        expect(hi - lo, closeTo(0.254, 1e-4));
      }

      // OBJ
      final obj = toObj(scene);
      expectSpan(obj
          .split('\n')
          .where((l) => l.startsWith('v '))
          .map((l) => double.parse(l.split(RegExp(r'\s+'))[1])));

      // ASCII STL
      final stl = toStlAscii(scene, scale: 1.0);
      expectSpan(stl
          .split('\n')
          .map((l) => l.trim())
          .where((l) => l.startsWith('vertex '))
          .map((l) => double.parse(l.split(RegExp(r'\s+'))[1])));

      // ASCII PLY
      final plyLines = toPlyAscii(scene).split('\n');
      final endHdr = plyLines.indexOf('end_header');
      final plyXs = <double>[];
      for (var i = endHdr + 1; i < plyLines.length; i++) {
        final parts = plyLines[i].trim().split(RegExp(r'\s+'));
        if (parts.length == 12) plyXs.add(double.parse(parts[0]));
      }
      expectSpan(plyXs);

      // DAE
      final dae = toDae(scene).xml;
      final daeMatch = RegExp(r'<float_array[^>]*-position-array[^>]*>([^<]+)</float_array>').firstMatch(dae);
      expect(daeMatch, isNotNull);
      final daeNums = daeMatch!.group(1)!.trim().split(RegExp(r'\s+')).map(double.parse).toList();
      expectSpan([for (var i = 0; i < daeNums.length; i += 3) daeNums[i]]);

      // DXF (metres)
      final dxfLines = toDxf(scene, scale: 1.0).split('\n').map((l) => l.trim()).toList();
      final entStart = dxfLines.indexOf('ENTITIES');
      expect(entStart, greaterThanOrEqualTo(0));
      final dxfXs = <double>[];
      for (var i = entStart; i < dxfLines.length - 1; i++) {
        if (dxfLines[i] == '10') {
          final v = double.tryParse(dxfLines[i + 1]);
          if (v != null && v.abs() > 1000.0) dxfXs.add(v);
        }
      }
      expectSpan(dxfXs);

      // IFC4
      final ifc = toIfc(scene, scale: 1.0);
      final ifcMatch = RegExp(r'IFCCARTESIANPOINTLIST3D\(\((.+)\)\);').firstMatch(ifc);
      expect(ifcMatch, isNotNull);
      final ifcXs = RegExp(r'\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\)')
          .allMatches(ifcMatch!.group(1)!)
          .map((m) => double.parse(m.group(1)!));
      expectSpan(ifcXs);
    });

    test('instanced scene far definition keeps millimetre dimensions and accurate bounds', () {
      final b = create();
      final offIn = _farM * _inchesPerMetre;
      final def = b.addComponentDefinition('FarBox', (d) {
        _addBoxFaces(d.addFace, offIn, 0, 0, _boxWIn, _boxDIn, _boxHIn);
      });
      b.addInstance(def, name: 'FarBox1');

      final inst = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
      expect(inst.meshResources.length, equals(1));
      expect(inst.meshResources[0].origin, equals((_farM, 0.0, 0.0)));
      expect(inst.sceneHierarchy.children[0].meshOrigin, equals((_farM, 0.0, 0.0)));
      expect(inst.bounds, isNotNull);
      expect(inst.bounds!.min.$1, closeTo(_farM, 1e-4));
      expect(inst.bounds!.size.$1, closeTo(0.254, 1e-4));
      expect(inst.bounds!.size.$2, closeTo(0.254, 1e-4));
      expect(inst.bounds!.size.$3, closeTo(0.508, 1e-4));
    });

    test('#903 nested component under far definition stays in place in instanced scene and GLB', () {
      final b = create();
      const boxIn = 1.0 * _inchesPerMetre;
      final inner = b.addComponentDefinition('Inner', (d) {
        _addBoxFaces(d.addFace, 0, 0, 0, boxIn, boxIn, boxIn);
      });
      final outer = b.addComponentDefinition('Outer', (d) {
        _addBoxFaces(d.addFace, 1000.0 * _inchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
        d.addInstance(inner, name: 'InnerInst', translation: (5.0 * _inchesPerMetre, 0, 0));
      });
      b.addInstance(outer, name: 'OuterInst');

      final inst = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
      final byName = _instancedWorldBoundsByNodeName(inst);
      expect(byName['OuterInst']!.$1[0], closeTo(1000.0, 1e-4));
      expect(byName['OuterInst']!.$2[0], closeTo(1001.0, 1e-4));
      expect(byName['InnerInst']!.$1[0], closeTo(5.0, 1e-4));
      expect(byName['InnerInst']!.$2[0], closeTo(6.0, 1e-4));
      expect(inst.bounds!.min.$1, closeTo(5.0, 1e-4));
      expect(inst.bounds!.max.$1, closeTo(1001.0, 1e-4));

      final glbByName = _glbBoundsByNodeName(toInstancedGlb(inst));
      expect(glbByName['OuterInst']!.$1[0], closeTo(1000.0, 1e-4));
      expect(glbByName['InnerInst']!.$1[0], closeTo(5.0, 1e-4));
      expect(glbByName['InnerInst']!.$2[0], closeTo(6.0, 1e-4));
    });

    test('root far loose geometry does not shift root child instances', () {
      final b = create();
      const boxIn = 1.0 * _inchesPerMetre;
      final childDef = b.addComponentDefinition('NearChild', (d) {
        _addBoxFaces(d.addFace, 0, 0, 0, boxIn, boxIn, boxIn);
      });
      _addBoxFaces(b.addFace, 1000.0 * _inchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
      b.addInstance(childDef, name: 'NearChildInst', translation: (5.0 * _inchesPerMetre, 0, 0));

      final inst = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
      expect(inst.sceneHierarchy.meshOrigin, equals((1000.0, 0.0, 0.0)));
      final byName = _instancedWorldBoundsByNodeName(inst);
      expect(byName['ROOT']!.$1[0], closeTo(1000.0, 1e-4));
      expect(byName['NearChildInst']!.$1[0], closeTo(5.0, 1e-4));
      expect(byName['NearChildInst']!.$2[0], closeTo(6.0, 1e-4));

      final glbByName = _glbBoundsByNodeName(toInstancedGlb(inst));
      expect(glbByName['ROOT']!.$1[0], closeTo(1000.0, 1e-4));
      expect(glbByName['NearChildInst']!.$1[0], closeTo(5.0, 1e-4));
    });

    test('two-level nested far definitions stay in place', () {
      final b = create();
      const boxIn = 1.0 * _inchesPerMetre;
      final inner = b.addComponentDefinition('InnerFar', (d) {
        _addBoxFaces(d.addFace, 200.0 * _inchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
      });
      final outer = b.addComponentDefinition('OuterFar', (d) {
        _addBoxFaces(d.addFace, 1000.0 * _inchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
        d.addInstance(inner, name: 'InnerFarInst', translation: (5.0 * _inchesPerMetre, 0, 0));
      });
      b.addInstance(outer, name: 'OuterFarInst', translation: (10.0 * _inchesPerMetre, 0, 0));

      final inst = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
      final byName = _instancedWorldBoundsByNodeName(inst);
      expect(byName['OuterFarInst']!.$1[0], closeTo(1010.0, 1e-4));
      expect(byName['InnerFarInst']!.$1[0], closeTo(215.0, 1e-4));
      expect(byName['InnerFarInst']!.$2[0], closeTo(216.0, 1e-4));
    });

    test('rotated and scaled far definition matches baked bounds', () {
      final b = create();
      const boxIn = 1.0 * _inchesPerMetre;
      final inner = b.addComponentDefinition('Inner', (d) {
        _addBoxFaces(d.addFace, 0, 0, 0, boxIn, boxIn, boxIn);
      });
      final outer = b.addComponentDefinition('Outer', (d) {
        _addBoxFaces(d.addFace, 1000.0 * _inchesPerMetre, 0, 0, boxIn, boxIn, boxIn);
        d.addInstance(inner, name: 'InnerInst', translation: (5.0 * _inchesPerMetre, 0, 0));
      });
      const m3x3 = (0.0, -2.0, 0.0, 2.0, 0.0, 0.0, 0.0, 0.0, 2.0);
      b.addInstance(outer, name: 'OuterInst', translation: (10.0 * _inchesPerMetre, 0, 0), matrix3x3: m3x3);
      final bytes = b.toBytes();

      final baked = SkpFile.fromBuffer(bytes).buildScene();
      final inst = SkpFile.fromBuffer(bytes).buildInstancedScene();

      final bMin = [double.infinity, double.infinity, double.infinity];
      final bMax = [double.negativeInfinity, double.negativeInfinity, double.negativeInfinity];
      for (final p in baked.surfacePrimitives) {
        final wp = worldPositions(p);
        for (var i = 0; i < wp.length; i += 3) {
          if (wp[i] < bMin[0]) bMin[0] = wp[i];
          if (wp[i] > bMax[0]) bMax[0] = wp[i];
          if (wp[i + 1] < bMin[1]) bMin[1] = wp[i + 1];
          if (wp[i + 1] > bMax[1]) bMax[1] = wp[i + 1];
          if (wp[i + 2] < bMin[2]) bMin[2] = wp[i + 2];
          if (wp[i + 2] > bMax[2]) bMax[2] = wp[i + 2];
        }
      }

      expect(inst.bounds!.min.$1, closeTo(bMin[0], 1e-3));
      expect(inst.bounds!.min.$2, closeTo(bMin[1], 1e-3));
      expect(inst.bounds!.min.$3, closeTo(bMin[2], 1e-3));
      expect(inst.bounds!.max.$1, closeTo(bMax[0], 1e-3));
      expect(inst.bounds!.max.$2, closeTo(bMax[1], 1e-3));
      expect(inst.bounds!.max.$3, closeTo(bMax[2], 1e-3));
    });

    test('loose edges of far definitions are where the baked scene puts them', () {
      // The same face, polyline and arc 1 km from the origin of a turned
      // component and 2 km out in the model itself, plus a component with
      // loose edges only.
      final bytes =
          File('${Directory.current.path}/test/fixtures/far_loose_edges_2017.skp').readAsBytesSync();
      final baked = SkpFile.fromBuffer(bytes).buildScene();
      final scene = SkpFile.fromBuffer(bytes).buildInstancedScene();
      final resources = {for (final r in scene.curveResources) r.id: r};

      final runs = <List<(double, double, double)>>[];
      final arcs = <List<(double, double, double)>>[];
      void walk(InstancedNode node, List<double> parent) {
        final world = _mul4(parent, node.matrix);
        List<(double, double, double)> place(List<(double, double, double)> points) =>
            [for (final p in points) _transformPt(world, p.$1, p.$2, p.$3)];
        final id = node.curveResourceId;
        if (id != null) {
          final resource = resources[id]!;
          expect(resource.origin, node.meshOrigin);
          for (final curve in resource.curves) {
            runs.add(place(curve.pointsM));
            final arc = curve.arc;
            if (arc != null) arcs.add(place(arc.points));
          }
        }
        for (final child in node.children) {
          walk(child, world);
        }
      }

      walk(scene.sceneHierarchy, <double>[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

      int byFirst(List<(double, double, double)> a, List<(double, double, double)> b) {
        final x = a.first.$1.compareTo(b.first.$1);
        return x != 0 ? x : a.first.$2.compareTo(b.first.$2);
      }

      final expectedRuns = [for (final c in baked.curveSets) c.pointsM]..sort(byFirst);
      final expectedArcs = [
        for (final c in baked.curveSets)
          if (c.arc != null) c.arc!.points,
      ]..sort(byFirst);
      runs.sort(byFirst);
      arcs.sort(byFirst);
      expect([runs.length, arcs.length], [5, 2]);
      for (final (got, want) in [(runs, expectedRuns), (arcs, expectedArcs)]) {
        expect([for (final p in got) p.length], [for (final p in want) p.length]);
        for (var i = 0; i < got.length; i++) {
          for (var j = 0; j < got[i].length; j++) {
            expect(got[i][j].$1, closeTo(want[i][j].$1, 2e-6));
            expect(got[i][j].$2, closeTo(want[i][j].$2, 2e-6));
            expect(got[i][j].$3, closeTo(want[i][j].$3, 2e-6));
          }
        }
      }
      double originX(String name) =>
          scene.curveResources.firstWhere((r) => r.definitionName == name).origin.$1;
      expect(originX('Lines only'), 0.0);
      expect(originX('Far part'), closeTo(1000.0, 1.0));
      expect(originX('ROOT_MODEL'), closeTo(2000.0, 1.0));
    });
  });
}
