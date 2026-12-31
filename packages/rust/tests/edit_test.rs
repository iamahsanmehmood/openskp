//! Tests for `openskp::edit::open_existing`, ported from the C++ `edit_test.cpp`: build a file
//! with the writer, save it, reopen it with `open_existing()`, and check the rebuilt builder's own
//! re-parsed output preserves the original's structure - plus an end-to-end pass against a real
//! SketchUp-SDK-authored fixture (capilla_quiroz_v17.skp).
//!
//! `open_existing` only accepts legacy-format sources, and the writer only emits that format, so
//! `legacy.rs` is ported. The replay itself is exercised against VFF-parsed models by the unit
//! tests in `src/edit.rs`.

mod common;

use std::path::PathBuf;

use common::fixture;
use openskp::create::{
    create, Color3, DefinitionOptions, FaceOptions, GuideOptions, InstanceOptions, LayerOptions,
    Point3,
};
use openskp::{open_existing, OpenExistingError, ParseOptions, SkpFile, SkpModel};

fn temp_skp(stem: &str) -> PathBuf {
    std::env::temp_dir().join(format!("openskp_edit_test_{stem}.skp"))
}

/// A syntactically-tiny PNG - just the magic bytes plus filler.
fn fake_png_bytes() -> Vec<u8> {
    let mut data = vec![0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n'];
    data.extend(std::iter::repeat_n(0x42, 64));
    data
}

fn parse(bytes: Vec<u8>) -> SkpModel {
    SkpFile::from_buffer(bytes)
        .parse(&ParseOptions::default())
        .expect("parse")
}

fn square(size: f64) -> Vec<Point3> {
    vec![
        [0.0, 0.0, 0.0],
        [size, 0.0, 0.0],
        [size, size, 0.0],
        [0.0, size, 0.0],
    ]
}

#[test]
fn rejects_a_modern_non_legacy_file() {
    let err = open_existing(fixture("Untitled.skp")).unwrap_err();
    assert!(matches!(err, OpenExistingError::Write(_)), "{err:?}");
}

#[test]
fn rejects_a_missing_file() {
    let err = open_existing(fixture("does_not_exist_at_all.skp")).unwrap_err();
    assert!(matches!(err, OpenExistingError::Write(_)), "{err:?}");
}

#[test]
fn round_trips_a_freshly_built_file() {
    let path = temp_skp("roundtrip");
    {
        let mut builder = create();
        let red = builder.add_material("Red", [255, 0, 0], None).unwrap();
        let roof = builder.add_layer("Roof", &LayerOptions::default()).unwrap();

        let mut chair = builder
            .add_component_definition("Chair", &DefinitionOptions::default())
            .unwrap();
        chair
            .add_face(&square(20.0), &FaceOptions::default())
            .unwrap();
        let chair = chair.close().unwrap();
        let iopts = InstanceOptions {
            translation: [200.0, 0.0, 0.0],
            ..Default::default()
        };
        builder.add_instance(chair, &iopts).unwrap();

        let opts = FaceOptions {
            material: Some(red),
            layer: Some(roof),
            ..Default::default()
        };
        builder.add_face(&square(100.0), &opts).unwrap();
        builder.save(&path).unwrap();
    }

    let mut result = open_existing(&path).unwrap();
    assert!(result.builder.materials_by_name().contains_key("Red"));
    assert!(result.builder.layers_by_name().contains_key("Roof"));
    assert!(result.definitions.contains_key("Chair"));

    // The rebuilt file should carry the same face/material/layer/instance/definition counts as
    // the original when parsed back with our own reader.
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    assert_eq!(rebuilt.materials.len(), 1);
    assert_eq!(rebuilt.layers.len(), 2); // Layer0 + Roof
    assert_eq!(rebuilt.definitions.len(), 1);
    assert_eq!(rebuilt.root().faces.len(), 1);
    assert_eq!(rebuilt.root().instances.len(), 1);

    let _ = std::fs::remove_file(&path);
}

#[test]
fn default_projected_texture_gets_an_explicit_uv_pin_not_left_corrupted() {
    // Found via cross-language analysis (2026-08-28): replay_materials wrote every rebuilt
    // texture material with a corrupted default applied height, and replay_uv only replayed a
    // face's UV when it already had an explicit uv_transform - leaving a DEFAULT-projected
    // textured face's material corrupted end to end. Both are fixed; this checks the rebuilt face
    // actually gets a pin and that the material's applied size isn't the corrupted sentinel.
    let png_path = std::env::temp_dir().join("openskp_edit_test_uv_texture.png");
    std::fs::write(&png_path, fake_png_bytes()).unwrap();
    let path = temp_skp("default_projected_texture");
    {
        let mut builder = create();
        let brick = builder
            .add_texture_material("Brick", &png_path, None, None, None)
            .unwrap();
        let opts = FaceOptions {
            material: Some(brick),
            ..Default::default()
        };
        builder.add_face(&square(100.0), &opts).unwrap(); // no front_uv
        builder.save(&path).unwrap();
    }
    let _ = std::fs::remove_file(&png_path);

    let mut result = open_existing(&path).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    assert_eq!(rebuilt.materials.len(), 1);
    let texture = rebuilt.materials[0].texture.as_ref().expect("texture");
    assert_eq!(texture.width, 1.0);
    assert_eq!(texture.height, 1.0);
    assert_eq!(rebuilt.root().faces.len(), 1);
    assert!(rebuilt
        .root()
        .faces
        .values()
        .next()
        .unwrap()
        .uv_transform
        .is_some());
}

#[test]
fn genuinely_empty_instance_name_is_preserved_not_replaced() {
    // Found via cross-language analysis (2026-08-28): add_instance's own name fallback and
    // replay_instance's `if !inst.name.is_empty()` both silently replaced a genuinely empty
    // instance name with its definition's name.
    let path = temp_skp("empty_instance_name");
    {
        let mut builder = create();
        let mut bx = builder
            .add_component_definition("Box", &DefinitionOptions::default())
            .unwrap();
        bx.add_face(&square(10.0), &FaceOptions::default()).unwrap();
        let bx = bx.close().unwrap();
        let iopts = InstanceOptions {
            name: Some(String::new()),
            ..Default::default()
        };
        builder.add_instance(bx, &iopts).unwrap();
        builder.save(&path).unwrap();
    }

    let source = SkpFile::open(&path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(source.root().instances.len(), 1);
    assert_eq!(source.root().instances[0].name, "");

    let mut result = open_existing(&path).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    assert_eq!(rebuilt.root().instances.len(), 1);
    assert_eq!(rebuilt.root().instances[0].name, "");
}

#[test]
fn genuinely_empty_definition_name_is_preserved_not_replaced() {
    // Same bug class as the empty instance name case above: a fabricated "Definition<id>" name
    // used to replace a genuinely empty one. SketchUp Groups are internally just unnamed
    // component definitions, so an empty name is common in real files.
    let path = temp_skp("empty_definition_name");
    {
        let mut builder = create();
        let mut bx = builder
            .add_component_definition("", &DefinitionOptions::default())
            .unwrap();
        bx.add_face(&square(10.0), &FaceOptions::default()).unwrap();
        let bx = bx.close().unwrap();
        builder
            .add_instance(bx, &InstanceOptions::default())
            .unwrap();
        builder.save(&path).unwrap();
    }

    let source = SkpFile::open(&path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(source.definitions.len(), 1);
    assert_eq!(source.definitions.values().next().unwrap().name, "");

    let mut result = open_existing(&path).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    assert_eq!(rebuilt.definitions.len(), 1);
    assert_eq!(rebuilt.definitions.values().next().unwrap().name, "");
}

#[test]
fn returned_builder_can_add_more_geometry_and_cannot_register_new_sections() {
    let path = temp_skp("addmore");
    {
        let mut builder = create();
        builder
            .add_face(&square(10.0), &FaceOptions::default())
            .unwrap();
        builder.save(&path).unwrap();
    }

    let mut result = open_existing(&path).unwrap();
    // More geometry is fine.
    result
        .builder
        .add_face(
            &[
                [50.0, 50.0, 0.0],
                [60.0, 50.0, 0.0],
                [60.0, 60.0, 0.0],
                [50.0, 60.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    // Registering a genuinely new material/layer is not - the file format's ordering
    // requirement (materials/layers/definitions before any geometry) was already satisfied by
    // replaying the source's own root-level geometry.
    let color: Color3 = [1, 2, 3];
    assert!(result.builder.add_material("New", color, None).is_err());
    assert!(result
        .builder
        .add_layer("New", &LayerOptions::default())
        .is_err());

    let model = parse(result.builder.to_bytes().unwrap());
    assert_eq!(model.root().faces.len(), 2);

    let _ = std::fs::remove_file(&path);
}

#[test]
fn definitions_map_allows_placing_more_instances_of_an_existing_definition() {
    let path = temp_skp("moreinstances");
    {
        let mut builder = create();
        let mut wheel = builder
            .add_component_definition("Wheel", &DefinitionOptions::default())
            .unwrap();
        wheel
            .add_face(&square(10.0), &FaceOptions::default())
            .unwrap();
        let wheel = wheel.close().unwrap();
        builder
            .add_instance(wheel, &InstanceOptions::default())
            .unwrap();
        builder.save(&path).unwrap();
    }

    let mut result = open_existing(&path).unwrap();
    let wheel = *result.definitions.get("Wheel").expect("Wheel");
    let opts = InstanceOptions {
        translation: [500.0, 0.0, 0.0],
        ..Default::default()
    };
    result.builder.add_instance(wheel, &opts).unwrap();

    let model = parse(result.builder.to_bytes().unwrap());
    assert_eq!(model.root().instances.len(), 2);

    let _ = std::fs::remove_file(&path);
}

#[test]
fn empty_blank_scaffold_has_no_geometry_to_replay_but_still_opens() {
    // An empty v17 blank document has 0 materials/layers-beyond-Layer0/definitions/root entities -
    // exercises the "nothing to replay" path (no crash, an empty-but-valid builder).
    let path = temp_skp("empty_blank");
    std::fs::write(&path, openskp::create::build_blank_v17().data).unwrap();
    let mut result = open_existing(&path).unwrap();
    let _ = std::fs::remove_file(&path);
    assert!(result.definitions.is_empty());
    // Can't call to_bytes() yet - matches create()'s own "no geometry added" guard - but adding a
    // face and saving should work.
    assert!(result.builder.to_bytes().is_err());
    result
        .builder
        .add_face(
            &[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0]],
            &FaceOptions::default(),
        )
        .unwrap();
    result.builder.to_bytes().unwrap();
}

#[test]
fn preserves_opened_file_defaults_instead_of_replacing_with_openskp_defaults() {
    let src_path = fixture("capilla_quiroz_v17.skp");
    let src_raw = std::fs::read(&src_path).unwrap();
    let src_defaults = openskp::create::extract_classic_defaults(&src_raw);
    let original = SkpFile::open(&src_path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    let mut result = open_existing(&src_path).unwrap();
    let rebuilt_bytes = result.builder.to_bytes().unwrap();
    let rebuilt_defaults = openskp::create::extract_classic_defaults(&rebuilt_bytes);
    let rebuilt = parse(rebuilt_bytes);

    assert_eq!(rebuilt.face_front_color, original.face_front_color);
    assert_eq!(rebuilt.face_back_color, original.face_back_color);
    assert_ne!(rebuilt.face_front_color, Some([242, 242, 242]));
    assert_eq!(rebuilt.layers[0].color, original.layers[0].color);
    assert_ne!(rebuilt.layers[0].color, [120, 120, 120]);
    for i in 0..3 {
        assert!((rebuilt_defaults.camera_eye[i] - src_defaults.camera_eye[i]).abs() < 1e-6);
        assert!((rebuilt_defaults.camera_target[i] - src_defaults.camera_target[i]).abs() < 1e-6);
    }
    assert_eq!(
        rebuilt_defaults.camera_perspective,
        src_defaults.camera_perspective
    );
    assert_eq!(
        rebuilt_defaults.saved_style_name,
        src_defaults.saved_style_name
    );
    assert_ne!(rebuilt_defaults.saved_style_name, "OpenSKP Default");
    assert_eq!(rebuilt_defaults.model_guid, src_defaults.model_guid);
    assert_eq!(rebuilt_defaults.city, src_defaults.city);
    assert_eq!(rebuilt_defaults.country, src_defaults.country);
    assert_eq!(rebuilt_defaults.latitude, src_defaults.latitude);
    assert_eq!(rebuilt_defaults.longitude, src_defaults.longitude);
    assert_eq!(rebuilt_defaults.dim_font_name, src_defaults.dim_font_name);
    assert_eq!(rebuilt_defaults.text_font_name, src_defaults.text_font_name);
}

// ---------------------------------------------------------------------------------------------
// End-to-end against a real SketchUp-SDK-authored fixture.
// ---------------------------------------------------------------------------------------------

#[test]
fn real_fixture_round_trips_with_consistent_top_level_counts() {
    let original = SkpFile::open(fixture("capilla_quiroz_v17.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    let mut result = open_existing(fixture("capilla_quiroz_v17.skp")).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());

    // Materials and layers are replayed 1:1.
    assert_eq!(rebuilt.materials.len(), original.materials.len());
    assert_eq!(rebuilt.layers.len(), original.layers.len());
    // Definitions with no replayable geometry are skipped (and warned about), so the definition
    // count can be lower but never higher.
    assert!(rebuilt.definitions.len() <= original.definitions.len());
}

#[test]
fn replays_nested_definition_construction() {
    let path = temp_skp("nested_construction");
    {
        let mut builder = create();
        let mut nested = builder
            .add_component_definition("GuideGroup", &DefinitionOptions::default())
            .unwrap();
        nested
            .add_face(&square(10.0), &FaceOptions::default())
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
        builder
            .add_instance(nested, &InstanceOptions::default())
            .unwrap();
        builder
            .add_face(
                &[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                &FaceOptions::default(),
            )
            .unwrap();
        builder.save(&path).unwrap();
    }

    let mut result = open_existing(&path).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    let group = rebuilt
        .definitions
        .values()
        .find(|d| d.name == "GuideGroup")
        .expect("GuideGroup");
    assert_eq!(group.construction_points.len(), 1);
    common::assert_near(group.construction_points[0].position[0], 4.0, 1e-9);
    assert_eq!(group.construction_lines.len(), 1);
    assert!(
        group.construction_lines[0].start.is_some() && group.construction_lines[0].end.is_some()
    );
}

// Ported from the C++ edit_test.cpp (openskp#475): open_existing replays a guide's hidden flag
// and layer.
#[test]
fn replays_guide_hidden_flag_and_layer() {
    let path = temp_skp("guide_hidden_layer");
    {
        let mut builder = create();
        let guides = builder
            .add_layer("Guides", &LayerOptions::default())
            .unwrap();
        builder
            .add_face(
                &[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
                &FaceOptions::default(),
            )
            .unwrap();
        builder
            .add_construction_point(
                [1.0, 2.0, 3.0],
                &GuideOptions {
                    layer: None,
                    hidden: true,
                    ..Default::default()
                },
            )
            .unwrap();
        builder
            .add_construction_line(
                [0.0; 3],
                Some([12.0, 0.0, 0.0]),
                None,
                &GuideOptions {
                    layer: Some(guides),
                    hidden: true,
                    ..Default::default()
                },
            )
            .unwrap();
        builder.save(&path).unwrap();
    }

    let mut result = open_existing(&path).unwrap();
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    let points = &rebuilt.root().construction_points;
    assert_eq!(points.len(), 1);
    assert!(points[0].hidden);
    let lines = &rebuilt.root().construction_lines;
    assert_eq!(lines.len(), 1);
    assert!(lines[0].hidden);
    assert_eq!(lines[0].layer, "Guides");
}

#[test]
fn skips_definitions_whose_only_guides_cannot_be_replayed() {
    let path = temp_skp("half_zero_guides");
    let mut builder = create();
    let half = {
        let mut def = builder
            .add_component_definition("Half", &DefinitionOptions::default())
            .unwrap();
        def.add_construction_line(
            [0.0; 3],
            Some([12345.0, 0.0, 0.0]),
            None,
            &GuideOptions::default(),
        )
        .unwrap();
        def.close().unwrap()
    };
    let zero = {
        let mut def = builder
            .add_component_definition("Zero", &DefinitionOptions::default())
            .unwrap();
        def.add_construction_line(
            [0.0; 3],
            Some([54321.0, 0.0, 0.0]),
            None,
            &GuideOptions::default(),
        )
        .unwrap();
        def.close().unwrap()
    };
    let tri = [[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]];
    builder.add_face(&tri, &FaceOptions::default()).unwrap();
    builder
        .add_instance(half, &InstanceOptions::default())
        .unwrap();
    builder
        .add_instance(zero, &InstanceOptions::default())
        .unwrap();

    let mut raw = builder.to_bytes().unwrap();
    for (target, repl) in [(12345.0_f64, 1e30_f64), (54321.0_f64, 0.0_f64)] {
        let needle = target.to_le_bytes();
        let pos = raw
            .windows(8)
            .position(|w| w == needle)
            .expect("f64 marker");
        raw[pos..pos + 8].copy_from_slice(&repl.to_le_bytes());
    }
    std::fs::write(&path, &raw).unwrap();

    let mut result = open_existing(&path).unwrap();
    let _ = std::fs::remove_file(&path);

    assert!(!result.definitions.contains_key("Half"));
    assert!(!result.definitions.contains_key("Zero"));
    let warnings = &result.warnings;
    assert!(warnings.iter().any(|w| w.contains("'Half': skipped")));
    assert!(warnings.iter().any(|w| w.contains("'Zero': skipped")));
    let rebuilt = parse(result.builder.to_bytes().unwrap());
    assert_eq!(rebuilt.root().faces.len(), 1);
    assert!(rebuilt.definitions.is_empty());
}

#[test]
fn preserves_texture_filenames_including_empty_without_embedding_temp_path() {
    use openskp::create::{ImageOptions, TextureMaterialOptions};

    let temp_dir_str = std::env::temp_dir()
        .to_string_lossy()
        .trim_end_matches(['\\', '/'])
        .to_owned();
    let ascii_needle = temp_dir_str.as_bytes().to_vec();
    let utf16_needle: Vec<u8> = temp_dir_str
        .encode_utf16()
        .flat_map(u16::to_le_bytes)
        .collect();
    let assert_no_temp_dir = |bytes: &[u8]| {
        assert!(
            !bytes.windows(ascii_needle.len()).any(|w| w == ascii_needle),
            "saved bytes contain ASCII temp dir"
        );
        assert!(
            !bytes.windows(utf16_needle.len()).any(|w| w == utf16_needle),
            "saved bytes contain UTF-16LE temp dir"
        );
    };

    let png_path =
        std::env::temp_dir().join(format!("openskp_rs_667_tex_{}.png", std::process::id()));
    std::fs::write(&png_path, fake_png_bytes()).unwrap();

    let mut def_builder = create();
    let def_mat = def_builder
        .add_texture_material("DefaultMat", &png_path, None, None, None)
        .unwrap();
    def_builder
        .add_face(
            &square(10.0),
            &FaceOptions {
                material: Some(def_mat),
                ..Default::default()
            },
        )
        .unwrap();
    let def_model = parse(def_builder.to_bytes().unwrap());
    assert_eq!(
        def_model.materials[0].texture.as_ref().unwrap().filename,
        png_path.file_name().unwrap().to_string_lossy()
    );

    let src_path = temp_skp("tex_filenames_667");
    {
        let mut builder = create();
        let m1 = builder
            .add_texture_material_with_options(
                "Concrete",
                &png_path,
                &TextureMaterialOptions {
                    filename: Some("Polished Concrete Old.jpg".to_owned()),
                    ..Default::default()
                },
            )
            .unwrap();
        let m2 = builder
            .add_texture_material_with_options(
                "Nameless",
                &png_path,
                &TextureMaterialOptions {
                    filename: Some(String::new()),
                    ..Default::default()
                },
            )
            .unwrap();
        builder
            .add_image(
                &png_path,
                20.0,
                10.0,
                &ImageOptions {
                    filename: Some("Poster.png".to_owned()),
                    ..Default::default()
                },
            )
            .unwrap();
        builder
            .add_face(
                &square(100.0),
                &FaceOptions {
                    material: Some(m1),
                    ..Default::default()
                },
            )
            .unwrap();
        builder
            .add_face(
                &[
                    [200.0, 0.0, 0.0],
                    [300.0, 0.0, 0.0],
                    [300.0, 100.0, 0.0],
                    [200.0, 100.0, 0.0],
                ],
                &FaceOptions {
                    material: Some(m2),
                    ..Default::default()
                },
            )
            .unwrap();
        builder.save(&src_path).unwrap();
    }
    let orig = SkpFile::open(&src_path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let orig_names: std::collections::BTreeMap<_, _> = orig
        .materials
        .iter()
        .map(|m| (m.name.clone(), m.texture.as_ref().unwrap().filename.clone()))
        .collect();
    assert_eq!(orig_names["__openskp_image_2"], "Poster.png");
    assert_eq!(orig_names["Nameless"], "Nameless.png");

    let mut edited = open_existing(&src_path).unwrap();
    let saved_bytes = edited.builder.to_bytes().unwrap();
    let _ = std::fs::remove_file(&src_path);
    let _ = std::fs::remove_file(&png_path);

    assert_no_temp_dir(&saved_bytes);
    let rebuilt = parse(saved_bytes);
    let rebuilt_names: std::collections::BTreeMap<_, _> = rebuilt
        .materials
        .iter()
        .map(|m| (m.name.clone(), m.texture.as_ref().unwrap().filename.clone()))
        .collect();
    assert_eq!(rebuilt_names, orig_names);
}

#[test]
fn preserves_non_unit_texture_applied_size_and_pinned_uvs() {
    let png_path = std::env::temp_dir().join("openskp_edit_test_scaled_uv_rs.png");
    std::fs::write(&png_path, fake_png_bytes()).unwrap();
    let path = temp_skp("scaled_uv_edit_rs");
    {
        let mut builder = create();
        let front = builder
            .add_texture_material("FrontTex", &png_path, Some(20.0), Some(10.0), None)
            .unwrap();
        let back = builder
            .add_texture_material("BackTex", &png_path, Some(8.0), Some(4.0), None)
            .unwrap();
        let opts = FaceOptions {
            material: Some(front),
            back_material: Some(back),
            front_uv: Some(vec![
                ([0.0, 0.0, 0.0], [0.0, 0.0]),
                ([50.0, 0.0, 0.0], [2.5, 0.0]),
                ([0.0, 40.0, 0.0], [0.0, 1.0]),
            ]),
            back_uv: Some(vec![
                ([0.0, 0.0, 0.0], [0.25, 0.5]),
                ([50.0, 0.0, 0.0], [2.75, 0.5]),
                ([0.0, 40.0, 0.0], [0.25, 2.5]),
            ]),
            ..Default::default()
        };
        builder
            .add_face(
                &[
                    [50.0, 0.0, 0.0],
                    [50.0, 40.0, 0.0],
                    [0.0, 40.0, 0.0],
                    [0.0, 0.0, 0.0],
                ],
                &opts,
            )
            .unwrap();
        builder.save(&path).unwrap();
    }
    let _ = std::fs::remove_file(&png_path);

    let orig = SkpFile::open(&path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let mut edited = open_existing(&path).unwrap();
    let rebuilt = parse(edited.builder.to_bytes().unwrap());
    let _ = std::fs::remove_file(&path);

    assert_eq!(rebuilt.materials.len(), 2);
    let by_name: std::collections::BTreeMap<_, _> = rebuilt
        .materials
        .iter()
        .map(|m| {
            let t = m.texture.as_ref().unwrap();
            (m.name.as_str(), (t.width, t.height))
        })
        .collect();
    assert_eq!(by_name["FrontTex"], (10.0, 20.0));
    assert_eq!(by_name["BackTex"], (4.0, 8.0));

    let orig_face = orig.root().faces.values().next().unwrap();
    let rebuilt_face = rebuilt.root().faces.values().next().unwrap();
    let of = orig_face.uv_transform.unwrap();
    let rf = rebuilt_face.uv_transform.unwrap();
    let ob = orig_face.uv_transform_back.unwrap();
    let rb = rebuilt_face.uv_transform_back.unwrap();
    for i in 0..9 {
        assert!((rf[i] - of[i]).abs() < 1e-6);
        assert!((rb[i] - ob[i]).abs() < 1e-6);
    }
}

#[test]
fn preserves_pre2020_derived_units_old_versions_display_shadows_georef_and_tiff_textures() {
    use openskp::create::{
        build_blank_v17_with_defaults, extract_classic_defaults, ClassicAttrVal, ClassicDefaults,
        TextureMaterialOptions,
    };

    // 1 & 3. Pre-2020 Area/Volume derivation + DisplayShadows on capilla_quiroz_v17.skp.
    let cap_out = open_existing(fixture("capilla_quiroz_v17.skp"))
        .unwrap()
        .builder
        .to_bytes()
        .unwrap();
    let cap_def = extract_classic_defaults(&cap_out);
    assert_eq!(cap_def.length_unit, 4);
    assert_eq!(cap_def.area_unit, 4);
    assert_eq!(cap_def.volume_unit, 4);
    assert_eq!(cap_def.area_precision, 2);
    assert_eq!(cap_def.volume_precision, 2);
    assert!(cap_def.display_shadows);

    // 2a. SketchUp 3 inline camera, CShadowInfo, pre-style name ("Style" / ""), and CRenderingOptions.
    let v3_out = open_existing(fixture("legacy_v3_synthetic.skp"))
        .unwrap()
        .builder
        .to_bytes()
        .unwrap();
    let v3_def = extract_classic_defaults(&v3_out);
    assert!((v3_def.camera_eye[0] - 100.0).abs() < 1e-6);
    assert!((v3_def.camera_eye[1] + 100.0).abs() < 1e-6);
    assert!((v3_def.camera_eye[2] - 100.0).abs() < 1e-6);
    assert!(!v3_def.camera_perspective);
    assert_eq!(v3_def.saved_style_name, "Style");
    assert_eq!(v3_def.saved_style_description, "");
    assert_eq!(v3_def.city, "Boulder (CO)");
    assert_eq!(v3_def.country, "USA");
    assert_eq!(v3_def.shadow_time, 1_782_048_600);
    assert!((v3_def.saved_style_items[&1009] - 4.0).abs() < 1e-6);
    assert!((v3_def.saved_style_items[&1011] - 5.0).abs() < 1e-6);
    assert_eq!(v3_def.length_format, 1);
    assert_eq!(v3_def.length_precision, 4);
    assert_eq!(v3_def.area_precision, 2);
    assert_eq!(v3_def.volume_precision, 2);

    // 2b. SketchUp 4 & 6 tail OptionsProviders (Units/Page/Slideshow), style, and rendering options.
    for fname in ["color_by_tag_v4.skp", "color_by_tag_v6.skp"] {
        let old_out = open_existing(fixture(fname))
            .unwrap()
            .builder
            .to_bytes()
            .unwrap();
        let old_def = extract_classic_defaults(&old_out);
        let old_model = parse(old_out);
        assert!(old_model.color_by_tag);
        assert_eq!(old_def.saved_style_name, "Style");
        assert_eq!(old_def.saved_style_description, "");
        assert_eq!(old_def.length_format, 1);
        assert_eq!(old_def.length_precision, 4);
        assert_eq!(old_def.area_precision, 2);
        assert_eq!(old_def.volume_precision, 2);
        assert!((old_def.transition_time - 1.5).abs() < 1e-6);
        assert!(old_def.loop_slideshow);
        assert!((old_def.slide_time - 1.0).abs() < 1e-6);
        assert!((old_def.saved_style_items[&1009] - 4.0).abs() < 1e-6);
        assert!((old_def.saved_style_items[&1011] - 5.0).abs() < 1e-6);
    }

    // 2c, 3 & 4. SketchUp 8 CSkpStyle (fmt_ver=1, kind=5 STYLE_COLOR, kind=3 STYLE_INT32),
    // non-style CRenderingOptions, and GeoReference dictionary.
    let saved_front = u32::from_le_bytes([212, 188, 140, 255]) as f64;
    let work_front = u32::from_le_bytes([195, 175, 130, 255]) as f64;
    let saved_bg = u32::from_le_bytes([235, 240, 245, 255]) as f64;
    let mut su8_defaults = ClassicDefaults {
        saved_style_name: "SU8 Architectural".to_owned(),
        saved_style_description: "SketchUp 8 style with kind=5 colours.".to_owned(),
        working_style_name: "SU8 Working".to_owned(),
        working_style_description: "Modified SU8 working style.".to_owned(),
        display_shadows: true,
        display_fog: true,
        fog_color: [180, 190, 200, 255],
        fog_use_bk_color: false,
        fog_start_dist: 25.0,
        fog_end_dist: 250.0,
        inactive_fade: 0.4,
        instance_fade: 0.6,
        inactive_hidden: true,
        display_dims: false,
        show_view_name: false,
        geo_reference_entries: vec![
            ("Latitude".to_owned(), ClassicAttrVal::Double(37.7749)),
            (
                "LocationSource".to_owned(),
                ClassicAttrVal::String("Google Earth".to_owned()),
            ),
            ("UsesGeoReferencing".to_owned(), ClassicAttrVal::Bool(true)),
        ],
        ..ClassicDefaults::default()
    };
    su8_defaults.saved_style_items.insert(1002, 1.0);
    su8_defaults.saved_style_items.insert(2001, 2.0);
    su8_defaults.saved_style_items.insert(2002, saved_front);
    su8_defaults.saved_style_items.insert(4000, saved_bg);
    su8_defaults.working_style_items.insert(1002, 1.0);
    su8_defaults.working_style_items.insert(2001, 2.0);
    su8_defaults.working_style_items.insert(2002, work_front);
    su8_defaults.working_style_items.insert(4000, saved_bg);

    let seed_path = temp_skp("su8_seed");
    std::fs::write(
        &seed_path,
        build_blank_v17_with_defaults(&su8_defaults).data,
    )
    .unwrap();
    let mut seed_edit = open_existing(&seed_path).unwrap();
    let _ = std::fs::remove_file(&seed_path);
    seed_edit
        .builder
        .add_face(&square(10.0), &FaceOptions::default())
        .unwrap();
    let mut raw_su8 = seed_edit.builder.to_bytes().unwrap();

    let marker = [
        0xFF, 0xFE, 0xFF, 0x00, 0x03, 0x00, 0x00, 0x00, 0xFF, 0xFE, 0xFF,
    ];
    let is_color_pid =
        |pid: u32| matches!(pid, 1014 | 2002 | 2003 | 4000 | 4001 | 4003 | 7000..=7005);
    let mut s_pos = 0usize;
    let mut patched = 0usize;
    while s_pos + marker.len() <= raw_su8.len() {
        let Some(rel) = raw_su8[s_pos..]
            .windows(marker.len())
            .position(|w| w == marker)
        else {
            break;
        };
        let idx = s_pos + rel;
        raw_su8[idx + 4] = 1; // fmt_ver = 1 (SketchUp 8)
        let mut p = idx + 8;
        for _ in 0..2 {
            p += 4 + usize::from(raw_su8[p + 3]) * 2;
        }
        let cnt = u32::from_le_bytes(raw_su8[p..p + 4].try_into().unwrap());
        p += 4;
        for _ in 0..cnt {
            let pid = u32::from_le_bytes(raw_su8[p..p + 4].try_into().unwrap());
            let valid = u32::from_le_bytes(raw_su8[p + 4..p + 8].try_into().unwrap());
            p += 8;
            if valid == 0 {
                continue;
            }
            let kind = u32::from_le_bytes(raw_su8[p..p + 4].try_into().unwrap());
            if is_color_pid(pid) && kind == 4 {
                raw_su8[p..p + 4].copy_from_slice(&5u32.to_le_bytes());
            } else if matches!(pid, 1002 | 2001) && kind == 4 {
                raw_su8[p..p + 4].copy_from_slice(&3u32.to_le_bytes());
            }
            p += 4 + match kind {
                1 => 1,
                7 => 8,
                _ => 4,
            };
        }
        patched += 1;
        s_pos = p;
    }
    assert_eq!(patched, 2);

    let su8_path = temp_skp("su8_patched");
    std::fs::write(&su8_path, &raw_su8).unwrap();
    let su8_re_out = open_existing(&su8_path)
        .unwrap()
        .builder
        .to_bytes()
        .unwrap();
    let _ = std::fs::remove_file(&su8_path);
    let su8_def = extract_classic_defaults(&su8_re_out);
    let su8_model = parse(su8_re_out);
    assert_eq!(su8_def.saved_style_name, "SU8 Architectural");
    assert_eq!(su8_def.working_style_name, "SU8 Working");
    assert_eq!(su8_def.saved_style_items[&2002], saved_front);
    assert_eq!(su8_def.working_style_items[&2002], work_front);
    assert_eq!(su8_def.saved_style_items[&4000], saved_bg);
    assert_eq!(su8_model.face_front_color, Some([195, 175, 130]));
    assert!(su8_def.display_shadows);
    assert!(su8_def.display_fog);
    assert_eq!(su8_def.fog_color, [180, 190, 200, 255]);
    assert!(!su8_def.fog_use_bk_color);
    assert!((su8_def.fog_start_dist - 25.0).abs() < 1e-6);
    assert!((su8_def.fog_end_dist - 250.0).abs() < 1e-6);
    assert!((su8_def.inactive_fade - 0.4).abs() < 1e-6);
    assert!((su8_def.instance_fade - 0.6).abs() < 1e-6);
    assert!(su8_def.inactive_hidden);
    assert!(!su8_def.display_dims);
    assert!(!su8_def.show_view_name);
    assert_eq!(
        su8_def.geo_reference_entries,
        vec![
            ("Latitude".to_owned(), ClassicAttrVal::Double(37.7749)),
            (
                "LocationSource".to_owned(),
                ClassicAttrVal::String("Google Earth".to_owned()),
            ),
            ("UsesGeoReferencing".to_owned(), ClassicAttrVal::Bool(true)),
        ]
    );

    // 5. TIFF texture carry-through on texture_tiff_2017.skp + LE/BE TIFF add_texture_material.
    let tif_path = fixture("texture_tiff_2017.skp");
    let tif_orig = SkpFile::open(&tif_path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let tif_rebuilt = parse(
        open_existing(&tif_path)
            .unwrap()
            .builder
            .to_bytes()
            .unwrap(),
    );
    assert_eq!(tif_rebuilt.materials.len(), 1);
    assert_eq!(tif_rebuilt.materials[0].name, "Tex_TIF");
    let tif_tex = tif_rebuilt.materials[0].texture.as_ref().unwrap();
    assert_eq!(tif_tex.filename, "C:/tx/tex.tif");
    assert_eq!(
        tif_tex.data,
        tif_orig.materials[0].texture.as_ref().unwrap().data
    );
    assert!((tif_tex.width - 100.0).abs() < 1e-6);
    assert!((tif_tex.height - 100.0).abs() < 1e-6);

    let le_tif = std::env::temp_dir().join(format!("openskp_rs_le_{}.tif", std::process::id()));
    let be_tif = std::env::temp_dir().join(format!("openskp_rs_be_{}.tif", std::process::id()));
    std::fs::write(&le_tif, [0x49, 0x49, 0x2A, 0x00, 8, 0, 0, 0, 0, 0, 0, 0]).unwrap();
    std::fs::write(&be_tif, [0x4D, 0x4D, 0x00, 0x2A, 0, 0, 0, 8, 0, 0, 0, 0]).unwrap();
    let mut tb = create();
    let m_le = tb
        .add_texture_material_with_options(
            "TiffLE",
            &le_tif,
            &TextureMaterialOptions {
                filename: Some(String::new()),
                ..Default::default()
            },
        )
        .unwrap();
    let m_be = tb
        .add_texture_material_with_options(
            "TiffBE",
            &be_tif,
            &TextureMaterialOptions {
                filename: Some("custom_be.tiff".to_owned()),
                ..Default::default()
            },
        )
        .unwrap();
    let _ = std::fs::remove_file(&le_tif);
    let _ = std::fs::remove_file(&be_tif);
    tb.add_face(
        &square(10.0),
        &FaceOptions {
            material: Some(m_le),
            ..Default::default()
        },
    )
    .unwrap();
    tb.add_face(
        &[[20.0, 0.0, 0.0], [30.0, 0.0, 0.0], [30.0, 10.0, 0.0]],
        &FaceOptions {
            material: Some(m_be),
            ..Default::default()
        },
    )
    .unwrap();
    let tb_parsed = parse(tb.to_bytes().unwrap());
    let tb_by_name: std::collections::BTreeMap<_, _> = tb_parsed
        .materials
        .iter()
        .map(|m| (m.name.as_str(), m.texture.as_ref().unwrap()))
        .collect();
    assert_eq!(tb_by_name["TiffLE"].filename, "TiffLE.tif");
    assert_eq!(
        &tb_by_name["TiffLE"].data.as_ref().unwrap()[..4],
        b"II*\x00"
    );
    assert_eq!(tb_by_name["TiffBE"].filename, "custom_be.tiff");
    assert_eq!(
        &tb_by_name["TiffBE"].data.as_ref().unwrap()[..4],
        b"MM\x00*"
    );
}

#[test]
fn preserves_all_model_and_entity_attribute_dictionaries_and_all_13_typed_values() {
    use openskp::create::{
        build_blank_v17_with_defaults, AttributeValue, ClassicDefaults, GroupOptions,
        MaterialOptions, OrderedAttributeDict, OrderedAttributeDictList, TextureMaterialOptions,
    };

    let all13_entries: Vec<(String, AttributeValue)> = vec![
        ("k_null".to_owned(), AttributeValue::Null),
        ("k_byte".to_owned(), AttributeValue::Byte(0xAB)),
        ("k_short".to_owned(), AttributeValue::Short(-1234)),
        ("k_int32".to_owned(), AttributeValue::Int32(-123_456)),
        ("k_float".to_owned(), AttributeValue::Float(1.5)),
        ("k_double_whole".to_owned(), AttributeValue::Double(25.0)),
        ("k_double_frac".to_owned(), AttributeValue::Double(3.125)),
        ("k_bool_true".to_owned(), AttributeValue::Bool(true)),
        ("k_bool_false".to_owned(), AttributeValue::Bool(false)),
        (
            "k_color".to_owned(),
            AttributeValue::Color([12, 34, 56, 200]),
        ),
        (
            "k_time".to_owned(),
            AttributeValue::Timestamp(1_700_123_456),
        ),
        (
            "k_str".to_owned(),
            AttributeValue::String("alpha".to_owned()),
        ),
        (
            "k_str_empty".to_owned(),
            AttributeValue::String(String::new()),
        ),
        (
            "k_str_ws".to_owned(),
            AttributeValue::String("  padded \t\n ".to_owned()),
        ),
        ("k_length".to_owned(), AttributeValue::Length(42.5)),
        (
            "k_point3d".to_owned(),
            AttributeValue::Point3d([1.25, -2.5, 3.75]),
        ),
        (
            "k_vector3d".to_owned(),
            AttributeValue::Vector3d([0.0, 0.0, 1.0]),
        ),
        (
            "k_array".to_owned(),
            AttributeValue::Array(vec![
                AttributeValue::Null,
                AttributeValue::Byte(7),
                AttributeValue::Short(-9),
                AttributeValue::Int32(42),
                AttributeValue::Float(-0.25),
                AttributeValue::Double(25.0),
                AttributeValue::Bool(true),
                AttributeValue::Color([250, 120, 30, 255]),
                AttributeValue::Timestamp(1_600_000_000),
                AttributeValue::String(String::new()),
                AttributeValue::Length(12.0),
                AttributeValue::Point3d([4.0, 5.0, 6.0]),
                AttributeValue::Vector3d([1.0, 0.0, 0.0]),
                AttributeValue::Array(vec![
                    AttributeValue::String("nested".to_owned()),
                    AttributeValue::Int32(99),
                ]),
                AttributeValue::Array(vec![]),
            ]),
        ),
        ("k_array_empty".to_owned(), AttributeValue::Array(vec![])),
    ];

    let model_dicts: OrderedAttributeDictList = vec![
        OrderedAttributeDict {
            name: "SynthModelBag".to_owned(),
            entries: all13_entries.clone(),
        },
        OrderedAttributeDict {
            name: String::new(),
            entries: vec![(
                "empty_name_key".to_owned(),
                AttributeValue::String("kept".to_owned()),
            )],
        },
        OrderedAttributeDict {
            name: "EmptyBag".to_owned(),
            entries: vec![],
        },
        OrderedAttributeDict {
            name: "SecondModelBag".to_owned(),
            entries: vec![
                ("rev".to_owned(), AttributeValue::Int32(3)),
                ("whole".to_owned(), AttributeValue::Double(25.0)),
            ],
        },
    ];
    let layer0_dicts: OrderedAttributeDictList = vec![OrderedAttributeDict {
        name: "LayerZeroBag".to_owned(),
        entries: vec![
            (
                "tag_role".to_owned(),
                AttributeValue::String("base".to_owned()),
            ),
            ("priority".to_owned(), AttributeValue::Short(5)),
        ],
    }];

    let src_defaults = ClassicDefaults {
        model_attribute_dicts: model_dicts.clone(),
        layer0_attribute_dicts: layer0_dicts.clone(),
        ..ClassicDefaults::default()
    };
    let doc = build_blank_v17_with_defaults(&src_defaults);

    // Note: SkpBuilder::with_blank_document is crate-private; write blank with defaults, reopen via
    // open_existing to obtain a builder initialized with those model & Layer0 attribute dicts!
    let seed_path = temp_skp("attr_dicts_559_seed");
    std::fs::write(&seed_path, doc.data).unwrap();
    let mut src_builder = open_existing(&seed_path).unwrap().builder;
    let _ = std::fs::remove_file(&seed_path);

    let solid_opts = MaterialOptions {
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "SolidMatBag".to_owned(),
            entries: all13_entries.clone(),
        }],
        ..Default::default()
    };
    let solid_mat = src_builder
        .add_material_with_options("SynthPaint", [180, 90, 40, 255], &solid_opts)
        .unwrap();

    let tex_opts = TextureMaterialOptions {
        applied_height: Some(24.0),
        applied_width: Some(12.0),
        opacity: None,
        filename: Some("synth_tile.png".to_owned()),
    };
    let tex_mat_attrs = MaterialOptions {
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "TexMatBag".to_owned(),
            entries: vec![
                (
                    "finish".to_owned(),
                    AttributeValue::String("matte".to_owned()),
                ),
                ("tile_len".to_owned(), AttributeValue::Length(12.0)),
                (
                    "tint".to_owned(),
                    AttributeValue::Color([200, 210, 220, 255]),
                ),
            ],
        }],
        ..Default::default()
    };
    let tex_mat = src_builder
        .add_texture_material_bytes_with_attributes(
            "SynthTile",
            &fake_png_bytes(),
            &tex_opts,
            &tex_mat_attrs,
        )
        .unwrap();

    let layer0_handle = src_builder.register_builtin_layer0().unwrap();
    let custom_layer_opts = LayerOptions {
        color: Some([40, 120, 200, 255]),
        hidden: false,
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "CustomLayerBag".to_owned(),
            entries: all13_entries.clone(),
        }],
        ..Default::default()
    };
    let custom_layer = src_builder
        .add_layer("SynthTag", &custom_layer_opts)
        .unwrap();

    let def_opts = DefinitionOptions {
        ordered_attribute_dicts: vec![
            OrderedAttributeDict {
                name: "DefBag".to_owned(),
                entries: all13_entries.clone(),
            },
            OrderedAttributeDict {
                name: "EmptyBag".to_owned(),
                entries: vec![],
            },
        ],
        ..Default::default()
    };
    let comp_face_opts = FaceOptions {
        material: Some(solid_mat),
        layer: Some(layer0_handle),
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "CompFaceBag".to_owned(),
            entries: vec![
                ("idx".to_owned(), AttributeValue::Int32(1)),
                ("note".to_owned(), AttributeValue::String(String::new())),
            ],
        }],
        ..Default::default()
    };
    let comp_def = {
        let mut d = src_builder
            .add_component_definition("SynthWidget", &def_opts)
            .unwrap();
        d.add_face(&square(10.0), &comp_face_opts).unwrap();
        d.close().unwrap()
    };

    let grp_opts = GroupOptions {
        name: Some("SynthEnclosure".to_owned()),
        translation: [30.0, 0.0, 0.0],
        layer: Some(custom_layer),
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "GroupBag".to_owned(),
            entries: all13_entries.clone(),
        }],
        ..Default::default()
    };
    {
        let mut grp = src_builder.add_group(&grp_opts).unwrap();
        grp.add_face(&square(8.0), &FaceOptions::default()).unwrap();
        grp.close().unwrap();
    }

    let inst_opts = InstanceOptions {
        name: Some("WidgetPlacement".to_owned()),
        translation: [60.0, 0.0, 0.0],
        layer: Some(custom_layer),
        ordered_attribute_dicts: vec![
            OrderedAttributeDict {
                name: "InstBag".to_owned(),
                entries: all13_entries.clone(),
            },
            OrderedAttributeDict {
                name: String::new(),
                entries: vec![("blank_dict_k".to_owned(), AttributeValue::Int32(7))],
            },
        ],
        ..Default::default()
    };
    src_builder.add_instance(comp_def, &inst_opts).unwrap();

    let root_face_opts = FaceOptions {
        material: Some(tex_mat),
        layer: Some(custom_layer),
        ordered_attribute_dicts: vec![OrderedAttributeDict {
            name: "RootFaceBag".to_owned(),
            entries: all13_entries,
        }],
        ..Default::default()
    };
    src_builder
        .add_face(
            &[
                [0.0, 20.0, 0.0],
                [20.0, 20.0, 0.0],
                [20.0, 40.0, 0.0],
                [0.0, 40.0, 0.0],
            ],
            &root_face_opts,
        )
        .unwrap();

    let src_path = temp_skp("attr_dicts_559_all_owners");
    src_builder.save(&src_path).unwrap();

    let mut reopened = open_existing(&src_path).unwrap();
    let _ = std::fs::remove_file(&src_path);
    reopened
        .builder
        .add_face(
            &[[100.0, 0.0, 0.0], [110.0, 0.0, 0.0], [100.0, 10.0, 0.0]],
            &FaceOptions::default(),
        )
        .unwrap();
    let rebuilt = parse(reopened.builder.to_bytes().unwrap());

    // 1. Model dictionaries (order, empty name, 0-key dict, and all 13 typed values).
    assert_eq!(rebuilt.typed_attribute_dictionaries, model_dicts);

    // 2. Layers: Layer0 not duplicated, and both Layer0 and SynthTag keep their dictionaries.
    assert_eq!(rebuilt.layers.len(), 2);
    let layer0_count = rebuilt.layers.iter().filter(|l| l.name == "Layer0").count();
    assert_eq!(layer0_count, 1);
    for lay in &rebuilt.layers {
        if lay.name == "Layer0" {
            assert_eq!(lay.typed_attribute_dictionaries, layer0_dicts);
        } else if lay.name == "SynthTag" {
            assert_eq!(
                lay.typed_attribute_dictionaries,
                custom_layer_opts.ordered_attribute_dicts
            );
        }
    }

    // 3. Materials (solid + textured).
    assert_eq!(rebuilt.materials.len(), 2);
    let mat_dicts: std::collections::BTreeMap<_, _> = rebuilt
        .materials
        .iter()
        .map(|m| (m.name.as_str(), &m.typed_attribute_dictionaries))
        .collect();
    assert_eq!(mat_dicts["SynthPaint"], &solid_opts.ordered_attribute_dicts);
    assert_eq!(
        mat_dicts["SynthTile"],
        &tex_mat_attrs.ordered_attribute_dicts
    );

    // 4. Component definition & group definition classification + dictionaries.
    let rebuilt_comp_def = rebuilt
        .definitions
        .values()
        .find(|d| d.name == "SynthWidget")
        .expect("SynthWidget");
    let rebuilt_grp_def = rebuilt
        .definitions
        .values()
        .find(|d| d.name == "SynthEnclosure")
        .expect("SynthEnclosure");
    assert!(!rebuilt_comp_def.is_group);
    assert!(rebuilt_grp_def.is_group);
    assert_eq!(
        rebuilt_comp_def.typed_attribute_dictionaries,
        def_opts.ordered_attribute_dicts
    );
    assert_eq!(rebuilt_comp_def.faces.len(), 1);
    assert_eq!(
        rebuilt_comp_def
            .faces
            .values()
            .next()
            .unwrap()
            .typed_attribute_dictionaries,
        comp_face_opts.ordered_attribute_dicts
    );

    // 5. Instances & groups at root.
    assert_eq!(rebuilt.root().instances.len(), 2);
    let rebuilt_grp = rebuilt
        .root()
        .instances
        .iter()
        .find(|i| i.name == "SynthEnclosure")
        .expect("SynthEnclosure placement");
    let rebuilt_inst = rebuilt
        .root()
        .instances
        .iter()
        .find(|i| i.name == "WidgetPlacement")
        .expect("WidgetPlacement");
    assert!(rebuilt_grp.is_group);
    assert!(!rebuilt_inst.is_group);
    assert_eq!(
        rebuilt_grp.typed_attribute_dictionaries,
        grp_opts.ordered_attribute_dicts
    );
    assert_eq!(
        rebuilt_inst.typed_attribute_dictionaries,
        inst_opts.ordered_attribute_dicts
    );

    // 6. Root textured face dictionaries (alongside UV pin replay).
    let root_attributed: Vec<_> = rebuilt
        .root()
        .faces
        .values()
        .filter(|f| !f.typed_attribute_dictionaries.is_empty())
        .collect();
    assert_eq!(root_attributed.len(), 1);
    assert_eq!(
        root_attributed[0].typed_attribute_dictionaries,
        root_face_opts.ordered_attribute_dicts
    );
}

/// Values as in `packages/cpp/tests/shadow_info_test.cpp`: north is turned by 30 degrees.
#[test]
fn open_existing_keeps_the_shadow_settings_when_north_is_turned() {
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../cpp/tests/fixtures");
    for version in ["v6", "2017", "2020"] {
        let path = dir.join(format!("sdk_shadow_info_{version}.skp"));
        let mut opened = open_existing(&path).expect("open_existing");
        opened
            .builder
            .add_face(&square(100.0), &FaceOptions::default())
            .unwrap();
        let got = openskp::create::extract_classic_defaults(&opened.builder.to_bytes().unwrap());
        assert_eq!(got.city, "\u{5317}\u{4eac}", "{version}");
        assert_eq!(got.country, "\u{4e2d}\u{56fd}");
        assert_eq!(
            (got.latitude, got.longitude, got.tz_offset),
            (39.9289, 116.3883, 8.0)
        );
        assert_eq!(got.shadow_time, 1_794_134_999);
        assert_eq!((got.shadow_light, got.shadow_dark), (61, 23));
        assert!(got.daylight_savings && got.display_north && got.edges_cast_shadows);
        let (sin, cos) = 30f64.to_radians().sin_cos();
        for (value, want) in got.north.iter().zip([sin, cos, 0.0]) {
            assert!((value - want).abs() < 1e-12, "{version}: {:?}", got.north);
        }
    }
}
