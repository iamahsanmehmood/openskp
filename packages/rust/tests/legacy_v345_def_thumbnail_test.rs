//! Regression tests for #831:
//! 1. SketchUp 3, 4 and 5 component definitions with rendered CDib thumbnail
//!    images (and non-zero SketchUp 3 inline thumbnail camera coordinates)
//!    must consume the thumbnail completely and read trailing root geometry.
//! 2. When a classic file declares root entities (root_count > 0) and zero of
//!    them can be parsed, return a parse error instead of an empty model.

mod common;

use common::fixture;
use openskp::create::{create, FaceOptions};
use openskp::{ParseOptions, SkpFile};
use std::error::Error as _;

fn check_def_thumbnail_fixture(filename: &str, expected_version: &str) {
    let skp = SkpFile::open(fixture(filename)).unwrap();
    let opts = ParseOptions::default();
    let model = skp.parse(&opts).unwrap();

    assert_eq!(model.version, expected_version);
    assert_eq!(model.unread_root_entities, 0);
    assert_eq!(model.definitions.len(), 1);
    let tile = model.definitions.values().next().unwrap();
    assert_eq!(tile.name, "Tile");
    assert_eq!(tile.faces.len(), 1);
    assert_eq!(tile.edges.len(), 4);
    assert_eq!(model.root().faces.len(), 6);
    assert_eq!(model.root().edges.len(), 24);
    assert_eq!(model.root().vertices.len(), 24);
    assert_eq!(model.root().instances.len(), 1);

    let scene = skp.build_scene(&opts).unwrap();
    assert_eq!(scene.unread_root_entities, 0);
    assert!(!scene.surface_primitives().is_empty());

    let instanced = skp.build_instanced_scene(&opts).unwrap();
    assert_eq!(instanced.unread_root_entities, 0);
    assert!(!instanced.mesh_resources.is_empty());
}

#[test]
fn sketchup_3_reads_root_geometry_after_thumbnail() {
    check_def_thumbnail_fixture("legacy_v3_def_thumbnail.skp", "{3.0.1}");
}

#[test]
fn sketchup_4_reads_root_geometry_after_thumbnail() {
    check_def_thumbnail_fixture("legacy_v4_def_thumbnail.skp", "{4.0.1}");
}

#[test]
fn sketchup_5_reads_root_geometry_after_thumbnail() {
    check_def_thumbnail_fixture("legacy_v5_def_thumbnail.skp", "{5.0.1}");
}

#[test]
fn unreadable_first_root_entity_errors_instead_of_empty_model() {
    let mut builder = create();
    builder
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
    let mut raw = builder.to_bytes().unwrap();

    let needle = b"CEdge";
    let idx = raw
        .windows(needle.len())
        .position(|w| w == needle)
        .expect("CEdge marker");
    assert!(idx >= 6);
    assert_eq!(&raw[idx - 6..idx - 4], &[0xff, 0xff]);
    raw[idx - 6] = 0xfe;
    raw[idx - 5] = 0x7e;

    let skp = SkpFile::from_buffer(raw);
    let opts = ParseOptions::default();
    let err = skp.parse(&opts).unwrap_err();
    let cause = err
        .source()
        .map(ToString::to_string)
        .unwrap_or_else(|| err.to_string());
    assert!(
        cause.contains("root entity list unreadable"),
        "unexpected error: {err} (cause: {cause})"
    );
    assert!(skp.build_scene(&opts).is_err());
    assert!(skp.build_instanced_scene(&opts).is_err());
}
