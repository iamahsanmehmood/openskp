//! Regression tests for hard-edge vertex normals (#850).

use openskp::create::{create, FaceOptions};
use openskp::{ParseOptions, SkpFile};

const AXIS_NORMALS: [[f32; 3]; 6] = [
    [1.0, 0.0, 0.0],
    [-1.0, 0.0, 0.0],
    [0.0, 1.0, 0.0],
    [0.0, -1.0, 0.0],
    [0.0, 0.0, 1.0],
    [0.0, 0.0, -1.0],
];

fn is_axis_normal(nx: f32, ny: f32, nz: f32) -> bool {
    AXIS_NORMALS
        .iter()
        .any(|a| (nx - a[0]).abs() < 1e-5 && (ny - a[1]).abs() < 1e-5 && (nz - a[2]).abs() < 1e-5)
}

fn build_plain_box_bytes() -> Vec<u8> {
    let mut b = create();
    let mat = b.add_material("Box", [200, 200, 200], None).unwrap();
    let opts = FaceOptions {
        material: Some(mat),
        back_material: Some(mat),
        ..Default::default()
    };
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [0.0, 10.0, 0.0],
            [10.0, 10.0, 0.0],
            [10.0, 0.0, 0.0],
        ],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 10.0],
            [10.0, 0.0, 10.0],
            [10.0, 10.0, 10.0],
            [0.0, 10.0, 10.0],
        ],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 0.0, 10.0],
            [0.0, 0.0, 10.0],
        ],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 10.0, 0.0],
            [0.0, 10.0, 10.0],
            [10.0, 10.0, 10.0],
            [10.0, 10.0, 0.0],
        ],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[
            [0.0, 0.0, 0.0],
            [0.0, 0.0, 10.0],
            [0.0, 10.0, 10.0],
            [0.0, 10.0, 0.0],
        ],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [10.0, 10.0, 10.0],
            [10.0, 0.0, 10.0],
        ],
        &opts,
    )
    .unwrap();
    b.to_bytes().unwrap()
}

fn build_right_angle_triangles_bytes() -> Vec<u8> {
    let mut b = create();
    let mat = b.add_material("Corner", [200, 200, 200], None).unwrap();
    let opts = FaceOptions {
        material: Some(mat),
        back_material: Some(mat),
        ..Default::default()
    };
    // Face A in XY plane (+Z normal -> glTF +Y) and Face B in XZ plane (-Y normal -> glTF +Z).
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 10.0, 0.0]],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [0.0, 0.0, 10.0]],
        &opts,
    )
    .unwrap();
    b.to_bytes().unwrap()
}

#[test]
fn plain_box_at_origin_has_24_vertices_with_face_normals() {
    let bytes = build_plain_box_bytes();
    let opts = ParseOptions::default();

    let baked = SkpFile::from_buffer(bytes.clone())
        .build_scene(&opts)
        .unwrap();
    assert_eq!(baked.glb_primitives.len(), 1);
    let bp = &baked.glb_primitives[0];
    assert_eq!(bp.positions.len() / 3, 24);
    for i in (0..bp.normals.len()).step_by(3) {
        assert!(
            is_axis_normal(bp.normals[i], bp.normals[i + 1], bp.normals[i + 2]),
            "unexpected normal {:?}",
            &bp.normals[i..i + 3]
        );
    }

    let inst = SkpFile::from_buffer(bytes)
        .build_instanced_scene(&opts)
        .unwrap();
    assert_eq!(inst.mesh_resources.len(), 1);
    assert_eq!(inst.mesh_resources[0].primitives.len(), 1);
    let ip = &inst.mesh_resources[0].primitives[0];
    assert_eq!(ip.positions.len() / 3, 24);
    for i in (0..ip.normals.len()).step_by(3) {
        assert!(
            is_axis_normal(ip.normals[i], ip.normals[i + 1], ip.normals[i + 2]),
            "unexpected normal {:?}",
            &ip.normals[i..i + 3]
        );
    }
}

#[test]
fn two_right_angle_triangles_at_origin_split_into_6_vertices() {
    let bytes = build_right_angle_triangles_bytes();
    let opts = ParseOptions::default();

    let check_prim = |positions: &[f32], normals: &[f32]| {
        assert_eq!(positions.len() / 3, 6);
        let mut origin_normals = Vec::new();
        for i in (0..positions.len()).step_by(3) {
            if positions[i].abs() < 1e-6
                && positions[i + 1].abs() < 1e-6
                && positions[i + 2].abs() < 1e-6
            {
                origin_normals.push([normals[i], normals[i + 1], normals[i + 2]]);
            }
        }
        assert_eq!(origin_normals.len(), 2);
        assert!(origin_normals
            .iter()
            .any(|n| { n[0].abs() < 1e-5 && (n[1] - 1.0).abs() < 1e-5 && n[2].abs() < 1e-5 }));
        assert!(origin_normals
            .iter()
            .any(|n| { n[0].abs() < 1e-5 && n[1].abs() < 1e-5 && (n[2] - 1.0).abs() < 1e-5 }));
    };

    let baked = SkpFile::from_buffer(bytes.clone())
        .build_scene(&opts)
        .unwrap();
    check_prim(
        &baked.glb_primitives[0].positions,
        &baked.glb_primitives[0].normals,
    );

    let inst = SkpFile::from_buffer(bytes)
        .build_instanced_scene(&opts)
        .unwrap();
    check_prim(
        &inst.mesh_resources[0].primitives[0].positions,
        &inst.mesh_resources[0].primitives[0].normals,
    );
}

#[test]
fn coplanar_faces_still_share_vertices() {
    let mut b = create();
    let mat = b.add_material("Flat", [200, 200, 200], None).unwrap();
    let opts = FaceOptions {
        material: Some(mat),
        back_material: Some(mat),
        ..Default::default()
    };
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 10.0, 0.0]],
        &opts,
    )
    .unwrap();
    b.add_face(
        &[[0.0, 0.0, 0.0], [10.0, 10.0, 0.0], [0.0, 10.0, 0.0]],
        &opts,
    )
    .unwrap();
    let bytes = b.to_bytes().unwrap();
    let parse_opts = ParseOptions::default();

    assert_eq!(
        SkpFile::from_buffer(bytes.clone())
            .build_scene(&parse_opts)
            .unwrap()
            .glb_primitives[0]
            .positions
            .len()
            / 3,
        4
    );
    assert_eq!(
        SkpFile::from_buffer(bytes)
            .build_instanced_scene(&parse_opts)
            .unwrap()
            .mesh_resources[0]
            .primitives[0]
            .positions
            .len()
            / 3,
        4
    );
}
