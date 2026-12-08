mod common;

use common::fixture;
use openskp::create::create;
use openskp::{Edge, FaceOptions, ParseOptions, SkpFile};

fn assert_two_cube_casts_shadows(filename: &str) {
    let model = SkpFile::open(fixture(filename))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let qft_def = model
        .definitions
        .values()
        .find(|d| d.name == "QFT_Quad_Cube")
        .expect("QFT_Quad_Cube");
    let soft_def = model
        .definitions
        .values()
        .find(|d| d.name == "SoftenSmooth_Cube")
        .expect("SoftenSmooth_Cube");

    let qft_diags = qft_def
        .edges
        .values()
        .filter(|e| e.soft && e.smooth && !e.casts_shadows)
        .count();
    let soft_diags = soft_def
        .edges
        .values()
        .filter(|e| e.soft && e.smooth && e.casts_shadows)
        .count();

    assert_eq!(qft_diags, 6, "{filename}");
    assert_eq!(soft_diags, 6, "{filename}");
    assert!(
        soft_def.edges.values().all(|e| e.casts_shadows),
        "{filename}"
    );
}

#[test]
fn edge_casts_shadows_vff_2023() {
    assert_two_cube_casts_shadows("openskptestcube_1_2023.skp");
}

#[test]
fn edge_casts_shadows_classic_2020() {
    assert_two_cube_casts_shadows("openskptestcube_1_2020.skp");
}

#[test]
fn edge_casts_shadows_pre_v4_defaults_true() {
    let model = SkpFile::open(fixture("legacy_v3_textured.skp"))
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap();
    let all_edges: Vec<&Edge> = model
        .root()
        .edges
        .values()
        .chain(model.definitions.values().flat_map(|d| d.edges.values()))
        .collect();
    assert!(!all_edges.is_empty());
    assert!(all_edges.iter().all(|e| e.casts_shadows));
    assert!(Edge::default().casts_shadows);
}

#[test]
fn edge_casts_shadows_writer_output_defaults_true() {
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
    let model = SkpFile::from_buffer(b.to_bytes().unwrap())
        .parse(&ParseOptions::default())
        .unwrap();
    assert_eq!(model.root().edges.len(), 4);
    assert!(model.root().edges.values().all(|e| e.casts_shadows));
}
