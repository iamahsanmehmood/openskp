use std::collections::BTreeMap;

use openskp::create::*;
use openskp::create_vff::{create_vff, VffCameraOptions, VffCreateOptions};
use openskp::{parse_skp, ParseOptions, ViewCamera};

const SQUARE: [Point3; 4] = [
    [0.0, 0.0, 0.0],
    [100.0, 0.0, 0.0],
    [100.0, 100.0, 0.0],
    [0.0, 100.0, 0.0],
];

fn start_camera(bytes: &[u8]) -> ViewCamera {
    parse_skp(bytes, &ParseOptions::default())
        .unwrap()
        .camera
        .expect("start camera")
}

fn two_layer_model() -> (SkpBuilder, i32, i32) {
    let mut b = create();
    let wood = b.add_material("Wood", [200, 160, 120], None).unwrap();
    let roof = b.add_layer("Roof", &LayerOptions::default()).unwrap();
    let plan = b
        .add_layer(
            "Plan",
            &LayerOptions {
                hidden: true,
                ..Default::default()
            },
        )
        .unwrap();
    {
        let mut g = b
            .add_group(&GroupOptions {
                name: Some("Roof".to_owned()),
                layer: Some(roof),
                ..Default::default()
            })
            .unwrap();
        g.add_face(
            &SQUARE,
            &FaceOptions {
                material: Some(wood),
                ..Default::default()
            },
        )
        .unwrap();
        g.close().unwrap();
    }
    {
        let mut g = b
            .add_group(&GroupOptions {
                name: Some("Plan".to_owned()),
                layer: Some(plan),
                ..Default::default()
            })
            .unwrap();
        let shifted: Vec<Point3> = SQUARE.iter().map(|p| [p[0] + 300.0, p[1], p[2]]).collect();
        g.add_face(
            &shifted,
            &FaceOptions {
                material: Some(wood),
                ..Default::default()
            },
        )
        .unwrap();
        g.close().unwrap();
    }
    (b, roof, plan)
}

#[test]
fn add_scene_round_trips_cameras_hidden_layers_and_selection() {
    let (mut b, roof, plan) = two_layer_model();
    b.add_scene(
        "Roof",
        [-200.0, -400.0, 150.0],
        [50.0, 50.0, 0.0],
        &SceneOptions {
            hidden_layers: vec![plan],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "Plan",
        [350.0, 50.0, 1000.0],
        [350.0, 50.0, 0.0],
        &SceneOptions {
            perspective: false,
            ortho_height: 150.0,
            hidden_layers: vec![roof, plan, roof],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "Both",
        [0.0, -500.0, 300.0],
        [150.0, 50.0, 0.0],
        &SceneOptions {
            up: Some([0.0, 0.0, 1.0]),
            fov: 50.0,
            ..Default::default()
        },
    )
    .unwrap();

    let model = parse_skp(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap();
    let names: Vec<&str> = model.pages.iter().map(|p| p.name.as_str()).collect();
    let selected: Vec<bool> = model.pages.iter().map(|p| p.selected).collect();
    assert_eq!(names, vec!["Roof", "Plan", "Both"]);
    assert_eq!(selected, vec![true, false, false]);

    let roof_scene = &model.pages[0];
    assert_eq!(roof_scene.eye, Some([-200.0, -400.0, 150.0]));
    assert_eq!(roof_scene.target, Some([50.0, 50.0, 0.0]));
    assert!(!roof_scene.parallel);
    assert!((roof_scene.fov - 35.0).abs() < 1e-9);
    assert_eq!(roof_scene.hidden_layers, vec!["Plan"]);
    let up = roof_scene.up.expect("default up present");
    let dot = 250.0 * up[0] + 450.0 * up[1] - 150.0 * up[2];
    assert!(dot.abs() < 1e-9);
    assert!(up[2] > 0.0);

    let plan_scene = &model.pages[1];
    assert!(plan_scene.parallel);
    assert!((plan_scene.ortho_height - 150.0).abs() < 1e-9);
    assert_eq!(plan_scene.up, Some([0.0, 1.0, 0.0]));
    assert_eq!(plan_scene.hidden_layers, vec!["Roof", "Plan"]);

    let both_scene = &model.pages[2];
    assert!(!both_scene.parallel);
    assert!((both_scene.fov - 50.0).abs() < 1e-9);
    assert_eq!(both_scene.up, Some([0.0, 0.0, 1.0]));
    assert!(both_scene.hidden_layers.is_empty());
}

fn replace_once(data: &mut [u8], old: &[u8], new: &[u8]) {
    assert_eq!(old.len(), new.len());
    let hits: Vec<usize> = data
        .windows(old.len())
        .enumerate()
        .filter(|(_, w)| *w == old)
        .map(|(i, _)| i)
        .collect();
    assert_eq!(hits.len(), 1);
    data[hits[0]..hits[0] + new.len()].copy_from_slice(new);
}

// SketchUp 2017 writes the layout the writer does, but declares schema 12 for
// CViewPage and 1 for CSkpStyle; scenes an extension made carry every bit of
// PAGE_USE_ALL (ingelibre/ingetrazo#1951).
#[test]
fn scenes_saved_by_sketchup_2017_itself_are_read() {
    let (mut b, roof, plan) = two_layer_model();
    for (name, eye, hidden) in [
        ("Front", [-200.0, -400.0, 150.0], plan),
        ("Back", [0.0, -500.0, 300.0], roof),
    ] {
        b.add_scene(
            name,
            eye,
            [50.0, 50.0, 0.0],
            &SceneOptions {
                hidden_layers: vec![hidden],
                ..Default::default()
            },
        )
        .unwrap();
    }
    let mut data = b.to_bytes().unwrap();
    replace_once(
        &mut data,
        b"\xff\xff\x0d\x00\x09\x00CViewPage",
        b"\xff\xff\x0c\x00\x09\x00CViewPage",
    );
    replace_once(
        &mut data,
        b"\xff\xff\x02\x00\x09\x00CSkpStyle",
        b"\xff\xff\x01\x00\x09\x00CSkpStyle",
    );
    for name in ["Front", "Back"] {
        let mut head = vec![0xff, 0xfe, 0xff, name.len() as u8];
        head.extend(name.encode_utf16().flat_map(u16::to_le_bytes));
        head.extend([0xff, 0xfe, 0xff, 0x00]);
        let old = [head.as_slice(), &0x7Fu32.to_le_bytes()].concat();
        let new = [head.as_slice(), &0xFFFu32.to_le_bytes()].concat();
        replace_once(&mut data, &old, &new);
    }

    let model = parse_skp(&data, &ParseOptions::default()).unwrap();
    assert_eq!(model.pages.len(), 2);
    let (front, back) = (&model.pages[0], &model.pages[1]);
    assert_eq!((front.name.as_str(), back.name.as_str()), ("Front", "Back"));
    assert_eq!(front.eye, Some([-200.0, -400.0, 150.0]));
    assert_eq!(back.eye, Some([0.0, -500.0, 300.0]));
    assert_eq!(front.hidden_layers, vec!["Plan"]);
    assert_eq!(back.hidden_layers, vec!["Roof"]);
    assert_eq!(front.capture_flags, Some(0xFFF));
    assert_eq!(back.capture_flags, Some(0xFFF));
    assert!(front.selected && !back.selected);
}

#[test]
fn add_scene_handles_slots_past_short_ref_boundary() {
    let (mut b, roof, plan) = two_layer_model();
    for k in 0..2400 {
        let ox = 150.0 * (k % 60) as f64;
        let oy = 150.0 * (k / 60) as f64;
        let pts: Vec<Point3> = SQUARE
            .iter()
            .map(|p| [p[0] + ox, p[1] + oy, p[2] - 50.0])
            .collect();
        b.add_face(&pts, &FaceOptions::default()).unwrap();
    }
    b.add_scene(
        "A",
        [-200.0, -400.0, 150.0],
        [50.0, 50.0, 0.0],
        &SceneOptions {
            hidden_layers: vec![plan],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "B",
        [0.0, -500.0, 300.0],
        [150.0, 50.0, 0.0],
        &SceneOptions {
            hidden_layers: vec![roof],
            ..Default::default()
        },
    )
    .unwrap();
    let model = parse_skp(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap();
    assert_eq!(model.pages.len(), 2);
    assert_eq!(model.pages[0].name, "A");
    assert_eq!(model.pages[0].hidden_layers, vec!["Plan"]);
    assert_eq!(model.pages[1].name, "B");
    assert_eq!(model.pages[1].hidden_layers, vec!["Roof"]);
}

#[test]
fn add_scene_carries_document_options_style_items() {
    let build = |items: BTreeMap<i32, f64>| {
        let mut b = create();
        b.use_deterministic_ids(1_700_000_000);
        b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
        b.set_document_options(&DocumentOptions {
            style_items: items,
            ..Default::default()
        })
        .unwrap();
        b.add_scene(
            "One",
            [0.0, -50.0, 20.0],
            [5.0, 5.0, 0.0],
            &SceneOptions::default(),
        )
        .unwrap();
        b.to_bytes().unwrap()
    };
    let plain = build(BTreeMap::new());
    let mut style = BTreeMap::new();
    style.insert(1006, 0.0);
    style.insert(1007, 5.0);
    let changed = build(style);
    assert_ne!(plain, changed);
    let model = parse_skp(&changed, &ParseOptions::default()).unwrap();
    assert_eq!(model.pages.len(), 1);
    assert_eq!(model.pages[0].name, "One");
}

#[test]
fn add_scene_rejects_bad_inputs() {
    let (mut b, _, _) = two_layer_model();
    let mut m_builder = create();
    let red = m_builder.add_material("Red", [255, 0, 0], None).unwrap();
    m_builder
        .add_face(&SQUARE, &FaceOptions::default())
        .unwrap();

    let def = SceneOptions::default();
    assert!(b
        .add_scene("", [0.0, -100.0, 50.0], [0.0, 0.0, 0.0], &def)
        .is_err());
    assert!(b
        .add_scene(&"x".repeat(255), [0.0, -100.0, 50.0], [0.0, 0.0, 0.0], &def)
        .is_err());
    assert!(b
        .add_scene(
            &"\u{1F3E0}".repeat(128),
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &def
        )
        .is_err());
    assert!(b
        .add_scene("S", [1.0, 2.0, 3.0], [1.0, 2.0, 3.0], &def)
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [1.0, 2.0, 3.0],
            [1.0, 2.0, 3.0],
            &SceneOptions {
                up: Some([0.0, 0.0, 1.0]),
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene("S", [f64::NAN, 0.0, 0.0], [0.0, 0.0, 0.0], &def)
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                up: Some([0.0, 0.0, 0.0]),
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                up: Some([0.0, 100.0, -50.0]),
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                fov: 0.0,
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                fov: 180.0,
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                ortho_height: 0.0,
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                hidden_layers: vec![9999],
                ..Default::default()
            }
        )
        .is_err());
    assert!(b
        .add_scene(
            "S",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                hidden_layers: vec![0],
                ..Default::default()
            }
        )
        .is_err());
    assert!(m_builder
        .add_scene(
            "BadMat",
            [0.0, -100.0, 50.0],
            [0.0, 0.0, 0.0],
            &SceneOptions {
                hidden_layers: vec![red],
                ..Default::default()
            }
        )
        .is_err());

    b.add_scene("Dup", [0.0, -100.0, 50.0], [0.0, 0.0, 0.0], &def)
        .unwrap();
    assert!(b
        .add_scene("Dup", [0.0, -200.0, 50.0], [0.0, 0.0, 0.0], &def)
        .is_err());
}

#[test]
fn set_camera_round_trips_a_perspective_and_a_parallel_view() {
    let mut b = create();
    b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    b.set_camera(
        [120.0, -80.0, 60.0],
        [10.0, 20.0, 5.0],
        &CameraOptions {
            fov: 45.0,
            ..Default::default()
        },
    )
    .unwrap();
    let cam = start_camera(&b.to_bytes().unwrap());
    assert_eq!(cam.eye, [120.0, -80.0, 60.0]);
    assert_eq!(cam.target, [10.0, 20.0, 5.0]);
    assert!(!cam.parallel);
    assert_eq!(cam.fov, 45.0);

    // The last call wins.
    b.set_camera(
        [50.0, 50.0, 500.0],
        [50.0, 50.0, 0.0],
        &CameraOptions {
            up: Some([0.0, 1.0, 0.0]),
            perspective: false,
            ortho_height: 240.0,
            ..Default::default()
        },
    )
    .unwrap();
    let cam = start_camera(&b.to_bytes().unwrap());
    assert_eq!(cam.eye, [50.0, 50.0, 500.0]);
    assert_eq!(cam.target, [50.0, 50.0, 0.0]);
    assert_eq!(cam.up, [0.0, 1.0, 0.0]);
    assert!(cam.parallel);
    assert_eq!(cam.ortho_height, 240.0);
}

#[test]
fn set_camera_has_the_defaults_of_the_2021_writer() {
    let eye = [90.0, -120.0, 80.0];
    let target = [10.0, 10.0, 0.0];
    let mut b = create();
    b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    b.set_camera(eye, target, &CameraOptions::default())
        .unwrap();
    let classic = start_camera(&b.to_bytes().unwrap());

    let mut v = create_vff(VffCreateOptions::default()).unwrap();
    v.add_face(&SQUARE, &Default::default()).unwrap();
    v.set_camera(eye, target, &VffCameraOptions::default())
        .unwrap();
    let vff = start_camera(&v.to_bytes().unwrap());

    assert_eq!(classic.eye, vff.eye);
    assert_eq!(classic.target, vff.target);
    for (a, b) in classic.up.iter().zip(&vff.up) {
        assert!((a - b).abs() < 1e-9);
    }
    assert_eq!(classic.parallel, vff.parallel);
    assert_eq!(classic.fov, vff.fov);
}

#[test]
fn set_camera_leaves_the_scenes_as_they_are() {
    let build = |with_camera: bool| {
        let (mut b, roof, plan) = two_layer_model();
        b.add_scene(
            "Roof",
            [-200.0, -400.0, 150.0],
            [50.0, 50.0, 0.0],
            &SceneOptions {
                hidden_layers: vec![plan],
                ..Default::default()
            },
        )
        .unwrap();
        b.add_scene(
            "Plan",
            [350.0, 50.0, 1000.0],
            [350.0, 50.0, 0.0],
            &SceneOptions {
                perspective: false,
                ortho_height: 150.0,
                hidden_layers: vec![roof],
                ..Default::default()
            },
        )
        .unwrap();
        if with_camera {
            b.set_camera(
                [900.0, -900.0, 700.0],
                [150.0, 50.0, 0.0],
                &CameraOptions {
                    fov: 20.0,
                    ..Default::default()
                },
            )
            .unwrap();
        }
        parse_skp(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap()
    };
    let model = build(true);
    assert_eq!(model.pages.len(), 2);
    assert_eq!(model.pages, build(false).pages);
    let cam = model.camera.unwrap();
    assert_eq!(cam.eye, [900.0, -900.0, 700.0]);
    assert_eq!(cam.fov, 20.0);
}

#[test]
fn set_camera_changes_only_the_camera_record() {
    let doc = build_blank_v17();
    let build = |with_camera: bool| {
        let mut b = create();
        b.set_guid("00112233445566778899aabbccddeeff").unwrap();
        b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
        if with_camera {
            b.set_camera(
                [120.0, -80.0, 60.0],
                [10.0, 20.0, 5.0],
                &CameraOptions::default(),
            )
            .unwrap();
        }
        b.to_bytes().unwrap()
    };
    let start = doc.camera_body_offset;
    let end = start + doc.camera_body_len;
    let plain = build(false);
    let changed = build(true);
    assert_eq!(plain[start..end], doc.data[start..end]);
    assert_eq!(changed.len(), plain.len());
    assert_ne!(changed[start..end], plain[start..end]);
    assert_eq!(changed[..start], plain[..start]);
    assert_eq!(changed[end..], plain[end..]);
}

#[test]
fn set_camera_rejects_bad_inputs_and_keeps_the_last_valid_view() {
    let mut b = create();
    b.add_face(&SQUARE, &FaceOptions::default()).unwrap();
    let def = CameraOptions::default();
    let (eye, target) = ([0.0, -100.0, 50.0], [0.0, 0.0, 0.0]);
    b.set_camera(eye, target, &def).unwrap();

    assert!(b
        .set_camera([1.0, 2.0, 3.0], [1.0, 2.0, 3.0], &def)
        .is_err());
    assert!(b.set_camera([f64::NAN, 0.0, 0.0], target, &def).is_err());
    for bad in [
        CameraOptions {
            up: Some([0.0, 100.0, -50.0]),
            ..def
        },
        CameraOptions { fov: 180.0, ..def },
        CameraOptions {
            ortho_height: 0.0,
            ..def
        },
    ] {
        assert!(b.set_camera(eye, target, &bad).is_err());
    }
    assert_eq!(start_camera(&b.to_bytes().unwrap()).eye, eye);
}
