//! Holes of one face that overlap each other are cut as their union (openskp#285), like Python's
//! `test_overlapping_face_holes.py`. The scene's area is compared with the exact one.

use openskp::create::{create, FaceOptions, Point3};
use openskp::{build_scene, ParseOptions};

type Ring = Vec<[f64; 2]>;

const OUTER: [[f64; 2]; 4] = [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]];

fn rect(x0: f64, y0: f64, x1: f64, y1: f64) -> Ring {
    vec![[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
}

fn circle(x: f64, y: f64, r: f64) -> Ring {
    (0..24)
        .map(|i| {
            let a = f64::from(i) * std::f64::consts::TAU / 24.0;
            [x + r * a.cos(), y + r * a.sin()]
        })
        .collect()
}

/// (triangles, vertices, area in square inches) of the 10 x 10 face with `holes`, after placing
/// its plane with `place`.
fn bake(holes: &[Ring], place: impl Fn([f64; 2]) -> Point3) -> (usize, usize, f64) {
    let mut b = create();
    let options = FaceOptions {
        holes: holes
            .iter()
            .map(|h| h.iter().map(|&p| place(p)).collect())
            .collect(),
        ..Default::default()
    };
    b.add_face(&OUTER.map(&place), &options).unwrap();
    let scene = build_scene(&b.to_bytes().unwrap(), &ParseOptions::default()).unwrap();
    let (mut triangles, mut vertices, mut area) = (0, 0, 0.0);
    // An unpainted face has a second primitive for its back.
    for prim in scene.glb_primitives.iter().filter(|p| !p.unpainted_back) {
        let at = |i: u32| -> [f64; 3] {
            let i = 3 * i as usize;
            [0, 1, 2].map(|k| f64::from(prim.positions[i + k]) / 0.0254)
        };
        triangles += prim.indices.len() / 3;
        vertices += prim.positions.len() / 3;
        for t in prim.indices.chunks(3) {
            let (a, b, c) = (at(t[0]), at(t[1]), at(t[2]));
            let u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
            let v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
            let n = [
                u[1] * v[2] - u[2] * v[1],
                u[2] * v[0] - u[0] * v[2],
                u[0] * v[1] - u[1] * v[0],
            ];
            area += (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt() / 2.0;
        }
    }
    (triangles, vertices, area)
}

fn flat(p: [f64; 2]) -> Point3 {
    [p[0], p[1], 0.0]
}

/// A tilted plane that does not pass through the origin; lengths are kept.
fn tilted(p: [f64; 2]) -> Point3 {
    [3.0 + 0.6 * p[0], 40.0 + p[1], 7.0 + 0.8 * p[0]]
}

fn assert_bakes(holes: &[Ring], vertices: usize, triangles: usize, area: f64) {
    for (name, place) in [("flat", flat as fn([f64; 2]) -> Point3), ("tilted", tilted)] {
        let (t, v, a) = bake(holes, place);
        assert!((a - area).abs() < 1e-3, "{name}: area {a}, not {area}");
        assert_eq!((v, t), (vertices, triangles), "{name}");
    }
}

#[test]
fn crossing_rectangles_are_cut_as_one_hole() {
    // A corner of each inside the other: 8 vertices of the union, 2 of them new.
    let holes = [rect(2.0, 2.0, 5.0, 5.0), rect(4.0, 4.0, 7.0, 7.0)];
    assert_bakes(&holes, 4 + 8, 12, 100.0 - 17.0);
    // A plus sign, where no corner of either lies inside the other: 12 vertices, 4 of them new.
    let plus = [rect(2.0, 4.0, 8.0, 6.0), rect(4.0, 2.0, 6.0, 8.0)];
    assert_bakes(&plus, 4 + 12, 16, 100.0 - 20.0);
}

#[test]
fn holes_that_share_part_of_an_edge_and_a_hole_inside_another() {
    // The lower edges run along the same line.
    let holes = [rect(2.0, 2.0, 6.0, 5.0), rect(4.0, 2.0, 8.0, 4.0)];
    let (_, _, area) = bake(&holes, tilted);
    assert!((area - (100.0 - 16.0)).abs() < 1e-3, "{area}");
    let nested = [rect(2.0, 2.0, 8.0, 8.0), rect(4.0, 4.0, 5.0, 5.0)];
    assert_bakes(&nested, 4 + 4, 8, 100.0 - 36.0);
}

#[test]
fn overlapping_circles_leave_the_area_of_their_union() {
    let holes = [circle(5.0, 4.5, 2.0), circle(5.0, 6.0, 2.0)];
    // One is right above the other, so at every height the union is as wide as the wider one.
    let width = |ring: &Ring, y: f64| {
        let mut width = 0.0;
        for (i, a) in ring.iter().enumerate() {
            let b = ring[(i + 1) % ring.len()];
            if (a[1] > y) != (b[1] > y) {
                let x = a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0]);
                width += (x - 5.0).abs();
            }
        }
        width
    };
    let steps = 100_000;
    let step = 10.0 / f64::from(steps);
    let union: f64 = (0..steps)
        .map(|i| (f64::from(i) + 0.5) * step)
        .map(|y| width(&holes[0], y).max(width(&holes[1], y)) * step)
        .sum();
    for place in [flat, tilted] {
        let (triangles, vertices, area) = bake(&holes, place);
        // One hole: n - 2 + 2 triangles for n boundary vertices.
        assert_eq!(triangles, vertices);
        assert!((area - (100.0 - union)).abs() < 1e-3, "{area}");
    }
}

#[test]
fn face_inside_a_frame_of_holes_stays() {
    // Four slots around a 4 x 4 island, which has a hole of its own.
    let holes = [
        rect(2.0, 2.0, 8.0, 3.0),
        rect(2.0, 7.0, 8.0, 8.0),
        rect(2.0, 2.0, 3.0, 8.0),
        rect(7.0, 2.0, 8.0, 8.0),
        rect(4.0, 4.0, 5.0, 5.0),
    ];
    for place in [flat, tilted] {
        let (_, _, area) = bake(&holes, place);
        assert!((area - (100.0 - 20.0 - 1.0)).abs() < 1e-3, "{area}");
    }
}

#[test]
fn separate_and_touching_holes_are_left_alone() {
    let apart = [rect(1.0, 1.0, 3.0, 3.0), rect(6.0, 6.0, 8.0, 8.0)];
    assert_bakes(&apart, 4 + 8, 14, 100.0 - 8.0);
    // An overlapping pair next to a separate hole.
    let mixed = [
        rect(1.0, 1.0, 3.0, 3.0),
        rect(5.0, 5.0, 7.0, 7.0),
        rect(6.0, 6.0, 8.0, 8.0),
    ];
    assert_bakes(&mixed, 4 + 4 + 8, 18, 100.0 - 4.0 - 7.0);
}
