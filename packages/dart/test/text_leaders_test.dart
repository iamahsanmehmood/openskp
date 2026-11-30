import 'dart:io';

import 'package:openskp/openskp.dart';
import 'package:test/test.dart';

void main() {
  group('TextEntity.leader and writer leader storage', () {
    for (final (fixtureName, isVff) in const [
      ('sdk_text_leaders_2017.skp', false),
      ('sdk_text_leaders_2021.skp', true),
    ]) {
      test('matches SketchUpAPI on $fixtureName', () {
        final model = SkpFile.open('test/fixtures/$fixtureName').parse();
        final byText = {for (final t in model.root.texts) t.text: t};
        expect(byText.keys.toList(), equals([
          'Free pushpin',
          'Free view',
          'Vertex pushpin',
          'Vertex view',
          'Hidden leader',
          'Screen note',
        ]));

        final fp = byText['Free pushpin']!;
        expect(fp.point, equals((100.0, 50.0, 20.0)));
        expect(fp.leader, equals((130.0, 60.0, 45.0)));
        expect(fp.labelPoint, equals((130.0, 60.0, 45.0)));
        expect(fp.leaderType, equals(2));
        expect(fp.arrowType, equals(3));

        final fv = byText['Free view']!;
        expect(fv.point, equals((30.0, -10.0, 5.0)));
        expect(fv.leader, equals((25.0, 18.0, 0.0)));
        expect(fv.labelPoint, equals((25.0, 18.0, 0.0)));
        expect(fv.leaderType, equals(1));
        expect(fv.arrowType, equals(1));

        final vp = byText['Vertex pushpin']!;
        expect(vp.point, equals((20.0, 30.0, 0.0)));
        expect(vp.leader, equals((-12.0, 15.0, 22.0)));
        expect(vp.labelPoint, equals((-12.0, 15.0, 22.0)));
        expect(vp.leaderType, equals(2));
        expect(vp.arrowType, equals(4));

        final vv = byText['Vertex view']!;
        expect(vv.point, equals((20.0, 0.0, 0.0)));
        expect(vv.leader, equals((16.0, -9.0, 0.0)));
        expect(vv.labelPoint, equals((16.0, -9.0, 0.0)));
        expect(vv.leaderType, equals(1));
        expect(vv.arrowType, equals(2));

        final hid = byText['Hidden leader']!;
        expect(hid.point, equals((40.0, 15.0, 8.0)));
        expect(hid.leader, equals((10.0, 20.0, 30.0)));
        expect(hid.labelPoint, equals((10.0, 20.0, 30.0)));
        expect(hid.leaderType, equals(0));
        expect(hid.arrowType, equals(3));

        final scr = byText['Screen note']!;
        expect(scr.point, equals(isVff ? null : (0.0, 0.0, 0.0)));
        expect(scr.leader, equals((0.0, 0.0, 0.0)));
        expect(scr.labelPoint, equals((0.0, 0.0, 0.0)));
        expect(scr.screenPosition, equals((0.25, 0.75)));
        expect(scr.leaderType, equals(0));
        expect(scr.arrowType, equals(0));
      });
    }

    test('stores leader directly in create() and openExisting()', () {
      final builder = create();
      final sub = builder.addComponentDefinition('Sub', (def) {
        def.addFace(const [
          (0.0, 0.0, 0.0),
          (10.0, 0.0, 0.0),
          (10.0, 10.0, 0.0),
          (0.0, 10.0, 0.0),
        ]);
        def.addText('comp_pin', (5.0, 6.0, 7.0), leader: (-3.0, 4.0, 9.0));
      });
      builder.addInstance(sub, translation: (50.0, 0.0, 0.0));
      builder.addFace(const [
        (0.0, 0.0, 0.0),
        (20.0, 0.0, 0.0),
        (20.0, 20.0, 0.0),
        (0.0, 20.0, 0.0),
      ]);
      builder.addText('pin', (100.0, 50.0, 20.0), leader: (130.0, 60.0, 45.0));
      builder.addText(
        'view',
        (30.0, -10.0, 5.0),
        leader: (25.0, 18.0, 0.0),
        leaderType: 1,
        arrowType: 1,
      );
      builder.addText(
        'hidden_disp',
        (40.0, 15.0, 8.0),
        leader: (10.0, 20.0, 30.0),
        displayLeader: false,
      );
      builder.addText(
        'screen',
        (0.0, 0.0, 0.0),
        leader: (0.0, 0.0, 0.0),
        screenPosition: (0.25, 0.75),
      );

      final bytes = builder.toBytes();
      final model = SkpFile.fromBuffer(bytes).parse();
      final byText = {for (final t in model.root.texts) t.text: t};

      expect(byText['pin']!.point, equals((100.0, 50.0, 20.0)));
      expect(byText['pin']!.leader, equals((130.0, 60.0, 45.0)));
      expect(byText['pin']!.labelPoint, equals((130.0, 60.0, 45.0)));
      expect(byText['view']!.leader, equals((25.0, 18.0, 0.0)));
      expect(byText['view']!.leaderType, equals(1));
      expect(byText['hidden_disp']!.leader, equals((10.0, 20.0, 30.0)));
      expect(byText['hidden_disp']!.displayLeader, isFalse);
      expect(byText['screen']!.screenPosition, equals((0.25, 0.75)));

      final subDef =
          model.definitions.values.singleWhere((d) => d.name == 'Sub');
      expect(subDef.texts, hasLength(1));
      expect(subDef.texts[0].point, equals((5.0, 6.0, 7.0)));
      expect(subDef.texts[0].leader, equals((-3.0, 4.0, 9.0)));

      final tmpDir = Directory.systemTemp.createTempSync('openskp_leader_');
      try {
        final srcPath = '${tmpDir.path}/src.skp';
        File(srcPath).writeAsBytesSync(bytes);
        final edited = openExisting(srcPath);
        edited.builder.addText(
          'after_edit',
          (100.0, 50.0, 20.0),
          leader: (130.0, 60.0, 45.0),
        );
        final editedModel =
            SkpFile.fromBuffer(edited.builder.toBytes()).parse();
        expect(
          editedModel.root.texts.map((t) => t.text).toList(),
          equals(['after_edit']),
        );
        expect(editedModel.root.texts[0].point, equals((100.0, 50.0, 20.0)));
        expect(editedModel.root.texts[0].leader, equals((130.0, 60.0, 45.0)));
        expect(toDartCode(editedModel), isNot(contains('addText')));
      } finally {
        tmpDir.deleteSync(recursive: true);
      }
    });
  });
}
