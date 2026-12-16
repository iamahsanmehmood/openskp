//! Which section plane cuts: `SectionPlane::id`,
//! `Definition::active_section_plane_id` and `Page::active_section_plane_id`
//! (openskp#920). The synthetic per-scene case is in
//! `src/unit_tests/pages_dimensions_test.rs`.

use std::collections::BTreeMap;
use std::path::PathBuf;

use openskp::{ParseOptions, SkpFile, SkpModel};

fn python_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../python/tests/fixtures/vff_writer")
        .join(name)
}

fn cpp_fixture(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../cpp/tests/fixtures")
        .join(name)
}

fn parse(path: PathBuf) -> SkpModel {
    SkpFile::open(path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap()
}

// Saved by SketchUp 2025 with "Section A" active. Before #920 the Rust reader
// read no 2021+ section plane at all: the 9313 pool and its 5C44 planes were
// not parsed as containers.
#[test]
fn a_genuine_file_names_its_planes_and_the_one_that_cuts() {
    let model = parse(python_fixture("genuine_annotations_2025.skp"));
    let root = model.root();
    let planes: BTreeMap<_, _> = root
        .section_planes
        .iter()
        .map(|sp| (sp.name.as_str(), sp.id))
        .collect();
    assert_eq!(
        planes,
        BTreeMap::from([("Section A", Some(41473)), ("Section B", Some(41474))])
    );
    assert_eq!(root.active_section_plane_id, Some(41473));
    for sp in &root.section_planes {
        assert!(!sp.hidden);
        assert_eq!(sp.plane.len(), 4);
    }
}

// Every scene saves its section planes, but the model has none: 7151 is empty.
#[test]
fn scenes_that_turn_on_no_plane_have_none() {
    let model = parse(python_fixture("genuine_scenes_2025.skp"));
    assert!(!model.pages.is_empty());
    for page in &model.pages {
        assert_eq!(page.use_section_planes(), Some(true));
        assert_eq!(page.active_section_plane_id, None);
    }
    assert_eq!(model.root().active_section_plane_id, None);
}

#[test]
fn a_classic_plane_has_its_id_too() {
    let model = parse(cpp_fixture("legacy_annotations.skp"));
    let root = model.root();
    assert!(!root.section_planes.is_empty());
    assert!(root.section_planes.iter().all(|sp| sp.id.is_some()));
    // Classic files don't give the active plane yet.
    assert_eq!(root.active_section_plane_id, None);
}
