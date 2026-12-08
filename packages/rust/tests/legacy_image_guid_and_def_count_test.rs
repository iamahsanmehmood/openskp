//! Regression tests for #853:
//! 1. Pre-2014 classic CImage records omit the 16-byte GUID (and SketchUp 3/4
//!    omits the source path string as well).
//! 2. A classic file whose declared definition count exceeds the definitions
//!    that actually follow stops at the end of the definitions instead of
//!    misreading the root entity count.

mod common;

use common::fixture;
use openskp::create::{create, DefinitionOptions, FaceOptions, InstanceOptions};
use openskp::{ParseOptions, SkpFile};

fn patch_def_count(raw: &[u8], delta: u32) -> Vec<u8> {
    let needle = b"CComponentDefinition";
    let idx = raw
        .windows(needle.len())
        .position(|w| w == needle)
        .expect("CComponentDefinition marker");
    assert!(idx >= 10);
    let decl_pos = idx - 6;
    assert_eq!(&raw[decl_pos..decl_pos + 2], &[0xff, 0xff]);
    let cnt_pos = decl_pos - 4;
    let mut out = raw.to_vec();
    let old = u32::from_le_bytes(out[cnt_pos..cnt_pos + 4].try_into().unwrap());
    out[cnt_pos..cnt_pos + 4].copy_from_slice(&(old + delta).to_le_bytes());
    out
}

#[test]
fn legacy_v8_image_without_guid_parses_all_trailing_root_entities() {
    let model = SkpFile::open(fixture("legacy_v8_image.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    assert_eq!(model.definitions.len(), 2);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 2);
    let box_def = model
        .definitions
        .values()
        .find(|d| d.name == "BoxA")
        .expect("BoxA definition");
    assert_eq!(box_def.faces.len(), 1);
    assert_eq!(box_def.edges.len(), 4);
}

#[test]
fn legacy_v4_image_without_path_or_guid_parses_all_root_entities() {
    let model = SkpFile::open(fixture("legacy_v4_image.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    assert_eq!(model.definitions.len(), 2);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 2);
}

#[test]
fn definition_count_one_too_high_stops_before_root_entity_count() {
    let mut b = create();
    let mut defs = Vec::new();
    for name in ["DefA", "DefB", "DefC"] {
        let mut comp = b
            .add_component_definition(name, &DefinitionOptions::default())
            .unwrap();
        comp.add_face(
            &[
                [0.0, 0.0, 0.0],
                [5.0, 0.0, 0.0],
                [5.0, 5.0, 0.0],
                [0.0, 5.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
        defs.push(comp.close().unwrap());
    }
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
    for (i, handle) in defs.into_iter().enumerate() {
        let opts = InstanceOptions {
            translation: [i as f64 * 20.0, 0.0, 0.0],
            ..Default::default()
        };
        b.add_instance(handle, &opts).unwrap();
    }

    let patched = patch_def_count(&b.to_bytes().unwrap(), 1);
    let model = SkpFile::from_buffer(patched)
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    let mut names: Vec<&str> = model
        .definitions
        .values()
        .map(|d| d.name.as_str())
        .collect();
    names.sort_unstable();
    assert_eq!(names, vec!["DefA", "DefB", "DefC"]);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 3);
}

#[test]
fn legacy_v8_image_combined_with_overstated_definition_count() {
    let raw = std::fs::read(fixture("legacy_v8_image.skp")).unwrap();
    let model = SkpFile::from_buffer(patch_def_count(&raw, 1))
        .parse(&ParseOptions::default())
        .unwrap();

    assert_eq!(model.unread_root_entities, 0);
    assert_eq!(model.definitions.len(), 2);
    assert_eq!(model.root().faces.len(), 1);
    assert_eq!(model.root().edges.len(), 4);
    assert_eq!(model.root().instances.len(), 2);
}
