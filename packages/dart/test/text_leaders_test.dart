import 'dart:io';
import 'dart:math' as math;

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

    (double, double, double) onSavedView(
      SkpModel model,
      (double, double, double) leader,
    ) {
      final cam = model.camera!;
      (double, double, double) unit((double, double, double) v) {
        final len = math.sqrt(v.$1 * v.$1 + v.$2 * v.$2 + v.$3 * v.$3);
        return (v.$1 / len, v.$2 / len, v.$3 / len);
      }

      (double, double, double) cross(
        (double, double, double) a,
        (double, double, double) b,
      ) => (
        a.$2 * b.$3 - a.$3 * b.$2,
        a.$3 * b.$1 - a.$1 * b.$3,
        a.$1 * b.$2 - a.$2 * b.$1,
      );

      final sight = unit((
        cam.target.$1 - cam.eye.$1,
        cam.target.$2 - cam.eye.$2,
        cam.target.$3 - cam.eye.$3,
      ));
      final right = unit(cross(sight, cam.up));
      final up = cross(right, sight);
      return (
        leader.$1 * right.$1 + leader.$2 * up.$1,
        leader.$1 * right.$2 + leader.$2 * up.$2,
        leader.$1 * right.$3 + leader.$2 * up.$3,
      );
    }

    void expectNear3(
      (double, double, double)? actual,
      (double, double, double) expected, [
      double tol = 1e-3,
    ]) {
      expect(actual, isNotNull);
      expect(actual!.$1, closeTo(expected.$1, tol));
      expect(actual.$2, closeTo(expected.$2, tol));
      expect(actual.$3, closeTo(expected.$3, tol));
    }

    for (final name in const ['text_labels_2018.skp', 'text_labels_2027.skp']) {
      test('resolves nested component vertex labels and leaders on $name', () {
        final model = SkpFile.open('test/fixtures/$name').parse();
        expect(model.root.texts, hasLength(4));
        expect(model.camera, isNotNull);
        expectNear3(model.camera!.eye, (189.1816, -240.1043, 74.0176));
        expect(model.camera!.parallel, isFalse);
        expect(model.camera!.fov, closeTo(35.0, 1e-6));

        final byText = {for (final t in model.root.texts) t.text: t};
        expectNear3(byText['Free view']!.point, (30.0, 0.0, 0.0));
        expectNear3(byText['Free pin']!.point, (40.0, -20.0, 5.0));
        expectNear3(
          byText['Attached view']!.point,
          (110.0, 66.3205, 21.7321),
        );
        expectNear3(
          byText['Attached pin']!.point,
          (110.0, 66.3205, 21.7321),
        );

        expect(byText['Free pin']!.leaderType, equals(2));
        expectNear3(byText['Free pin']!.leader, (-10.0, -5.0, 30.0));
        expectNear3(byText['Attached pin']!.leader, (12.0, -8.0, 18.0));

        expect(byText['Free view']!.leaderType, equals(1));
        expectNear3(
          onSavedView(model, byText['Free view']!.leader!),
          (5.4023, 5.5902, 14.9105),
        );
        expectNear3(
          onSavedView(model, byText['Attached view']!.leader!),
          (6.476, 8.0151, 27.257),
        );
      });
    }

    test('reads classic parallel and VFF saved views', () {
      final classic = SkpFile.open('test/fixtures/classic_scenes_2018.skp').parse();
      expect(classic.camera, isNotNull);
      expect(classic.camera!.eye, equals((50.0, 30.0, 400.0)));
      expect(classic.camera!.target, equals((50.0, 30.0, 0.0)));
      expect(classic.camera!.parallel, isTrue);
      expect(classic.camera!.orthoHeight, closeTo(150.0, 1e-6));

      final vff = SkpFile.open('test/fixtures/Untitled.skp').parse();
      expect(vff.camera, isNotNull);
      expectNear3(vff.camera!.eye, (452.09, -974.12, 367.93), 0.01);
      expect(vff.camera!.target.$1, closeTo(226.24, 0.01));
      expect(vff.camera!.parallel, isFalse);
      expect(vff.camera!.fov, closeTo(35.0, 1e-6));
    });
  });
}
