use std::path::PathBuf;

use openskp::create::{create, DefinitionOptions, FaceOptions, InstanceOptions, TextOptions};
use openskp::{open_existing, to_rust_code, ParseOptions, SkpFile};

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join(name)
}

#[test]
fn sdk_text_leader_fixtures_match_sketchup_api() {
    for (fixture_name, is_vff) in [
        ("sdk_text_leaders_2017.skp", false),
        ("sdk_text_leaders_2021.skp", true),
    ] {
        let model = SkpFile::open(fixture(fixture_name))
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        let names: Vec<&str> = model.root().texts.iter().map(|t| t.text.as_str()).collect();
        assert_eq!(
            names,
            vec![
                "Free pushpin",
                "Free view",
                "Vertex pushpin",
                "Vertex view",
                "Hidden leader",
                "Screen note",
            ]
        );
        let find = |s: &str| {
            model
                .root()
                .texts
                .iter()
                .find(|t| t.text == s)
                .unwrap_or_else(|| panic!("missing text {s} in {fixture_name}"))
        };

        let fp = find("Free pushpin");
        assert_eq!(fp.point, Some([100.0, 50.0, 20.0]));
        assert_eq!(fp.leader, Some([130.0, 60.0, 45.0]));
        assert_eq!(fp.label_point, Some([130.0, 60.0, 45.0]));
        assert_eq!((fp.leader_type, fp.arrow_type), (2, 3));

        let fv = find("Free view");
        assert_eq!(fv.point, Some([30.0, -10.0, 5.0]));
        assert_eq!(fv.leader, Some([25.0, 18.0, 0.0]));
        assert_eq!(fv.label_point, Some([25.0, 18.0, 0.0]));
        assert_eq!((fv.leader_type, fv.arrow_type), (1, 1));

        let vp = find("Vertex pushpin");
        assert_eq!(vp.point, Some([20.0, 30.0, 0.0]));
        assert_eq!(vp.leader, Some([-12.0, 15.0, 22.0]));
        assert_eq!(vp.label_point, Some([-12.0, 15.0, 22.0]));
        assert_eq!((vp.leader_type, vp.arrow_type), (2, 4));

        let vv = find("Vertex view");
        assert_eq!(vv.point, Some([20.0, 0.0, 0.0]));
        assert_eq!(vv.leader, Some([16.0, -9.0, 0.0]));
        assert_eq!(vv.label_point, Some([16.0, -9.0, 0.0]));
        assert_eq!((vv.leader_type, vv.arrow_type), (1, 2));

        let hid = find("Hidden leader");
        assert_eq!(hid.point, Some([40.0, 15.0, 8.0]));
        assert_eq!(hid.leader, Some([10.0, 20.0, 30.0]));
        assert_eq!(hid.label_point, Some([10.0, 20.0, 30.0]));
        assert_eq!((hid.leader_type, hid.arrow_type), (0, 3));

        let scr = find("Screen note");
        assert_eq!(scr.point, if is_vff { None } else { Some([0.0, 0.0, 0.0]) });
        assert_eq!(scr.leader, Some([0.0, 0.0, 0.0]));
        assert_eq!(scr.label_point, Some([0.0, 0.0, 0.0]));
        assert_eq!(scr.screen_position, Some([0.25, 0.75]));
        assert_eq!((scr.leader_type, scr.arrow_type), (0, 0));
    }
}

#[test]
fn writer_and_open_existing_store_leader_vector_directly() {
    let mut b = create();
    let sub = {
        let mut def = b
            .add_component_definition("Sub", &DefinitionOptions::default())
            .unwrap();
        def.add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
        def.add_text(
            "comp_pin",
            [5.0, 6.0, 7.0],
            [-3.0, 4.0, 9.0],
            &TextOptions::default(),
        )
        .unwrap();
        def.close().unwrap()
    };
    b.add_instance(
        sub,
        &InstanceOptions {
            translation: [50.0, 0.0, 0.0],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [20.0, 0.0, 0.0],
            [20.0, 20.0, 0.0],
            [0.0, 20.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_text("pin", [100.0, 50.0, 20.0], [130.0, 60.0, 45.0])
        .unwrap();
    b.add_text_with_options(
        "view",
        [30.0, -10.0, 5.0],
        [25.0, 18.0, 0.0],
        &TextOptions {
            leader_type: 1,
            arrow_type: 1,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_text_with_options(
        "hidden_disp",
        [40.0, 15.0, 8.0],
        [10.0, 20.0, 30.0],
        &TextOptions {
            display_leader: false,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_text_with_options(
        "screen",
        [0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0],
        &TextOptions {
            screen_position: Some([0.25, 0.75]),
            ..Default::default()
        },
    )
    .unwrap();

    let raw = b.to_bytes().unwrap();
    let model = SkpFile::from_buffer(raw.clone())
        .parse(&ParseOptions::default())
        .unwrap();
    let find = |s: &str| model.root().texts.iter().find(|t| t.text == s).unwrap();

    assert_eq!(find("pin").point, Some([100.0, 50.0, 20.0]));
    assert_eq!(find("pin").leader, Some([130.0, 60.0, 45.0]));
    assert_eq!(find("pin").label_point, Some([130.0, 60.0, 45.0]));
    assert_eq!(find("view").leader, Some([25.0, 18.0, 0.0]));
    assert_eq!(find("view").leader_type, 1);
    assert_eq!(find("hidden_disp").leader, Some([10.0, 20.0, 30.0]));
    assert!(!find("hidden_disp").display_leader);
    assert_eq!(find("screen").screen_position, Some([0.25, 0.75]));

    let sub_def = model
        .definitions
        .values()
        .find(|d| d.name == "Sub")
        .unwrap();
    assert_eq!(sub_def.texts.len(), 1);
    assert_eq!(sub_def.texts[0].point, Some([5.0, 6.0, 7.0]));
    assert_eq!(sub_def.texts[0].leader, Some([-3.0, 4.0, 9.0]));

    let tmp_path = std::env::temp_dir().join("openskp_rust_leader_test.skp");
    std::fs::write(&tmp_path, &raw).unwrap();
    let mut edited = open_existing(&tmp_path).unwrap();
    let _ = std::fs::remove_file(&tmp_path);
    edited
        .builder
        .add_text("after_edit", [100.0, 50.0, 20.0], [130.0, 60.0, 45.0])
        .unwrap();
    let edited_model = SkpFile::from_buffer(edited.builder.to_bytes().unwrap())
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(edited_model.root().texts.len(), 1);
    assert_eq!(edited_model.root().texts[0].text, "after_edit");
    assert_eq!(
        edited_model.root().texts[0].point,
        Some([100.0, 50.0, 20.0])
    );
    assert_eq!(
        edited_model.root().texts[0].leader,
        Some([130.0, 60.0, 45.0])
    );
    assert!(!to_rust_code(&edited_model).contains("add_text"));
}

fn on_saved_view(model: &openskp::SkpModel, leader: [f64; 3]) -> [f64; 3] {
    let cam = model.camera.expect("camera");
    let unit = |a: [f64; 3]| {
        let len = (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt();
        [a[0] / len, a[1] / len, a[2] / len]
    };
    let cross = |a: [f64; 3], b: [f64; 3]| {
        [
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        ]
    };
    let sight = unit([
        cam.target[0] - cam.eye[0],
        cam.target[1] - cam.eye[1],
        cam.target[2] - cam.eye[2],
    ]);
    let right = unit(cross(sight, cam.up));
    let up = cross(right, sight);
    [
        leader[0] * right[0] + leader[1] * up[0],
        leader[0] * right[1] + leader[1] * up[1],
        leader[0] * right[2] + leader[1] * up[2],
    ]
}

fn assert_near3(actual: Option<[f64; 3]>, expected: [f64; 3], tol: f64) {
    let a = actual.expect("point/leader");
    for axis in 0..3 {
        assert!(
            (a[axis] - expected[axis]).abs() <= tol,
            "axis {axis}: got {}, expected {}",
            a[axis],
            expected[axis]
        );
    }
}

#[test]
fn attached_labels_and_leaders_match_sketchup() {
    for name in ["text_labels_2018.skp", "text_labels_2027.skp"] {
        let model = SkpFile::open(fixture(name))
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        assert_eq!(model.root().texts.len(), 4, "{name}");
        let cam = model.camera.expect("camera");
        assert_near3(Some(cam.eye), [189.1816, -240.1043, 74.0176], 1e-3);
        assert!(!cam.parallel, "{name}");
        assert!((cam.fov - 35.0).abs() <= 1e-6, "{name}");

        let find = |s: &str| {
            model
                .root()
                .texts
                .iter()
                .find(|t| t.text == s)
                .unwrap_or_else(|| panic!("missing {s} in {name}"))
        };

        assert_near3(find("Free view").point, [30.0, 0.0, 0.0], 1e-3);
        assert_near3(find("Free pin").point, [40.0, -20.0, 5.0], 1e-3);
        assert_near3(find("Attached view").point, [110.0, 66.3205, 21.7321], 1e-3);
        assert_near3(find("Attached pin").point, [110.0, 66.3205, 21.7321], 1e-3);

        assert_eq!(find("Free pin").leader_type, 2);
        assert_near3(find("Free pin").leader, [-10.0, -5.0, 30.0], 1e-3);
        assert_near3(find("Attached pin").leader, [12.0, -8.0, 18.0], 1e-3);

        assert_eq!(find("Free view").leader_type, 1);
        assert_near3(
            Some(on_saved_view(&model, find("Free view").leader.unwrap())),
            [5.4023, 5.5902, 14.9105],
            1e-3,
        );
        assert_near3(
            Some(on_saved_view(&model, find("Attached view").leader.unwrap())),
            [6.476, 8.0151, 27.257],
            1e-3,
        );
    }
}

#[test]
fn classic_parallel_saved_camera_is_read() {
    let classic = SkpFile::open(fixture("classic_scenes_2018.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let cam = classic.camera.expect("camera");
    assert_eq!(cam.eye, [50.0, 30.0, 400.0]);
    assert_eq!(cam.target, [50.0, 30.0, 0.0]);
    assert!(cam.parallel);
    assert!((cam.ortho_height - 150.0).abs() <= 1e-6);
}
