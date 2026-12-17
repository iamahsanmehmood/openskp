import 'package:openskp/openskp.dart';
import 'package:openskp_fragments/openskp_fragments.dart';
import 'package:openskp_fragments/src/fragments_fb/fragments_generated.dart' as ffb;
import 'package:test/test.dart';

List<String> _collectNames(InstancedNode node) {
  final names = <String>[node.name];
  for (final child in node.children) {
    names.addAll(_collectNames(child));
  }
  return names;
}

void main() {
  group('Fragments hidden node filtering', () {
    for (final fixture in ['instanced_hidden_vff.skp', 'instanced_hidden_classic.skp']) {
      test('omits hidden nodes by default and restores them with includeHidden on $fixture', () {
        final scene = SkpFile.open('../dart/test/fixtures/$fixture').buildInstancedScene();

        final fragVisBytes = toFragments(scene, const FragmentExportOptions(raw: true));
        final fragAllBytes = toFragments(
          scene,
          const FragmentExportOptions(raw: true, includeHidden: true),
        );

        final fragVis = fromFragments(fragVisBytes);
        final fragAll = fromFragments(fragAllBytes);

        final visNames = _collectNames(fragVis.sceneHierarchy);
        final allNames = _collectNames(fragAll.sceneHierarchy);

        expect(visNames, contains('VisibleComp'));
        expect(visNames, contains('NestedVisible'));
        expect(visNames, isNot(contains('HiddenComp')));
        expect(visNames, isNot(contains('HiddenGroup')));
        expect(visNames, isNot(contains('NestedHidden')));
        expect(visNames, isNot(contains('NestedHiddenGroup')));

        expect(allNames, contains('HiddenComp'));
        expect(allNames, contains('HiddenGroup'));
        expect(allNames, contains('NestedHidden'));
        expect(allNames, contains('NestedHiddenGroup'));
      });
    }

    test('omits hidden-only shells and materials', () {
      final b = create();
      final visMat = b.addMaterial('VisColor', [40, 180, 60]);
      final hidMat = b.addMaterial('HidColor', [220, 40, 40]);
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

      final scene = SkpFile.fromBuffer(b.toBytes()).buildInstancedScene();
      final rawVis = toFragments(scene, const FragmentExportOptions(raw: true));
      final rawAll = toFragments(
        scene,
        const FragmentExportOptions(raw: true, includeHidden: true),
      );

      final mVis = ffb.Model(rawVis);
      final mAll = ffb.Model(rawAll);
      expect(mVis.localIds?.length, equals(1));
      expect(mVis.meshes?.shells?.length, equals(1));
      expect(mVis.meshes?.materials?.length, equals(1));
      expect(mAll.localIds?.length, equals(2));
      expect(mAll.meshes?.shells?.length, equals(2));
      expect(mAll.meshes?.materials?.length, equals(2));
    });

    test('far_loose_edges_2017.skp is byte-for-byte identical', () {
      final scene = SkpFile.open('../dart/test/fixtures/far_loose_edges_2017.skp')
          .buildInstancedScene();
      final fragDefault = toFragments(scene, const FragmentExportOptions(raw: true));
      final fragInclude = toFragments(
        scene,
        const FragmentExportOptions(raw: true, includeHidden: true),
      );
      expect(fragDefault, equals(fragInclude));
    });
  });
}
