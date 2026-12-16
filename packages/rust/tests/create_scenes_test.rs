use std::collections::BTreeMap;

use openskp::create::*;
use openskp::{parse_skp, ParseOptions};

const SQUARE: [Point3; 4] = [
    [0.0, 0.0, 0.0],
    [100.0, 0.0, 0.0],
    [100.0, 100.0, 0.0],
    [0.0, 100.0, 0.0],
];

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
