// The material painted on a text label or a dimension, which gives it its color in SketchUp.
//
// Fixtures annotation_colors_2018.skp and annotation_colors_2027.skp: one model built in SketchUp
// 2027 through its Ruby API and saved in the SketchUp 2018 (classic) and the current format. At
// the root: a rectangle, the labels "red label" (material "Label Red", 218, 0, 0) and "plain
// label", and two dimensions, the first with the material "Dimension Green" (14, 137, 30).
// SketchUp gives the label and the dimension that were not painted a material of their own,
// named "*", with its default annotation color (63, 63, 63). No private content.
import 'package:openskp/openskp.dart';
import 'package:path/path.dart' as p;
import 'package:test/test.dart';

String _fixture(String name) => p.join('test', 'fixtures', name);

Material? _material(SkpModel model, int? id) {
  if (id == null) return null;
  for (final candidate in model.materials) {
    if (candidate.id == id) return candidate;
  }
  return null;
}

void main() {
  group('AnnotationMaterials', () {
    test('reads the material of labels and dimensions in both formats', () {
      for (final name in [
        'annotation_colors_2018.skp',
        'annotation_colors_2027.skp',
      ]) {
        final model = SkpFile.open(_fixture(name)).parse();
        final root = model.root;

        expect(root.texts.length, 2, reason: name);
        expect(root.texts[0].text, 'red label', reason: name);
        final red = _material(model, root.texts[0].materialId);
        expect(red, isNotNull, reason: name);
        expect(model.materialsById[root.texts[0].materialId], same(red),
            reason: name);
        expect(red!.name, 'Label Red', reason: name);
        expect(red.color, (218, 0, 0, 255), reason: name);
        expect(root.texts[1].text, 'plain label', reason: name);
        final plain = _material(model, root.texts[1].materialId);
        expect(plain, isNotNull, reason: name);
        expect(model.materialsById[root.texts[1].materialId], same(plain),
            reason: name);
        expect(plain!.name, '*', reason: name);
        expect(plain.color, (63, 63, 63, 255), reason: name);

        expect(root.dimensions.length, 2, reason: name);
        final green = _material(model, root.dimensions[0].materialId);
        expect(green, isNotNull, reason: name);
        expect(model.materialsById[root.dimensions[0].materialId], same(green),
            reason: name);
        expect(green!.name, 'Dimension Green', reason: name);
        expect(green.color, (14, 137, 30, 255), reason: name);
        final unpainted = _material(model, root.dimensions[1].materialId);
        expect(unpainted, isNotNull, reason: name);
        expect(model.materialsById[root.dimensions[1].materialId],
            same(unpainted),
            reason: name);
        expect(unpainted!.name, '*', reason: name);
        expect(unpainted.color, (63, 63, 63, 255), reason: name);

        if (model.dimensions.isNotEmpty) {
          expect(model.dimensions.length, 2, reason: name);
          expect(model.dimensions[0].materialId, root.dimensions[0].materialId,
              reason: name);
          expect(model.dimensions[1].materialId, root.dimensions[1].materialId,
              reason: name);
        }
      }
    });

    test('leaves materialId unset when unpainted', () {
      final builder = create();
      builder.addText('Note', (0.0, 0.0, 0.0), leader: (5.0, 5.0, 0.0));
      builder.addDimension((0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
          offsetVector: (0.0, 3.0, 0.0));
      final model = SkpFile.fromBuffer(builder.toBytes()).parse();
      expect(model.root.texts.length, 1);
      expect(model.root.texts[0].materialId, isNull);
      expect(model.root.dimensions.length, 1);
      expect(model.root.dimensions[0].materialId, isNull);
    });
  });
}
