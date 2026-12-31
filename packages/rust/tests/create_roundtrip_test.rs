//! Reader-dependent half of the C++ `create_test.cpp`: build a file with the writer, parse it back
//! with the crate's own reader and assert on the model. Ported assertion-for-assertion.
//!
//! The writer only ever emits the legacy (v17 MFC-archive) format, so every test here parses a
//! mesh-index one also needs the scene builder). Run them with `cargo test -- --ignored` once it
//! is.

use std::collections::BTreeMap;
use std::f64::consts::PI;

use openskp::create::{
    create, ArcOptions, AttributeDict, AttributeValue, CircleOptions, DefinitionOptions,
    DimensionOptions, FaceOptions, GroupInstanceOptions, GroupOptions, GuideOptions, ImageOptions,
    InstanceOptions, LayerOptions, Point3, PolylineOptions, SectionPlaneOptions, SkpBuilder,
    TextOptions, TextureMaterialOptions, UvCorrespondence, DEFAULT_DIMENSION_OFFSET,
    DEFAULT_TEXT_LEADER,
};
use openskp::{open_existing, AttributeKind, Definition, ParseOptions, SkpFile, SkpModel};

const PNG: &str = "tests/fixtures/create_reference/fake.png";

fn round_trip(builder: &mut SkpBuilder) -> SkpModel {
    let bytes = builder.to_bytes().expect("to_bytes");
    SkpFile::from_buffer(bytes)
        .parse(&ParseOptions::default())
        .expect("parse")
}

/// Image bytes the writer embeds verbatim: a PNG signature plus filler (the fixture file).
fn fake_png_bytes() -> Vec<u8> {
    let mut data = vec![0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n'];
    data.extend(std::iter::repeat_n(0x42, 64));
    data
}

fn square() -> Vec<Point3> {
    vec![
        [0.0, 0.0, 0.0],
        [100.0, 0.0, 0.0],
        [100.0, 100.0, 0.0],
        [0.0, 100.0, 0.0],
    ]
}

fn triangle() -> Vec<Point3> {
    vec![[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0]]
}

fn attrs(entries: &[(&str, AttributeValue)]) -> AttributeDict {
    entries
        .iter()
        .map(|(k, v)| ((*k).to_owned(), v.clone()))
        .collect()
}

fn pins(points: [(Point3, [f64; 2]); 3]) -> Option<UvCorrespondence> {
    Some(points.to_vec())
}

fn assert_near(actual: f64, expected: f64, tolerance: f64) {
    assert!(
        (actual - expected).abs() <= tolerance,
        "{actual} != {expected} (+/- {tolerance})"
    );
}

fn expect_matrix(m: &[f64; 9], expected: [f64; 9], tolerance: f64) {
    for i in 0..9 {
        assert!(
            (m[i] - expected[i]).abs() <= tolerance,
            "m[{i}] = {} != {}",
            m[i],
            expected[i]
        );
    }
}

fn simple_definition(
    b: &mut SkpBuilder,
    name: &str,
    points: &[Point3],
) -> openskp::create::DefinitionHandle {
    let mut d = b
        .add_component_definition(name, &DefinitionOptions::default())
        .unwrap();
    d.add_face(points, &FaceOptions::default()).unwrap();
    d.close().unwrap()
}

// ---------------------------------------------------------------------------------------------
// Single face / basic geometry.
// ---------------------------------------------------------------------------------------------

#[test]
fn single_face_round_trips() {
    let mut b = create();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    let model = round_trip(&mut b);
    let root = model.root();
    assert_eq!(root.faces.len(), 1);
    assert_eq!(root.vertices.len(), 4);
    assert_eq!(root.edges.len(), 4);
    for p in square() {
        assert!(
            root.vertices
                .values()
                .any(|v| v.x == p[0] && v.y == p[1] && v.z == p[2]),
            "expected vertex {p:?} not found"
        );
    }
}

#[test]
fn shared_vertices_and_edges_are_deduplicated() {
    let mut b = create();
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 10.0, 0.0], [0.0, 10.0, 0.0]],
        &FaceOptions::default(),
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 2);
    assert_eq!(model.root().vertices.len(), 4); // not 6
    assert_eq!(model.root().edges.len(), 5); // not 6
}

// ---------------------------------------------------------------------------------------------
// Materials.
// ---------------------------------------------------------------------------------------------

#[test]
fn solid_material_round_trips() {
    let mut b = create();
    let red = b.add_material("Red", [255, 0, 0], None).unwrap();
    let small = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 10.0, 0.0],
        [0.0, 10.0, 0.0],
    ];
    b.add_face(
        &small,
        &FaceOptions {
            material: Some(red),
            ..Default::default()
        },
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.materials.len(), 1);
    assert_eq!(model.materials[0].name, "Red");
    assert_eq!(model.materials[0].color[..3], [255, 0, 0]);

    assert_eq!(model.root().faces.len(), 1);
    let face = model.root().faces.values().next().unwrap();
    let material_id = face.material_id.expect("face material");
    let mat = model.material_by_id(material_id).expect("material by id");
    assert_eq!(mat.name, "Red");
}

fn textured_model(
    applied_height: Option<f64>,
    applied_width: Option<f64>,
    opacity: Option<f64>,
) -> SkpModel {
    let mut b = create();
    let brick = b
        .add_texture_material("Brick", PNG, applied_height, applied_width, opacity)
        .unwrap();
    b.add_face(
        &square(),
        &FaceOptions {
            material: Some(brick),
            ..Default::default()
        },
    )
    .unwrap();
    round_trip(&mut b)
}

#[test]
fn textured_material_round_trips() {
    let model = textured_model(None, None, None);
    assert_eq!(model.materials.len(), 1);
    let mat = &model.materials[0];
    assert_eq!(mat.name, "Brick");
    let texture = mat.texture.as_ref().expect("texture");
    assert_eq!(texture.data.as_deref(), Some(&fake_png_bytes()[..]));
}

#[test]
fn textured_material_default_applied_height_is_one_not_corrupted() {
    // Regression: an omitted applied_height once wrote a garbage sentinel (~1.29e-231) that real
    // SketchUp renders as a streaky, vertically-smeared texture.
    let model = textured_model(None, None, None);
    let texture = model.materials[0].texture.as_ref().expect("texture");
    assert_eq!(texture.width, 1.0);
    assert_eq!(texture.height, 1.0);
}

#[test]
fn textured_material_explicit_applied_height_still_overridable() {
    let model = textured_model(Some(48.0), None, None);
    assert_eq!(
        model.materials[0].texture.as_ref().expect("texture").height,
        48.0
    );
}

#[test]
fn textured_material_applied_size_fully_overridable() {
    // Real SketchUp writes the tile size in both axes (SketchUp Web: 8.0 x 16.0 for a brick);
    // without positioning this pair IS the mapping (openskp#252).
    let model = textured_model(Some(16.0), Some(8.0), None);
    let texture = model.materials[0].texture.as_ref().expect("texture");
    assert_eq!(texture.width, 8.0);
    assert_eq!(texture.height, 16.0);
}

#[test]
fn textured_material_carries_opacity() {
    let model = textured_model(None, None, Some(0.5));
    assert_near(model.materials[0].transparency, 0.5, 1e-9);
}

#[test]
fn solid_material_carries_opacity() {
    let mut b = create();
    let glass = b
        .add_material("Glass", [200, 220, 255, 255], Some(0.35))
        .unwrap();
    b.add_face(
        &square(),
        &FaceOptions {
            material: Some(glass),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.materials.len(), 1);
    assert_near(model.materials[0].transparency, 0.35, 1e-9);
}

#[test]
fn omitted_opacity_stays_fully_opaque() {
    let mut b = create();
    let red = b.add_material("Red", [255, 0, 0], None).unwrap();
    b.add_face(
        &square(),
        &FaceOptions {
            material: Some(red),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.materials.len(), 1);
    assert_eq!(model.materials[0].transparency, 1.0);
}

#[test]
fn folder_of_a_texture_or_image_is_not_stored() {
    let mut b = create();
    let brick = b
        .add_texture_material("Brick", PNG, None, None, None)
        .unwrap();
    b.add_texture_material_with_options(
        "Chosen",
        PNG,
        &TextureMaterialOptions {
            filename: Some("C:/Textures/tex.png".to_owned()),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_image(PNG, 48.0, 36.0, &ImageOptions::default())
        .unwrap();
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
        &FaceOptions {
            material: Some(brick),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    let stored = |name: &str| {
        let material = model.materials.iter().find(|m| m.name == name).unwrap();
        material.texture.as_ref().unwrap().filename.clone()
    };
    assert_eq!(stored("Brick"), "fake.png");
    assert_eq!(stored("Chosen"), "C:/Textures/tex.png");
    for material in &model.materials {
        let filename = &material.texture.as_ref().unwrap().filename;
        assert!(!filename.contains("create_reference"), "{filename}");
    }
}

#[test]
fn add_image_places_a_real_image_entity_not_a_plain_textured_face() {
    let mut b = create();
    let options = ImageOptions {
        translation: [0.0, 0.0, 40.0],
        rotation: Some(([1.0, 0.0, 0.0], PI / 2.0)),
        ..Default::default()
    };
    b.add_image(PNG, 48.0, 36.0, &options).unwrap();
    let model = round_trip(&mut b);

    let image_defs: Vec<_> = model
        .definitions
        .iter()
        .filter(|(_, d)| d.is_image)
        .collect();
    assert_eq!(image_defs.len(), 1);
    let (image_def_id, image_def) = image_defs[0];
    assert_eq!(image_def.faces.len(), 1);
    assert_eq!(model.root().instances.len(), 1);
    assert_eq!(model.root().instances[0].ref_idx, Some(*image_def_id));
}

// ---------------------------------------------------------------------------------------------
// Layers.
// ---------------------------------------------------------------------------------------------

#[test]
fn layer_round_trips() {
    let mut b = create();
    let roof = b
        .add_layer(
            "Roof",
            &LayerOptions {
                color: Some([10, 20, 30, 255]),
                hidden: true,
                ..Default::default()
            },
        )
        .unwrap();
    b.add_face(
        &triangle(),
        &FaceOptions {
            layer: Some(roof),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    // Layer0 (from the scaffold) + "Roof".
    assert_eq!(model.layers.len(), 2);
    let roof_layer = model
        .layers
        .iter()
        .find(|l| l.name == "Roof")
        .expect("Roof layer");
    assert!(roof_layer.hidden);
    assert_eq!(roof_layer.color[..3], [10, 20, 30]);
}

// ---------------------------------------------------------------------------------------------
// Component definitions + instances.
// ---------------------------------------------------------------------------------------------

#[test]
fn component_definition_and_multiple_instances() {
    let mut b = create();
    let chair = simple_definition(
        &mut b,
        "Chair",
        &[
            [0.0, 0.0, 0.0],
            [20.0, 0.0, 0.0],
            [20.0, 20.0, 0.0],
            [0.0, 20.0, 0.0],
        ],
    );
    b.add_instance(
        chair,
        &InstanceOptions {
            translation: [100.0, 0.0, 0.0],
            ..Default::default()
        },
    )
    .unwrap();
    let second = InstanceOptions {
        translation: [200.0, 0.0, 0.0],
        name: Some("Second Chair".into()),
        ..Default::default()
    };
    b.add_instance(chair, &second).unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.definitions.len(), 1);
    let def = model.definitions.values().next().unwrap();
    assert_eq!(def.name, "Chair");
    assert_eq!(def.faces.len(), 1);

    assert_eq!(model.root().instances.len(), 2);
    let (mut found_translation_100, mut found_named) = (false, false);
    for inst in &model.root().instances {
        assert!(inst.matrix.len() >= 12);
        found_translation_100 |= (inst.matrix[9] - 100.0).abs() < 1e-9;
        found_named |= inst.name == "Second Chair";
    }
    assert!(found_translation_100);
    assert!(found_named);
}

// ---------------------------------------------------------------------------------------------
// Groups + nesting.
// ---------------------------------------------------------------------------------------------

#[test]
fn group_self_places() {
    let mut b = create();
    let mut table = b
        .add_group(&GroupOptions {
            name: Some("Table".into()),
            translation: [50.0, 0.0, 0.0],
            ..Default::default()
        })
        .unwrap();
    table
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [30.0, 0.0, 0.0],
                [30.0, 30.0, 0.0],
                [0.0, 30.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    table.close().unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.definitions.len(), 1);
    assert_eq!(model.root().instances.len(), 1);
    let inst = &model.root().instances[0];
    assert_eq!(inst.name, "Table");
    assert!(inst.matrix.len() >= 12);
    assert_near(inst.matrix[9], 50.0, 1e-9);
}

#[test]
fn a_group_is_written_as_a_group_and_a_component_as_a_component() {
    // SketchUp 2025's own library reports one group and one component definition here (#446).
    let mut b = create();
    let mut table = b
        .add_group(&GroupOptions {
            name: Some("Table".into()),
            ..Default::default()
        })
        .unwrap();
    table.add_face(&square(), &FaceOptions::default()).unwrap();
    table.close().unwrap();
    let chair = simple_definition(&mut b, "Chair", &square());
    b.add_instance(chair, &InstanceOptions::default()).unwrap();

    let model = round_trip(&mut b);
    let mut groups = 0;
    for d in model.definitions.values() {
        if d.is_group {
            groups += 1;
        }
        if d.name == "Chair" {
            assert!(!d.is_group);
        }
    }
    assert_eq!(groups, 1);
}

#[test]
fn a_group_placed_inside_a_component_is_a_group() {
    // SketchUp 2025 reports the placed definition as a group and the enclosing one as a
    // component (#467).
    let mut b = create();
    let engine = simple_definition(&mut b, "Engine", &square());
    let mut car = b
        .add_component_definition("Car", &DefinitionOptions::default())
        .unwrap();
    car.add_face(&square(), &FaceOptions::default()).unwrap();
    car.add_group_instance(
        engine,
        &GroupInstanceOptions {
            translation: [50.0, 0.0, 10.0],
            ..Default::default()
        },
    )
    .unwrap();
    let car = car.close().unwrap();
    b.add_instance(car, &InstanceOptions::default()).unwrap();

    let model = round_trip(&mut b);
    for d in model.definitions.values() {
        if d.name == "Engine" {
            assert!(d.is_group);
        }
        if d.name == "Car" {
            assert!(!d.is_group);
        }
    }
}

#[test]
fn group_attributes_round_trip() {
    // Groups used to hardcode a null attribute pointer; real SketchUp 2020 files carry a real
    // CAttributeContainer on attributed groups (#261). Smoke test, like the C++ one.
    let mut b = create();
    let options = GroupOptions {
        name: Some("Table".into()),
        attributes: attrs(&[("sku", "TBL-1".into()), ("qty", 2.into())]),
        ..Default::default()
    };
    let mut table = b.add_group(&options).unwrap();
    table
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [30.0, 0.0, 0.0],
                [30.0, 30.0, 0.0],
                [0.0, 30.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    table.close().unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().instances.len(), 1);
}

#[test]
fn nested_definition_instance_and_nested_group_instance() {
    let mut b = create();
    let wheel = simple_definition(
        &mut b,
        "Wheel",
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
    );
    let engine = simple_definition(
        &mut b,
        "Engine",
        &[
            [0.0, 0.0, 0.0],
            [30.0, 0.0, 0.0],
            [30.0, 30.0, 0.0],
            [0.0, 30.0, 0.0],
        ],
    );
    let mut car = b
        .add_component_definition("Car", &DefinitionOptions::default())
        .unwrap();
    car.add_face(
        &[
            [0.0, 0.0, 0.0],
            [150.0, 0.0, 0.0],
            [150.0, 60.0, 0.0],
            [0.0, 60.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    car.add_instance(wheel, &InstanceOptions::default())
        .unwrap();
    car.add_group_instance(
        engine,
        &GroupInstanceOptions {
            translation: [50.0, 0.0, 10.0],
            ..Default::default()
        },
    )
    .unwrap();
    let car = car.close().unwrap();
    b.add_instance(car, &InstanceOptions::default()).unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.definitions.len(), 3);
    let car_def = model
        .definitions
        .values()
        .find(|d| d.name == "Car")
        .expect("Car");
    assert_eq!(car_def.faces.len(), 1);
    assert_eq!(car_def.instances.len(), 2); // the wheel instance + the engine group instance
}

#[test]
fn nested_group_instance_carries_its_own_attributes_too() {
    let mut b = create();
    let engine = simple_definition(
        &mut b,
        "Engine",
        &[
            [0.0, 0.0, 0.0],
            [30.0, 0.0, 0.0],
            [30.0, 30.0, 0.0],
            [0.0, 30.0, 0.0],
        ],
    );
    let mut car = b
        .add_component_definition("Car", &DefinitionOptions::default())
        .unwrap();
    car.add_face(
        &[
            [0.0, 0.0, 0.0],
            [150.0, 0.0, 0.0],
            [150.0, 60.0, 0.0],
            [0.0, 60.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    let options = GroupInstanceOptions {
        translation: [50.0, 0.0, 10.0],
        attributes: attrs(&[("part", "V6".into())]),
        ..Default::default()
    };
    car.add_group_instance(engine, &options).unwrap();
    let car = car.close().unwrap();
    b.add_instance(car, &InstanceOptions::default()).unwrap();

    let model = round_trip(&mut b);
    let car_def = model
        .definitions
        .values()
        .find(|d| d.name == "Car")
        .expect("Car");
    assert_eq!(car_def.instances.len(), 1);
}

#[test]
fn each_nested_level_keeps_its_own_instance_name_in_mesh_index() {
    // Parity check for openskp#240: a shallow instance's name must not overwrite the names of
    // the meshes beneath it in scene.mesh_index.
    let mut b = create();
    let leaf = simple_definition(
        &mut b,
        "Leaf",
        &[
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [1.0, 1.0, 0.0],
            [0.0, 1.0, 0.0],
        ],
    );
    let mut middle = b
        .add_component_definition("Middle", &DefinitionOptions::default())
        .unwrap();
    middle
        .add_face(
            &[
                [0.0, 0.0, 10.0],
                [1.0, 0.0, 10.0],
                [1.0, 1.0, 10.0],
                [0.0, 1.0, 10.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    middle
        .add_instance(
            leaf,
            &InstanceOptions {
                name: Some("LeafInstance".into()),
                ..Default::default()
            },
        )
        .unwrap();
    let middle = middle.close().unwrap();
    let mut outer = b
        .add_component_definition("Outer", &DefinitionOptions::default())
        .unwrap();
    outer
        .add_face(
            &[
                [0.0, 0.0, 20.0],
                [1.0, 0.0, 20.0],
                [1.0, 1.0, 20.0],
                [0.0, 1.0, 20.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    outer
        .add_instance(
            middle,
            &InstanceOptions {
                name: Some("MiddleInstance".into()),
                ..Default::default()
            },
        )
        .unwrap();
    let outer = outer.close().unwrap();
    b.add_instance(
        outer,
        &InstanceOptions {
            name: Some("OuterInstance".into()),
            ..Default::default()
        },
    )
    .unwrap();

    let scene = SkpFile::from_buffer(b.to_bytes().unwrap())
        .build_scene(&ParseOptions::default())
        .expect("scene");
    let mut names: Vec<String> = scene
        .surface_primitives()
        .iter()
        .map(|p| scene.mesh_index[&p.geom_name].name.clone())
        .collect();
    names.sort();
    assert_eq!(names, ["LeafInstance", "MiddleInstance", "OuterInstance"]);
}

// ---------------------------------------------------------------------------------------------
// Rotation + hidden.
// ---------------------------------------------------------------------------------------------

#[test]
fn rotation_convenience_produces_a_rotation_matrix() {
    let mut b = create();
    let part = simple_definition(
        &mut b,
        "Part",
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
    );
    b.add_instance(
        part,
        &InstanceOptions {
            rotation: Some(([0.0, 0.0, 1.0], PI / 2.0)),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().instances.len(), 1);
    let m = &model.root().instances[0].matrix;
    assert!(m.len() >= 9);
    // Row-major +90 degrees around Z: (1,0,0) -> (0,1,0), i.e. m[0] = cos = 0, m[1] = -sin = -1.
    assert_near(m[0], 0.0, 1e-9);
    assert_near(m[1], -1.0, 1e-9);
    assert_near(m[3], 1.0, 1e-9);
    assert_near(m[4], 0.0, 1e-9);
}

#[test]
fn hidden_face_and_instance_round_trip() {
    let mut b = create();
    let part = simple_definition(&mut b, "Part", &triangle());
    b.add_instance(
        part,
        &InstanceOptions {
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();
    b.add_face(
        &triangle(),
        &FaceOptions {
            hidden: true,
            ..Default::default()
        },
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert!(model.root().faces.values().any(|f| f.hidden));
    assert_eq!(model.root().instances.len(), 1);
    assert!(model.root().instances[0].hidden);
}

// ---------------------------------------------------------------------------------------------
// Holes + auto_triangulate.
// ---------------------------------------------------------------------------------------------

#[test]
fn face_with_hole_has_two_loops() {
    let mut b = create();
    let wall = [
        [0.0, 0.0, 0.0],
        [200.0, 0.0, 0.0],
        [200.0, 100.0, 0.0],
        [0.0, 100.0, 0.0],
    ];
    let window = vec![
        [80.0, 30.0, 0.0],
        [120.0, 30.0, 0.0],
        [120.0, 70.0, 0.0],
        [80.0, 70.0, 0.0],
    ];
    b.add_face(
        &wall,
        &FaceOptions {
            holes: vec![window],
            ..Default::default()
        },
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 1);
    let face = model.root().faces.values().next().unwrap();
    assert_eq!(face.loops.len(), 2);
    assert_eq!(face.loops[0].len(), 4);
    assert_eq!(face.loops[1].len(), 4);
    // 4 outer + 4 hole vertices/edges, all distinct (the hole does not touch the boundary).
    assert_eq!(model.root().vertices.len(), 8);
    assert_eq!(model.root().edges.len(), 8);
}

const WALL: [Point3; 4] = [
    [0.0, 0.0, 0.0],
    [200.0, 0.0, 0.0],
    [200.0, 100.0, 0.0],
    [0.0, 100.0, 0.0],
];
const WINDOW: [Point3; 4] = [
    [80.0, 30.0, 0.0],
    [120.0, 30.0, 0.0],
    [120.0, 70.0, 0.0],
    [80.0, 70.0, 0.0],
];

fn read_back_loops(wall: &[Point3], hole: &[Point3]) -> Vec<Vec<Point3>> {
    let mut b = create();
    b.add_face(
        wall,
        &FaceOptions {
            holes: vec![hole.to_vec()],
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    let root = model.root();
    let face = root.faces.values().next().unwrap();
    face.loops
        .iter()
        .map(|ring| {
            ring.iter()
                .map(|co_edge| {
                    let edge = &root.edges[&co_edge.edge_id];
                    let start = if co_edge.orientation == 1 {
                        edge.v1_id
                    } else {
                        edge.v2_id
                    };
                    let v = &root.vertices[&start];
                    [v.x, v.y, v.z]
                })
                .collect()
        })
        .collect()
}

fn newell_z(ring: &[Point3]) -> f64 {
    (0..ring.len())
        .map(|i| {
            let (p, q) = (ring[i], ring[(i + 1) % ring.len()]);
            (p[0] - q[0]) * (p[1] + q[1])
        })
        .sum()
}

// SketchUp always saves a hole wound opposite to its face's outer boundary and readers can depend
// on it (#815), so the writer reverses a hole passed wound the same way as the boundary.
#[test]
fn hole_is_saved_wound_opposite_to_the_outer_boundary() {
    for flip_wall in [false, true] {
        for flip_hole in [false, true] {
            let mut wall = WALL.to_vec();
            let mut window = WINDOW.to_vec();
            if flip_wall {
                wall.reverse();
            }
            if flip_hole {
                window.reverse();
            }
            let loops = read_back_loops(&wall, &window);
            assert_eq!(loops.len(), 2);
            assert_eq!(loops[0], wall);
            assert_eq!(loops[1].len(), 4);
            assert!(
                newell_z(&loops[0]) * newell_z(&loops[1]) < 0.0,
                "wall reversed: {flip_wall}, hole reversed: {flip_hole}"
            );
        }
    }
}

#[test]
fn hole_already_wound_opposite_is_written_unchanged() {
    let mut opposite = WINDOW.to_vec();
    opposite.reverse();
    assert_eq!(read_back_loops(&WALL, &opposite)[1], opposite);
}

#[test]
fn auto_triangulate_splits_a_non_planar_quad_into_two_faces() {
    let mut b = create();
    let warped = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 10.0, 5.0],
        [0.0, 10.0, 0.0],
    ];
    b.add_face(
        &warped,
        &FaceOptions {
            auto_triangulate: true,
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(round_trip(&mut b).root().faces.len(), 2);
}

#[test]
fn auto_triangulate_leaves_an_already_planar_quad_as_one_face() {
    let mut b = create();
    let flat = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 10.0, 0.0],
        [0.0, 10.0, 0.0],
    ];
    b.add_face(
        &flat,
        &FaceOptions {
            auto_triangulate: true,
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(round_trip(&mut b).root().faces.len(), 1);
}

// ---------------------------------------------------------------------------------------------
// Circles, arcs, polylines.
// ---------------------------------------------------------------------------------------------

#[test]
fn circle_produces_a_face_with_n_segment_vertices_and_edges() {
    let mut b = create();
    b.add_circle(
        [50.0, 50.0, 0.0],
        [0.0, 0.0, 1.0],
        40.0,
        &CircleOptions {
            num_segments: 16,
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().vertices.len(), 16);
    assert_eq!(model.root().edges.len(), 16);
}

#[test]
fn arc_produces_edges_but_no_face() {
    let mut b = create();
    b.add_arc(
        [50.0, 50.0, 0.0],
        [0.0, 0.0, 1.0],
        40.0,
        0.0,
        PI / 2.0,
        &ArcOptions {
            num_segments: 8,
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 0);
    assert_eq!(model.root().vertices.len(), 9); // num_segments + 1 endpoints
    assert_eq!(model.root().edges.len(), 8);
}

#[test]
fn polyline_produces_edges_but_no_face() {
    let mut b = create();
    b.add_polyline(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [20.0, 0.0, 0.0],
            [30.0, 10.0, 0.0],
        ],
        &PolylineOptions::default(),
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 0);
    assert_eq!(model.root().vertices.len(), 4);
    assert_eq!(model.root().edges.len(), 3);
}

#[test]
fn closed_polyline_connects_last_point_to_first() {
    let mut b = create();
    b.add_polyline(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &PolylineOptions {
            closed: true,
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().vertices.len(), 4);
    assert_eq!(model.root().edges.len(), 4);
}

// ---------------------------------------------------------------------------------------------
// Attributes.
// ---------------------------------------------------------------------------------------------

#[test]
fn instance_attributes_round_trip() {
    // Custom attributes are CAttributeNamed dictionaries; the model keeps their types, while
    // `properties` (the stringified dynamic-attributes view) stays empty.
    let mut b = create();
    let part = simple_definition(&mut b, "Part", &triangle());
    let options = InstanceOptions {
        attributes: attrs(&[
            ("count", 42.into()),
            ("label", "widget".into()),
            ("weight", 3.5.into()),
        ]),
        ..Default::default()
    };
    b.add_instance(part, &options).unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().instances.len(), 1);
    let inst = &model.root().instances[0];
    assert!(inst.properties.is_empty());
    let attrs = &inst.attribute_dictionaries["attributes"];
    assert_eq!(attrs["count"].kind(), AttributeKind::Integer);
    assert_eq!(attrs["count"].integer(), 42);
    assert_eq!(attrs["label"].to_string(), "widget");
    assert_eq!(attrs["weight"].kind(), AttributeKind::Float);
    assert_eq!(attrs["weight"].number(), 3.5);
}

#[test]
fn instance_boolean_and_length_attributes_keep_their_types() {
    let mut b = create();
    let part = simple_definition(&mut b, "Part", &triangle());
    let options = InstanceOptions {
        attributes: attrs(&[
            ("visible", true.into()),
            ("hidden", false.into()),
            ("depth", AttributeValue::Length(15.5)),
            ("weight", 3.5.into()),
        ]),
        ..Default::default()
    };
    b.add_instance(part, &options).unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().instances.len(), 1);
    let attrs = &model.root().instances[0].attribute_dictionaries["attributes"];
    assert_eq!(attrs["visible"].kind(), AttributeKind::Boolean);
    assert_eq!(attrs["visible"].integer(), 1);
    assert_eq!(attrs["hidden"].kind(), AttributeKind::Boolean);
    assert_eq!(attrs["hidden"].integer(), 0);
    assert_eq!(attrs["depth"].kind(), AttributeKind::Length);
    assert_eq!(attrs["depth"].number(), 15.5);
    assert_eq!(attrs["weight"].kind(), AttributeKind::Float);
    // Stringified views keep the integer / float text they always had.
    assert_eq!(attrs["visible"].to_string(), "1");
    assert_eq!(attrs["depth"].to_string(), "15.5");
}

#[test]
fn layer_extra_dictionaries_round_trip() {
    let mut b = create();
    let options = LayerOptions {
        extra_dictionaries: BTreeMap::from([("plugin".to_owned(), attrs(&[("n", 7.into())]))]),
        ..Default::default()
    };
    b.add_layer("Walls", &options).unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();

    let model = round_trip(&mut b);
    let walls = model
        .layers
        .iter()
        .find(|l| l.name == "Walls")
        .expect("Walls layer");
    let plugin = walls
        .attribute_dictionaries
        .get("plugin")
        .expect("plugin dictionary");
    assert_eq!(plugin["n"].to_string(), "7");
}

#[test]
fn face_and_definition_attributes_do_not_throw() {
    // The reader's model doesn't expose face/definition attributes; smoke test that writing them
    // still produces a file the reader parses.
    let mut b = create();
    let definition_options = DefinitionOptions {
        attributes: attrs(&[("material_code", "ABC-123".into())]),
        ..Default::default()
    };
    let mut part = b
        .add_component_definition("Part", &definition_options)
        .unwrap();
    part.add_face(
        &triangle(),
        &FaceOptions {
            attributes: attrs(&[("area_sqft", 12.5.into())]),
            ..Default::default()
        },
    )
    .unwrap();
    let part = part.close().unwrap();
    b.add_instance(part, &InstanceOptions::default()).unwrap();
    round_trip(&mut b);
}

// ---------------------------------------------------------------------------------------------
// Explicit texture positioning (front_uv/back_uv).
// ---------------------------------------------------------------------------------------------

fn positioned_face_uv(
    applied: Option<(f64, f64)>,
    points: &[Point3],
    uv: Option<UvCorrespondence>,
) -> ([f64; 9], SkpModel) {
    let mut b = create();
    let (height, width) = applied.map_or((None, None), |(h, w)| (Some(h), Some(w)));
    let tex = b
        .add_texture_material("Brick", PNG, height, width, None)
        .unwrap();
    b.add_face(
        points,
        &FaceOptions {
            material: Some(tex),
            front_uv: uv,
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 1);
    let transform = model
        .root()
        .faces
        .values()
        .next()
        .unwrap()
        .uv_transform
        .expect("uv transform");
    (transform, model)
}

#[test]
fn explicit_front_uv_round_trips() {
    let mut b = create();
    let brick = b.add_material("Brick", [150, 100, 50], None).unwrap();
    let options = FaceOptions {
        material: Some(brick),
        front_uv: pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([50.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, 50.0, 0.0], [0.0, 1.0]),
        ]),
        ..Default::default()
    };
    b.add_face(&square(), &options).unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().faces.len(), 1);
    assert!(model
        .root()
        .faces
        .values()
        .next()
        .unwrap()
        .uv_transform
        .is_some());
}

#[test]
fn vertex_order_does_not_turn_the_mapping() {
    // The square listed from another corner (first edge runs +Y), pinned to u = x/50, v = y/50:
    // SketchUp's basis depends on the normal alone, so the matrix stays diag(50, 50).
    let (m, _) = positioned_face_uv(
        None,
        &[
            [100.0, 0.0, 0.0],
            [100.0, 100.0, 0.0],
            [0.0, 100.0, 0.0],
            [0.0, 0.0, 0.0],
        ],
        pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([50.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, 50.0, 0.0], [0.0, 1.0]),
        ]),
    );
    expect_matrix(&m, [50.0, 0.0, 0.0, 0.0, 50.0, 0.0, 0.0, 0.0, 1.0], 1e-9);
}

#[test]
fn downward_face_uses_minus_x_plus_y() {
    // Clockwise XY loop -> normal -Z; in SketchUp's downward (-X, +Y) basis the pins store
    // diag(-2, 2).
    let (m, model) = positioned_face_uv(
        None,
        &[
            [0.0, 2.0, 0.0],
            [2.0, 2.0, 0.0],
            [2.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
        ],
        pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([2.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, 2.0, 0.0], [0.0, 1.0]),
        ]),
    );
    let normal = model
        .root()
        .faces
        .values()
        .next()
        .unwrap()
        .normal
        .expect("normal");
    assert_near(normal[2], -1.0, 1e-9);
    expect_matrix(&m, [-2.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0, 1.0], 1e-9);
}

#[test]
fn pins_are_in_tiles_whatever_the_applied_size() {
    // A 10 in tile with (50,0) -> (1,0) stores a 5x scale, not the unscaled 50.
    let (m, _) = positioned_face_uv(
        Some((10.0, 10.0)),
        &square(),
        pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([50.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, 50.0, 0.0], [0.0, 1.0]),
        ]),
    );
    expect_matrix(&m, [5.0, 0.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 1.0], 1e-9);
}

#[test]
fn tilted_face_edge_aligned_mapping_is_a_pure_scale() {
    let s = 70.710_678_118_654_76; // 100 / sqrt(2)
    let (m, _) = positioned_face_uv(
        None,
        &[
            [0.0, 0.0, 0.0],
            [100.0, 0.0, 0.0],
            [100.0, s, s],
            [0.0, s, s],
        ],
        pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([100.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, s, s], [0.0, 1.0]),
        ]),
    );
    expect_matrix(&m, [100.0, 0.0, 0.0, 0.0, 100.0, 0.0, 0.0, 0.0, 1.0], 1e-6);
}

// ---------------------------------------------------------------------------------------------
// The archive-slot 0x7FFF boundary.
// ---------------------------------------------------------------------------------------------

#[test]
fn large_model_crossing_the_slot_boundary_round_trips() {
    let mut b = create();
    for i in 0..5000 {
        let x = f64::from(i) * 10.0;
        b.add_face(
            &[[x, 0.0, 0.0], [x + 1.0, 0.0, 0.0], [x, 1.0, 0.0]],
            &FaceOptions::default(),
        )
        .unwrap();
    }
    assert_eq!(round_trip(&mut b).root().faces.len(), 5000);
}

// ---------------------------------------------------------------------------------------------
// Section plane / dimension / text / construction geometry.
// ---------------------------------------------------------------------------------------------

#[test]
fn section_plane_text_dimension_round_trip() {
    let mut b = create();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_section_plane([10.0, 20.0, 30.0], [0.0, 0.0, 1.0])
        .unwrap();
    b.add_text("Hello", [5.0, 5.0, 5.0], DEFAULT_TEXT_LEADER)
        .unwrap();
    b.add_dimension([0.0, 0.0, 0.0], [10.0, 0.0, 0.0], DEFAULT_DIMENSION_OFFSET)
        .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().section_planes.len(), 1);
    let sp = &model.root().section_planes[0];
    assert_near(sp.plane[0], 0.0, 1e-6);
    assert_near(sp.plane[1], 0.0, 1e-6);
    assert_near(sp.plane[2], 1.0, 1e-6);
    assert_near(sp.plane[3], -30.0, 1e-6);
    assert!(!sp.hidden);

    assert_eq!(model.root().texts.len(), 1);
    assert_eq!(model.root().texts[0].text, "Hello");
    assert!(!model.root().texts[0].hidden);

    assert_eq!(model.root().dimensions.len(), 1);
}

#[test]
fn section_plane_normalizes_a_non_unit_normal() {
    let mut b = create();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_section_plane([0.0, 0.0, 5.0], [0.0, 0.0, 2.0])
        .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().section_planes.len(), 1);
    assert_near(model.root().section_planes[0].plane[2], 1.0, 1e-6);
    assert_near(model.root().section_planes[0].plane[3], -5.0, 1e-6);
}

#[test]
fn two_dimensions_share_one_embedded_font() {
    // Only the first dimension/text embeds the CSkFont inline; later ones back-reference it.
    let mut b = create();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_dimension([0.0, 0.0, 0.0], [10.0, 0.0, 0.0], DEFAULT_DIMENSION_OFFSET)
        .unwrap();
    b.add_dimension([0.0, 5.0, 0.0], [10.0, 5.0, 0.0], DEFAULT_DIMENSION_OFFSET)
        .unwrap();
    b.add_text("First", [1.0, 1.0, 1.0], DEFAULT_TEXT_LEADER)
        .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.root().dimensions.len(), 2);
    assert_eq!(model.root().texts.len(), 1);
}

#[test]
fn construction_line_and_point_do_not_corrupt_the_file() {
    let mut b = create();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .unwrap();
    b.add_construction_point([1.0, 2.0, 3.0], &GuideOptions::default())
        .unwrap();
    b.add_construction_line(
        [0.0; 3],
        Some([10.0, 0.0, 0.0]),
        None,
        &GuideOptions::default(),
    )
    .unwrap();
    b.add_construction_line(
        [0.0; 3],
        None,
        Some([0.0, 0.0, 1.0]),
        &GuideOptions::default(),
    )
    .unwrap();
    b.add_section_plane([10.0, 20.0, 30.0], [0.0, 0.0, 1.0])
        .unwrap(); // still readable afterwards
    let model = round_trip(&mut b);
    assert_eq!(model.root().section_planes.len(), 1);
    assert_near(model.root().section_planes[0].plane[3], -30.0, 1e-6);
}

#[test]
fn nested_definition_construction_round_trips() {
    // Construction last inside the nested definition on purpose: that used to desync the legacy
    // walk (cline trailer calibration against the definition's nrel=0 tail). Root-level guides
    // follow, so a wrong cached trailer length would corrupt those too.
    let mut b = create();
    let mut nested = b
        .add_component_definition("GuideGroup", &DefinitionOptions::default())
        .unwrap();
    nested
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    nested
        .add_construction_point([4.0, 5.0, 6.0], &GuideOptions::default())
        .unwrap();
    nested
        .add_construction_line(
            [1.0, 1.0, 1.0],
            Some([2.0, 2.0, 2.0]),
            None,
            &GuideOptions::default(),
        )
        .unwrap();
    let nested = nested.close().unwrap();
    b.add_instance(nested, &InstanceOptions::default()).unwrap();
    b.add_construction_point([1.0, 2.0, 3.0], &GuideOptions::default())
        .unwrap();
    b.add_construction_line(
        [0.0, 0.0, 0.0],
        Some([12.0, 0.0, 0.0]),
        None,
        &GuideOptions::default(),
    )
    .unwrap();
    b.add_construction_line(
        [0.0, 0.0, 4.0],
        None,
        Some([0.0, 0.0, 1.0]),
        &GuideOptions::default(),
    )
    .unwrap();

    let model = round_trip(&mut b);
    let root = model.root();
    assert_eq!(root.construction_points.len(), 1);
    assert_near(root.construction_points[0].position[0], 1.0, 1e-9);
    assert_near(root.construction_points[0].position[1], 2.0, 1e-9);
    assert_near(root.construction_points[0].position[2], 3.0, 1e-9);

    assert_eq!(root.construction_lines.len(), 2);
    assert!(root.construction_lines[0].start.is_some() && root.construction_lines[0].end.is_some());
    assert_near(root.construction_lines[0].end.unwrap()[0], 12.0, 1e-9);
    assert!(root.construction_lines[1].start.is_none());
    assert!(root.construction_lines[1].end.is_none());
    assert_near(root.construction_lines[1].point[2], 4.0, 1e-9);

    let group = model
        .definitions
        .values()
        .find(|d| d.name == "GuideGroup")
        .expect("GuideGroup");
    assert_eq!(group.construction_points.len(), 1);
    assert_near(group.construction_points[0].position[0], 4.0, 1e-9);
    assert_eq!(group.construction_lines.len(), 1);
    assert!(
        group.construction_lines[0].start.is_some() && group.construction_lines[0].end.is_some()
    );
}

// ---------------------------------------------------------------------------------------------
// Cross-language parity, read side (Dart's create_test.dart): the Python references for circle
// and arc are byte-compared in create_reference_test.rs; this re-checks them numerically.
// ---------------------------------------------------------------------------------------------

#[test]
fn circle_and_arc_references_decode_to_the_same_vertices() {
    let mut circle = create();
    circle
        .add_circle(
            [50.0, 50.0, 0.0],
            [0.0, 0.0, 1.0],
            40.0,
            &CircleOptions {
                num_segments: 12,
                ..Default::default()
            },
        )
        .unwrap();
    let mut arc = create();
    arc.add_arc(
        [50.0, 50.0, 0.0],
        [0.0, 0.0, 1.0],
        40.0,
        0.0,
        PI / 2.0,
        &ArcOptions {
            num_segments: 8,
            ..Default::default()
        },
    )
    .unwrap();
    for (name, builder) in [("circle", &mut circle), ("arc", &mut arc)] {
        let ours = round_trip(builder);
        let path = format!(
            "{}/tests/fixtures/create_reference/{name}.skp",
            env!("CARGO_MANIFEST_DIR")
        );
        let theirs = SkpFile::from_buffer(std::fs::read(path).unwrap())
            .parse(&ParseOptions::default())
            .expect("parse");
        assert_eq!(ours.root().faces.len(), theirs.root().faces.len());
        assert_eq!(ours.root().edges.len(), theirs.root().edges.len());
        assert_eq!(ours.root().vertices.len(), theirs.root().vertices.len());
        for (a, b) in ours
            .root()
            .vertices
            .values()
            .zip(theirs.root().vertices.values())
        {
            assert_near(a.x, b.x, 1e-9);
            assert_near(a.y, b.y, 1e-9);
            assert_near(a.z, b.z, 1e-9);
        }
    }
}

// Ported from the C++ create_test.cpp (openskp#475): a guide's hidden flag and layer.
#[test]
fn guide_options_round_trip_hidden_flag_and_layer() {
    let mut b = create();
    let guides = b.add_layer("Guides", &LayerOptions::default()).unwrap();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    let hidden = GuideOptions {
        layer: None,
        hidden: true,
        ..Default::default()
    };
    let on_guides = GuideOptions {
        layer: Some(guides),
        hidden: false,
        ..Default::default()
    };
    let hidden_on_guides = GuideOptions {
        layer: Some(guides),
        hidden: true,
        ..Default::default()
    };
    b.add_construction_point([1.0, 2.0, 3.0], &hidden).unwrap();
    b.add_construction_point([4.0, 5.0, 6.0], &on_guides)
        .unwrap();
    b.add_construction_line([0.0; 3], Some([10.0, 0.0, 0.0]), None, &hidden_on_guides)
        .unwrap();
    b.add_construction_line(
        [0.0, 0.0, 4.0],
        None,
        Some([0.0, 0.0, 1.0]),
        &GuideOptions::default(),
    )
    .unwrap();

    let model = round_trip(&mut b);
    let points = &model.root().construction_points;
    assert_eq!(points.len(), 2);
    assert!(points[0].hidden);
    assert!(points[0].layer.is_empty());
    assert!(!points[1].hidden);
    assert_eq!(points[1].layer, "Guides");
    let lines = &model.root().construction_lines;
    assert_eq!(lines.len(), 2);
    assert!(lines[0].hidden);
    assert_eq!(lines[0].layer, "Guides");
    assert!(!lines[1].hidden);
    assert!(lines[1].layer.is_empty());
}

#[test]
fn guide_options_reject_a_foreign_layer_handle() {
    let mut b = create();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    let foreign = GuideOptions {
        layer: Some(42),
        hidden: false,
        ..Default::default()
    };
    assert!(b.add_construction_point([1.0, 2.0, 3.0], &foreign).is_err());
    assert!(b
        .add_construction_line([0.0; 3], Some([1.0, 0.0, 0.0]), None, &foreign)
        .is_err());
}

#[test]
fn attribute_strings_cross_mfc_length_boundaries() {
    for length in [254usize, 255, 256, 65_533, 65_534, 65_535, 65_536] {
        let mut b = create();
        let mut def = b
            .add_component_definition("TextCarrier", &DefinitionOptions::default())
            .unwrap();
        def.add_face(
            &[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
            &FaceOptions::default(),
        )
        .unwrap();
        let def = def.close().unwrap();
        let ascii = "x".repeat(length);
        let unicode = format!("{}\u{1F600}", "x".repeat(length - 2));
        b.add_instance(
            def,
            &InstanceOptions {
                attributes: attrs(&[
                    ("ascii", ascii.as_str().into()),
                    ("unicode", unicode.as_str().into()),
                ]),
                attribute_dict_name: "RoundTrip".into(),
                ..Default::default()
            },
        )
        .unwrap();
        let model = round_trip(&mut b);
        assert_eq!(model.root().instances.len(), 1);
        let dict = &model.root().instances[0].attribute_dictionaries["RoundTrip"];
        assert_eq!(dict["ascii"].text(), ascii);
        assert_eq!(dict["unicode"].text(), unicode);
    }
}

#[test]
fn malformed_utf16_attribute_strings_use_replacement_characters() {
    let mut b = create();
    let mut def = b
        .add_component_definition("TextCarrier", &DefinitionOptions::default())
        .unwrap();
    def.add_face(
        &[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        &FaceOptions::default(),
    )
    .unwrap();
    let def = def.close().unwrap();
    b.add_instance(
        def,
        &InstanceOptions {
            attributes: attrs(&[
                ("damaged", "WXYZQ".into()),
                ("intact", "still readable".into()),
            ]),
            attribute_dict_name: "RoundTrip".into(),
            ..Default::default()
        },
    )
    .unwrap();

    let mut bytes = b.to_bytes().unwrap();
    let original: [u8; 10] = [b'W', 0, b'X', 0, b'Y', 0, b'Z', 0, b'Q', 0];
    let malformed: [u8; 10] = [0x00, 0xDC, 0x00, 0xD8, b'Y', 0, 0x3D, 0xD8, 0x00, 0xDE];
    let start = bytes
        .windows(original.len())
        .position(|w| w == original)
        .expect("find WXYZQ");
    bytes[start..start + malformed.len()].copy_from_slice(&malformed);

    let parsed = SkpFile::from_buffer(bytes.clone())
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(parsed.root().instances.len(), 1);
    let dict = &parsed.root().instances[0].attribute_dictionaries["RoundTrip"];
    assert_eq!(dict["damaged"].text(), "\u{FFFD}\u{FFFD}Y\u{1F600}");
    assert_eq!(dict["intact"].text(), "still readable");

    // A trailing high surrogate cannot read into the next archive field.
    bytes[start + 9] = 0xD8;
    let trailing = SkpFile::from_buffer(bytes)
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(trailing.root().instances.len(), 1);
    assert_eq!(
        trailing.root().instances[0].attribute_dictionaries["RoundTrip"]["damaged"].text(),
        "\u{FFFD}\u{FFFD}Y\u{FFFD}\u{FFFD}"
    );
}

#[test]
fn opaque_textured_material_uses_alpha_255_and_single_quad_counter_15() {
    let mut single = create();
    single.add_face(&square(), &FaceOptions::default()).unwrap();
    let single_bytes = single.to_bytes().unwrap();
    let next_pid = u64::from_le_bytes(single_bytes[1987..1995].try_into().unwrap());
    assert_eq!(next_pid, 15);

    let mut b = create();
    let brick = b
        .add_texture_material("Brick", PNG, None, None, None)
        .unwrap();
    b.add_face(
        &square(),
        &FaceOptions {
            material: Some(brick),
            ..Default::default()
        },
    )
    .unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.materials.len(), 1);
    assert_eq!(model.materials[0].color, [255, 255, 255, 255]);
    assert!(!model.materials[0].colorized);
}

#[test]
fn model_guid_is_unique_per_builder_and_stable_across_writes() {
    let default_blank = [
        0xbc, 0x4b, 0x77, 0x76, 0xde, 0x1c, 0xba, 0x5f, 0xb9, 0xba, 0x69, 0x14, 0xfe, 0x7e, 0x4b,
        0xda,
    ];
    let mut first = create();
    let mut second = create();
    first.add_face(&square(), &FaceOptions::default()).unwrap();
    second.add_face(&square(), &FaceOptions::default()).unwrap();
    let a = first.to_bytes().unwrap();
    let b = second.to_bytes().unwrap();
    let again = first.to_bytes().unwrap();
    assert!(a.len() >= 68);
    assert!(b.len() >= 68);
    assert!(again.len() >= 68);
    let guid = &a[52..68];
    assert_ne!(guid, &default_blank);
    assert_ne!(guid, &b[52..68]);
    assert_eq!(guid, &again[52..68]);
    assert_eq!(guid[7] & 0xf0, 0x40);
    assert_eq!(guid[8] & 0xc0, 0x80);
}

#[test]
fn open_existing_preserves_model_guid() {
    let native = [
        0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46, 0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee,
        0xff,
    ];
    let tmp = std::env::temp_dir().join("openskp_rust_preserve_model_guid_test.skp");
    let mut builder = create();
    builder
        .set_guid("00112233-4455-4677-8899-aabbccddeeff")
        .unwrap();
    builder
        .add_face(&square(), &FaceOptions::default())
        .unwrap();
    builder.save(&tmp).unwrap();
    let mut reopened = open_existing(&tmp).unwrap();
    let rebuilt = reopened.builder.to_bytes().unwrap();
    let _ = std::fs::remove_file(&tmp);
    assert_eq!(&rebuilt[52..68], &native);
}

#[test]
fn explicit_model_guid_uses_native_byte_order() {
    let mut b = create();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    let native = [
        0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46, 0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee,
        0xff,
    ];
    for guid in [
        "00112233-4455-4677-8899-aabbccddeeff",
        "00112233445546778899AABBCCDDEEFF",
    ] {
        b.set_guid(guid).unwrap();
        let data = b.to_bytes().unwrap();
        assert!(data.len() >= 68);
        assert_eq!(&data[52..68], &native);
    }
    assert!(b.set_guid("not-a-guid").is_err());
    assert!(b.set_guid("00112233445546778899AABBCCDDEEFZ").is_err());
    assert!(b.set_guid("00112233-4455-4677-8899a-abbccddeeff").is_err());
    let unchanged = b.to_bytes().unwrap();
    assert_eq!(&unchanged[52..68], &native);
    b.set_guid("").unwrap();
    let reset = b.to_bytes().unwrap();
    assert_ne!(&reset[52..68], &native);
}

#[test]
fn definition_guid_preserved_in_archive_and_public_model() {
    let native = [
        0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x46, 0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee,
        0xff,
    ];
    for guid in [
        "00112233-4455-4677-8899-aabbccddeeff",
        "00112233445546778899AABBCCDDEEFF",
    ] {
        let mut b = create();
        let opts = DefinitionOptions {
            guid: guid.to_owned(),
            ..Default::default()
        };
        let def = {
            let mut d = b.add_component_definition("Identified", &opts).unwrap();
            d.add_face(&square(), &FaceOptions::default()).unwrap();
            d.close().unwrap()
        };
        b.add_instance(def, &InstanceOptions::default()).unwrap();
        let data = b.to_bytes().unwrap();
        assert!(data.windows(native.len()).any(|w| w == native));
        let model = SkpFile::from_buffer(data)
            .parse(&ParseOptions::default())
            .unwrap();
        assert_eq!(model.definitions.len(), 1);
        let only_def = model.definitions.values().next().unwrap();
        assert_eq!(only_def.guid, "00112233445546778899AABBCCDDEEFF");
        assert_eq!(model.root().instances.len(), 1);
        let ref_idx = model.root().instances[0].ref_idx.unwrap();
        assert_eq!(
            model.definitions[&ref_idx].guid,
            "00112233445546778899AABBCCDDEEFF"
        );
    }
}

#[test]
fn invalid_definition_guid_does_not_partially_add_definition() {
    let mut b = create();
    let bad = DefinitionOptions {
        guid: "not-a-guid".to_owned(),
        ..Default::default()
    };
    assert!(b.add_component_definition("Invalid", &bad).is_err());
    let good = {
        let mut d = b
            .add_component_definition("Valid", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.close().unwrap()
    };
    b.add_instance(good, &InstanceOptions::default()).unwrap();
    let model = round_trip(&mut b);
    assert_eq!(model.definitions.len(), 1);
    assert_eq!(model.definitions.values().next().unwrap().name, "Valid");
}

#[test]
fn default_definition_guids_are_distinct_and_stable() {
    let mut b = create();
    let def_a = {
        let mut d = b
            .add_component_definition("Same name", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.close().unwrap()
    };
    let def_b = {
        let mut d = b
            .add_component_definition("Same name", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.close().unwrap()
    };
    b.add_instance(def_a, &InstanceOptions::default()).unwrap();
    b.add_instance(def_b, &InstanceOptions::default()).unwrap();
    let first = round_trip(&mut b);
    let second = round_trip(&mut b);
    assert_eq!(first.definitions.len(), 2);
    let defs: Vec<_> = first.definitions.values().collect();
    assert_ne!(defs[0].guid, defs[1].guid);
    for (id, defn) in &first.definitions {
        assert_eq!(defn.guid, second.definitions[id].guid);
    }
}

#[test]
fn annotation_drawing_properties_round_trip() {
    let mut b = create();
    let layer = b
        .add_layer("Annotations", &LayerOptions::default())
        .unwrap();
    let dim_options = DimensionOptions {
        layer: Some(layer),
        hidden: true,
        ..Default::default()
    };
    let mut text_options = TextOptions {
        layer: Some(layer),
        hidden: true,
        screen_position: Some([0.23, 0.67]),
        ..Default::default()
    };
    let nested = {
        let mut def = b
            .add_component_definition("TextOnly", &DefinitionOptions::default())
            .unwrap();
        def.add_text("Screen label", [0.0; 3], [0.0; 3], &text_options)
            .unwrap();
        def.close().unwrap()
    };
    b.add_instance(nested, &InstanceOptions::default()).unwrap();
    text_options.screen_position = None;
    let root_pt = [2.0, 3.0, 4.0];
    b.add_text_with_options("Root label", root_pt, [0.0, 0.0, 5.0], &text_options)
        .unwrap();
    b.add_dimension_with_options([0.0; 3], [10.0, 0.0, 0.0], [0.0, 3.0, 0.0], &dim_options)
        .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().dimensions.len(), 1);
    assert_eq!(model.root().dimensions[0].layer, "Annotations");
    assert!(model.root().dimensions[0].hidden);
    assert_eq!(model.root().texts.len(), 1);
    let text = &model.root().texts[0];
    assert_eq!(text.layer, "Annotations");
    assert!(text.hidden);
    assert_eq!(text.point, Some([2.0, 3.0, 4.0]));
    assert_eq!(text.label_point, Some([0.0, 0.0, 5.0]));
    assert_eq!(text.leader, Some([0.0, 0.0, 5.0]));
    let def = model
        .definitions
        .values()
        .find(|d| d.name == "TextOnly")
        .expect("TextOnly");
    assert_eq!(def.texts.len(), 1);
    let screen = &def.texts[0];
    assert_eq!(screen.layer, "Annotations");
    assert!(screen.hidden);
    assert_eq!(screen.leader_type, 0);
    assert_eq!(screen.screen_position, Some([0.23, 0.67]));
}

#[test]
fn leaderless_model_text_retains_both_points_and_visibility() {
    let mut b = create();
    let nested = {
        let mut def = b
            .add_component_definition("Leader visibility", &DefinitionOptions::default())
            .unwrap();
        for ltype in [0, 1, 2] {
            for display in [false, true] {
                let options = TextOptions {
                    leader_type: ltype,
                    display_leader: display,
                    ..Default::default()
                };
                def.add_text("Model label", [5.0, 6.0, 7.0], [2.0, 3.0, 4.0], &options)
                    .unwrap();
            }
        }
        let screen = TextOptions {
            screen_position: Some([0.23, 0.67]),
            ..Default::default()
        };
        def.add_text("Screen label", [0.0; 3], [0.0; 3], &screen)
            .unwrap();
        def.close().unwrap()
    };
    b.add_instance(nested, &InstanceOptions::default()).unwrap();
    for ltype in [0, 1, 2] {
        for display in [false, true] {
            let options = TextOptions {
                leader_type: ltype,
                display_leader: display,
                ..Default::default()
            };
            b.add_text_with_options("Model label", [5.0, 6.0, 7.0], [2.0, 3.0, 4.0], &options)
                .unwrap();
        }
    }
    let screen = TextOptions {
        screen_position: Some([0.23, 0.67]),
        ..Default::default()
    };
    b.add_text_with_options("Screen label", [0.0; 3], [0.0; 3], &screen)
        .unwrap();

    let model = round_trip(&mut b);
    let verify = |owner: &Definition| {
        assert_eq!(owner.texts.len(), 7);
        for (i, text) in owner.texts.iter().take(6).enumerate() {
            assert_eq!(text.point, Some([5.0, 6.0, 7.0]));
            assert_eq!(text.label_point, Some([2.0, 3.0, 4.0]));
            assert_eq!(text.leader, Some([2.0, 3.0, 4.0]));
            assert_ne!(text.leader_type, 0);
            assert_eq!(text.display_leader, i == 3 || i == 5);
        }
        assert_eq!(owner.texts[6].leader_type, 0);
        assert_eq!(owner.texts[6].screen_position, Some([0.23, 0.67]));
    };
    verify(model.root());
    assert_eq!(model.definitions.len(), 1);
    verify(model.definitions.values().next().unwrap());
}

#[test]
fn invalid_annotation_options_leave_archive_usable() {
    let mut b = create();
    let bad_dim = DimensionOptions {
        layer: Some(999),
        hidden: false,
        ..Default::default()
    };
    assert!(b
        .add_dimension_with_options([0.0; 3], [10.0, 0.0, 0.0], [0.0, 3.0, 0.0], &bad_dim)
        .is_err());
    assert!(b.add_dimension([0.0; 3], [0.0; 3], 10.0).is_err());
    assert!(b
        .add_dimension_with_offset_vector([0.0; 3], [10.0, 0.0, 0.0], [f64::NAN, 0.0, 0.0])
        .is_err());
    let bad_layer = TextOptions {
        layer: Some(999),
        ..Default::default()
    };
    assert!(b
        .add_text_with_options("Bad layer", [0.0; 3], [1.0, 0.0, 0.0], &bad_layer)
        .is_err());
    let bad_pos = TextOptions {
        screen_position: Some([-1.0, 0.5]),
        ..Default::default()
    };
    assert!(b
        .add_text_with_options("Bad position", [0.0; 3], [1.0, 0.0, 0.0], &bad_pos)
        .is_err());
    assert!(b
        .add_text("NaN", [f64::NAN, 0.0, 0.0], [1.0, 0.0, 0.0])
        .is_err());
    assert!(b
        .add_text("Inf", [0.0; 3], [f64::INFINITY, 0.0, 0.0])
        .is_err());
    let after_layer = b
        .add_layer("AfterReject", &LayerOptions::default())
        .unwrap();
    let valid_opts = TextOptions {
        layer: Some(after_layer),
        ..Default::default()
    };
    b.add_text_with_options("Valid", [0.0; 3], [1.0, 0.0, 0.0], &valid_opts)
        .unwrap();
    let model = round_trip(&mut b);
    assert!(model.root().dimensions.is_empty());
    assert_eq!(model.root().texts.len(), 1);
    assert_eq!(model.root().texts[0].text, "Valid");
    assert_eq!(model.root().texts[0].layer, "AfterReject");
}

#[test]
fn face_with_uv_and_attributes_writes_dictionaries_before_texture_coords() {
    let mut b = create();
    let tex = b
        .add_texture_material("Brick", PNG, None, None, None)
        .unwrap();
    let opts = FaceOptions {
        material: Some(tex),
        front_uv: pins([
            ([0.0, 0.0, 0.0], [0.0, 0.0]),
            ([50.0, 0.0, 0.0], [1.0, 0.0]),
            ([0.0, 50.0, 0.0], [0.0, 1.0]),
        ]),
        attribute_dicts: vec![
            (
                "attributes".to_owned(),
                [("d".to_owned(), AttributeValue::Int32(1))]
                    .into_iter()
                    .collect(),
            ),
            (
                "second".to_owned(),
                [("k".to_owned(), AttributeValue::String("v".to_owned()))]
                    .into_iter()
                    .collect(),
            ),
        ],
        ..Default::default()
    };
    b.add_face(&square(), &opts).unwrap();
    let raw = b.to_bytes().unwrap();
    let first_utf16: Vec<u8> = "attributes"
        .encode_utf16()
        .flat_map(|u| u.to_le_bytes())
        .collect();
    let second_utf16: Vec<u8> = "second"
        .encode_utf16()
        .flat_map(|u| u.to_le_bytes())
        .collect();
    let ftc_ascii = b"CFaceTextureCoords";
    let first_pos = raw
        .windows(first_utf16.len())
        .position(|w| w == first_utf16.as_slice())
        .expect("attributes dict present");
    let dict_pos = raw
        .windows(second_utf16.len())
        .position(|w| w == second_utf16.as_slice())
        .expect("second dict present");
    let ftc_pos = raw
        .windows(ftc_ascii.len())
        .position(|w| w == ftc_ascii)
        .expect("CFaceTextureCoords present");
    assert!(
        first_pos < dict_pos && dict_pos < ftc_pos,
        "CAttributeNamed dictionaries must precede CFaceTextureCoords"
    );
    let model = SkpFile::from_buffer(raw)
        .parse(&ParseOptions::default())
        .unwrap();
    let face = model.root().faces.values().next().unwrap();
    assert!(face.uv_transform.is_some());
}

#[test]
fn circle_pins_scale_by_applied_size_matching_face() {
    let mut b = create();
    let tex = b
        .add_texture_material("Brick", PNG, Some(20.0), Some(10.0), None)
        .unwrap();
    let back_tex = b
        .add_texture_material("BackBrick", PNG, Some(8.0), Some(4.0), None)
        .unwrap();
    let front_pins = pins([
        ([0.0, 0.0, 0.0], [0.0, 0.0]),
        ([50.0, 0.0, 0.0], [1.0, 0.0]),
        ([0.0, 40.0, 0.0], [0.0, 1.0]),
    ]);
    let back_pins = pins([
        ([0.0, 0.0, 0.0], [0.0, 0.0]),
        ([20.0, 0.0, 0.0], [1.0, 0.0]),
        ([0.0, 16.0, 0.0], [0.0, 1.0]),
    ]);
    let fopts = FaceOptions {
        material: Some(tex),
        back_material: Some(back_tex),
        front_uv: front_pins.clone(),
        back_uv: back_pins.clone(),
        ..Default::default()
    };
    let copts = CircleOptions {
        material: Some(tex),
        back_material: Some(back_tex),
        front_uv: front_pins,
        back_uv: back_pins,
        ..Default::default()
    };
    let def = {
        let mut d = b
            .add_component_definition("DiscDef", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &fopts).unwrap();
        d.add_circle([200.0, 0.0, 0.0], [0.0, 0.0, 1.0], 30.0, &copts)
            .unwrap();
        d.close().unwrap()
    };
    b.add_instance(def, &InstanceOptions::default()).unwrap();
    b.add_face(&square(), &fopts).unwrap();
    b.add_circle([200.0, 0.0, 0.0], [0.0, 0.0, 1.0], 30.0, &copts)
        .unwrap();

    let model = round_trip(&mut b);
    for owner in [model.root(), model.definitions.values().next().unwrap()] {
        let faces: Vec<_> = owner.faces.values().collect();
        assert_eq!(faces.len(), 2);
        let quad_f = faces[0].uv_transform.unwrap();
        let disc_f = faces[1].uv_transform.unwrap();
        let quad_b = faces[0].uv_transform_back.unwrap();
        let disc_b = faces[1].uv_transform_back.unwrap();
        for i in 0..9 {
            assert!((quad_f[i] - disc_f[i]).abs() < 1e-9);
            assert!((quad_b[i] - disc_b[i]).abs() < 1e-9);
        }
    }
}

#[test]
fn curves_over_existing_and_retracing_edges_omit_shared_edges() {
    let sq = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 10.0, 0.0],
        [0.0, 10.0, 0.0],
    ];

    let mut b1 = create();
    b1.add_face(&sq, &FaceOptions::default()).unwrap();
    b1.add_polyline(
        &sq,
        &PolylineOptions {
            closed: true,
            ..Default::default()
        },
    )
    .unwrap();
    let raw1 = b1.to_bytes().unwrap();
    assert!(!raw1.windows(6).any(|w| w == b"CCurve"));
    let m1 = SkpFile::from_buffer(raw1)
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(m1.root().edges.len(), 4);
    assert!(m1.root().edges.values().all(|e| e.curve_id.is_none()));

    let mut b2 = create();
    b2.add_face(&sq, &FaceOptions::default()).unwrap();
    b2.add_polyline(
        &[
            [20.0, -10.0, 0.0],
            [20.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [20.0, 10.0, 0.0],
            [20.0, 20.0, 0.0],
        ],
        &PolylineOptions::default(),
    )
    .unwrap();
    b2.add_polyline(
        &[
            [0.0, 30.0, 0.0],
            [10.0, 30.0, 0.0],
            [0.0, 30.0, 0.0],
            [10.0, 30.0, 0.0],
        ],
        &PolylineOptions::default(),
    )
    .unwrap();
    let m2 = round_trip(&mut b2);
    assert_eq!(m2.root().edges.len(), 9);
    let curve_ids: Vec<_> = m2
        .root()
        .edges
        .values()
        .filter_map(|e| e.curve_id)
        .collect();
    assert_eq!(curve_ids.len(), 4);
    let unique_curves: std::collections::BTreeSet<_> = curve_ids.into_iter().collect();
    assert_eq!(unique_curves.len(), 2);

    let mut b3 = create();
    let c8 = CircleOptions {
        num_segments: 8,
        ..Default::default()
    };
    b3.add_circle([0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 10.0, &c8)
        .unwrap();
    b3.add_circle([0.0, 0.0, 0.0], [0.0, 0.0, 1.0], 10.0, &c8)
        .unwrap();
    let m3 = round_trip(&mut b3);
    assert_eq!(m3.root().edges.len(), 8);
    assert_eq!(m3.root().arcs.len(), 1);
}

#[test]
fn textured_material_stores_sketchup_floor_average_color_for_png_and_white_for_jpeg_tiff() {
    fn from_hex(hex: &str) -> Vec<u8> {
        (0..hex.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap())
            .collect()
    }

    let png_frac = from_hex(concat!(
        "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73",
        "0000001649444154789c63b863a3a1517187c1664bf0e7531a00273705e5b95b39c2",
        "0000000049454e44ae426082",
    ));
    let png_rgba = from_hex(concat!(
        "89504e470d0a1a0a0000000d494844520000000200000002080600000072b60d24",
        "0000001849444154789c633c91a2f19f8181818191e1d70910cd00002f850418ec31f950",
        "0000000049454e44ae426082",
    ));
    let jpg_tile = from_hex(concat!(
        "ffd8ffe000104a46494600010100000100010000ffdb004300020101010101020101010202020202040302020202",
        "0504040304060506060605060606070908060709070606080b08090a0a0a0a0a06080b0c0b0a0c090a0a0affdb00",
        "4301020202020202050303050a0706070a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a",
        "0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0a0affc00011080008001003011100021101031101ffc4001f00000105",
        "01010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d",
        "01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a2526",
        "2728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485",
        "868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6",
        "d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffc4001f010003010101010101010101000000000000",
        "0102030405060708090a0bffc400b511000201020404030407050404000102770001020311040521310612415107",
        "61711322328108144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a4344",
        "45464748494a535455565758595a636465666768696a737475767778797a82838485868788898a92939495969798",
        "999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9",
        "eaf2f3f4f5f6f7f8f9faffda000c03010002110311003f00f27afe6b3fd483b0aff590ff009d73ffd9",
    ));
    let tif_solid = from_hex(concat!(
        "49492a00080000000a00000104000100000002000000010104000100000002000000020103000300000086000000",
        "03010300010000000100000006010300010000000200000011010400010000008c00000015010300010000000300",
        "000016010400010000000200000017010400010000000c0000001c01030001000000010000000000000008000800",
        "08003c8cd23c8cd23c8cd23c8cd2",
    ));

    let dir = std::env::temp_dir().join(format!(
        "openskp_rust_texcol_{}_{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir_all(&dir).unwrap();
    let p_frac = dir.join("frac.png");
    let p_rgba = dir.join("rgba.png");
    let p_jpg = dir.join("tile.jpg");
    let p_tif = dir.join("solid.tif");
    std::fs::write(&p_frac, &png_frac).unwrap();
    std::fs::write(&p_rgba, &png_rgba).unwrap();
    std::fs::write(&p_jpg, &jpg_tile).unwrap();
    std::fs::write(&p_tif, &tif_solid).unwrap();

    let mut b = create();
    let opts_fn = |name: &str| openskp::create::TextureMaterialOptions {
        filename: Some(name.to_owned()),
        ..Default::default()
    };
    let m_frac = b
        .add_texture_material_with_options("PngFrac", &p_frac, &opts_fn("frac.png"))
        .unwrap();
    let m_rgba = b
        .add_texture_material_with_options("PngRgba", &p_rgba, &opts_fn("rgba.png"))
        .unwrap();
    let m_jpg = b
        .add_texture_material_with_options("JpgTile", &p_jpg, &opts_fn("tile.jpg"))
        .unwrap();
    let m_tif = b
        .add_texture_material_with_options("TifSolid", &p_tif, &opts_fn("solid.tif"))
        .unwrap();
    for (i, m) in [m_frac, m_rgba, m_jpg, m_tif].into_iter().enumerate() {
        let x0 = (i as f64) * 20.0;
        b.add_face(
            &[
                [x0, 0.0, 0.0],
                [x0 + 10.0, 0.0, 0.0],
                [x0 + 10.0, 10.0, 0.0],
            ],
            &FaceOptions {
                material: Some(m),
                ..Default::default()
            },
        )
        .unwrap();
    }

    let raw = b.to_bytes().unwrap();
    let _ = std::fs::remove_dir_all(&dir);
    let parsed = SkpFile::from_buffer(raw.clone())
        .parse(&ParseOptions::default())
        .unwrap();
    let by_name: std::collections::BTreeMap<_, _> = parsed
        .materials
        .iter()
        .map(|m| (m.name.as_str(), m.color))
        .collect();
    assert_eq!(by_name["PngFrac"], [140, 140, 95, 255]);
    assert_eq!(by_name["PngRgba"], [100, 175, 120, 255]);
    assert_eq!(by_name["JpgTile"], [255, 255, 255, 255]);
    assert_eq!(by_name["TifSolid"], [255, 255, 255, 255]);

    let needle = [100u8, 175, 120, 127, 0, 100, 175, 120, 255];
    assert!(raw.windows(needle.len()).any(|w| w == needle));
}

#[test]
fn textured_material_from_bytes_round_trips() {
    let mut b = create();
    let topts = TextureMaterialOptions {
        applied_width: Some(24.0),
        applied_height: Some(12.0),
        ..Default::default()
    };
    let brick = b
        .add_texture_material_bytes("Brick", &fake_png_bytes(), &topts)
        .unwrap();
    assert_eq!(
        b.add_texture_material_bytes(
            "Brick",
            &fake_png_bytes(),
            &TextureMaterialOptions::default(),
        )
        .unwrap(),
        brick
    );
    let jpg_bytes = [
        0xFFu8, 0xD8, 0xFF, 0xE0, 0, 0x10, b'J', b'F', b'I', b'F', 0xFF, 0xD9,
    ];
    let tile = b
        .add_texture_material_bytes("Tile", &jpg_bytes, &TextureMaterialOptions::default())
        .unwrap();
    let tif_bytes = [b'I', b'I', 0x2A, 0x00, 0x08, 0x00, 0x00, 0x00];
    let scan = b
        .add_texture_material_bytes("Scan", &tif_bytes, &TextureMaterialOptions::default())
        .unwrap();
    let named = b
        .add_texture_material_bytes(
            "Custom",
            &fake_png_bytes(),
            &TextureMaterialOptions {
                filename: Some("assets/brick_albedo.png".to_owned()),
                ..Default::default()
            },
        )
        .unwrap();
    b.add_face(
        &square(),
        &FaceOptions {
            material: Some(brick),
            back_material: Some(tile),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_face(
        &[
            [200.0, 0.0, 0.0],
            [300.0, 0.0, 0.0],
            [300.0, 100.0, 0.0],
            [200.0, 100.0, 0.0],
        ],
        &FaceOptions {
            material: Some(scan),
            back_material: Some(named),
            ..Default::default()
        },
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.materials.len(), 4);
    let by_name: BTreeMap<_, _> = model
        .materials
        .iter()
        .map(|m| (m.name.as_str(), m))
        .collect();
    let mat = by_name["Brick"];
    let tex = mat.texture.as_ref().expect("texture");
    assert_eq!(tex.data.as_deref(), Some(fake_png_bytes().as_slice()));
    assert_eq!(tex.filename, "Brick.png");
    assert_eq!(tex.width, 24.0);
    assert_eq!(tex.height, 12.0);
    assert_eq!(
        by_name["Tile"].texture.as_ref().unwrap().filename,
        "Tile.jpg"
    );
    assert_eq!(
        by_name["Scan"].texture.as_ref().unwrap().filename,
        "Scan.tif"
    );
    assert_eq!(
        by_name["Custom"].texture.as_ref().unwrap().filename,
        "assets/brick_albedo.png"
    );
}

#[test]
fn textured_material_from_bytes_rejects_empty_and_unknown_bytes() {
    let mut b = create();
    assert!(b
        .add_texture_material_bytes("Empty", &[], &TextureMaterialOptions::default())
        .is_err());
    assert!(b
        .add_texture_material_bytes("Gif", b"GIF89a", &TextureMaterialOptions::default())
        .is_err());
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    assert!(b
        .add_texture_material_bytes(
            "TooLate",
            &fake_png_bytes(),
            &TextureMaterialOptions::default(),
        )
        .is_err());
}

#[test]
fn polyline_layer_round_trips_on_every_edge() {
    let mut b = create();
    let walls = b.add_layer("Walls", &LayerOptions::default()).unwrap();
    let room = {
        let mut d = b
            .add_component_definition("Room", &DefinitionOptions::default())
            .unwrap();
        d.add_polyline(
            &[[0.0, 0.0, 0.0], [5.0, 0.0, 0.0], [5.0, 5.0, 0.0]],
            &PolylineOptions {
                layer: Some(walls),
                ..Default::default()
            },
        )
        .unwrap();
        d.close().unwrap()
    };
    b.add_instance(room, &InstanceOptions::default()).unwrap();
    b.add_polyline(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
        &PolylineOptions {
            layer: Some(walls),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_polyline(
        &[[0.0, 20.0, 0.0], [10.0, 20.0, 0.0]],
        &PolylineOptions::default(),
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().edges.len(), 3);
    let on_walls = model
        .root()
        .edges
        .values()
        .filter(|e| e.layer == "Walls")
        .count();
    let untagged = model
        .root()
        .edges
        .values()
        .filter(|e| e.layer.is_empty() || e.layer == "Layer0")
        .count();
    assert_eq!(on_walls, 2);
    assert_eq!(untagged, 1);
    let def = model
        .definitions
        .values()
        .find(|d| d.name == "Room")
        .expect("Room");
    assert_eq!(def.edges.len(), 2);
    assert!(def.edges.values().all(|e| e.layer == "Walls"));
}

#[test]
fn polyline_rejects_a_foreign_layer_handle() {
    let mut b = create();
    let bad = PolylineOptions {
        layer: Some(42),
        ..Default::default()
    };
    assert!(b
        .add_polyline(&[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0]], &bad)
        .is_err());
    let mut def = b
        .add_component_definition("Room", &DefinitionOptions::default())
        .unwrap();
    assert!(def
        .add_polyline(&[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0]], &bad)
        .is_err());
}

#[test]
fn dimension_text_override_round_trips() {
    let mut b = create();
    let room = {
        let mut d = b
            .add_component_definition("Room", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.add_dimension_with_options(
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [0.0, -5.0, 0.0],
            &DimensionOptions {
                text: "Stud A".to_owned(),
                ..Default::default()
            },
        )
        .unwrap();
        d.close().unwrap()
    };
    b.add_instance(room, &InstanceOptions::default()).unwrap();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    b.add_dimension_with_options(
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [0.0, -5.0, 0.0],
        &DimensionOptions {
            text: "Wall A".to_owned(),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_dimension_with_options(
        [0.0, 0.0, 0.0],
        [0.0, 10.0, 0.0],
        [-5.0, 0.0, 0.0],
        &DimensionOptions::default(),
    )
    .unwrap();

    let model = round_trip(&mut b);
    assert_eq!(model.root().dimensions.len(), 2);
    assert_eq!(model.root().dimensions[0].text, "Wall A");
    assert!(model.root().dimensions[1].text.is_empty());
    let def = model
        .definitions
        .values()
        .find(|d| d.name == "Room")
        .expect("Room");
    assert_eq!(def.dimensions.len(), 1);
    assert_eq!(def.dimensions[0].text, "Stud A");
}

#[test]
fn section_plane_options_round_trip_layer_and_hidden_flag() {
    let mut b = create();
    let cuts = b.add_layer("Cuts", &LayerOptions::default()).unwrap();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    b.add_section_plane_with_options(
        [0.0, 0.0, 5.0],
        [0.0, 0.0, 1.0],
        &SectionPlaneOptions {
            layer: Some(cuts),
            hidden: true,
            locked: true,
        },
    )
    .unwrap();
    b.add_section_plane([0.0, 5.0, 0.0], [0.0, 1.0, 0.0])
        .unwrap();

    let raw = b.to_bytes().unwrap();
    let sp_pos = raw
        .windows(b"CSectionPlane".len())
        .position(|w| w == b"CSectionPlane")
        .expect("CSectionPlane class declared");
    // Class header: 2 (0xFFFF) + 2 (schema) + 2 (len) + 13 ("CSectionPlane") + 4 (preamble) = 23;
    // drawbase[7] is the locked flag byte.
    let db_pos = sp_pos - 6 + 23;
    assert_eq!(raw[db_pos + 2], 1); // hidden
    assert_eq!(raw[db_pos + 7], 1); // locked

    let model = SkpFile::from_buffer(raw)
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.root().section_planes.len(), 2);
    assert_eq!(model.root().section_planes[0].layer, "Cuts");
    assert!(model.root().section_planes[0].hidden);
    assert!(!model.root().section_planes[1].hidden);
    assert_ne!(model.root().section_planes[1].layer, "Cuts");
}

#[test]
fn section_plane_inside_a_component_definition() {
    let mut b = create();
    let cuts = b.add_layer("Cuts", &LayerOptions::default()).unwrap();
    let room = {
        let mut d = b
            .add_component_definition("Room", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.add_section_plane_with_options(
            [0.0, 0.0, 3.0],
            [0.0, 0.0, -1.0],
            &SectionPlaneOptions {
                layer: Some(cuts),
                hidden: true,
                locked: false,
            },
        )
        .unwrap();
        d.close().unwrap()
    };
    b.add_instance(room, &InstanceOptions::default()).unwrap();

    let model = round_trip(&mut b);
    let def = model
        .definitions
        .values()
        .find(|d| d.name == "Room")
        .expect("Room");
    assert_eq!(def.section_planes.len(), 1);
    assert_eq!(def.section_planes[0].layer, "Cuts");
    assert!(def.section_planes[0].hidden);
    assert!(model.root().section_planes.is_empty());
}

#[test]
fn section_plane_rejects_a_foreign_layer_handle() {
    let mut b = create();
    let bad = SectionPlaneOptions {
        layer: Some(42),
        hidden: false,
        locked: false,
    };
    assert!(b
        .add_section_plane_with_options([0.0, 0.0, 0.0], [0.0, 0.0, 1.0], &bad)
        .is_err());
    let mut def = b
        .add_component_definition("Room", &DefinitionOptions::default())
        .unwrap();
    assert!(def
        .add_section_plane_with_options([0.0, 0.0, 0.0], [0.0, 0.0, 1.0], &bad)
        .is_err());
}

#[test]
fn component_and_root_annotations_share_single_sk_font() {
    let mut b = create();
    let room = {
        let mut d = b
            .add_component_definition("Room", &DefinitionOptions::default())
            .unwrap();
        d.add_face(&square(), &FaceOptions::default()).unwrap();
        d.add_dimension_with_options(
            [0.0, 0.0, 0.0],
            [100.0, 0.0, 0.0],
            [0.0, -8.0, 0.0],
            &DimensionOptions {
                layer: None,
                hidden: false,
                text: "Stud A".to_owned(),
                ..Default::default()
            },
        )
        .unwrap();
        d.add_text(
            "In definition",
            [0.0, 0.0, 0.0],
            DEFAULT_TEXT_LEADER,
            &TextOptions::default(),
        )
        .unwrap();
        d.close().unwrap()
    };
    b.add_instance(room, &InstanceOptions::default()).unwrap();
    b.add_face(&square(), &FaceOptions::default()).unwrap();
    b.add_dimension_with_options(
        [0.0, 0.0, 0.0],
        [100.0, 0.0, 0.0],
        [0.0, -12.0, 0.0],
        &DimensionOptions {
            layer: None,
            hidden: false,
            text: "Wall A".to_owned(),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_text("At root", [50.0, 50.0, 0.0], DEFAULT_TEXT_LEADER)
        .unwrap();

    let raw = b.to_bytes().unwrap();
    let verdana_utf16: Vec<u8> = "Verdana"
        .encode_utf16()
        .flat_map(|u| u.to_le_bytes())
        .collect();
    let verdana_count = raw
        .windows(verdana_utf16.len())
        .filter(|w| *w == verdana_utf16.as_slice())
        .count();
    assert_eq!(verdana_count, 3);

    let model = SkpFile::from_buffer(raw)
        .parse(&ParseOptions::default())
        .unwrap();
    let room_def = model
        .definitions
        .values()
        .find(|d| d.name == "Room")
        .expect("Room");
    assert_eq!(room_def.dimensions.len(), 1);
    assert_eq!(room_def.dimensions[0].text, "Stud A");
    assert_eq!(room_def.texts.len(), 1);
    assert_eq!(room_def.texts[0].text, "In definition");
    assert_eq!(model.root().dimensions.len(), 1);
    assert_eq!(model.root().dimensions[0].text, "Wall A");
    assert_eq!(model.root().texts.len(), 1);
    assert_eq!(model.root().texts[0].text, "At root");
}
