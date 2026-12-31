//! Which section plane cuts: `SectionPlane::id`,
//! `Definition::active_section_plane_id` and `Page::active_section_plane_id`
//! (openskp#920). The synthetic per-scene case is in
//! `src/unit_tests/pages_dimensions_test.rs`.

use std::collections::BTreeMap;
use std::path::PathBuf;

use openskp::create::{FaceOptions, SectionPlaneOptions};
use openskp::create_vff::{
    create_vff, VffBuilder, VffCreateOptions, VffSceneOptions, VffSectionPlaneOptions,
};
use openskp::{parse_skp, ParseOptions, SkpFile, SkpModel};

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

/// A square with a horizontal and a vertical cut, and the handles of both.
fn cut_model() -> (VffBuilder, u32, u32) {
    let mut b = create_vff(VffCreateOptions::default()).unwrap();
    let square = [
        [0.0, 0.0, 0.0],
        [100.0, 0.0, 0.0],
        [100.0, 100.0, 0.0],
        [0.0, 100.0, 0.0],
    ];
    b.add_face(&square, &FaceOptions::default()).unwrap();
    let plane = |name: &str, hidden: bool| VffSectionPlaneOptions {
        name: name.to_owned(),
        section: SectionPlaneOptions {
            hidden,
            ..Default::default()
        },
        ..Default::default()
    };
    let plan = b
        .add_section_plane(
            [0.0, 0.0, 48.0],
            [0.0, 0.0, -1.0],
            false,
            &plane("Plan", true),
        )
        .unwrap();
    let side = b
        .add_section_plane(
            [50.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            false,
            &plane("Side", false),
        )
        .unwrap();
    (b, plan, side)
}

fn cut_by(section_plane: Option<u32>) -> VffSceneOptions {
    VffSceneOptions {
        section_plane,
        ..Default::default()
    }
}

#[test]
fn a_written_scene_keeps_its_cut() {
    let (mut b, plan, side) = cut_model();
    for (name, plane) in [
        ("Whole", None),
        ("Ground", Some(plan)),
        ("Across", Some(side)),
    ] {
        b.add_scene(
            name,
            [300.0, -300.0, 300.0],
            [50.0, 50.0, 0.0],
            &cut_by(plane),
        )
        .unwrap();
    }
    let model = parse_skp(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap();
    let root = model.root();
    let cuts: Vec<_> = model
        .pages
        .iter()
        .map(|page| {
            let cut = root
                .section_planes
                .iter()
                .find(|sp| sp.id.is_some() && sp.id == page.active_section_plane_id);
            (page.name.as_str(), cut.map(|sp| sp.name.as_str()))
        })
        .collect();
    assert_eq!(
        cuts,
        [
            ("Whole", None),
            ("Ground", Some("Plan")),
            ("Across", Some("Side"))
        ]
    );
    // "Whole" saves that nothing cuts; otherwise the last cut would stay on.
    assert!(model
        .pages
        .iter()
        .all(|page| page.use_section_planes() == Some(true)));
    assert_eq!(root.active_section_plane_id, None);
}

#[test]
fn scenes_without_a_cut_are_written_as_before() {
    let (mut b, _, _) = cut_model();
    b.add_scene(
        "Whole",
        [300.0, -300.0, 300.0],
        [50.0, 50.0, 0.0],
        &cut_by(None),
    )
    .unwrap();
    let model = parse_skp(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap();
    assert_eq!(model.pages.len(), 1);
    assert_eq!(model.pages[0].use_section_planes(), Some(false));
    assert_eq!(model.pages[0].active_section_plane_id, None);
}

#[test]
fn a_scene_takes_only_planes_of_its_own_model() {
    let (mut b, plan, _) = cut_model();
    let (eye, target) = ([0.0, 0.0, 400.0], [0.0, 0.0, 0.0]);
    let err = b
        .add_scene("Bad", eye, target, &cut_by(Some(plan + 999)))
        .unwrap_err();
    assert!(err.to_string().contains("add_section_plane"), "{err}");
    // The name is still free.
    b.add_scene("Bad", eye, target, &cut_by(Some(plan)))
        .unwrap();
}
