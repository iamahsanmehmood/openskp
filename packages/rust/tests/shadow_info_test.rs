//! Shadow and sun settings (`ShadowInfo`) of the model and its scenes, ported from the C++
//! `shadow_info_test.cpp`, plus the 2021+ writer.

use std::path::PathBuf;

use openskp::create::{create, DocumentOptions, FaceOptions, SceneOptions};
use openskp::create_vff::{create_vff, VffCreateOptions, VffSceneOptions};
use openskp::{open_existing, parse_skp, ParseOptions, ShadowInfo, SkpFile, SkpModel};

const EYE: [f64; 3] = [100.0, -100.0, 100.0];
const TARGET: [f64; 3] = [0.0, 0.0, 0.0];
const TRIANGLE: [[f64; 3]; 3] = [[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]];

/// Written and read back with SketchUp 2026's own library, which reports exactly these values.
fn beijing() -> ShadowInfo {
    ShadowInfo {
        display_shadows: true,
        display_north: true,
        display_on_all_faces: false,
        display_on_ground_plane: false,
        edges_cast_shadows: true,
        use_sun_for_all_shading: true,
        daylight_savings: true,
        light: 61,
        dark: 23,
        latitude: 39.9289,
        longitude: 116.3883,
        tz_offset: 8.0,
        north_angle: 30.0,
        shadow_time: 1_794_134_999,
        city: "\u{5317}\u{4eac}".into(),
        country: "\u{4e2d}\u{56fd}".into(),
    }
}

fn sydney() -> ShadowInfo {
    ShadowInfo {
        display_shadows: true,
        display_on_all_faces: true,
        display_on_ground_plane: false,
        use_sun_for_all_shading: true,
        light: 12,
        dark: 34,
        latitude: -33.8688,
        longitude: 151.2093,
        tz_offset: 10.0,
        north_angle: 200.0,
        shadow_time: 1_797_843_600,
        city: "Sydney".into(),
        country: "Australia".into(),
        ..Default::default()
    }
}

fn cpp_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../cpp/tests/fixtures")
        .join(name)
}

fn parse(bytes: &[u8]) -> SkpModel {
    parse_skp(bytes, &ParseOptions::default()).unwrap()
}

#[test]
fn reads_the_model_and_scenes_saved_by_sketchup() {
    for version in ["v6", "2017", "2020", "2021"] {
        let path = cpp_fixture(&format!("sdk_shadow_info_{version}.skp"));
        let model = SkpFile::open(path)
            .unwrap()
            .parse(&ParseOptions::default())
            .unwrap();
        assert_eq!(model.shadow_info, Some(beijing()), "{version}");
        if version == "v6" {
            continue; // its scene records aren't read
        }
        assert_eq!(model.pages.len(), 2, "{version}");
        assert_eq!(model.pages[0].shadow_info, Some(sydney()), "{version}");
        assert_eq!(model.pages[1].shadow_info, None, "{version}");
    }
}

/// Values that make no sense drop the scene's shadows, not the scenes.
#[test]
fn keeps_a_scenes_other_data_when_its_shadows_are_invalid() {
    let mut bytes = std::fs::read(cpp_fixture("sdk_shadow_info_2017.skp")).unwrap();
    let brightness = [12u8, 0, 0, 0, 34, 0, 0, 0]; // the scene's
    let at = bytes.windows(8).position(|w| w == brightness).unwrap();
    bytes[at] = 200;
    let model = parse(&bytes);
    assert_eq!(model.shadow_info, Some(beijing()));
    assert_eq!(model.pages.len(), 2);
    assert_eq!(model.pages[0].name, "One");
    assert_eq!(model.pages[0].shadow_info, None);
}

#[test]
fn reads_a_file_saved_by_the_application() {
    let bytes = std::fs::read(
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/capilla_quiroz_v17.skp"),
    )
    .unwrap();
    let shadow = parse(&bytes).shadow_info.unwrap();
    assert!(shadow.display_shadows);
    assert_eq!(shadow.city, "Barcelona");
    assert_eq!(shadow.shadow_time, 1_472_998_359);
    assert_eq!(shadow.latitude, 41.383);
}

/// A classic file with one scene that has `scene` as its settings and one without its own.
fn write_classic(document: Option<ShadowInfo>, scene: Option<ShadowInfo>) -> Vec<u8> {
    let mut b = create();
    let mut options = DocumentOptions {
        shadow_info: document,
        ..Default::default()
    };
    options.style_items.insert(7011, 1.0); // the byte after next to "Display shadows"
    b.set_document_options(&options).unwrap();
    b.add_face(&TRIANGLE, &FaceOptions::default()).unwrap();
    let with = SceneOptions {
        shadow_info: scene,
        ..Default::default()
    };
    b.add_scene("With", EYE, TARGET, &with).unwrap();
    b.add_scene("Without", EYE, TARGET, &SceneOptions::default())
        .unwrap();
    b.to_bytes().unwrap()
}

fn write_vff(document: Option<ShadowInfo>, scene: Option<ShadowInfo>) -> Vec<u8> {
    let mut b = create_vff(VffCreateOptions::default()).unwrap();
    let options = DocumentOptions {
        shadow_info: document,
        ..Default::default()
    };
    b.set_document_options(Some(&options), 0, 3, &Default::default())
        .unwrap();
    b.add_face(&TRIANGLE, &FaceOptions::default()).unwrap();
    let with = VffSceneOptions {
        shadow_info: scene,
        ..Default::default()
    };
    b.add_scene("With", EYE, TARGET, &with).unwrap();
    b.add_scene("Without", EYE, TARGET, &VffSceneOptions::default())
        .unwrap();
    b.to_bytes().unwrap()
}

#[test]
fn writes_the_model_and_scenes() {
    let classic = parse(&write_classic(Some(beijing()), Some(sydney())));
    assert!(classic.color_by_tag);
    let vff = parse(&write_vff(Some(beijing()), Some(sydney())));
    for model in [classic, vff] {
        assert_eq!(model.shadow_info, Some(beijing()));
        assert_eq!(model.pages.len(), 2);
        assert_eq!(model.pages[0].shadow_info, Some(sydney()));
        assert_eq!(model.pages[1].shadow_info, Some(beijing()));
    }
}

#[test]
fn unset_keeps_the_blank_document() {
    for bytes in [write_classic(None, None), write_vff(None, None)] {
        let shadow = parse(&bytes).shadow_info.unwrap();
        assert!(!shadow.display_shadows);
        assert_eq!(shadow.city, "");
        assert_eq!(shadow.north_angle, 0.0);
    }
}

#[test]
fn refuses_values_out_of_range() {
    let bad = [
        ShadowInfo {
            latitude: 91.0,
            ..beijing()
        },
        ShadowInfo {
            longitude: f64::NAN,
            ..beijing()
        },
        ShadowInfo {
            light: 101,
            ..beijing()
        },
    ];
    for shadow in bad {
        let options = DocumentOptions {
            shadow_info: Some(shadow.clone()),
            ..Default::default()
        };
        let mut classic = create();
        assert!(classic.set_document_options(&options).is_err());
        let scene = SceneOptions {
            shadow_info: Some(shadow.clone()),
            ..Default::default()
        };
        assert!(classic.add_scene("S", EYE, TARGET, &scene).is_err());

        let mut vff = create_vff(VffCreateOptions::default()).unwrap();
        assert!(vff
            .set_document_options(Some(&options), 0, 3, &Default::default())
            .is_err());
        let scene = VffSceneOptions {
            shadow_info: Some(shadow),
            ..Default::default()
        };
        assert!(vff.add_scene("S", EYE, TARGET, &scene).is_err());
    }
}

#[test]
fn editing_keeps_a_turned_north() {
    let path = std::env::temp_dir().join("openskp_rust_shadow_north.skp");
    std::fs::write(&path, write_classic(Some(beijing()), None)).unwrap();
    let mut opened = open_existing(&path).unwrap();
    std::fs::remove_file(&path).unwrap();
    opened
        .builder
        .add_face(
            &[[20.0, 0.0, 0.0], [30.0, 0.0, 0.0], [30.0, 10.0, 0.0]],
            &FaceOptions::default(),
        )
        .unwrap();
    let model = parse(&opened.builder.to_bytes().unwrap());
    assert_eq!(model.shadow_info, Some(beijing()));
}
