use openskp::create::*;

const SQUARE: [Point3; 4] = [
    [0.0, 0.0, 0.0],
    [10.0, 0.0, 0.0],
    [10.0, 10.0, 0.0],
    [0.0, 10.0, 0.0],
];
const GUID: &str = "00000000-0000-4000-8000-000000000844";
const BAD: [f64; 3] = [f64::NAN, f64::INFINITY, f64::NEG_INFINITY];

// 1x1 PNG, enough for the writer's magic-byte check.
const PNG: &[u8] = &[
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53,
    0xDE, 0x00, 0x00, 0x00, 0x0C, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0xF8, 0xCF, 0xC0, 0x00,
    0x00, 0x03, 0x01, 0x01, 0x00, 0xC9, 0xFE, 0x92, 0xEF, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E,
    0x44, 0xAE, 0x42, 0x60, 0x82,
];

fn run_geom_root(
    b: &mut SkpBuilder,
    idx: usize,
    bad: f64,
) -> (&'static str, Result<(), SkpWriteError>) {
    let face3 = [[0.0, 0.0, 0.0], [bad, 0.0, 0.0], [1.0, 1.0, 0.0]];
    let face4 = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, bad, 0.0],
        [0.0, 10.0, 0.0],
    ];
    let hole = vec![vec![[2.0, 2.0, 0.0], [4.0, 2.0, bad], [4.0, 4.0, 0.0]]];
    let poly = [[0.0, 0.0, 0.0], [0.0, bad, 0.0]];
    match idx {
        0 => ("face point", b.add_face(&face3, &FaceOptions::default())),
        1 => (
            "face point, 4 points",
            b.add_face(&face4, &FaceOptions::default()),
        ),
        2 => (
            "face point, auto_triangulate",
            b.add_face(
                &face3,
                &FaceOptions {
                    auto_triangulate: true,
                    ..Default::default()
                },
            ),
        ),
        3 => (
            "hole point",
            b.add_face(
                &SQUARE,
                &FaceOptions {
                    holes: hole,
                    ..Default::default()
                },
            ),
        ),
        4 => (
            "polyline point",
            b.add_polyline(&poly, &PolylineOptions::default()),
        ),
        5 => (
            "circle center",
            b.add_circle(
                [bad, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                &CircleOptions::default(),
            ),
        ),
        6 => (
            "circle normal",
            b.add_circle(
                [0.0, 0.0, 0.0],
                [0.0, bad, 1.0],
                5.0,
                &CircleOptions::default(),
            ),
        ),
        7 => (
            "circle radius",
            b.add_circle(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                bad,
                &CircleOptions::default(),
            ),
        ),
        8 => (
            "arc center",
            b.add_arc(
                [0.0, 0.0, bad],
                [0.0, 0.0, 1.0],
                5.0,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        9 => (
            "arc normal",
            b.add_arc(
                [0.0, 0.0, 0.0],
                [bad, 0.0, 1.0],
                5.0,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        10 => (
            "arc radius",
            b.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                bad,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        11 => (
            "arc start_angle",
            b.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                bad,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        12 => (
            "arc end_angle",
            b.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                0.0,
                bad,
                &ArcOptions::default(),
            ),
        ),
        _ => unreachable!(),
    }
}

fn run_geom_def(
    d: &mut ComponentDefinitionBuilder<'_>,
    idx: usize,
    bad: f64,
) -> (&'static str, Result<(), SkpWriteError>) {
    let face3 = [[0.0, 0.0, 0.0], [bad, 0.0, 0.0], [1.0, 1.0, 0.0]];
    let face4 = [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, bad, 0.0],
        [0.0, 10.0, 0.0],
    ];
    let hole = vec![vec![[2.0, 2.0, 0.0], [4.0, 2.0, bad], [4.0, 4.0, 0.0]]];
    let poly = [[0.0, 0.0, 0.0], [0.0, bad, 0.0]];
    match idx {
        0 => ("face point", d.add_face(&face3, &FaceOptions::default())),
        1 => (
            "face point, 4 points",
            d.add_face(&face4, &FaceOptions::default()),
        ),
        2 => (
            "face point, auto_triangulate",
            d.add_face(
                &face3,
                &FaceOptions {
                    auto_triangulate: true,
                    ..Default::default()
                },
            ),
        ),
        3 => (
            "hole point",
            d.add_face(
                &SQUARE,
                &FaceOptions {
                    holes: hole,
                    ..Default::default()
                },
            ),
        ),
        4 => (
            "polyline point",
            d.add_polyline(&poly, &PolylineOptions::default()),
        ),
        5 => (
            "circle center",
            d.add_circle(
                [bad, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                &CircleOptions::default(),
            ),
        ),
        6 => (
            "circle normal",
            d.add_circle(
                [0.0, 0.0, 0.0],
                [0.0, bad, 1.0],
                5.0,
                &CircleOptions::default(),
            ),
        ),
        7 => (
            "circle radius",
            d.add_circle(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                bad,
                &CircleOptions::default(),
            ),
        ),
        8 => (
            "arc center",
            d.add_arc(
                [0.0, 0.0, bad],
                [0.0, 0.0, 1.0],
                5.0,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        9 => (
            "arc normal",
            d.add_arc(
                [0.0, 0.0, 0.0],
                [bad, 0.0, 1.0],
                5.0,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        10 => (
            "arc radius",
            d.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                bad,
                0.0,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        11 => (
            "arc start_angle",
            d.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                bad,
                1.0,
                &ArcOptions::default(),
            ),
        ),
        12 => (
            "arc end_angle",
            d.add_arc(
                [0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0],
                5.0,
                0.0,
                bad,
                &ArcOptions::default(),
            ),
        ),
        _ => unreachable!(),
    }
}

#[test]
fn create_rejects_non_finite_geometry() {
    for bad in BAD {
        for idx in 0..13 {
            let mut b = create();
            let (label, res) = run_geom_root(&mut b, idx, bad);
            let expected = if label.ends_with("radius") && bad < 0.0 {
                "positive"
            } else {
                "finite"
            };
            let err = res.expect_err(&format!("root {label} ({bad}) should fail"));
            assert!(
                err.to_string().contains(expected),
                "root {label} ({bad}): got '{err}', expected '{expected}'"
            );

            let mut b2 = create();
            let mut part = b2
                .add_component_definition("Part", &DefinitionOptions::default())
                .unwrap();
            let (_, dres) = run_geom_def(&mut part, idx, bad);
            let derr = dres.expect_err(&format!("def {label} ({bad}) should fail"));
            assert!(
                derr.to_string().contains(expected),
                "def {label} ({bad}): got '{derr}', expected '{expected}'"
            );
        }
    }
}

#[test]
fn create_rejects_non_finite_placements() {
    let tmp = std::env::temp_dir().join("openskp_rust_nf_img.png");
    std::fs::write(&tmp, PNG).unwrap();

    for bad in BAD {
        let specs: [(Point3, Option<Matrix3x3>, Option<Rotation>); 4] = [
            ([bad, 0.0, 0.0], None, None),
            (
                [0.0, 0.0, 0.0],
                Some([1.0, 0.0, 0.0, 0.0, bad, 0.0, 0.0, 0.0, 1.0]),
                None,
            ),
            ([0.0, 0.0, 0.0], None, Some(([0.0, bad, 1.0], 0.5))),
            ([0.0, 0.0, 0.0], None, Some(([0.0, 0.0, 1.0], bad))),
        ];
        for (tr, m3, rot) in specs {
            let iopt = InstanceOptions {
                translation: tr,
                matrix3x3: m3,
                rotation: rot,
                ..Default::default()
            };
            let giopt = GroupInstanceOptions {
                translation: tr,
                matrix3x3: m3,
                rotation: rot,
                ..Default::default()
            };
            let gopt = GroupOptions {
                name: Some("Table".into()),
                translation: tr,
                matrix3x3: m3,
                rotation: rot,
                ..Default::default()
            };
            let imgopt = ImageOptions {
                translation: tr,
                matrix3x3: m3,
                rotation: rot,
                ..Default::default()
            };

            let make_with_part = || {
                let mut b = create();
                let mut p = b
                    .add_component_definition("Part", &DefinitionOptions::default())
                    .unwrap();
                p.add_face(&SQUARE, &FaceOptions::default()).unwrap();
                let handle = p.close().unwrap();
                (b, handle)
            };

            {
                let (mut b, h) = make_with_part();
                let err = b.add_instance(h, &iopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
            {
                let (mut b, h) = make_with_part();
                let err = b.add_group_instance(h, &giopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
            {
                let (mut b, h) = make_with_part();
                let mut asm = b
                    .add_component_definition("Assembly", &DefinitionOptions::default())
                    .unwrap();
                let err = asm.add_instance(h, &iopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
            {
                let (mut b, h) = make_with_part();
                let mut asm = b
                    .add_component_definition("Assembly", &DefinitionOptions::default())
                    .unwrap();
                let err = asm.add_group_instance(h, &giopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
            {
                let mut b = create();
                let err = b.add_group(&gopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
            {
                let mut b = create();
                let err = b.add_image(&tmp, 10.0, 10.0, &imgopt).unwrap_err();
                assert!(err.to_string().contains("finite"), "{err}");
            }
        }
    }

    let _ = std::fs::remove_file(&tmp);
}

#[test]
fn create_rejects_non_finite_material_opacity() {
    for bad in BAD {
        let mut b = create();
        let err = b
            .add_material("Red", [255, 0, 0, 255], Some(bad))
            .unwrap_err();
        assert!(err.to_string().contains("opacity must be finite"), "{err}");

        let mut b2 = create();
        let err2 = b2
            .add_texture_material_bytes(
                "Tex",
                PNG,
                &TextureMaterialOptions {
                    opacity: Some(bad),
                    ..Default::default()
                },
            )
            .unwrap_err();
        assert!(
            err2.to_string().contains("opacity must be finite"),
            "{err2}"
        );
    }
}

#[test]
fn rejected_calls_leave_builder_usable() {
    let nan = f64::NAN;
    let mut builder = create();
    builder.set_guid(GUID).unwrap();
    let red = builder
        .add_material("Red", [255, 0, 0, 255], Some(0.5))
        .unwrap();
    assert!(builder
        .add_material("Bad", [0, 255, 0, 255], Some(nan))
        .is_err());
    builder
        .add_face(
            &SQUARE,
            &FaceOptions {
                material: Some(red),
                ..Default::default()
            },
        )
        .unwrap();
    for idx in 0..13 {
        let (label, res) = run_geom_root(&mut builder, idx, nan);
        assert!(res.is_err(), "{label} should fail");
    }

    let mut reference = create();
    reference.set_guid(GUID).unwrap();
    let ref_red = reference
        .add_material("Red", [255, 0, 0, 255], Some(0.5))
        .unwrap();
    reference
        .add_face(
            &SQUARE,
            &FaceOptions {
                material: Some(ref_red),
                ..Default::default()
            },
        )
        .unwrap();
    assert_eq!(builder.to_bytes().unwrap(), reference.to_bytes().unwrap());
}
