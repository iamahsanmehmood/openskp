//! The axis SketchUp's X/Y/Z dimensions measure along: `Dimension::axis_direction` read from files
//! SketchUp saved, and `DimensionOptions::measure_axis` with both writers. Ported from C++ (#973).

use std::path::PathBuf;

use openskp::create::{create, DefinitionOptions, DimensionOptions, FaceOptions, SkpWriteError};
use openskp::create_vff::{create_vff, VffCreateOptions, VffDimensionOptions};
use openskp::{parse_skp, Dimension, ParseOptions, SkpFile, SkpModel, Vec3};

const SQUARE: [Vec3; 4] = [
    [0.0, 0.0, 0.0],
    [10.0, 0.0, 0.0],
    [10.0, 10.0, 0.0],
    [0.0, 10.0, 0.0],
];

fn fixture(name: &str) -> SkpModel {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures")
        .join(name);
    SkpFile::open(path)
        .unwrap()
        .parse(&ParseOptions::default())
        .unwrap()
}

fn dot(a: Vec3, b: Vec3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn assert_near(actual: Option<Vec3>, expected: Vec3) {
    let actual = actual.expect("a vector");
    for (a, e) in actual.iter().zip(expected) {
        assert!((a - e).abs() < 1e-9, "{actual:?} is not {expected:?}");
    }
}

/// The dimensions of these files lie along the axis they measure.
fn assert_measures_its_span(d: &Dimension) {
    let axis = d.axis_direction.expect("axis direction");
    assert!((dot(axis, axis) - 1.0).abs() < 1e-9);
    if let (Some(a), Some(b)) = (d.a, d.b) {
        let span = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        assert!((dot(span, axis).abs() - dot(span, span).sqrt()).abs() < 1e-6);
    }
}

#[test]
fn classic_dimensions_measure_along_their_plane_axes() {
    let model = fixture("capilla_quiroz_v17.skp");
    let mut counts = [0; 3];
    for d in &model.root().dimensions {
        counts[d.axis as usize] += 1;
        if d.axis == 0 {
            assert_eq!(d.axis_direction, None);
        } else {
            assert_measures_its_span(d);
        }
    }
    assert_eq!(counts, [6, 11, 11]);
}

#[test]
fn vff_dimensions_measure_along_their_x_axis() {
    let model = fixture("Untitled.skp");
    assert_eq!(model.dimensions.len(), 13);
    for d in &model.dimensions {
        assert_eq!(d.axis, 1);
        assert_near(d.axis_direction, d.normal.unwrap()); // 5BD0, the X axis
        assert_measures_its_span(d);
    }
}

type Case = (Vec3, Vec3, Vec3, Option<Vec3>);

fn write_classic(cases: &[Case]) -> Result<Vec<u8>, SkpWriteError> {
    let mut b = create();
    b.add_face(&SQUARE, &FaceOptions::default())?;
    for &(p1, p2, offset, measure_axis) in cases {
        let options = DimensionOptions {
            measure_axis,
            ..Default::default()
        };
        b.add_dimension_with_options(p1, p2, offset, &options)?;
    }
    b.to_bytes()
}

fn write_vff(cases: &[Case]) -> Result<Vec<u8>, SkpWriteError> {
    let mut b = create_vff(VffCreateOptions::default())?;
    b.add_face(&SQUARE, &FaceOptions::default())?;
    for &(p1, p2, offset, measure_axis) in cases {
        let options = VffDimensionOptions {
            offset_vector: Some(offset),
            dimension: DimensionOptions {
                measure_axis,
                ..Default::default()
            },
            ..Default::default()
        };
        b.add_dimension(p1, p2, &options)?;
    }
    b.to_bytes()
}

#[test]
fn measure_axis_round_trips() {
    let o = [0.0; 3];
    let cases = [
        (o, [10.0, 4.0, 6.0], [0.0, 0.0, 3.0], Some([-2.0, 0.0, 0.0])),
        // The offset's component along the axis is dropped, as for an aligned dimension.
        (
            [1.0, 2.0, 3.0],
            [4.0, 6.0, 8.0],
            [-5.0, 0.0, 7.0],
            Some([0.0, 0.0, 1.0]),
        ),
        // Without a measure axis the frame X axis is the span.
        (o, [3.0, 4.0, 0.0], [0.0, 0.0, 2.0], None),
    ];
    for bytes in [write_classic(&cases).unwrap(), write_vff(&cases).unwrap()] {
        let model = parse_skp(&bytes, &ParseOptions::default()).unwrap();
        let dims = &model.root().dimensions;
        assert_eq!(dims.len(), 3);
        for (d, &(p1, p2, ..)) in dims.iter().zip(&cases) {
            assert_near(d.a, p1);
            assert_near(d.b, p2);
            assert_eq!(d.axis, 1);
        }
        assert_near(dims[0].axis_direction, [-1.0, 0.0, 0.0]);
        assert_near(dims[0].offset_vector, [0.0, 0.0, 3.0]);
        assert_near(dims[1].axis_direction, [0.0, 0.0, 1.0]);
        assert_near(dims[1].offset_vector, [-5.0, 0.0, 0.0]);
        assert_near(dims[2].axis_direction, [0.6, 0.8, 0.0]);
    }
}

#[test]
fn degenerate_measure_axes_are_refused() {
    let (p1, p2) = ([0.0; 3], [10.0, 0.0, 0.0]);
    let bad = [
        ([0.0, 3.0, 0.0], [0.0; 3]),
        ([0.0, 0.0, 3.0], [0.0, 1.0, 0.0]), // across the span
        ([0.0, 3.0, 0.0], [f64::INFINITY, 0.0, 0.0]),
    ];
    for (offset, axis) in bad {
        let case = [(p1, p2, offset, Some(axis))];
        assert!(write_classic(&case).is_err(), "{axis:?}");
        assert!(write_vff(&case).is_err(), "{axis:?}");
    }

    let across = DimensionOptions {
        measure_axis: Some([0.0, 1.0, 0.0]),
        ..Default::default()
    };
    let mut b = create();
    let mut definition = b
        .add_component_definition("Dims", &DefinitionOptions::default())
        .unwrap();
    assert!(definition
        .add_dimension_with_options(p1, p2, [0.0, 3.0, 0.0], &across)
        .is_err());

    // The 2021+ writer also takes a scalar offset, which has no plane to measure in.
    let scalar = VffDimensionOptions {
        dimension: DimensionOptions {
            measure_axis: Some([1.0, 0.0, 0.0]),
            ..Default::default()
        },
        ..Default::default()
    };
    let mut v = create_vff(VffCreateOptions::default()).unwrap();
    assert!(v.add_dimension(p1, p2, &scalar).is_err());
}
