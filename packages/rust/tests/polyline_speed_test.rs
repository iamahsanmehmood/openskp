//! Regression tests for linear-time add_polyline / add_curve_edges scaling.

use std::collections::BTreeSet;
use std::time::Instant;

use openskp::create::{create, FaceOptions, PolylineOptions};
use openskp::create_vff::{create_vff, VffCreateOptions};
use openskp::{parse_skp, ParseOptions};

#[test]
fn vff_and_classic_polyline_edge_reuse_and_validation() {
    let mut vff = create_vff(VffCreateOptions {
        guid_seed: Some(7),
        save_time: Some(1_700_000_000),
        definition_time: Some(1_700_000_000),
        model_guid: None,
    })
    .expect("vff");
    vff.add_face(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &FaceOptions::default(),
    )
    .expect("face");
    vff.add_polyline(
        &[
            [0.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [20.0, 0.0, 0.0],
            [30.0, 0.0, 0.0],
        ],
        &PolylineOptions::default(),
    )
    .expect("poly1");
    vff.add_polyline(
        &[
            [0.0, 20.0, 0.0],
            [10.0, 20.0, 0.0],
            [10.0, 10.0, 0.0],
            [0.0, 10.0, 0.0],
        ],
        &PolylineOptions {
            closed: true,
            ..Default::default()
        },
    )
    .expect("poly2");
    vff.add_polyline(
        &[
            [1.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [3.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [4.0, 0.0, 0.0],
        ],
        &PolylineOptions::default(),
    )
    .expect("poly3");
    assert!(vff
        .add_polyline(
            &[[5.0, 5.0, 0.0], [5.0, 5.0, 0.0]],
            &PolylineOptions::default()
        )
        .is_err());

    let vff_model = parse_skp(
        &vff.to_bytes().expect("vff bytes"),
        &ParseOptions::default(),
    )
    .expect("parse");
    assert_eq!(vff_model.root().edges.len(), 12);
    let vff_curves: BTreeSet<_> = vff_model
        .root()
        .edges
        .values()
        .filter_map(|e| e.curve_id)
        .collect();
    assert_eq!(vff_curves.len(), 3);

    let mut classic = create();
    classic
        .add_face(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .expect("face");
    classic
        .add_polyline(
            &[
                [0.0, 0.0, 0.0],
                [10.0, 0.0, 0.0],
                [20.0, 0.0, 0.0],
                [30.0, 0.0, 0.0],
            ],
            &PolylineOptions::default(),
        )
        .expect("poly1");
    classic
        .add_polyline(
            &[
                [0.0, 20.0, 0.0],
                [10.0, 20.0, 0.0],
                [10.0, 10.0, 0.0],
                [0.0, 10.0, 0.0],
            ],
            &PolylineOptions {
                closed: true,
                ..Default::default()
            },
        )
        .expect("poly2");
    classic
        .add_polyline(
            &[
                [1.0, 0.0, 0.0],
                [2.0, 0.0, 0.0],
                [3.0, 0.0, 0.0],
                [2.0, 0.0, 0.0],
                [4.0, 0.0, 0.0],
            ],
            &PolylineOptions::default(),
        )
        .expect("poly3");

    let classic_model = parse_skp(
        &classic.to_bytes().expect("classic bytes"),
        &ParseOptions::default(),
    )
    .expect("parse");
    assert_eq!(classic_model.root().edges.len(), 12);
    let classic_curves: BTreeSet<_> = classic_model
        .root()
        .edges
        .values()
        .filter_map(|e| e.curve_id)
        .collect();
    assert_eq!(classic_curves.len(), 3);
}

#[test]
fn vff_and_classic_many_polylines_stay_linear() {
    let t0 = Instant::now();
    let mut vff = create_vff(VffCreateOptions::default()).expect("vff");
    let opts = PolylineOptions::default();
    for i in 0..5000 {
        vff.add_polyline(&[[i as f64, 0.0, 0.0], [i as f64, 1.0, 0.0]], &opts)
            .expect("2pt");
    }
    for i in 0..1000 {
        vff.add_polyline(
            &[
                [i as f64, 10.0, 0.0],
                [i as f64, 11.0, 0.0],
                [i as f64 + 0.5, 11.0, 0.0],
            ],
            &opts,
        )
        .expect("3pt");
    }
    let vff_bytes = vff.to_bytes().expect("vff bytes");
    let vff_dt = t0.elapsed().as_secs_f64();
    assert!(vff_dt < 10.0, "VFF 6,000 polylines took {vff_dt:.2}s");
    assert_eq!(
        parse_skp(&vff_bytes, &ParseOptions::default())
            .expect("parse")
            .root()
            .edges
            .len(),
        7000
    );

    let t1 = Instant::now();
    let mut classic = create();
    for i in 0..5000 {
        classic
            .add_polyline(&[[i as f64, 0.0, 0.0], [i as f64, 1.0, 0.0]], &opts)
            .expect("2pt");
    }
    for i in 0..1000 {
        classic
            .add_polyline(
                &[
                    [i as f64, 10.0, 0.0],
                    [i as f64, 11.0, 0.0],
                    [i as f64 + 0.5, 11.0, 0.0],
                ],
                &opts,
            )
            .expect("3pt");
    }
    let classic_bytes = classic.to_bytes().expect("classic bytes");
    let classic_dt = t1.elapsed().as_secs_f64();
    assert!(
        classic_dt < 10.0,
        "Classic 6,000 polylines took {classic_dt:.2}s"
    );
    assert_eq!(
        parse_skp(&classic_bytes, &ParseOptions::default())
            .expect("parse")
            .root()
            .edges
            .len(),
        7000
    );
}
