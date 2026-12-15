import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

void main() {
  group('Classic polyline speed and edge reuse', () {
    test('preserves edge reuse and curve runs on overlapping polylines', () {
      final b = create();
      b.addFace([
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
      ]);
      b.addPolyline([
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (30.0, 0.0, 0.0),
      ]);
      b.addPolyline(
        [
          (0.0, 20.0, 0.0),
          (10.0, 20.0, 0.0),
          (10.0, 10.0, 0.0),
          (0.0, 10.0, 0.0),
        ],
        closed: true,
      );
      b.addPolyline([
        (1.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (3.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (4.0, 0.0, 0.0),
      ]);

      final model = SkpFile.fromBuffer(b.toBytes()).parse();
      expect(model.root.edges.length, equals(12));
      final curves = model.root.edges.values
          .map((e) => e.curveId)
          .whereType<int>()
          .toSet();
      expect(curves.length, equals(3));
    });

    test('writes 6,000 polylines linearly without quadratic edge copying', () {
      final sw = Stopwatch()..start();
      final b = create();
      for (var i = 0; i < 5000; i++) {
        b.addPolyline([(i.toDouble(), 0.0, 0.0), (i.toDouble(), 1.0, 0.0)]);
      }
      for (var i = 0; i < 1000; i++) {
        b.addPolyline([
          (i.toDouble(), 10.0, 0.0),
          (i.toDouble(), 11.0, 0.0),
          (i.toDouble() + 0.5, 11.0, 0.0),
        ]);
      }
      final bytes = b.toBytes();
      sw.stop();
      expect(sw.elapsedMilliseconds, lessThan(10000));
      expect(SkpFile.fromBuffer(bytes).parse().root.edges.length, equals(7000));
    });
  });
}
