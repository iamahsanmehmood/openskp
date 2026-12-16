import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:openskp/openskp.dart';
import 'package:test/test.dart';
import 'package:xml/xml.dart';

const double _inchesPerM = 1.0 / 0.0254;

final Uint8List _png2x2 = Uint8List.fromList([
  0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D,
  0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x02,
  0x08, 0x02, 0x00, 0x00, 0x00, 0xFD, 0xD4, 0x9A, 0x73, 0x00, 0x00, 0x00,
  0x14, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0xC0,
  0xC0, 0xC4, 0xC0, 0xC0, 0x00, 0x00, 0x00, 0x04, 0x1E, 0x00, 0x1D, 0x98,
  0x01, 0x9E, 0xBE, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE,
  0x42, 0x60, 0x82,
]);

typedef _Vec3 = (double, double, double);
typedef _Tri = (_Vec3, _Vec3, _Vec3);

double _signedVolume(Iterable<_Tri> triangles) {
  var total = 0.0;
  for (final (v0, v1, v2) in triangles) {
    final cx = v1.$2 * v2.$3 - v1.$3 * v2.$2;
    final cy = v1.$3 * v2.$1 - v1.$1 * v2.$3;
    final cz = v1.$1 * v2.$2 - v1.$2 * v2.$1;
    total += v0.$1 * cx + v0.$2 * cy + v0.$3 * cz;
  }
  return total / 6.0;
}

_Vec3 _geomNormal(_Vec3 v0, _Vec3 v1, _Vec3 v2) {
  final e1x = v1.$1 - v0.$1, e1y = v1.$2 - v0.$2, e1z = v1.$3 - v0.$3;
  final e2x = v2.$1 - v0.$1, e2y = v2.$2 - v0.$2, e2z = v2.$3 - v0.$3;
  final nx = e1y * e2z - e1z * e2y;
  final ny = e1z * e2x - e1x * e2z;
  final nz = e1x * e2y - e1y * e2x;
  final len = math.sqrt(nx * nx + ny * ny + nz * nz);
  expect(len, greaterThan(1e-12));
  return (nx / len, ny / len, nz / len);
}

double _dot(_Vec3 a, _Vec3 b) => a.$1 * b.$1 + a.$2 * b.$2 + a.$3 * b.$3;

void _addBoxFaces(
  ComponentDefinitionBuilder defn,
  double s, {
  int? material,
  int? backMaterial,
}) {
  final faces = <List<_Vec3>>[
    [(0, 0, s), (s, 0, s), (s, s, s), (0, s, s)],
    [(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)],
    [(s, 0, 0), (s, s, 0), (s, s, s), (s, 0, s)],
    [(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)],
    [(0, s, 0), (0, s, s), (s, s, s), (s, s, 0)],
    [(0, 0, 0), (s, 0, 0), (s, 0, s), (0, 0, s)],
  ];
  for (final pts in faces) {
    defn.addFace(pts, material: material, backMaterial: backMaterial);
  }
}

void _addSlopedWedgeFaces(
  ComponentDefinitionBuilder defn,
  double s, {
  int? material,
  int? backMaterial,
}) {
  final faces = <List<_Vec3>>[
    [(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)],
    [(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)],
    [(0, 0, 0), (s, 0, 0), (0, 0, s)],
    [(0, s, 0), (0, s, s), (s, s, 0)],
    [(s, 0, 0), (s, s, 0), (0, s, s), (0, 0, s)],
  ];
  for (final pts in faces) {
    defn.addFace(pts, material: material, backMaterial: backMaterial);
  }
}

Uint8List _buildSingleShapeSkp({
  Matrix3x3? matrix3x3,
  Matrix3x3? parentMatrix3x3,
  bool frontOnlyPaint = false,
  bool wedge = false,
}) {
  final b = create();
  final red = b.addMaterial('Red', [220, 45, 45]);
  final backMat = frontOnlyPaint ? null : red;
  final shape = b.addComponentDefinition('Shape', (d) {
    if (wedge) {
      _addSlopedWedgeFaces(d, 2.0 * _inchesPerM, material: red, backMaterial: backMat);
    } else {
      _addBoxFaces(d, 2.0 * _inchesPerM, material: red, backMaterial: backMat);
    }
  });
  if (parentMatrix3x3 != null) {
    final parent = b.addComponentDefinition('Parent', (d) {
      d.addInstance(shape, name: 'Child', matrix3x3: matrix3x3);
    });
    b.addInstance(parent, name: 'Outer', matrix3x3: parentMatrix3x3);
  } else {
    b.addInstance(shape, name: 'Item', matrix3x3: matrix3x3);
  }
  return b.toBytes();
}

GlbPrimitive _frontRedPrim(Scene scene) {
  final matches = scene.glbPrimitives.where((p) {
    final mat = scene.gltfMaterials[p.materialIndex];
    final pbr = mat['pbrMetallicRoughness'] as Map<String, dynamic>;
    final bcf = pbr['baseColorFactor'] as List<dynamic>;
    return (bcf[0] as num) > 0.8 && (bcf[1] as num) < 0.3;
  }).toList();
  expect(matches, hasLength(1));
  return matches.single;
}

(List<_Tri>, List<_Tri>) _extractPrim(GlbPrimitive prim) {
  final pos = worldPositions(prim);
  final tris = <_Tri>[];
  final norms = <_Tri>[];
  for (var t = 0; t < prim.indices.length; t += 3) {
    final i0 = prim.indices[t];
    final i1 = prim.indices[t + 1];
    final i2 = prim.indices[t + 2];
    tris.add((
      (pos[i0 * 3], pos[i0 * 3 + 1], pos[i0 * 3 + 2]),
      (pos[i1 * 3], pos[i1 * 3 + 1], pos[i1 * 3 + 2]),
      (pos[i2 * 3], pos[i2 * 3 + 1], pos[i2 * 3 + 2]),
    ));
    norms.add((
      (prim.normals[i0 * 3], prim.normals[i0 * 3 + 1], prim.normals[i0 * 3 + 2]),
      (prim.normals[i1 * 3], prim.normals[i1 * 3 + 1], prim.normals[i1 * 3 + 2]),
      (prim.normals[i2 * 3], prim.normals[i2 * 3 + 1], prim.normals[i2 * 3 + 2]),
    ));
  }
  return (tris, norms);
}

void main() {
  group('mirrored and scaled winding & normals in buildScene()', () {
    final cases = <(String, Matrix3x3?, Matrix3x3?, double)>[
      ('plain', null, null, 8.0),
      ('mirrored_x', (-1, 0, 0, 0, 1, 0, 0, 0, 1), null, 8.0),
      ('mirrored_z', (1, 0, 0, 0, 1, 0, 0, 0, -1), null, 8.0),
      ('stretched', (2, 0, 0, 0, 1, 0, 0, 0, 1), null, 16.0),
      ('mirrored_and_stretched', (-2, 0, 0, 0, 1, 0, 0, 0, 1), null, 16.0),
      (
        'mirrored_twice_through_parent',
        (1, 0, 0, 0, -1, 0, 0, 0, 1),
        (-1, 0, 0, 0, 1, 0, 0, 0, 1),
        8.0,
      ),
      (
        'mirrored_once_through_parent',
        null,
        (-1, 0, 0, 0, 1, 0, 0, 0, 1),
        8.0,
      ),
    ];

    for (final (label, mat, parentMat, expectedVol) in cases) {
      test('box winding and outward normals: $label', () {
        final raw = _buildSingleShapeSkp(
          matrix3x3: mat,
          parentMatrix3x3: parentMat,
          frontOnlyPaint: true,
        );
        final scene = SkpFile.fromBuffer(raw).buildScene();
        final (tris, norms) = _extractPrim(_frontRedPrim(scene));
        expect(_signedVolume(tris), closeTo(expectedVol, expectedVol * 1e-4));
        for (var i = 0; i < tris.length; i++) {
          final (v0, v1, v2) = tris[i];
          final (n0, n1, n2) = norms[i];
          final gn = _geomNormal(v0, v1, v2);
          expect(_dot(n0, gn), greaterThan(0.999));
          expect(_dot(n1, gn), greaterThan(0.999));
          expect(_dot(n2, gn), greaterThan(0.999));
        }
      });
    }

    for (final (label, sx) in [('stretched_wedge', 2.0), ('mirrored_and_stretched_wedge', -2.0)]) {
      test('inverse-transpose normals on sloped wedge: $label', () {
        final raw = _buildSingleShapeSkp(
          matrix3x3: (sx, 0, 0, 0, 1, 0, 0, 0, 1),
          wedge: true,
        );
        final scene = SkpFile.fromBuffer(raw).buildScene();
        final (tris, norms) = _extractPrim(_frontRedPrim(scene));
        expect(_signedVolume(tris), closeTo(8.0, 1e-3));
        for (var i = 0; i < tris.length; i++) {
          final (v0, v1, v2) = tris[i];
          final (n0, n1, n2) = norms[i];
          final gn = _geomNormal(v0, v1, v2);
          final e1 = (v1.$1 - v0.$1, v1.$2 - v0.$2, v1.$3 - v0.$3);
          final e2 = (v2.$1 - v0.$1, v2.$2 - v0.$2, v2.$3 - v0.$3);
          for (final vn in [n0, n1, n2]) {
            expect(_dot(vn, gn), greaterThan(0.999));
            expect(_dot(vn, e1).abs(), lessThan(1e-4));
            expect(_dot(vn, e2).abs(), lessThan(1e-4));
          }
        }
      });
    }

    test('loose edges, UVs, and buildInstancedScene remain unchanged', () {
      final b = create();
      final texMat = b.addTextureMaterialBytes(
        'Check',
        _png2x2,
        appliedWidth: 10.0,
        appliedHeight: 10.0,
      );
      const s = 2.0 * _inchesPerM;
      final part = b.addComponentDefinition('Part', (d) {
        d.addFace(
          [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0)],
          material: texMat,
          backMaterial: texMat,
        );
        d.addPolyline([(0, 0, s), (s, 0, s)]);
      });
      b.addInstance(part, name: 'Plain', translation: (0, 0, 0));
      b.addInstance(
        part,
        name: 'Mirrored',
        translation: (5.0 * _inchesPerM, 0, 0),
        matrix3x3: (-1, 0, 0, 0, 1, 0, 0, 0, 1),
      );
      final raw = b.toBytes();

      final baked = SkpFile.fromBuffer(raw).buildScene();
      final plainPrim = baked.glbPrimitives.singleWhere((p) => p.geomName.contains('Plain'));
      final mirrPrim = baked.glbPrimitives.singleWhere((p) => p.geomName.contains('Mirrored'));
      expect(mirrPrim.uvs.length, plainPrim.uvs.length);
      for (var i = 0; i < plainPrim.uvs.length; i++) {
        expect(mirrPrim.uvs[i], closeTo(plainPrim.uvs[i], 1e-6));
      }

      expect(baked.curveSets, hasLength(2));
      final mirrCurve = baked.curveSets.singleWhere((c) => c.path.contains('Mirrored'));
      final pts = List<_Vec3>.of(mirrCurve.pointsM)..sort((a, b) => a.$1.compareTo(b.$1));
      expect(pts[0].$1, closeTo(3.0, 1e-4));
      expect(pts[0].$2, closeTo(2.0, 1e-4));
      expect(pts[0].$3, closeTo(0.0, 1e-4));
      expect(pts[1].$1, closeTo(5.0, 1e-4));
      expect(pts[1].$2, closeTo(2.0, 1e-4));
      expect(pts[1].$3, closeTo(0.0, 1e-4));

      final instanced = SkpFile.fromBuffer(raw).buildInstancedScene();
      expect(instanced.meshResources, hasLength(1));
      final localPrim = instanced.meshResources.single.primitives.single;
      expect(localPrim.indices, equals(plainPrim.indices));
      for (var i = 0; i < plainPrim.normals.length; i++) {
        expect(localPrim.normals[i], closeTo(plainPrim.normals[i], 1e-6));
      }
      final mirrNode =
          instanced.sceneHierarchy.children.singleWhere((n) => n.name == 'Mirrored');
      final m = mirrNode.matrix;
      final det = m[0] * (m[5] * m[10] - m[6] * m[9]) -
          m[4] * (m[1] * m[10] - m[2] * m[9]) +
          m[8] * (m[1] * m[6] - m[2] * m[5]);
      expect(det, closeTo(-1.0, 1e-6));
    });

    test('all baked exporters emit outward faces for a mirrored box', () {
      final raw = _buildSingleShapeSkp(
        matrix3x3: (-1, 0, 0, 0, 1, 0, 0, 0, 1),
        frontOnlyPaint: false,
      );
      final skp = SkpFile.fromBuffer(raw);
      final scene = skp.buildScene();

      // 1. STL ASCII
      final stlAscii = toStlAscii(scene);
      final stlTris = <_Tri>[];
      final stlNorms = <_Vec3>[];
      final cur = <_Vec3>[];
      for (final rawLine in stlAscii.split('\n')) {
        final s = rawLine.trim();
        if (s.startsWith('facet normal ')) {
          final p = s.split(RegExp(r'\s+'));
          stlNorms.add((double.parse(p[2]), double.parse(p[3]), double.parse(p[4])));
          cur.clear();
        } else if (s.startsWith('vertex ')) {
          final p = s.split(RegExp(r'\s+'));
          cur.add((double.parse(p[1]), double.parse(p[2]), double.parse(p[3])));
        } else if (s == 'endfacet') {
          stlTris.add((cur[0], cur[1], cur[2]));
        }
      }
      expect(stlTris, hasLength(12));
      expect(_signedVolume(stlTris), closeTo(8.0, 1e-3));
      for (var i = 0; i < 12; i++) {
        expect(_dot(stlNorms[i], _geomNormal(stlTris[i].$1, stlTris[i].$2, stlTris[i].$3)),
            greaterThan(0.999));
      }

      // 2. STL Binary
      final stlBin = toStlBinary(scene);
      final stlBd = ByteData.sublistView(stlBin);
      expect(stlBd.getUint32(80, Endian.little), 12);
      final binTris = <_Tri>[];
      for (var i = 0; i < 12; i++) {
        final off = 84 + i * 50;
        _Vec3 rv(int o) => (
              stlBd.getFloat32(o, Endian.little),
              stlBd.getFloat32(o + 4, Endian.little),
              stlBd.getFloat32(o + 8, Endian.little),
            );
        final fn = rv(off);
        final tri = (rv(off + 12), rv(off + 24), rv(off + 36));
        binTris.add(tri);
        expect(_dot(fn, _geomNormal(tri.$1, tri.$2, tri.$3)), greaterThan(0.999));
      }
      expect(_signedVolume(binTris), closeTo(8.0, 1e-3));

      // 3. OBJ
      final objText = toObj(scene);
      final objVerts = <_Vec3>[];
      final objNorms = <_Vec3>[];
      final objTris = <_Tri>[];
      for (final rawLine in objText.split('\n')) {
        final s = rawLine.trim();
        if (s.startsWith('v ')) {
          final p = s.split(RegExp(r'\s+'));
          objVerts.add((double.parse(p[1]), double.parse(p[2]), double.parse(p[3])));
        } else if (s.startsWith('vn ')) {
          final p = s.split(RegExp(r'\s+'));
          objNorms.add((double.parse(p[1]), double.parse(p[2]), double.parse(p[3])));
        } else if (s.startsWith('f ')) {
          final p = s.split(RegExp(r'\s+'));
          final v0 = int.parse(p[1].split('/')[0]) - 1;
          final v1 = int.parse(p[2].split('/')[0]) - 1;
          final v2 = int.parse(p[3].split('/')[0]) - 1;
          final n0 = int.parse(p[1].split('/')[2]) - 1;
          final n1 = int.parse(p[2].split('/')[2]) - 1;
          final n2 = int.parse(p[3].split('/')[2]) - 1;
          final tri = (objVerts[v0], objVerts[v1], objVerts[v2]);
          objTris.add(tri);
          final gn = _geomNormal(tri.$1, tri.$2, tri.$3);
          expect(_dot(objNorms[n0], gn), greaterThan(0.999));
          expect(_dot(objNorms[n1], gn), greaterThan(0.999));
          expect(_dot(objNorms[n2], gn), greaterThan(0.999));
        }
      }
      expect(objTris, hasLength(12));
      expect(_signedVolume(objTris), closeTo(8.0, 1e-3));

      // 4. PLY ASCII
      final plyAscii = toPlyAscii(scene);
      final endHdr = plyAscii.indexOf('end_header\n');
      final plyHdr = plyAscii.substring(0, endHdr);
      final vCnt = int.parse(RegExp(r'element vertex (\d+)').firstMatch(plyHdr)!.group(1)!);
      final fCnt = int.parse(RegExp(r'element face (\d+)').firstMatch(plyHdr)!.group(1)!);
      final bodyLines = plyAscii
          .substring(endHdr + 'end_header\n'.length)
          .split('\n')
          .where((l) => l.trim().isNotEmpty)
          .toList();
      final plyVerts = <_Vec3>[];
      final plyNorms = <_Vec3>[];
      for (var i = 0; i < vCnt; i++) {
        final p = bodyLines[i].trim().split(RegExp(r'\s+'));
        plyVerts.add((double.parse(p[0]), double.parse(p[1]), double.parse(p[2])));
        plyNorms.add((double.parse(p[3]), double.parse(p[4]), double.parse(p[5])));
      }
      final plyTris = <_Tri>[];
      for (var i = 0; i < fCnt; i++) {
        final p = bodyLines[vCnt + i].trim().split(RegExp(r'\s+'));
        final i0 = int.parse(p[1]), i1 = int.parse(p[2]), i2 = int.parse(p[3]);
        final tri = (plyVerts[i0], plyVerts[i1], plyVerts[i2]);
        plyTris.add(tri);
        final gn = _geomNormal(tri.$1, tri.$2, tri.$3);
        expect(_dot(plyNorms[i0], gn), greaterThan(0.999));
        expect(_dot(plyNorms[i1], gn), greaterThan(0.999));
        expect(_dot(plyNorms[i2], gn), greaterThan(0.999));
      }
      expect(plyTris, hasLength(12));
      expect(_signedVolume(plyTris), closeTo(8.0, 1e-3));

      // 5. PLY Binary
      final plyBin = toPlyBinary(scene);
      final sep = ascii.encode('end_header\n');
      var sepPos = 0;
      for (var i = 0; i <= plyBin.length - sep.length; i++) {
        var match = true;
        for (var k = 0; k < sep.length; k++) {
          if (plyBin[i + k] != sep[k]) {
            match = false;
            break;
          }
        }
        if (match) {
          sepPos = i;
          break;
        }
      }
      final bHdr = ascii.decode(plyBin.sublist(0, sepPos));
      final bvCnt = int.parse(RegExp(r'element vertex (\d+)').firstMatch(bHdr)!.group(1)!);
      final bfCnt = int.parse(RegExp(r'element face (\d+)').firstMatch(bHdr)!.group(1)!);
      final plyBd = ByteData.sublistView(plyBin);
      var offB = sepPos + sep.length;
      final bVerts = <_Vec3>[];
      final bNorms = <_Vec3>[];
      for (var i = 0; i < bvCnt; i++) {
        bVerts.add((
          plyBd.getFloat32(offB, Endian.little),
          plyBd.getFloat32(offB + 4, Endian.little),
          plyBd.getFloat32(offB + 8, Endian.little),
        ));
        bNorms.add((
          plyBd.getFloat32(offB + 12, Endian.little),
          plyBd.getFloat32(offB + 16, Endian.little),
          plyBd.getFloat32(offB + 20, Endian.little),
        ));
        offB += 36;
      }
      final bTris = <_Tri>[];
      for (var i = 0; i < bfCnt; i++) {
        expect(plyBin[offB], 3);
        final i0 = plyBd.getInt32(offB + 1, Endian.little);
        final i1 = plyBd.getInt32(offB + 5, Endian.little);
        final i2 = plyBd.getInt32(offB + 9, Endian.little);
        offB += 13;
        final tri = (bVerts[i0], bVerts[i1], bVerts[i2]);
        bTris.add(tri);
        final gn = _geomNormal(tri.$1, tri.$2, tri.$3);
        expect(_dot(bNorms[i0], gn), greaterThan(0.999));
        expect(_dot(bNorms[i1], gn), greaterThan(0.999));
        expect(_dot(bNorms[i2], gn), greaterThan(0.999));
      }
      expect(bTris, hasLength(12));
      expect(_signedVolume(bTris), closeTo(8.0, 1e-3));

      // 6. GLB
      final glbBytes = toGlb(scene);
      final glbBd = ByteData.sublistView(glbBytes);
      final jsonLen = glbBd.getUint32(12, Endian.little);
      final gltf =
          jsonDecode(utf8.decode(glbBytes.sublist(20, 20 + jsonLen))) as Map<String, dynamic>;
      final binStart = 20 + jsonLen + 8;
      final accessors = gltf['accessors'] as List<dynamic>;
      final bufferViews = gltf['bufferViews'] as List<dynamic>;
      final primMap = ((gltf['meshes'] as List<dynamic>)[0]
          as Map<String, dynamic>)['primitives'][0] as Map<String, dynamic>;

      List<_Vec3> readVec3Acc(int idx) {
        final acc = accessors[idx] as Map<String, dynamic>;
        final bv = bufferViews[acc['bufferView'] as int] as Map<String, dynamic>;
        final start =
            binStart + ((bv['byteOffset'] as int?) ?? 0) + ((acc['byteOffset'] as int?) ?? 0);
        final count = acc['count'] as int;
        return [
          for (var k = 0; k < count; k++)
            (
              glbBd.getFloat32(start + k * 12, Endian.little),
              glbBd.getFloat32(start + k * 12 + 4, Endian.little),
              glbBd.getFloat32(start + k * 12 + 8, Endian.little),
            ),
        ];
      }

      List<int> readIdxAcc(int idx) {
        final acc = accessors[idx] as Map<String, dynamic>;
        final bv = bufferViews[acc['bufferView'] as int] as Map<String, dynamic>;
        final start =
            binStart + ((bv['byteOffset'] as int?) ?? 0) + ((acc['byteOffset'] as int?) ?? 0);
        final count = acc['count'] as int;
        final compType = acc['componentType'] as int;
        return [
          for (var k = 0; k < count; k++)
            compType == 5125
                ? glbBd.getUint32(start + k * 4, Endian.little)
                : glbBd.getUint16(start + k * 2, Endian.little),
        ];
      }

      final attrs = primMap['attributes'] as Map<String, dynamic>;
      final gPos = readVec3Acc(attrs['POSITION'] as int);
      final gNor = readVec3Acc(attrs['NORMAL'] as int);
      final gIdx = readIdxAcc(primMap['indices'] as int);
      final gTris = <_Tri>[];
      for (var t = 0; t < gIdx.length; t += 3) {
        final i0 = gIdx[t], i1 = gIdx[t + 1], i2 = gIdx[t + 2];
        final tri = (gPos[i0], gPos[i1], gPos[i2]);
        gTris.add(tri);
        final gn = _geomNormal(tri.$1, tri.$2, tri.$3);
        expect(_dot(gNor[i0], gn), greaterThan(0.999));
        expect(_dot(gNor[i1], gn), greaterThan(0.999));
        expect(_dot(gNor[i2], gn), greaterThan(0.999));
      }
      expect(gTris, hasLength(12));
      expect(_signedVolume(gTris), closeTo(8.0, 1e-3));

      // 7. DAE & 8. KMZ
      void checkDaeXml(String xmlStr) {
        final doc = XmlDocument.parse(xmlStr);
        final arrays = <String, List<double>>{};
        for (final fa in doc.findAllElements('float_array')) {
          final id = fa.getAttribute('id')!;
          arrays[id] = fa.innerText
              .trim()
              .split(RegExp(r'\s+'))
              .where((s) => s.isNotEmpty)
              .map(double.parse)
              .toList();
        }
        final posArr = arrays.entries.firstWhere((e) => e.key.contains('pos')).value;
        final norArr = arrays.entries.firstWhere((e) => e.key.contains('nor')).value;
        final triEl = doc.findAllElements('triangles').first;
        final stride = triEl
                .findElements('input')
                .map((e) => int.parse(e.getAttribute('offset')!))
                .reduce(math.max) +
            1;
        final pVals = triEl
            .getElement('p')!
            .innerText
            .trim()
            .split(RegExp(r'\s+'))
            .where((s) => s.isNotEmpty)
            .map(int.parse)
            .toList();
        final dTris = <_Tri>[];
        for (var t = 0; t < pVals.length; t += stride * 3) {
          final i0 = pVals[t], i1 = pVals[t + stride], i2 = pVals[t + 2 * stride];
          final v0 = (posArr[i0 * 3], posArr[i0 * 3 + 1], posArr[i0 * 3 + 2]);
          final v1 = (posArr[i1 * 3], posArr[i1 * 3 + 1], posArr[i1 * 3 + 2]);
          final v2 = (posArr[i2 * 3], posArr[i2 * 3 + 1], posArr[i2 * 3 + 2]);
          dTris.add((v0, v1, v2));
          final gn = _geomNormal(v0, v1, v2);
          for (final idx in [i0, i1, i2]) {
            final vn = (norArr[idx * 3], norArr[idx * 3 + 1], norArr[idx * 3 + 2]);
            expect(_dot(vn, gn), greaterThan(0.999));
          }
        }
        expect(dTris, hasLength(12));
        expect(_signedVolume(dTris), closeTo(8.0, 1e-3));
      }

      checkDaeXml(toDae(scene).xml);
      final kmzBytes = toKmzBytes(
        skp,
        location: GeoLocation(0.0, 0.0),
        scene: scene,
      );
      final archive = ZipDecoder().decodeBytes(kmzBytes);
      final daeFile = archive.files.singleWhere((f) => f.name == 'models/model.dae');
      checkDaeXml(utf8.decode(daeFile.content as List<int>));

      // 9. IFC4 & IFC2X3 (default millimetres: 8 m^3 = 8e9 mm^3)
      final ifc4 = toIfc(scene, schema: 'IFC4');
      final ptMatch = RegExp(r'IFCCARTESIANPOINTLIST3D\(\((.+?)\)\);').firstMatch(ifc4)!;
      final ifcPts = RegExp(r'\(([^(),]+),([^(),]+),([^(),]+)\)')
          .allMatches(ptMatch.group(1)!)
          .map((m) => (
                double.parse(m.group(1)!),
                double.parse(m.group(2)!),
                double.parse(m.group(3)!),
              ))
          .toList();
      final fsMatch =
          RegExp(r'IFCTRIANGULATEDFACESET\(#\d+,\$,\.[TF]\.,\((.+?)\),\$\);').firstMatch(ifc4)!;
      final ifcTris = RegExp(r'\((\d+),(\d+),(\d+)\)')
          .allMatches(fsMatch.group(1)!)
          .map((m) => (
                ifcPts[int.parse(m.group(1)!) - 1],
                ifcPts[int.parse(m.group(2)!) - 1],
                ifcPts[int.parse(m.group(3)!) - 1],
              ))
          .toList();
      expect(ifcTris, hasLength(12));
      expect(_signedVolume(ifcTris), closeTo(8.0e9, 8.0e5));

      final ifc2x3 = toIfc(scene, schema: 'IFC2X3');
      final ptsById = <int, _Vec3>{
        for (final m
            in RegExp(r'#(\d+)=IFCCARTESIANPOINT\(\(([^(),]+),([^(),]+),([^(),]+)\)\);')
                .allMatches(ifc2x3))
          int.parse(m.group(1)!): (
            double.parse(m.group(2)!),
            double.parse(m.group(3)!),
            double.parse(m.group(4)!),
          ),
      };
      final ifc2x3Tris = RegExp(r'IFCPOLYLOOP\(\(#(\d+),#(\d+),#(\d+)\)\);')
          .allMatches(ifc2x3)
          .map((m) => (
                ptsById[int.parse(m.group(1)!)]!,
                ptsById[int.parse(m.group(2)!)]!,
                ptsById[int.parse(m.group(3)!)]!,
              ))
          .toList();
      expect(ifc2x3Tris, hasLength(12));
      expect(_signedVolume(ifc2x3Tris), closeTo(8.0e9, 8.0e5));

      // 10. DXF (polyface & 3dface, default inches)
      const expectedCuIn = 8.0 * _inchesPerM * _inchesPerM * _inchesPerM;
      final dxfPf = toDxf(scene, mode: 'polyface').split('\n');
      final pfVerts = <_Vec3>[];
      final pfTris = <_Tri>[];
      for (var i = 0; i < dxfPf.length;) {
        final line = dxfPf[i].trim();
        if (line == 'AcDbPolyFaceMeshVertex') {
          var vx = 0.0, vy = 0.0, vz = 0.0;
          var j = i + 1;
          while (j + 1 < dxfPf.length && dxfPf[j].trim() != '0') {
            final code = dxfPf[j].trim();
            final val = dxfPf[j + 1].trim();
            if (code == '10') vx = double.parse(val);
            if (code == '20') vy = double.parse(val);
            if (code == '30') vz = double.parse(val);
            j += 2;
          }
          pfVerts.add((vx, vy, vz));
          i = j;
        } else if (line == 'AcDbFaceRecord') {
          var i0 = 0, i1 = 0, i2 = 0;
          var j = i + 1;
          while (j + 1 < dxfPf.length && dxfPf[j].trim() != '0') {
            final code = dxfPf[j].trim();
            final val = dxfPf[j + 1].trim();
            if (code == '71') i0 = int.parse(val) - 1;
            if (code == '72') i1 = int.parse(val) - 1;
            if (code == '73') i2 = int.parse(val) - 1;
            j += 2;
          }
          pfTris.add((pfVerts[i0], pfVerts[i1], pfVerts[i2]));
          i = j;
        } else {
          i++;
        }
      }
      expect(pfTris, hasLength(12));
      expect(_signedVolume(pfTris), closeTo(expectedCuIn, expectedCuIn * 1e-4));

      final dxf3f = toDxf(scene, mode: '3dface').split('\n');
      final f3Tris = <_Tri>[];
      for (var i = 0; i < dxf3f.length;) {
        if (dxf3f[i].trim() == 'AcDbFace') {
          final coords = <String, double>{};
          var j = i + 1;
          while (j + 1 < dxf3f.length && dxf3f[j].trim() != '0') {
            coords[dxf3f[j].trim()] = double.parse(dxf3f[j + 1].trim());
            j += 2;
          }
          f3Tris.add((
            (coords['10']!, coords['20']!, coords['30']!),
            (coords['11']!, coords['21']!, coords['31']!),
            (coords['12']!, coords['22']!, coords['32']!),
          ));
          i = j;
        } else {
          i++;
        }
      }
      expect(f3Tris, hasLength(12));
      expect(_signedVolume(f3Tris), closeTo(expectedCuIn, expectedCuIn * 1e-4));
    });

    for (final (fixtureName, maxInverted) in [
      ('Untitled.skp', 5),
      ('gondola_v20.skp', 120),
    ]) {
      test('real fixture winding matches vertex normals: $fixtureName', () {
        final scene = SkpFile.open('test/fixtures/$fixtureName').buildScene();
        var inverted = 0;
        var total = 0;
        for (final prim in scene.glbPrimitives) {
          final pos = worldPositions(prim);
          for (var t = 0; t < prim.indices.length; t += 3) {
            final i0 = prim.indices[t], i1 = prim.indices[t + 1], i2 = prim.indices[t + 2];
            final e1x = pos[i1 * 3] - pos[i0 * 3];
            final e1y = pos[i1 * 3 + 1] - pos[i0 * 3 + 1];
            final e1z = pos[i1 * 3 + 2] - pos[i0 * 3 + 2];
            final e2x = pos[i2 * 3] - pos[i0 * 3];
            final e2y = pos[i2 * 3 + 1] - pos[i0 * 3 + 1];
            final e2z = pos[i2 * 3 + 2] - pos[i0 * 3 + 2];
            final cx = e1y * e2z - e1z * e2y;
            final cy = e1z * e2x - e1x * e2z;
            final cz = e1x * e2y - e1y * e2x;
            if (cx * cx + cy * cy + cz * cz < 1e-18) continue;
            total++;
            final nx = prim.normals[i0 * 3] + prim.normals[i1 * 3] + prim.normals[i2 * 3];
            final ny = prim.normals[i0 * 3 + 1] + prim.normals[i1 * 3 + 1] + prim.normals[i2 * 3 + 1];
            final nz = prim.normals[i0 * 3 + 2] + prim.normals[i1 * 3 + 2] + prim.normals[i2 * 3 + 2];
            if (cx * nx + cy * ny + cz * nz < 0) inverted++;
          }
        }
        expect(total, greaterThan(0));
        expect(inverted, lessThanOrEqualTo(maxInverted));
      });
    }
  });
}
