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
