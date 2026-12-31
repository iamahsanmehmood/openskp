//! Development-only parity driver for the Rust VFF writer. It mirrors the
//! five builder scenarios in `.github/workflows/ci-writer-parity.yml` and
//! writes seeded/unseeded output into `target/vff-rust` for comparison with
//! the Python reference.

use std::collections::BTreeMap;
use std::path::PathBuf;

use openskp::create::{
    ArcOptions, AttributeValue, CircleOptions, DefinitionOptions, DimensionOptions, FaceOptions,
    GuideOptions, InstanceOptions, OrderedAttributeDict, PolylineOptions, SectionPlaneOptions,
    TextOptions,
};
use openskp::create_vff::{
    create_vff, create_vff_with_template, VffArcOptions, VffCameraOptions, VffCircleOptions,
    VffCreateOptions, VffCurveOptions, VffDimensionOptions, VffSceneOptions,
    VffSectionPlaneOptions, VffTemplate, VffTextureOptions,
};
use openskp::model::Vec3;

type Scenario = (&'static str, fn(Option<u32>) -> Vec<u8>);

const BOX_POINTS: [[f64; 3]; 8] = [
    [0.0, 0.0, 0.0],
    [24.0, 0.0, 0.0],
    [24.0, 18.0, 0.0],
    [0.0, 18.0, 0.0],
    [0.0, 0.0, 12.0],
    [24.0, 0.0, 12.0],
    [24.0, 18.0, 12.0],
    [0.0, 18.0, 12.0],
];
const BOX_FACES: [[usize; 4]; 6] = [
    [0, 3, 2, 1],
    [4, 5, 6, 7],
    [0, 1, 5, 4],
    [1, 2, 6, 5],
    [2, 3, 7, 6],
    [3, 0, 4, 7],
];
const COMP_GUID_2: &str = "22222222-3333-4444-8555-666666666666";

fn dict(name: &str, entries: &[(&str, AttributeValue)]) -> OrderedAttributeDict {
    OrderedAttributeDict {
        name: name.to_owned(),
        entries: entries
            .iter()
            .map(|(key, value)| ((*key).to_owned(), value.clone()))
            .collect(),
    }
}

fn seeded(seed: Option<u32>) -> VffCreateOptions {
    match seed {
        Some(guid_seed) => VffCreateOptions {
            guid_seed: Some(guid_seed),
            save_time: Some(1_700_000_123),
            definition_time: Some(1_700_000_456),
            model_guid: None,
        },
        None => VffCreateOptions::default(),
    }
}

fn fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../python/tests/fixtures")
        .join(name)
}

fn writer_fixture(name: &str) -> PathBuf {
    fixture("vff_writer").join(name)
}

fn build1(seed: Option<u32>) -> Vec<u8> {
    let mut b = create_vff(seeded(seed)).unwrap();
    let brick = b
        .add_material("BrickRed", &[210, 45, 35], None, &[])
        .unwrap();
    let glass = b
        .add_material("ClearBlue", &[90, 160, 230], Some(0.55), &[])
        .unwrap();
    let rgba_glass = b
        .add_material("RgbaGlass", &[170, 205, 225, 90], None, &[])
        .unwrap();
    let explicit_glass = b
        .add_material("ExplicitGlass", &[170, 205, 225, 90], Some(0.5), &[])
        .unwrap();
    let back_paint = b
        .add_material("WarmBack", &[240, 210, 170], None, &[])
        .unwrap();
    let walls = b
        .add_layer("Walls", Some(&[180, 60, 40]), false, &[])
        .unwrap();
    let hidden_tag = b
        .add_layer("HiddenHelpers", Some(&[90, 90, 120]), true, &[])
        .unwrap();
    for (idx, quad) in BOX_FACES.iter().enumerate() {
        let points: Vec<[f64; 3]> = quad.iter().map(|index| BOX_POINTS[*index]).collect();
        b.add_face(
            &points,
            &FaceOptions {
                material: Some(if idx == 1 {
                    glass
                } else if idx == 2 {
                    rgba_glass
                } else if idx == 3 {
                    explicit_glass
                } else {
                    brick
                }),
                layer: Some(walls),
                back_material: if idx == 0 { Some(back_paint) } else { None },
                soft_edges: idx == 4,
                smooth_edges: idx == 4,
                hidden_edges: idx == 5,
                ..Default::default()
            },
        )
        .unwrap();
    }
    b.add_face(
        &[
            [40.0, 0.0, 0.0],
            [50.0, 0.0, 0.0],
            [50.0, 10.0, 0.0],
            [40.0, 10.0, 0.0],
        ],
        &FaceOptions {
            layer: Some(hidden_tag),
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();
    let crate_def = {
        let mut definition = b
            .add_component_definition("Crate", &DefinitionOptions::default())
            .unwrap();
        for (idx, quad) in BOX_FACES.iter().enumerate() {
            let points: Vec<[f64; 3]> = quad
                .iter()
                .map(|index| {
                    [
                        BOX_POINTS[*index][0] * 0.5,
                        BOX_POINTS[*index][1] * 0.5,
                        BOX_POINTS[*index][2] * 0.5,
                    ]
                })
                .collect();
            definition
                .add_face(
                    &points,
                    &FaceOptions {
                        material: Some(if idx < 2 { glass } else { brick }),
                        layer: Some(walls),
                        ..Default::default()
                    },
                )
                .unwrap();
        }
        definition.close().unwrap()
    };
    b.add_instance(
        &crate_def,
        &InstanceOptions {
            name: Some("Crate_A".to_owned()),
            translation: [40.0, 0.0, 0.0],
            layer: Some(walls),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        &crate_def,
        &InstanceOptions {
            name: Some("Crate_B".to_owned()),
            translation: [40.0, 28.0, 0.0],
            rotation: Some(([0.0, 0.0, 1.0], std::f64::consts::PI / 3.0)),
            material: Some(glass),
            layer: Some(walls),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        &crate_def,
        &InstanceOptions {
            name: Some("Crate_Hidden".to_owned()),
            translation: [70.0, 0.0, 0.0],
            layer: Some(hidden_tag),
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();
    b.to_bytes().unwrap()
}

fn build2(seed: Option<u32>) -> Vec<u8> {
    let mut b = create_vff(seeded(seed)).unwrap();
    let png_path = writer_fixture("tex.png");
    let jpg_bytes = std::fs::read(writer_fixture("tex.jpg")).unwrap();
    let png_mat = b
        .add_texture_material(
            "PanelPNG",
            png_path.to_str().unwrap(),
            &VffTextureOptions {
                applied_width: Some(12.0),
                applied_height: Some(8.0),
                opacity: Some(0.9),
                filename: Some("textures/panel.png".to_owned()),
                attribute_dicts: vec![
                    dict(
                        "tex_meta",
                        &[
                            ("grade", AttributeValue::String("A".to_owned())),
                            ("tile_in", AttributeValue::Length(12.0)),
                        ],
                    ),
                    dict("empty_meta", &[]),
                ],
                ..Default::default()
            },
        )
        .unwrap();
    let jpg_mat = b
        .add_texture_material_bytes(
            "StoneJPG",
            &jpg_bytes,
            &VffTextureOptions {
                applied_width: Some(16.0),
                applied_height: Some(10.0),
                filename: Some("textures/stone.jpg".to_owned()),
                image_name: Some("stone_tile.jpg".to_owned()),
                ..Default::default()
            },
        )
        .unwrap();
    let tag = b
        .add_layer("Cladding", Some(&[40, 140, 110]), false, &[])
        .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [48.0, 0.0, 0.0],
            [48.0, 0.0, 36.0],
            [0.0, 0.0, 36.0],
        ],
        &FaceOptions {
            material: Some(png_mat),
            layer: Some(tag),
            back_material: Some(jpg_mat),
            front_uv: Some(vec![
                ([0.0, 0.0, 0.0], [0.0, 0.0]),
                ([24.0, 0.0, 0.0], [2.0, 0.0]),
                ([0.0, 0.0, 16.0], [0.0, 2.0]),
            ]),
            back_uv: Some(vec![
                ([0.0, 0.0, 0.0], [0.0, 0.0]),
                ([16.0, 0.0, 0.0], [1.0, 0.0]),
                ([0.0, 0.0, 10.0], [0.0, 1.0]),
            ]),
            holes: vec![vec![
                [14.0, 0.0, 10.0],
                [34.0, 0.0, 10.0],
                [34.0, 0.0, 26.0],
                [14.0, 0.0, 26.0],
            ]],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 20.0, 0.0],
            [30.0, 20.0, 0.0],
            [30.0, 50.0, 6.0],
            [0.0, 50.0, 0.0],
        ],
        &FaceOptions {
            material: Some(jpg_mat),
            layer: Some(tag),
            soft_edges: true,
            smooth_edges: true,
            auto_triangulate: true,
            ..Default::default()
        },
    )
    .unwrap();
    let cutout = {
        let mut definition = b
            .add_component_definition(
                "BillboardTree",
                &DefinitionOptions {
                    always_faces_camera: true,
                    shadows_face_sun: true,
                    guid: COMP_GUID_2.to_owned(),
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_face(
                &[
                    [-6.0, 0.0, 0.0],
                    [6.0, 0.0, 0.0],
                    [6.0, 0.0, 24.0],
                    [-6.0, 0.0, 24.0],
                ],
                &FaceOptions {
                    material: Some(png_mat),
                    front_uv: Some(vec![
                        ([-6.0, 0.0, 0.0], [0.0, 0.0]),
                        ([6.0, 0.0, 0.0], [1.0, 0.0]),
                        ([-6.0, 0.0, 24.0], [0.0, 1.0]),
                    ]),
                    ..Default::default()
                },
            )
            .unwrap();
        definition.close().unwrap()
    };
    let sub_part = {
        let mut definition = b
            .add_component_definition("SubShelf", &DefinitionOptions::default())
            .unwrap();
        definition
            .add_face(
                &[
                    [0.0, 0.0, 0.0],
                    [20.0, 0.0, 0.0],
                    [20.0, 10.0, 0.0],
                    [0.0, 10.0, 0.0],
                ],
                &FaceOptions {
                    material: Some(jpg_mat),
                    ..Default::default()
                },
            )
            .unwrap();
        definition.close().unwrap()
    };
    let bay = {
        let mut definition = b
            .add_component_definition("BayAssembly", &DefinitionOptions::default())
            .unwrap();
        definition
            .add_instance(
                &sub_part,
                &InstanceOptions {
                    name: Some("LowerShelf".to_owned()),
                    translation: [0.0, 0.0, 4.0],
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_group_instance(
                &sub_part,
                &openskp::create::GroupInstanceOptions {
                    name: Some("UpperShelfGroup".to_owned()),
                    translation: [0.0, 0.0, 16.0],
                    ..Default::default()
                },
            )
            .unwrap();
        let mut group = definition
            .add_group(&openskp::create::GroupOptions {
                name: Some("SidePanelGroup".to_owned()),
                translation: [20.0, 0.0, 0.0],
                layer: Some(tag),
                ..Default::default()
            })
            .unwrap();
        group
            .add_face(
                &[
                    [0.0, 0.0, 0.0],
                    [0.0, 10.0, 0.0],
                    [0.0, 10.0, 20.0],
                    [0.0, 0.0, 20.0],
                ],
                &FaceOptions {
                    material: Some(png_mat),
                    ..Default::default()
                },
            )
            .unwrap();
        group.close().unwrap();
        definition.close().unwrap()
    };
    b.add_instance(
        &cutout,
        &InstanceOptions {
            translation: [65.0, 15.0, 0.0],
            layer: Some(tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        &bay,
        &InstanceOptions {
            translation: [65.0, 35.0, 0.0],
            layer: Some(tag),
            ..Default::default()
        },
    )
    .unwrap();
    let mut plinth = b
        .add_group(&openskp::create::GroupOptions {
            name: Some("RootPlinth".to_owned()),
            translation: [0.0, 65.0, 0.0],
            layer: Some(tag),
            ..Default::default()
        })
        .unwrap();
    plinth
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [30.0, 0.0, 0.0],
                [30.0, 20.0, 0.0],
                [0.0, 20.0, 0.0],
            ],
            &FaceOptions {
                material: Some(jpg_mat),
                ..Default::default()
            },
        )
        .unwrap();
    plinth.close().unwrap();
    b.to_bytes().unwrap()
}

fn build3(seed: Option<u32>) -> Vec<u8> {
    let mut b = create_vff(seeded(seed)).unwrap();
    b.set_model_attributes(&[dict(
        "openskp_project",
        &[
            (
                "title",
                AttributeValue::String("VFF Parity Suite".to_owned()),
            ),
            ("revision", AttributeValue::Int32(7)),
            ("scale", AttributeValue::Double(1.25)),
            ("metric", AttributeValue::Bool(false)),
            ("notes", AttributeValue::Null),
            ("moduleLen", AttributeValue::Length(48.0)),
            (
                "origin",
                AttributeValue::Point3d(Vec3::from([10.0, 20.0, 30.0])),
            ),
            (
                "upAxis",
                AttributeValue::Vector3d(Vec3::from([0.0, 0.0, 1.0])),
            ),
            ("exportedAt", AttributeValue::Timestamp(1_700_000_500)),
            (
                "tags",
                AttributeValue::Array(vec![
                    AttributeValue::String("structural".to_owned()),
                    AttributeValue::Int32(2),
                    AttributeValue::Array(vec![AttributeValue::Bool(true), AttributeValue::Null]),
                ]),
            ),
        ],
    )])
    .unwrap();
    b.set_model_attributes(&[dict(
        "openskp_audit",
        &[
            ("author", AttributeValue::String("OpenSKP".to_owned())),
            ("verified", AttributeValue::Bool(true)),
        ],
    )])
    .unwrap();
    let mat = b
        .add_material(
            "CurveGold",
            &[230, 185, 45],
            None,
            &[
                dict(
                    "attributes",
                    &[
                        (
                            "finish",
                            AttributeValue::String("satin ]]> <bright>".to_owned()),
                        ),
                        ("reflectance", AttributeValue::Double(0.75)),
                        ("coatCount", AttributeValue::Int32(2)),
                        ("metallic", AttributeValue::Bool(true)),
                        ("notes", AttributeValue::Null),
                        ("thickness", AttributeValue::Length(0.125)),
                        (
                            "anchor",
                            AttributeValue::Point3d(Vec3::from([1.0, 2.0, 3.0])),
                        ),
                        (
                            "grain",
                            AttributeValue::Vector3d(Vec3::from([0.0, 1.0, 0.0])),
                        ),
                        ("ratedAt", AttributeValue::Timestamp(1_700_000_500)),
                        (
                            "layers",
                            AttributeValue::Array(vec![
                                AttributeValue::String("primer".to_owned()),
                                AttributeValue::Int32(1),
                                AttributeValue::Array(vec![
                                    AttributeValue::Bool(false),
                                    AttributeValue::Null,
                                ]),
                            ]),
                        ),
                        ("emptyList", AttributeValue::Array(Vec::new())),
                    ],
                ),
                dict(
                    "extra_mat",
                    &[("sku", AttributeValue::String("AU-230".to_owned()))],
                ),
            ],
        )
        .unwrap();
    let curve_tag = b
        .add_layer(
            "CurvesTag",
            Some(&[25, 120, 200]),
            false,
            &[
                dict(
                    "layer_z",
                    &[("discipline", AttributeValue::String("A-DETL".to_owned()))],
                ),
                dict("layer_a", &[("level", AttributeValue::Int32(2))]),
            ],
        )
        .unwrap();
    b.add_circle(
        [20.0, 20.0, 0.0],
        [0.0, 0.0, 1.0],
        14.0,
        &VffCircleOptions {
            circle: CircleOptions {
                num_segments: 7,
                material: Some(mat),
                layer: Some(curve_tag),
                ordered_attribute_dicts: vec![
                    dict("circle_z", &[("radiusIn", AttributeValue::Length(14.0))]),
                    dict("circle_a", &[("segments", AttributeValue::Int32(7))]),
                ],
                ..Default::default()
            },
            holes: vec![vec![
                [16.0, 16.0, 0.0],
                [24.0, 16.0, 0.0],
                [24.0, 24.0, 0.0],
                [16.0, 24.0, 0.0],
            ]],
        },
    )
    .unwrap();
    let hole_curve = b
        .add_circle_curve(
            [60.0, 20.0, 0.0],
            [0.0, 0.0, 1.0],
            5.0,
            &VffCurveOptions {
                num_segments: 7,
                ..Default::default()
            },
        )
        .unwrap();
    b.add_face(
        &[
            [48.0, 8.0, 0.0],
            [72.0, 8.0, 0.0],
            [72.0, 32.0, 0.0],
            [48.0, 32.0, 0.0],
        ],
        &FaceOptions {
            material: Some(mat),
            layer: Some(curve_tag),
            ordered_attribute_dicts: vec![
                dict(
                    "face_meta",
                    &[
                        ("cutout", AttributeValue::Bool(true)),
                        ("count", AttributeValue::Int32(1)),
                    ],
                ),
                dict(
                    "face_extra",
                    &[("code", AttributeValue::String("F-02".to_owned()))],
                ),
            ],
            holes: vec![hole_curve.points],
            ..Default::default()
        },
    )
    .unwrap();
    b.add_arc(
        [20.0, 55.0, 0.0],
        [0.0, 0.0, 1.0],
        10.0,
        &VffArcOptions {
            start_angle: 0.0,
            end_angle: std::f64::consts::PI / 2.0,
            arc: ArcOptions {
                num_segments: 5,
                smooth_edges: true,
                ..Default::default()
            },
        },
    )
    .unwrap();
    b.add_polyline(
        &[
            [45.0, 50.0, 0.0],
            [55.0, 60.0, 4.0],
            [68.0, 52.0, 8.0],
            [78.0, 62.0, 12.0],
        ],
        &PolylineOptions {
            layer: Some(curve_tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_polyline(
        &[
            [90.0, 45.0, 0.0],
            [104.0, 45.0, 0.0],
            [104.0, 59.0, 0.0],
            [90.0, 59.0, 0.0],
        ],
        &PolylineOptions {
            closed: true,
            layer: Some(curve_tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_polyline(
        &[
            [48.0, 8.0, 0.0],
            [72.0, 8.0, 0.0],
            [84.0, 8.0, 0.0],
            [84.0, 20.0, 0.0],
        ],
        &PolylineOptions {
            layer: Some(curve_tag),
            ..Default::default()
        },
    )
    .unwrap();
    let comp = {
        let mut definition = b
            .add_component_definition(
                "ProfileUnit",
                &DefinitionOptions {
                    ordered_attribute_dicts: vec![
                        dict(
                            "dynamic_attributes",
                            &[
                                ("lenx", AttributeValue::Length(12.0)),
                                ("material_code", AttributeValue::String("AU-1".to_owned())),
                            ],
                        ),
                        dict(
                            "def_extra",
                            &[("profile", AttributeValue::String("U-1".to_owned()))],
                        ),
                    ],
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_circle(
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                6.0,
                &VffCircleOptions {
                    circle: CircleOptions {
                        num_segments: 7,
                        material: Some(mat),
                        ..Default::default()
                    },
                    holes: Vec::new(),
                },
            )
            .unwrap();
        definition
            .add_arc(
                [0.0, 18.0, 0.0],
                [1.0, 0.0, 0.0],
                6.0,
                &VffArcOptions {
                    start_angle: 0.0,
                    end_angle: std::f64::consts::PI / 3.0,
                    arc: ArcOptions {
                        num_segments: 6,
                        ..Default::default()
                    },
                },
            )
            .unwrap();
        definition
            .add_polyline(
                &[[0.0, 30.0, 0.0], [0.0, 38.0, 6.0], [0.0, 46.0, 0.0]],
                &PolylineOptions {
                    layer: Some(curve_tag),
                    ..Default::default()
                },
            )
            .unwrap();
        definition.close().unwrap()
    };
    b.add_instance(
        &comp,
        &InstanceOptions {
            name: Some("Profile_1".to_owned()),
            translation: [120.0, 10.0, 0.0],
            layer: Some(curve_tag),
            ordered_attribute_dicts: vec![
                dict(
                    "dynamic_attributes",
                    &[
                        ("lenx", AttributeValue::Length(18.0)),
                        ("copies", AttributeValue::Int32(3)),
                    ],
                ),
                dict(
                    "inst_extra",
                    &[("mark", AttributeValue::String("P-1".to_owned()))],
                ),
            ],
            ..Default::default()
        },
    )
    .unwrap();
    let mut group = b
        .add_group(&openskp::create::GroupOptions {
            name: Some("AttributedGroup".to_owned()),
            translation: [120.0, 45.0, 0.0],
            ordered_attribute_dicts: vec![
                dict(
                    "attributes",
                    &[
                        ("bay", AttributeValue::Int32(2)),
                        ("locked_spec", AttributeValue::Bool(false)),
                        ("vec", AttributeValue::Vector3d(Vec3::from([1.0, 0.0, 0.0]))),
                    ],
                ),
                dict(
                    "group_extra",
                    &[("zone", AttributeValue::String("A".to_owned()))],
                ),
            ],
            ..Default::default()
        })
        .unwrap();
    group
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [12.0, 0.0, 0.0],
                [12.0, 12.0, 0.0],
                [0.0, 12.0, 0.0],
            ],
            &FaceOptions {
                material: Some(mat),
                ..Default::default()
            },
        )
        .unwrap();
    group.close().unwrap();
    b.to_bytes().unwrap()
}

fn build4(seed: Option<u32>) -> Vec<u8> {
    let mut b = create_vff(seeded(seed)).unwrap();
    b.set_guid("ABCDEF01-2345-4678-9ABC-DEF012345678").unwrap();
    b.set_document_options(None, 0, 3, &BTreeMap::new())
        .unwrap();
    let mat = b
        .add_material("SlabGrey", &[185, 190, 198], None, &[])
        .unwrap();
    let dim_tag = b
        .add_layer("Dimensions", Some(&[200, 40, 40]), false, &[])
        .unwrap();
    let sec_tag = b
        .add_layer("Sections", Some(&[40, 90, 200]), false, &[])
        .unwrap();
    let hide_in_plan = b
        .add_layer("Furniture", Some(&[120, 170, 60]), false, &[])
        .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [60.0, 0.0, 0.0],
            [60.0, 40.0, 0.0],
            [0.0, 40.0, 0.0],
        ],
        &FaceOptions {
            material: Some(mat),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_text(
        "North Corner",
        [0.0, 40.0, 0.0],
        [8.0, 10.0, 12.0],
        &TextOptions {
            layer: Some(dim_tag),
            leader_type: 2,
            arrow_type: 3,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_text(
        "HUD Note",
        [0.0, 0.0, 0.0],
        [0.0, 0.0, 0.0],
        &TextOptions {
            layer: Some(dim_tag),
            screen_position: Some([0.15, 0.85]),
            display_leader: false,
            leader_type: 2,
            arrow_type: 3,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_dimension(
        [0.0, 0.0, 0.0],
        [60.0, 0.0, 0.0],
        &VffDimensionOptions {
            offset: 10.0,
            offset_vector: Some([0.0, -10.0, 0.0]),
            dimension: DimensionOptions {
                layer: Some(dim_tag),
                text: "Wall A (60\")".to_owned(),
                ..Default::default()
            },
        },
    )
    .unwrap();
    b.add_dimension(
        [60.0, 0.0, 0.0],
        [60.0, 40.0, 0.0],
        &VffDimensionOptions {
            offset: 8.0,
            dimension: DimensionOptions {
                layer: Some(dim_tag),
                ..Default::default()
            },
            ..Default::default()
        },
    )
    .unwrap();
    b.add_construction_line(
        [0.0, 20.0, 0.0],
        Some([60.0, 20.0, 0.0]),
        None,
        &GuideOptions {
            layer: Some(dim_tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_construction_line(
        [30.0, 0.0, 0.0],
        None,
        Some([0.0, 1.0, 0.0]),
        &GuideOptions {
            layer: Some(dim_tag),
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_construction_point(
        [30.0, 20.0, 6.0],
        &GuideOptions {
            layer: Some(dim_tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_section_plane(
        [0.0, 0.0, 12.0],
        [0.0, 0.0, -1.0],
        false,
        &VffSectionPlaneOptions {
            name: "Plan Cut".to_owned(),
            symbol: "P1".to_owned(),
            section: SectionPlaneOptions {
                layer: Some(sec_tag),
                ..Default::default()
            },
        },
    )
    .unwrap();
    b.add_section_plane(
        [30.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        true,
        &VffSectionPlaneOptions {
            name: "Active Cross".to_owned(),
            symbol: "S1".to_owned(),
            section: SectionPlaneOptions {
                layer: Some(sec_tag),
                locked: true,
                ..Default::default()
            },
        },
    )
    .unwrap();
    let room = {
        let mut definition = b
            .add_component_definition("RoomModule", &DefinitionOptions::default())
            .unwrap();
        definition
            .add_face(
                &[
                    [0.0, 0.0, 0.0],
                    [24.0, 0.0, 0.0],
                    [24.0, 24.0, 0.0],
                    [0.0, 24.0, 0.0],
                ],
                &FaceOptions {
                    material: Some(mat),
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_text(
                "Room Origin",
                [0.0, 0.0, 0.0],
                [4.0, 4.0, 8.0],
                &TextOptions {
                    layer: Some(dim_tag),
                    leader_type: 2,
                    arrow_type: 3,
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_dimension(
                [0.0, 0.0, 0.0],
                [24.0, 0.0, 0.0],
                &VffDimensionOptions {
                    offset: 6.0,
                    offset_vector: Some([0.0, -6.0, 0.0]),
                    dimension: DimensionOptions {
                        layer: Some(dim_tag),
                        text: "Stud A".to_owned(),
                        ..Default::default()
                    },
                },
            )
            .unwrap();
        definition
            .add_construction_line(
                [0.0, 12.0, 0.0],
                Some([24.0, 12.0, 0.0]),
                None,
                &GuideOptions {
                    layer: Some(dim_tag),
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_construction_point(
                [12.0, 12.0, 4.0],
                &GuideOptions {
                    layer: Some(dim_tag),
                    ..Default::default()
                },
            )
            .unwrap();
        definition
            .add_section_plane(
                [0.0, 12.0, 0.0],
                [0.0, 1.0, 0.0],
                &VffSectionPlaneOptions {
                    name: "Room Sec".to_owned(),
                    symbol: "R1".to_owned(),
                    section: SectionPlaneOptions {
                        layer: Some(sec_tag),
                        hidden: true,
                        ..Default::default()
                    },
                },
            )
            .unwrap();
        definition.close().unwrap()
    };
    b.add_instance(
        &room,
        &InstanceOptions {
            translation: [80.0, 0.0, 0.0],
            layer: Some(hide_in_plan),
            ..Default::default()
        },
    )
    .unwrap();
    let mut core = b
        .add_group(&openskp::create::GroupOptions {
            name: Some("ServiceCore".to_owned()),
            translation: [80.0, 32.0, 0.0],
            ..Default::default()
        })
        .unwrap();
    core.add_face(
        &[
            [0.0, 0.0, 0.0],
            [16.0, 0.0, 0.0],
            [16.0, 16.0, 0.0],
            [0.0, 16.0, 0.0],
        ],
        &FaceOptions {
            material: Some(mat),
            ..Default::default()
        },
    )
    .unwrap();
    core.add_text(
        "Core Tag",
        [8.0, 8.0, 0.0],
        [4.0, 4.0, 6.0],
        &TextOptions {
            leader_type: 2,
            arrow_type: 3,
            ..Default::default()
        },
    )
    .unwrap();
    core.add_dimension(
        [0.0, 0.0, 0.0],
        [16.0, 0.0, 0.0],
        &VffDimensionOptions {
            offset: 5.0,
            ..Default::default()
        },
    )
    .unwrap();
    core.add_construction_line(
        [0.0, 0.0, 0.0],
        Some([16.0, 16.0, 0.0]),
        None,
        &GuideOptions::default(),
    )
    .unwrap();
    core.add_construction_point([8.0, 8.0, 8.0], &GuideOptions::default())
        .unwrap();
    core.add_section_plane(
        [0.0, 0.0, 6.0],
        [0.0, 0.0, 1.0],
        &VffSectionPlaneOptions {
            name: "Core Cut".to_owned(),
            symbol: "C1".to_owned(),
            ..Default::default()
        },
    )
    .unwrap();
    core.close().unwrap();
    b.set_camera(
        [130.0, -100.0, 90.0],
        [40.0, 20.0, 10.0],
        &VffCameraOptions {
            fov: 38.0,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "Iso Overview",
        [130.0, -150.0, 100.0],
        [40.0, 20.0, 10.0],
        &VffSceneOptions {
            camera: VffCameraOptions {
                fov: 40.0,
                ..Default::default()
            },
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "Top Plan",
        [40.0, 20.0, 200.0],
        [40.0, 20.0, 0.0],
        &VffSceneOptions {
            camera: VffCameraOptions {
                up: Some([0.0, 1.0, 0.0]),
                perspective: false,
                ortho_height: 140.0,
                ..Default::default()
            },
            hidden_layers: vec![hide_in_plan],
            ..Default::default()
        },
    )
    .unwrap();
    b.to_bytes().unwrap()
}

fn build5(seed: Option<u32>) -> Vec<u8> {
    let template = VffTemplate::Path(fixture("definition_attribute_dictionaries_2026.skp"));
    let mut b = create_vff_with_template(template, seeded(seed)).unwrap();
    let accent = b
        .add_material("ExtensionTeal", &[20, 155, 145], None, &[])
        .unwrap();
    let ext_tag = b
        .add_layer("ExtensionLayer", Some(&[20, 155, 145]), false, &[])
        .unwrap();
    b.add_face(
        &[
            [60.0, 0.0, 0.0],
            [90.0, 0.0, 0.0],
            [90.0, 30.0, 0.0],
            [60.0, 30.0, 0.0],
        ],
        &FaceOptions {
            material: Some(accent),
            layer: Some(ext_tag),
            ordered_attribute_dicts: vec![dict(
                "attributes",
                &[("addedBy", AttributeValue::String("OpenSKP".to_owned()))],
            )],
            ..Default::default()
        },
    )
    .unwrap();
    let post = {
        let mut definition = b
            .add_component_definition("ExtensionPost", &DefinitionOptions::default())
            .unwrap();
        definition
            .add_face(
                &[
                    [0.0, 0.0, 0.0],
                    [6.0, 0.0, 0.0],
                    [6.0, 6.0, 0.0],
                    [0.0, 6.0, 0.0],
                ],
                &FaceOptions {
                    material: Some(accent),
                    ..Default::default()
                },
            )
            .unwrap();
        definition.close().unwrap()
    };
    b.add_instance(
        &post,
        &InstanceOptions {
            translation: [95.0, 0.0, 0.0],
            layer: Some(ext_tag),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_scene(
        "Extended View",
        [135.0, -105.0, 90.0],
        [45.0, 15.0, 10.0],
        &VffSceneOptions {
            camera: VffCameraOptions {
                fov: 35.0,
                ortho_height: 200.0,
                ..Default::default()
            },
            ..Default::default()
        },
    )
    .unwrap();
    b.to_bytes().unwrap()
}

fn base_scenarios() -> Vec<Scenario> {
    vec![
        ("01_basic_box_and_components.skp", build1),
        ("02_textures_uvs_holes_and_nesting.skp", build2),
        ("03_curves_and_attributes.skp", build3),
        ("04_annotations_scenes_and_camera.skp", build4),
        ("05_template_extension.skp", build5),
    ]
}

fn main() {
    let out = std::env::args()
        .nth(1)
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target/vff-rust"));
    let scenarios = base_scenarios();

    for (name, build) in scenarios {
        for (label, seed) in [("unseeded", None), ("seeded", Some(0x12345678))] {
            let directory = out.join(label);
            std::fs::create_dir_all(&directory).unwrap();
            let bytes = build(seed);
            if seed.is_some() {
                assert_eq!(
                    bytes,
                    build(seed),
                    "seeded writer is not deterministic for {name}"
                );
            }
            std::fs::write(directory.join(name), bytes).unwrap();
        }
    }
    println!("wrote {}", out.display());
}
