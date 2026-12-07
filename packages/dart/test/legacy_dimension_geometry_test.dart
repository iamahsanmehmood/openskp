import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

const Point3 kA = (1.0, 2.0, 3.0);
const Point3 kB = (4.0, 6.0, 3.0);
const Point3 kC = (11.0, 12.0, 13.0);
const Point3 kD = (14.0, 16.0, 13.0);

final Uint8List kVertexClass = Uint8List.fromList([
  0xFF, 0xFF, 0, 0, 7, 0,
  0x43, 0x56, 0x65, 0x72, 0x74, 0x65, 0x78, // "CVertex"
]);

Uint8List u32(int n) {
  final bd = ByteData(4)..setUint32(0, n, Endian.little);
  return bd.buffer.asUint8List();
}

Uint8List f64s(List<double> vals) {
  final bd = ByteData(vals.length * 8);
  for (var i = 0; i < vals.length; i++) {
    bd.setFloat64(i * 8, vals[i], Endian.little);
  }
  return bd.buffer.asUint8List();
}

Uint8List concatBytes(List<List<int>> parts) {
  final b = BytesBuilder(copy: false);
  for (final p in parts) {
    b.add(p);
  }
  return b.toBytes();
}

Uint8List refBytes(int slot, {bool large = false}) {
  if (large) return concatBytes([[0xFF, 0x7F], u32(slot)]);
  return Uint8List.fromList([slot & 0xFF, (slot >> 8) & 0xFF]);
}

Uint8List pointBytes(Point3 p) => f64s([p.$1, p.$2, p.$3]);

Uint8List connectionBytes(Point3 p) => concatBytes([u32(1), u32(4), pointBytes(p)]);

int locate(List<int> bytes, List<int> needle) {
  for (var i = 0; i + needle.length <= bytes.length; i++) {
    var match = true;
    for (var j = 0; j < needle.length; j++) {
      if (bytes[i + j] != needle[j]) {
        match = false;
        break;
      }
    }
    if (match) return i;
  }
  throw StateError('dimension test record not found');
}

List<int> fixtureBytes() {
  final builder = create();
  builder.addDimension(kA, kB, offset: -2.0);
  builder.addDimension(kC, kD, offset: 3.0);
  builder.addConstructionPoint((101.0, 102.0, 103.0));
  return builder.toBytes().toList();
}

int fontSlot(List<int> bytes) {
  final at = locate(bytes, connectionBytes(kC)) - 7;
  return bytes[at] | (bytes[at + 1] << 8);
}

Uint8List vertexBytes(Point3 p, List<int> tag) =>
    concatBytes([tag, [0, 0, 0], pointBytes(p)]);

void attach(List<int> bytes, Point3 original, List<int> objectBytes) {
  final at = locate(bytes, connectionBytes(original));
  bytes[at] = 2;
  for (var i = at + 8; i < at + 32; i++) {
    bytes[i] = 0;
  }
  bytes.removeRange(at + 32, at + 34);
  bytes.insertAll(at + 32, objectBytes);
}

void expectPoint((double, double, double)? actual, Point3 expected) {
  expect(actual, isNotNull);
  expect(actual!.$1, closeTo(expected.$1, 1e-9));
  expect(actual.$2, closeTo(expected.$2, 1e-9));
  expect(actual.$3, closeTo(expected.$3, 1e-9));
}

void expectTail(SkpModel model) {
  expect(model.root.constructionPoints, hasLength(1));
  expect(model.root.constructionPoints[0].position, (101.0, 102.0, 103.0));
}

void main() {
  group('legacy dimension geometry and vector offsets (#481)', () {
    test('free endpoints and frame survive parsing', () {
      final model = SkpFile.fromBuffer(Uint8List.fromList(fixtureBytes())).parse();
      expect(model.root.dimensions, hasLength(2));
      final first = model.root.dimensions[0];
      expectPoint(first.a, kA);
      expectPoint(first.b, kB);
      expect(first.offset, -2.0);
      expectPoint(first.planeX, (1.0, 0.0, 0.0));
      expectPoint(first.normal, (0.0, 0.0, 1.0));
      expect(first.offsetVector, isNull);
      expectPoint(model.root.dimensions[1].a, kC);
      expectPoint(model.root.dimensions[1].b, kD);
      expectTail(model);
    });

    test('inline vertices and later backrefs keep archive aligned', () {
      for (final large in [false, true]) {
        final bytes = fixtureBytes();
        final font = fontSlot(bytes);
        attach(bytes, kD, refBytes(font + 3, large: large));
        attach(bytes, kC, refBytes(font + 2, large: large));
        attach(
          bytes,
          kB,
          vertexBytes(
            kB,
            refBytes((large ? 0x80000000 : 0x8000) | (font + 1), large: large),
          ),
        );
        attach(bytes, kA, vertexBytes(kA, kVertexClass));
        final model = SkpFile.fromBuffer(Uint8List.fromList(bytes)).parse();
        expect(model.root.dimensions, hasLength(2));
        for (final dim in model.root.dimensions) {
          expectPoint(dim.a, kA);
          expectPoint(dim.b, kB);
        }
        expectTail(model);
      }
    });

    test('forward vertex references resolve after archive walk', () {
      final bytes = fixtureBytes();
      final font = fontSlot(bytes);
      attach(bytes, kC, vertexBytes(kC, refBytes(0x8000 | (font + 1))));
      attach(bytes, kB, vertexBytes(kB, kVertexClass));
      attach(bytes, kA, refBytes(font + 4, large: true));
      final model = SkpFile.fromBuffer(Uint8List.fromList(bytes)).parse();
      expect(model.root.dimensions, hasLength(2));
      expectPoint(model.root.dimensions[0].a, kC);
      expectPoint(model.root.dimensions[0].b, kB);
      expectPoint(model.root.dimensions[1].a, kC);
      expectTail(model);
    });

    test('plane axes preserve signed offset with reversed endpoints', () {
      for (final axis in [1, 2, 3]) {
        for (final reversed in [false, true]) {
          final builder = create();
          final p1 = reversed ? kB : kA;
          final p2 = reversed ? kA : kB;
          builder.addDimension(p1, p2, offset: -2.0);
          final bytes = builder.toBytes().toList();
          final at = locate(bytes, connectionBytes(p2)) + 32 + 2 + 10;
          final frame = concatBytes([f64s([0, -1, 0, 1, 0, 0]), u32(axis)]);
          bytes.replaceRange(at, at + frame.length, frame);
          final model = SkpFile.fromBuffer(Uint8List.fromList(bytes)).parse();
          expect(model.root.dimensions, hasLength(1));
          final dim = model.root.dimensions[0];
          expectPoint(dim.normal, (0.0, -1.0, 0.0));
          expectPoint(dim.planeX, (1.0, 0.0, 0.0));
          if (axis == 1) {
            expectPoint(dim.offsetVector, (0.0, 0.0, -2.0));
          } else if (axis == 2) {
            expectPoint(dim.offsetVector, (2.0, 0.0, 0.0));
          } else {
            expect(dim.offsetVector, isNull);
          }
        }
      }
    });

    test('nested paths are consumed without publishing local coordinates', () {
      final bytes = fixtureBytes();
      final at = locate(bytes, connectionBytes(kA)) + 32 + 2 + 2;
      bytes[at] = 1;
      bytes.insertAll(at + 4, refBytes(1234, large: true));
      final model = SkpFile.fromBuffer(Uint8List.fromList(bytes)).parse();
      expect(model.root.dimensions, hasLength(2));
      expect(model.root.dimensions[0].a, isNull);
      expectPoint(model.root.dimensions[0].b, kB);
      expectPoint(model.root.dimensions[1].a, kC);
      expectTail(model);
    });

    test('vector offsets survive root and nested round trips', () {
      const samples = <(Point3, Point3, Point3, Point3)>[
        ((1, 2, 3), (11, 2, 3), (0, 0, 4), (0, 0, 4)),
        ((11, 2, 3), (1, 2, 3), (0, 0, -4), (0, 0, -4)),
        ((1, 2, 3), (1, 2, 13), (-4, 0, 0), (-4, 0, 0)),
        ((1, 2, 3), (4, 6, 8), (-4, 3, 0), (-4, 3, 0)),
        ((1, 2, 3), (11, 2, 3), (7, -4, 0), (0, -4, 0)),
        ((1, 2, 3), (1, 2, 13), (0, 0, 0), (0, 0, 0)),
        ((1, 2, 3), (11, 2, 3), (7, 0, 0), (0, 0, 0)),
        ((1, 2, 3), (4, 6, 8), (3, 4, 5), (0, 0, 0)),
        ((1, 2, 3), (11, 2, 3), (0, 0, 1e-12), (0, 0, 1e-12)),
      ];
      final builder = create();
      final defn = builder.addComponentDefinition('Dimensions', (def) {
        for (final s in samples) {
          def.addDimension(s.$1, s.$2, offsetVector: s.$3);
        }
      });
      builder.addInstance(defn);
      for (final s in samples) {
        builder.addDimension(s.$1, s.$2, offsetVector: s.$3);
      }

      final model = SkpFile.fromBuffer(builder.toBytes()).parse();
      expect(model.root.dimensions, hasLength(samples.length));
      expect(model.definitions, hasLength(1));
      final defDims = model.definitions.values.first.dimensions;
      expect(defDims, hasLength(samples.length));
      for (final dims in [model.root.dimensions, defDims]) {
        for (var i = 0; i < samples.length; i++) {
          expectPoint(dims[i].a, samples[i].$1);
          expectPoint(dims[i].b, samples[i].$2);
          expectPoint(dims[i].offsetVector, samples[i].$4);
        }
      }
    });

    test('invalid vector dimension does not corrupt following records', () {
      final builder = create();
      final defn = builder.addComponentDefinition('Dimensions', (def) {
        for (final bad in [double.infinity, double.nan]) {
          expect(
            () => def.addDimension(kA, kB, offsetVector: (bad, 0.0, 0.0)),
            throwsA(isA<SkpWriteError>()),
          );
          expect(
            () => builder.addDimension((bad, 0.0, 0.0), kB, offsetVector: (0.0, 0.0, 1.0)),
            throwsA(isA<SkpWriteError>()),
          );
        }
        expect(
          () => def.addDimension(kA, kA, offsetVector: (0.0, 0.0, 1.0)),
          throwsA(isA<SkpWriteError>()),
        );
        def.addDimension(kA, kB, offsetVector: (0.0, 0.0, 2.0));
      });
      builder.addInstance(defn);
      for (final bad in [double.infinity, double.nan]) {
        expect(
          () => builder.addDimension((bad, 0.0, 0.0), kB, offsetVector: (0.0, 0.0, 1.0)),
          throwsA(isA<SkpWriteError>()),
        );
      }
      builder.addDimension(kA, kB, offsetVector: (0.0, 0.0, 3.0));

      final model = SkpFile.fromBuffer(builder.toBytes()).parse();
      expect(model.root.dimensions, hasLength(1));
      expect(model.definitions, hasLength(1));
      final defDims = model.definitions.values.first.dimensions;
      expect(defDims, hasLength(1));
      expectPoint(model.root.dimensions[0].offsetVector, (0.0, 0.0, 3.0));
      expectPoint(defDims[0].offsetVector, (0.0, 0.0, 2.0));
    });

    test('resolves component-attached dimension paths in owner coordinates (#840)', () {
      void patchAttached(
        List<int> bytes,
        double markerX,
        int connKind,
        Point3 parms,
        List<int> targetRef,
        List<List<int>> pathRefs,
      ) {
        final needle = concatBytes([
          connectionBytes((markerX, 0.0, 0.0)),
          [0, 0, 0, 0],
          u32(0),
          u32(0),
        ]);
        final at = locate(bytes, needle);
        final repl = concatBytes([
          u32(connKind),
          u32(4),
          pointBytes(parms),
          targetRef,
          [0, 0],
          u32(pathRefs.length),
          ...pathRefs,
          u32(0),
        ]);
        bytes.replaceRange(at, at + needle.length, repl);
      }

      final b = create();
      final dLeft = b.addComponentDefinition('LeftPost', (d) {
        d.addPolyline([(1.0, 2.0, 3.0), (11.0, 22.0, 33.0)]);
      });
      final dRight = b.addComponentDefinition('RightPost', (d) {
        d.addPolyline([(2.0, 4.0, 6.0), (7.0, 9.0, 11.0)]);
      });
      final dInner = b.addComponentDefinition('InnerBlock', (d) {
        d.addPolyline([(1.0, 1.0, 1.0), (5.0, 7.0, 9.0)]);
      });
      final dOuter = b.addComponentDefinition('OuterFrame', (d) {
        d.addPolyline([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]);
        d.addInstance(
          dInner,
          name: 'inner_inst',
          translation: (10.0, 20.0, 5.0),
          matrix3x3: (2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0),
        );
        d.addDimension((1001.0, 0.0, 0.0), (1002.0, 0.0, 0.0), offset: 5.0, text: 'outer_to_inner');
        d.addDimension((1003.0, 0.0, 0.0), (1004.0, 0.0, 0.0), offset: 5.0, text: 'outer_own_to_inner');
      });
      final dMir = b.addComponentDefinition('MirrorPlate', (d) {
        d.addFace([(1.0, 2.0, 3.0), (11.0, 2.0, 3.0), (11.0, 12.0, 3.0), (1.0, 12.0, 3.0)]);
        d.addConstructionPoint((4.0, 5.0, 6.0));
        d.addConstructionLine((1.0, 2.0, 3.0), point2: (11.0, 2.0, 3.0));
      });
      final c30 = math.cos(math.pi / 6.0);
      final s30 = math.sin(math.pi / 6.0);
      b.addGroup(
        (g) {
          g.addPolyline([(3.0, 4.0, 5.0), (13.0, 14.0, 15.0)]);
        },
        name: 'PanelGroup',
        translation: (20.0, -30.0, 10.0),
        matrix3x3: (c30, 0.0, s30, 0.0, 1.0, 0.0, -s30, 0.0, c30),
      );

      b.addInstance(
        dLeft,
        name: 'left_inst',
        translation: (100.0, 200.0, 30.0),
        matrix3x3: (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0),
      );
      b.addInstance(
        dRight,
        name: 'right_inst',
        translation: (300.0, -100.0, 40.0),
        matrix3x3: (-1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0),
      );
      final c45 = math.cos(math.pi / 4.0);
      final s45 = math.sin(math.pi / 4.0);
      b.addInstance(
        dOuter,
        name: 'outer_inst',
        translation: (-50.0, 40.0, 15.0),
        matrix3x3: (c45, -s45, 0.0, s45, c45, 0.0, 0.0, 0.0, 1.0),
      );
      b.addInstance(
        dMir,
        name: 'mirror_inst',
        translation: (50.0, -20.0, 5.0),
        matrix3x3: (-2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.5),
      );
      b.addInstance(dMir, name: 'uscale_inst', translation: (10.0, 20.0, 30.0));

      for (final (label, x1, x2) in [
        ('root_component', 2001.0, 2002.0),
        ('root_nested_2lvl', 2003.0, 2004.0),
        ('root_group', 2005.0, 2006.0),
        ('root_mirrored_scaled', 2007.0, 2008.0),
        ('root_uniform_scale', 2009.0, 2010.0),
        ('root_two_components', 2011.0, 2012.0),
        ('root_mixed_free_comp', 2013.0, 2014.0),
        ('root_edge_mid_and_param', 2015.0, 2016.0),
        ('root_guide_and_face', 2017.0, 2018.0),
        ('root_bad_path', 2019.0, 2020.0),
      ]) {
        b.addDimension((x1, 0.0, 0.0), (x2, 0.0, 0.0), offset: 5.0, text: label);
      }
      b.addConstructionPoint((101.0, 102.0, 103.0));

      final bytes = b.toBytes().toList();
      final xfAt = locate(bytes, f64s([10.0, 20.0, 30.0, 1.0]));
      bytes.replaceRange(xfAt + 24, xfAt + 32, f64s([2.5]));

      const eLeft = 16, vLeft1 = 18, vLeft2 = 19, vRight2 = 28, vIn1 = 35, vIn2 = 36, vOut2 = 44;
      const instInner = 46, vMir1 = 59, vMir2 = 60, vMir3 = 62, faceMir = 67, cpointMir = 76, clineMir = 78;
      const vGrp1 = 85, vGrp2 = 86, instGrp = 90, instLeft = 91, instRight = 93, instOuter = 95, instMirror = 97, instUscale = 99;

      patchAttached(bytes, 1001.0, 2, (0, 0, 0), refBytes(vIn1), [refBytes(instInner)]);
      patchAttached(bytes, 1002.0, 2, (0, 0, 0), refBytes(vIn2), [refBytes(instInner)]);
      patchAttached(bytes, 1003.0, 2, (0, 0, 0), refBytes(vOut2), []);
      patchAttached(bytes, 1004.0, 2, (0, 0, 0), refBytes(vIn2), [refBytes(instInner)]);

      patchAttached(bytes, 2001.0, 2, (0, 0, 0), refBytes(vLeft1), [refBytes(instLeft)]);
      patchAttached(bytes, 2002.0, 2, (0, 0, 0), refBytes(vLeft2), [refBytes(instLeft)]);
      patchAttached(bytes, 2003.0, 2, (0, 0, 0), refBytes(vIn1), [refBytes(instOuter), refBytes(instInner)]);
      patchAttached(bytes, 2004.0, 2, (0, 0, 0), refBytes(vIn2), [refBytes(instOuter), refBytes(instInner)]);
      patchAttached(bytes, 2005.0, 2, (0, 0, 0), refBytes(vGrp1), [refBytes(instGrp)]);
      patchAttached(bytes, 2006.0, 2, (0, 0, 0), refBytes(vGrp2), [refBytes(instGrp)]);
      patchAttached(bytes, 2007.0, 2, (0, 0, 0), refBytes(vMir1), [refBytes(instMirror)]);
      patchAttached(bytes, 2008.0, 2, (0, 0, 0), refBytes(vMir3), [refBytes(instMirror)]);
      patchAttached(bytes, 2009.0, 2, (0, 0, 0), refBytes(vMir1), [refBytes(instUscale)]);
      patchAttached(bytes, 2010.0, 2, (0, 0, 0), refBytes(vMir3), [refBytes(instUscale)]);
      patchAttached(bytes, 2011.0, 2, (0, 0, 0), refBytes(vLeft1), [refBytes(instLeft)]);
      patchAttached(bytes, 2012.0, 2, (0, 0, 0), refBytes(vRight2), [refBytes(instRight)]);
      patchAttached(bytes, 2013.0, 1, (7, 8, 9), [0, 0], []);
      patchAttached(bytes, 2014.0, 2, (0, 0, 0), refBytes(vLeft2), [refBytes(instLeft)]);
      patchAttached(bytes, 2015.0, 4, (0, 0, 0), refBytes(eLeft), [refBytes(instLeft)]);
      patchAttached(bytes, 2016.0, 5, (0.25, 0, 0), refBytes(eLeft), [refBytes(instLeft)]);
      patchAttached(bytes, 2017.0, 3, (0, 0, 0), refBytes(cpointMir), [refBytes(instUscale)]);
      patchAttached(bytes, 2018.0, 7, (0.2, 0.7, 0), refBytes(faceMir), [refBytes(instUscale)]);
      patchAttached(bytes, 2019.0, 2, (0, 0, 0), refBytes(vMir2), [refBytes(9999, large: true)]);
      patchAttached(bytes, 2020.0, 6, (3, 0, 0), refBytes(clineMir), [refBytes(instUscale)]);

      final model = SkpFile.fromBuffer(Uint8List.fromList(bytes)).parse();
      expectTail(model);
      final byText = {for (final d in model.root.dimensions) d.text: d};

      expectPoint(byText['root_component']!.a, (98.0, 201.0, 33.0));
      expectPoint(byText['root_component']!.b, (78.0, 211.0, 63.0));

      final s2 = math.sqrt2 / 2.0;
      expectPoint(byText['root_nested_2lvl']!.a, (-50.0 - 7.0 * s2, 40.0 + 31.0 * s2, 21.0));
      expectPoint(byText['root_nested_2lvl']!.b, (-50.0 + 9.0 * s2, 40.0 + 31.0 * s2, 27.0));

      expectPoint(byText['root_group']!.a, (20.0 + 3.0 * c30 + 5.0 * s30, -26.0, 10.0 - 3.0 * s30 + 5.0 * c30));
      expectPoint(byText['root_group']!.b, (20.0 + 13.0 * c30 + 15.0 * s30, -16.0, 10.0 - 13.0 * s30 + 15.0 * c30));

      expectPoint(byText['root_mirrored_scaled']!.a, (48.0, -14.0, 6.5));
      expectPoint(byText['root_mirrored_scaled']!.b, (28.0, 16.0, 6.5));

      expectPoint(byText['root_uniform_scale']!.a, (27.5, 55.0, 82.5));
      expectPoint(byText['root_uniform_scale']!.b, (52.5, 80.0, 82.5));

      expectPoint(byText['root_two_components']!.a, (98.0, 201.0, 33.0));
      expectPoint(byText['root_two_components']!.b, (293.0, -109.0, 51.0));

      expectPoint(byText['root_mixed_free_comp']!.a, (7.0, 8.0, 9.0));
      expectPoint(byText['root_mixed_free_comp']!.b, (78.0, 211.0, 63.0));

      expectPoint(byText['root_edge_mid_and_param']!.a, (88.0, 206.0, 48.0));
      expectPoint(byText['root_edge_mid_and_param']!.b, (93.0, 203.5, 40.5));

      expectPoint(byText['root_guide_and_face']!.a, (35.0, 62.5, 90.0));
      expectPoint(byText['root_guide_and_face']!.b, (32.5, 72.5, 82.5));

      expect(byText['root_bad_path']!.a, isNull);
      expectPoint(byText['root_bad_path']!.b, (35.0, 55.0, 82.5));

      final outerDef = model.definitions.values.firstWhere((d) => d.name == 'OuterFrame');
      final outerByText = {for (final d in outerDef.dimensions) d.text: d};
      expectPoint(outerByText['outer_to_inner']!.a, (12.0, 19.0, 6.0));
      expectPoint(outerByText['outer_to_inner']!.b, (20.0, 11.0, 12.0));
      expectPoint(outerByText['outer_own_to_inner']!.a, (20.0, 0.0, 0.0));
      expectPoint(outerByText['outer_own_to_inner']!.b, (20.0, 11.0, 12.0));
    });

    test('resolves all 28 classic dimensions in capilla_quiroz_v17.skp (#840)', () {
      final bytes = File('test/fixtures/capilla_quiroz_v17.skp').readAsBytesSync();
      final model = SkpFile.fromBuffer(bytes).parse();
      expect(model.root.dimensions, hasLength(28));
      expect(model.root.dimensions.where((d) => d.a == null || d.b == null), isEmpty);
      const expectedMid = (-312.4080734876256, 19.749055477327147, 39.179562728371565);
      expectPoint(model.root.dimensions[12].b, expectedMid);
      expectPoint(model.root.dimensions[13].a, expectedMid);
    });
  });
}
