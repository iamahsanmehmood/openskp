// Face normals and planar-face triangulation (`triangulator_test.cpp`).

mod common;

use std::collections::BTreeMap;

use common::assert_near;
use openskp::{compute_face_normal, triangulate_face_3d, EntityId, Vertex};

fn vertices(points: &[(EntityId, f64, f64, f64)]) -> BTreeMap<EntityId, Vertex> {
    points
        .iter()
        .map(|&(id, x, y, z)| (id, Vertex { id, x, y, z }))
        .collect()
}

fn tri_area(ts: &[[EntityId; 3]], v: &BTreeMap<EntityId, Vertex>) -> f64 {
    ts.iter()
        .map(|t| {
            let (p, q, r) = (&v[&t[0]], &v[&t[1]], &v[&t[2]]);
            ((q.x - p.x) * (r.y - p.y) - (r.x - p.x) * (q.y - p.y)).abs() / 2.0
        })
        .sum()
}

#[test]
fn computes_face_normal() {
    let normal = compute_face_normal(&[
        [0.0, 0.0, 0.0],
        [1.0, 0.0, 0.0],
        [1.0, 1.0, 0.0],
        [0.0, 1.0, 0.0],
    ])
    .unwrap();
    assert_near(normal[0], 0.0, 1e-12);
    assert_near(normal[1], 0.0, 1e-12);
    assert_near(normal[2], 1.0, 1e-12);
    assert!(compute_face_normal(&[[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]).is_none());
}

#[test]
fn splits_quad_consistently() {
    let v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, 1.0, 0.0, 0.0),
        (2, 1.0, 1.0, 0.0),
        (3, 0.0, 1.0, 0.0),
    ]);
    let triangles = triangulate_face_3d(&v, &[vec![0, 1, 2, 3]], [0.0, 0.0, 1.0]);
    assert_eq!(triangles, [[0, 1, 2], [0, 2, 3]]);
}

#[test]
fn concave() {
    let v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, 4.0, 0.0, 0.0),
        (2, 4.0, 2.0, 0.0),
        (3, 2.0, 2.0, 0.0),
        (4, 2.0, 4.0, 0.0),
        (5, 0.0, 4.0, 0.0),
    ]);
    let t = triangulate_face_3d(&v, &[vec![0, 1, 2, 3, 4, 5]], [0.0, 0.0, 1.0]);
    assert_eq!(t.len(), 4);
    assert_near(tri_area(&t, &v), 12.0, 1e-6);
}

// Ported from the C++ triangulator_test.cpp (openskp#495).
#[test]
fn concave_quad_splits_along_inside_diagonal() {
    // A dart of area 4 whose reflex corner is vertex 1: the 0-2 diagonal runs outside it.
    let v = vertices(&[
        (0, 4.0, 0.0, 0.0),
        (1, 1.0, 1.0, 0.0),
        (2, 0.0, 4.0, 0.0),
        (3, 0.0, 0.0, 0.0),
    ]);
    let t = triangulate_face_3d(&v, &[vec![0, 1, 2, 3]], [0.0, 0.0, 1.0]);
    assert_eq!(t.len(), 2);
    assert_near(tri_area(&t, &v), 4.0, 1e-9);
}

#[test]
fn hole() {
    let v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, 10.0, 0.0, 0.0),
        (2, 10.0, 10.0, 0.0),
        (3, 0.0, 10.0, 0.0),
        (10, 4.0, 4.0, 0.0),
        (11, 6.0, 4.0, 0.0),
        (12, 6.0, 6.0, 0.0),
        (13, 4.0, 6.0, 0.0),
    ]);
    let t = triangulate_face_3d(
        &v,
        &[vec![0, 1, 2, 3], vec![10, 11, 12, 13]],
        [0.0, 0.0, 1.0],
    );
    assert!(!t.is_empty());
    assert_near(tri_area(&t, &v), 96.0, 1e-6);
}

#[test]
fn a_missing_vertex_on_the_general_path_yields_nothing() {
    let v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, 1.0, 0.0, 0.0),
        (2, 1.0, 1.0, 0.0),
        (3, 0.0, 1.0, 0.0),
    ]);
    assert!(triangulate_face_3d(&v, &[vec![0, 1, 2, 3, 99]], [0.0, 0.0, 1.0]).is_empty());
    assert!(triangulate_face_3d(&v, &[], [0.0, 0.0, 1.0]).is_empty());
}

/// `n` vertices on a circle, ids from `first_id`.
fn add_circle(
    v: &mut BTreeMap<EntityId, Vertex>,
    first_id: EntityId,
    cx: f64,
    cy: f64,
    r: f64,
) -> Vec<EntityId> {
    let n = 24;
    (0..n)
        .map(|i| {
            let a = 2.0 * std::f64::consts::PI * f64::from(i) / f64::from(n);
            let id = first_id + EntityId::from(i);
            v.insert(
                id,
                Vertex {
                    id,
                    x: cx + r * a.cos(),
                    y: cy + r * a.sin(),
                    z: 0.0,
                },
            );
            id
        })
        .collect()
}

// Two overlapping circular holes (openskp#285): bridging each hole into the
// outer boundary independently produced a self-intersecting ring that the
// degenerate-vertex fallback then eroded; the area must instead match the
// closed-form circle-union area.
#[test]
fn overlapping_holes_match_independent_analytical_circle_union_area() {
    let r = 0.1969;
    let gap = 0.33 - 2.0 * r;
    assert!(
        gap < 0.0,
        "these two circles must genuinely overlap, not just sit close"
    );

    let (w, h) = (2.0, 4.0);
    let (c1x, c1y) = (1.0, 1.8345);
    let (c2x, c2y) = (1.0, 2.1655);

    let mut v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, w, 0.0, 0.0),
        (2, w, h, 0.0),
        (3, 0.0, h, 0.0),
    ]);
    let hole1 = add_circle(&mut v, 100, c1x, c1y, r);
    let hole2 = add_circle(&mut v, 200, c2x, c2y, r);

    let t = triangulate_face_3d(&v, &[vec![0, 1, 2, 3], hole1, hole2], [0.0, 0.0, 1.0]);
    assert!(!t.is_empty());

    let baked_area = tri_area(&t, &v);
    let dist = ((c1x - c2x) * (c1x - c2x) + (c1y - c2y) * (c1y - c2y)).sqrt();
    let inter =
        2.0 * r * r * (dist / (2.0 * r)).acos() - (dist / 2.0) * (4.0 * r * r - dist * dist).sqrt();
    let union_area = 2.0 * std::f64::consts::PI * r * r - inter;
    let expected_area = w * h - union_area;

    // Filtering is coarser at the cut than a clean union boundary; 5%
    // separates "correct, just coarser" from the pre-fix bug.
    let rel_error = (baked_area - expected_area).abs() / expected_area;
    assert!(
        rel_error < 0.05,
        "baked area {baked_area} vs analytical {expected_area} (rel err {rel_error})"
    );
}

#[test]
fn falls_back_to_outer_loop_fan_when_earcut_yields_nothing() {
    // Five collinear vertices: earcut_2d clips away every zero-area ear and
    // returns empty, so triangulate_face_3d falls back to fan triangulation of
    // loops[0], matching Python's _core.py (Part of #285).
    let v = vertices(&[
        (0, 0.0, 0.0, 0.0),
        (1, 1.0, 0.0, 0.0),
        (2, 2.0, 0.0, 0.0),
        (3, 3.0, 0.0, 0.0),
        (4, 4.0, 0.0, 0.0),
    ]);
    let triangles = triangulate_face_3d(&v, &[vec![0, 1, 2, 3, 4]], [0.0, 0.0, 1.0]);
    assert_eq!(triangles, [[0, 1, 2], [0, 2, 3], [0, 3, 4]]);

    // Fewer than 3 vertices in the outer loop must still yield nothing.
    assert!(triangulate_face_3d(&v, &[vec![0, 1]], [0.0, 0.0, 1.0]).is_empty());
}

#[test]
fn concave_and_multi_hole_faces_cover_exact_area() {
    use openskp::{create, FaceOptions, ParseOptions, SkpFile};

    const SQ_IN_PER_SQ_M: f64 = 1.0 / (0.0254 * 0.0254);
    let s2 = 1.0 / 2.0_f64.sqrt();
    let s6 = 1.0 / 6.0_f64.sqrt();
    let tilted = |x: f64, y: f64| -> [f64; 3] {
        [
            150.0 + x * s2 + y * s6,
            150.0 - x * s2 + y * s6,
            30.0 - 2.0 * y * s6,
        ]
    };

    type Case<'a> = (&'a str, Vec<[f64; 3]>, Vec<Vec<[f64; 3]>>, usize, f64);
    let cases: Vec<Case<'_>> = vec![
        (
            "L_shape",
            vec![
                [0.0, 0.0, 0.0],
                [20.0, 0.0, 0.0],
                [20.0, 10.0, 0.0],
                [10.0, 10.0, 0.0],
                [10.0, 20.0, 0.0],
                [0.0, 20.0, 0.0],
            ],
            vec![],
            4,
            300.0,
        ),
        (
            "U_shape",
            vec![
                [0.0, 0.0, 0.0],
                [30.0, 0.0, 0.0],
                [30.0, 20.0, 0.0],
                [23.0, 20.0, 0.0],
                [23.0, 5.0, 0.0],
                [7.0, 5.0, 0.0],
                [7.0, 20.0, 0.0],
                [0.0, 20.0, 0.0],
            ],
            vec![],
            6,
            360.0,
        ),
        (
            "Comb_5tooth",
            vec![
                [0.0, 0.0, 0.0],
                [54.0, 0.0, 0.0],
                [54.0, 20.0, 0.0],
                [48.0, 20.0, 0.0],
                [48.0, 6.0, 0.0],
                [42.0, 6.0, 0.0],
                [42.0, 20.0, 0.0],
                [36.0, 20.0, 0.0],
                [36.0, 6.0, 0.0],
                [30.0, 6.0, 0.0],
                [30.0, 20.0, 0.0],
                [24.0, 20.0, 0.0],
                [24.0, 6.0, 0.0],
                [18.0, 6.0, 0.0],
                [18.0, 20.0, 0.0],
                [12.0, 20.0, 0.0],
                [12.0, 6.0, 0.0],
                [6.0, 6.0, 0.0],
                [6.0, 20.0, 0.0],
                [0.0, 20.0, 0.0],
            ],
            vec![],
            18,
            744.0,
        ),
        (
            "Rect_3holes",
            vec![
                [0.0, 0.0, 0.0],
                [100.0, 0.0, 0.0],
                [100.0, 60.0, 0.0],
                [0.0, 60.0, 0.0],
            ],
            vec![
                vec![
                    [8.0, 8.0, 0.0],
                    [28.0, 8.0, 0.0],
                    [28.0, 23.0, 0.0],
                    [8.0, 23.0, 0.0],
                ],
                vec![
                    [40.0, 12.0, 0.0],
                    [58.0, 12.0, 0.0],
                    [58.0, 32.0, 0.0],
                    [40.0, 32.0, 0.0],
                ],
                vec![
                    [72.0, 38.0, 0.0],
                    [87.0, 38.0, 0.0],
                    [87.0, 50.0, 0.0],
                    [72.0, 50.0, 0.0],
                ],
            ],
            20,
            5160.0,
        ),
        (
            "L_3holes",
            vec![
                [0.0, 0.0, 0.0],
                [100.0, 0.0, 0.0],
                [100.0, 50.0, 0.0],
                [50.0, 50.0, 0.0],
                [50.0, 100.0, 0.0],
                [0.0, 100.0, 0.0],
            ],
            vec![
                vec![
                    [10.0, 10.0, 0.0],
                    [20.0, 10.0, 0.0],
                    [20.0, 20.0, 0.0],
                    [10.0, 20.0, 0.0],
                ],
                vec![
                    [65.0, 15.0, 0.0],
                    [77.0, 15.0, 0.0],
                    [77.0, 23.0, 0.0],
                    [65.0, 23.0, 0.0],
                ],
                vec![
                    [15.0, 65.0, 0.0],
                    [25.0, 65.0, 0.0],
                    [25.0, 77.0, 0.0],
                    [15.0, 77.0, 0.0],
                ],
            ],
            22,
            7184.0,
        ),
        (
            "U_3holes",
            vec![
                [0.0, 0.0, 0.0],
                [100.0, 0.0, 0.0],
                [100.0, 80.0, 0.0],
                [70.0, 80.0, 0.0],
                [70.0, 30.0, 0.0],
                [30.0, 30.0, 0.0],
                [30.0, 80.0, 0.0],
                [0.0, 80.0, 0.0],
            ],
            vec![
                vec![
                    [10.0, 45.0, 0.0],
                    [20.0, 45.0, 0.0],
                    [20.0, 65.0, 0.0],
                    [10.0, 65.0, 0.0],
                ],
                vec![
                    [40.0, 10.0, 0.0],
                    [60.0, 10.0, 0.0],
                    [60.0, 20.0, 0.0],
                    [40.0, 20.0, 0.0],
                ],
                vec![
                    [80.0, 45.0, 0.0],
                    [90.0, 45.0, 0.0],
                    [90.0, 65.0, 0.0],
                    [80.0, 65.0, 0.0],
                ],
            ],
            24,
            5400.0,
        ),
        (
            "Tilted_U_hole",
            vec![
                tilted(0.0, 0.0),
                tilted(40.0, 0.0),
                tilted(40.0, 30.0),
                tilted(28.0, 30.0),
                tilted(28.0, 12.0),
                tilted(12.0, 12.0),
                tilted(12.0, 30.0),
                tilted(0.0, 30.0),
            ],
            vec![vec![
                tilted(4.0, 3.0),
                tilted(10.0, 3.0),
                tilted(10.0, 9.0),
                tilted(4.0, 9.0),
            ]],
            12,
            876.0,
        ),
    ];

    for (name, outer, holes, expected_tris, expected_area) in cases {
        let mut builder = create();
        builder
            .add_face(
                &outer,
                &FaceOptions {
                    holes,
                    ..Default::default()
                },
            )
            .unwrap();
        let bytes = builder.to_bytes().unwrap();
        let scene = SkpFile::from_buffer(bytes)
            .build_scene(&ParseOptions::default())
            .unwrap();

        let mut tris = 0usize;
        let mut area_m2 = 0.0f64;
        for prim in scene.surface_primitives() {
            tris += prim.indices.len() / 3;
            for tri in prim.indices.as_chunks::<3>().0 {
                let ia = (tri[0] as usize) * 3;
                let ib = (tri[1] as usize) * 3;
                let ic = (tri[2] as usize) * 3;
                let ux = f64::from(prim.positions[ib]) - f64::from(prim.positions[ia]);
                let uy = f64::from(prim.positions[ib + 1]) - f64::from(prim.positions[ia + 1]);
                let uz = f64::from(prim.positions[ib + 2]) - f64::from(prim.positions[ia + 2]);
                let vx = f64::from(prim.positions[ic]) - f64::from(prim.positions[ia]);
                let vy = f64::from(prim.positions[ic + 1]) - f64::from(prim.positions[ia + 1]);
                let vz = f64::from(prim.positions[ic + 2]) - f64::from(prim.positions[ia + 2]);
                let cx = uy * vz - uz * vy;
                let cy = uz * vx - ux * vz;
                let cz = ux * vy - uy * vx;
                area_m2 += 0.5 * (cx * cx + cy * cy + cz * cz).sqrt();
            }
        }

        assert_eq!(tris, expected_tris, "{name}: triangle count mismatch");
        let area_in2 = area_m2 * SQ_IN_PER_SQ_M;
        assert!(
            (area_in2 - expected_area).abs() < 1e-2,
            "{name}: area {area_in2} != expected {expected_area}"
        );
    }
}
