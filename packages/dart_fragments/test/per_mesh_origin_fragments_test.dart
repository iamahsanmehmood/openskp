import 'package:openskp/openskp.dart';
import 'package:openskp_fragments/openskp_fragments.dart';
import 'package:test/test.dart';

const double _inchesPerMetre = 1.0 / 0.0254;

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

void main() {
  test('#903 Fragments keeps nested Inner in place under far Outer', () {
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

    final scene = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
    final rt = fromFragments(toFragments(scene));
    final resById = {for (final r in rt.meshResources) r.id: r};
    final boundsByName = <String, (double, double)>{};

    void walk(InstancedNode node) {
      final res = node.meshResourceId != null ? resById[node.meshResourceId] : null;
      if (res != null) {
        var lo = double.infinity, hi = double.negativeInfinity;
        final m = node.matrix;
        for (final p in res.primitives) {
          for (var i = 0; i < p.positions.length; i += 3) {
            final wx = m[0] * p.positions[i] + m[4] * p.positions[i + 1] + m[8] * p.positions[i + 2] + m[12];
            if (wx < lo) lo = wx;
            if (wx > hi) hi = wx;
          }
        }
        boundsByName[node.name] = (lo, hi);
      }
      for (final ch in node.children) {
        walk(ch);
      }
    }

    walk(rt.sceneHierarchy);
    expect(boundsByName['OuterInst']!.$1, closeTo(1000.0, 1e-3));
    expect(boundsByName['OuterInst']!.$2, closeTo(1001.0, 1e-3));
    expect(boundsByName['InnerInst']!.$1, closeTo(5.0, 1e-3));
    expect(boundsByName['InnerInst']!.$2, closeTo(6.0, 1e-3));
  });
}
