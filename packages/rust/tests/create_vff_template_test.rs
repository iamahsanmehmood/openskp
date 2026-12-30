//! Template extension and integrity-helper tests for the VFF writer.

use std::collections::BTreeSet;
use std::path::PathBuf;

use openskp::create::{DefinitionOptions, FaceOptions, GroupInstanceOptions, InstanceOptions};
use openskp::create_vff::{
    build_blank_vff, check_integrity, compute_integrity_word, create_vff, create_vff_with_template,
    read_stored_integrity_word, VffCameraOptions, VffCreateOptions, VffDimensionOptions,
    VffSceneOptions, VffTemplate, VffTextureOptions,
};
use openskp::{parse_skp, ParseOptions, SkpFile};

fn seeded() -> VffCreateOptions {
    VffCreateOptions {
        guid_seed: Some(0x1234_5678),
        save_time: Some(1_700_000_123),
        definition_time: Some(1_700_000_456),
        model_guid: None,
    }
}

#[test]
fn blank_template_round_trips_the_same_bytes() {
    let blank = build_blank_vff().expect("blank VFF should build");
    let expected = create_vff(seeded())
        .expect("blank builder")
        .to_bytes()
        .expect("serialize blank builder");
    let actual = create_vff_with_template(VffTemplate::Bytes(blank.data), seeded())
        .expect("template builder")
        .to_bytes()
        .expect("serialize template builder");
    assert_eq!(actual, expected);
}

#[test]
fn template_extension_keeps_the_archive_integrity_valid() {
    let blank = build_blank_vff().expect("blank VFF should build");
    let mut builder = create_vff_with_template(VffTemplate::Bytes(blank.data), seeded())
        .expect("template builder");
    let material = builder
        .add_material("ExtensionTeal", &[20, 155, 145], None, &[])
        .expect("material");
    let layer = builder
        .add_layer("ExtensionLayer", Some(&[20, 155, 145]), false, &[])
        .expect("layer");
    builder
        .add_face(
            &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
            &FaceOptions {
                material: Some(material),
                layer: Some(layer),
                ..Default::default()
            },
        )
        .expect("face");
    let bytes = builder.to_bytes().expect("serialize extended model");

    assert!(check_integrity(&bytes).expect("integrity check"));
    assert_eq!(
        read_stored_integrity_word(&bytes).expect("stored word"),
        compute_integrity_word(&bytes).expect("computed word")
    );
}

#[test]
fn corrupt_or_missing_templates_return_errors() {
    assert!(create_vff_with_template(
        VffTemplate::Bytes(b"not a VFF document".to_vec()),
        VffCreateOptions::default()
    )
    .is_err());

    let blank = build_blank_vff().expect("blank VFF should build");
    let mut truncated = blank.data;
    truncated.truncate(100);
    assert!(
        create_vff_with_template(VffTemplate::Bytes(truncated), VffCreateOptions::default())
            .is_err()
    );

    assert!(create_vff_with_template(
        VffTemplate::Path(PathBuf::from("this path does not exist.skp")),
        VffCreateOptions::default()
    )
    .is_err());
}

#[test]
fn extends_a_template_that_already_has_materials_layers_definitions_and_scenes() {
    let mut template = create_vff(seeded()).expect("template builder");
    for index in 0..5 {
        template
            .add_material(
                &format!("ExistingMat{index}"),
                &[20 + index as u8, 40, 60],
                None,
                &[],
            )
            .expect("existing material");
    }
    for index in 0..3 {
        template
            .add_layer(
                &format!("ExistingLayer{index}"),
                Some(&[30 + index as u8, 50, 70]),
                false,
                &[],
            )
            .expect("existing layer");
    }
    for index in 0..2 {
        let mut definition = template
            .add_component_definition(
                &format!("ExistingDef{index}"),
                &DefinitionOptions::default(),
            )
            .expect("existing definition");
        definition
            .add_face(
                &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
                &FaceOptions::default(),
            )
            .expect("existing face");
        definition.close().expect("close existing definition");
    }
    for index in 0..2 {
        template
            .add_scene(
                &format!("ExistingScene{index}"),
                [100.0, -100.0, 80.0],
                [0.0, 0.0, 0.0],
                &VffSceneOptions::default(),
            )
            .expect("existing scene");
    }
    let template_bytes = template.to_bytes().expect("serialize template");
    let before = parse_skp(&template_bytes, &ParseOptions::default()).expect("parse template");

    let mut builder =
        create_vff_with_template(template_bytes.clone(), seeded()).expect("extend template");
    let new_material = builder
        .add_material("AddedMat", &[200, 20, 20], None, &[])
        .expect("new material");
    let new_layer = builder
        .add_layer("AddedLayer", Some(&[20, 200, 20]), false, &[])
        .expect("new layer");
    let new_definition = {
        let mut definition = builder
            .add_component_definition("AddedDef", &DefinitionOptions::default())
            .expect("new definition");
        definition
            .add_face(
                &[[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [4.0, 4.0, 0.0]],
                &FaceOptions {
                    material: Some(new_material),
                    layer: Some(new_layer),
                    ..Default::default()
                },
            )
            .expect("new face");
        definition.close().expect("close new definition")
    };
    builder
        .add_instance(
            &new_definition,
            &InstanceOptions {
                translation: [20.0, 0.0, 0.0],
                layer: Some(new_layer),
                ..Default::default()
            },
        )
        .expect("new instance");
    builder
        .add_scene(
            "AddedScene",
            [120.0, -120.0, 90.0],
            [10.0, 10.0, 0.0],
            &VffSceneOptions {
                camera: VffCameraOptions::default(),
                ..Default::default()
            },
        )
        .expect("new scene");
    let extended = builder.to_bytes().expect("serialize extended template");
    let after = parse_skp(&extended, &ParseOptions::default()).expect("parse extended template");

    let before_materials: BTreeSet<String> = before
        .materials
        .iter()
        .map(|item| item.name.clone())
        .collect();
    let after_materials: BTreeSet<String> = after
        .materials
        .iter()
        .map(|item| item.name.clone())
        .collect();
    assert_eq!(before_materials.len(), 5);
    assert!(before_materials.is_subset(&after_materials));
    assert!(after_materials.contains("AddedMat"));
    assert_eq!(after.materials.len(), 6);

    let before_layers: BTreeSet<String> =
        before.layers.iter().map(|item| item.name.clone()).collect();
    let after_layers: BTreeSet<String> =
        after.layers.iter().map(|item| item.name.clone()).collect();
    assert_eq!(before_layers.len(), 4);
    assert!(before_layers.is_subset(&after_layers));
    assert!(after_layers.contains("AddedLayer"));
    assert_eq!(after.layers.len(), 5);

    let before_definitions: BTreeSet<i64> = before.definitions.keys().copied().collect();
    assert_eq!(before_definitions.len(), 2);
    let after_definitions: BTreeSet<i64> = after.definitions.keys().copied().collect();
    assert!(before_definitions.is_subset(&after_definitions));
    assert_eq!(after_definitions.len(), 3);
    assert_eq!(after.definitions.len(), 3);

    let before_scenes: BTreeSet<String> =
        before.pages.iter().map(|page| page.name.clone()).collect();
    let after_scenes: BTreeSet<String> = after.pages.iter().map(|page| page.name.clone()).collect();
    assert_eq!(before_scenes.len(), 2);
    assert!(before_scenes.is_subset(&after_scenes));
    assert!(after_scenes.contains("AddedScene"));
    assert_eq!(after.pages.len(), 3);

    assert_eq!(after.root().instances.len(), 1);
    assert!(check_integrity(&extended).expect("integrity"));
}

#[test]
fn vff_template_accepts_common_rust_inputs() {
    let _: VffTemplate = PathBuf::from("template.skp").into();
    let _: VffTemplate = std::path::Path::new("template.skp").into();
    let _: VffTemplate = "template.skp".into();
    let _: VffTemplate = String::from("template.skp").into();
    let _: VffTemplate = Vec::<u8>::new().into();
    let _: VffTemplate = (&b"template"[..]).into();
}

#[test]
fn template_rejects_zip_bomb_metadata() {
    let blank = build_blank_vff().expect("blank VFF should build");
    let mut bomb = blank.data.clone();
    let header = bomb
        .windows(b"PK\x03\x04".len())
        .rposition(|window| window == b"PK\x03\x04")
        .expect("model.dat local header");
    assert_eq!(&bomb[header + 30..header + 39], b"model.dat");
    bomb[header + 22..header + 26].copy_from_slice(&u32::MAX.to_le_bytes());
    let error =
        match create_vff_with_template(VffTemplate::Bytes(bomb), VffCreateOptions::default()) {
            Ok(_) => panic!("oversized template entry should be rejected"),
            Err(error) => error,
        };
    assert!(error.to_string().contains("template safety ceiling"));
    assert!(!error.to_string().contains("  "));

    let mut ratio_bomb = blank.data;
    let header = ratio_bomb
        .windows(b"PK\x03\x04".len())
        .rposition(|window| window == b"PK\x03\x04")
        .expect("model.dat local header");
    assert_eq!(&ratio_bomb[header + 30..header + 39], b"model.dat");
    ratio_bomb[header + 18..header + 22].copy_from_slice(&0u32.to_le_bytes());
    ratio_bomb[header + 22..header + 26].copy_from_slice(&10_000_000u32.to_le_bytes());
    let error =
        match create_vff_with_template(VffTemplate::Bytes(ratio_bomb), VffCreateOptions::default())
        {
            Ok(_) => panic!("implausible compression ratio should be rejected"),
            Err(error) => error,
        };
    assert!(error.to_string().contains("decompression bomb"));
    assert!(!error.to_string().contains("  "));
}

#[test]
fn integrity_helpers_accept_full_vff_files_and_reject_invalid_input() {
    let blank = build_blank_vff().expect("blank VFF should build");
    let stored = read_stored_integrity_word(&blank.data).expect("stored word");
    assert_eq!(
        compute_integrity_word(&blank.data).expect("computed word"),
        stored
    );
    assert!(check_integrity(&blank.data).expect("valid archive"));

    let mut corrupt = blank.data.clone();
    let offset = blank.integrity_word_offset;
    corrupt[offset] ^= 0xFF;
    assert!(!check_integrity(&corrupt).expect("archive still parses"));

    assert!(compute_integrity_word(b"").is_err());
    assert!(read_stored_integrity_word(b"").is_err());
    assert!(check_integrity(b"not a VFF file").is_err());
}

#[test]
fn root_add_group_instance_round_trips() {
    let mut builder = create_vff(seeded()).expect("builder");
    let tag = builder.add_layer("Placed", None, true, &[]).expect("layer");
    let defn = {
        let mut d = builder
            .add_component_definition(
                "Block",
                &DefinitionOptions {
                    is_group: true,
                    ..Default::default()
                },
            )
            .expect("def");
        d.add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .expect("face");
        d.close().expect("close")
    };
    builder
        .add_group_instance(
            &defn,
            &GroupInstanceOptions {
                name: Some("RootGroup".to_owned()),
                translation: [25.0, 5.0, 0.0],
                layer: Some(tag),
                hidden: true,
                ..Default::default()
            },
        )
        .expect("root add_group_instance");
    let bytes = builder.to_bytes().expect("serialize");
    assert!(check_integrity(&bytes).expect("integrity"));
    let model = parse_skp(&bytes, &ParseOptions::default()).expect("parse");
    assert_eq!(model.root().instances.len(), 1);
    let inst = &model.root().instances[0];
    assert_eq!(inst.name, "RootGroup");
    assert_eq!(inst.layer, "Placed");
    assert!(inst.hidden);
    let ref_idx = inst.ref_idx.expect("ref_idx");
    let parsed_def = model.definitions.get(&ref_idx).expect("definition");
    assert_eq!(parsed_def.name, "Block");
    assert!(parsed_def.is_group);
}

#[test]
fn folder_of_a_texture_is_not_stored() {
    const PNG: &str = "../python/tests/fixtures/vff_writer/tex.png";
    let mut builder = create_vff(seeded()).expect("builder");
    builder
        .add_texture_material("Tex", PNG, &VffTextureOptions::default())
        .expect("texture");
    let chosen = VffTextureOptions {
        filename: Some("C:/Textures/tex.png".to_owned()),
        ..Default::default()
    };
    builder
        .add_texture_material("Chosen", PNG, &chosen)
        .expect("texture with a chosen name");
    let model = SkpFile::from_buffer(builder.to_bytes().expect("bytes"))
        .parse(&ParseOptions::default())
        .expect("parse");
    let stored: Vec<_> = model
        .materials
        .iter()
        .map(|m| m.texture.as_ref().expect("texture").filename.as_str())
        .collect();
    assert_eq!(stored, ["tex.png", "C:/Textures/tex.png"]);
}

#[test]
fn a_dimension_with_a_scalar_offset_is_not_constrained_to_an_axis() {
    let options = |offset: f64, offset_vector: Option<[f64; 3]>| VffDimensionOptions {
        offset,
        offset_vector,
        ..Default::default()
    };
    // Constrained to its frame's X axis (axis 1), the second one would measure 0.
    let ends = [[10.0, 0.0, 0.0], [0.0, 10.0, 0.0], [3.0, 4.0, 0.0]];
    let mut builder = create_vff(seeded()).expect("blank builder");
    let mut unit = builder
        .add_component_definition("Unit", &DefinitionOptions::default())
        .expect("definition");
    for end in ends {
        unit.add_dimension([0.0; 3], end, &options(5.0, None))
            .expect("definition dimension");
    }
    unit.close().expect("finish definition");
    for end in ends {
        builder
            .add_dimension([0.0; 3], end, &options(-2.0, None))
            .expect("root dimension");
    }
    builder
        .add_dimension([0.0; 3], ends[0], &options(0.0, Some([0.0, 5.0, 0.0])))
        .expect("dimension with an offset vector");

    let model = parse_skp(
        &builder.to_bytes().expect("serialize"),
        &ParseOptions::default(),
    )
    .expect("parse");
    let axes = |d: &openskp::Definition| d.dimensions.iter().map(|d| d.axis).collect::<Vec<_>>();
    assert_eq!(axes(model.root()), [0, 0, 0, 1]);
    assert_eq!(axes(model.definitions.values().next().unwrap()), [0, 0, 0]);
    let offsets: Vec<_> = model.root().dimensions.iter().map(|d| d.offset).collect();
    assert_eq!(offsets, [-2.0, -2.0, -2.0, 5.0]);
}
