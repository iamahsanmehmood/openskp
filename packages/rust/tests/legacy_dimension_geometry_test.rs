// Legacy (MFC) linear dimensions keep their endpoints, plane frame and constrained offset.
// Ported from the C++ legacy_dimension_geometry_test.cpp (openskp#481, #474).
//
// The files come from this port's own writer (free dimensions: connection type 1, the point
// stored inline, null object refs), then get patched the way a real file can differ: a connection
// point that is a vertex written in full the first time it is referenced (a dimension comes before
// the geometry it is attached to), a back-reference to one, a forward reference, or an instance
// path. The last two cases write dimensions placed by an offset vector
// (`add_dimension_with_offset_vector`), at the root and inside a component definition.

mod common;

use std::collections::HashMap;
use std::f64::consts::PI;

use common::{concat, f64s, read_fixture};
use openskp::create::{
    create, DefinitionOptions, DimensionOptions, FaceOptions, GroupOptions, GuideOptions,
    InstanceOptions, Point3, PolylineOptions,
};
use openskp::internal::read_u16;
use openskp::{ParseOptions, SkpFile, SkpModel, Vec3};

const A: Point3 = [1.0, 2.0, 3.0];
const B: Point3 = [4.0, 6.0, 3.0];
const C: Point3 = [11.0, 12.0, 13.0];
const D: Point3 = [14.0, 16.0, 13.0];

fn u32le(n: u32) -> Vec<u8> {
    n.to_le_bytes().to_vec()
}

fn tag(slot: u32, large: bool) -> Vec<u8> {
    if large {
        concat(&[&[0xff, 0x7f], &u32le(slot)])
    } else {
        (slot as u16).to_le_bytes().to_vec()
    }
}

fn point_bytes(p: Point3) -> Vec<u8> {
    f64s(&p)
}

fn connection(p: Point3) -> Vec<u8> {
    concat(&[&u32le(1), &u32le(4), &point_bytes(p)])
}

fn locate(bytes: &[u8], needle: &[u8]) -> usize {
    bytes
        .windows(needle.len())
        .position(|w| w == needle)
        .expect("dimension test record not found")
}

fn fixture() -> Vec<u8> {
    let mut builder = create();
    builder.add_dimension(A, B, -2.0).unwrap();
    builder.add_dimension(C, D, 3.0).unwrap();
    // A successful parse must retain entities after the annotations, too.
    builder
        .add_construction_point([101.0, 102.0, 103.0], &GuideOptions::default())
        .unwrap();
    builder.to_bytes().unwrap()
}

fn parse(bytes: Vec<u8>) -> SkpModel {
    SkpFile::from_buffer(bytes)
        .parse(&ParseOptions::default())
        .unwrap()
}

/// The second dimension shares the first one's font: a two-byte backref, followed by five
/// reserved bytes, then its first connection block.
fn font_slot(bytes: &[u8]) -> u32 {
    u32::from(read_u16(bytes, locate(bytes, &connection(C)) - 7).unwrap())
}

/// A CVertex object: an attribute-container ref, a v17+ PID mask, and xyz.
fn vertex(p: Point3, tag: &[u8]) -> Vec<u8> {
    concat(&[tag, &[0, 0, 0], &point_bytes(p)])
}

const VERTEX_CLASS: &[u8] = &[
    0xff, 0xff, 0, 0, 7, 0, b'C', b'V', b'e', b'r', b't', b'e', b'x',
];

/// Turns the free connection at `original` into a vertex connection whose object ref is `object`.
fn attach(bytes: &mut Vec<u8>, original: Point3, object: &[u8]) {
    let at = locate(bytes, &connection(original));
    bytes[at] = 2; // vertex connection, instead of a free point
    bytes[at + 8..at + 32].fill(0);
    bytes.splice(at + 32..at + 34, object.iter().copied()); // replaces the null object ref
}

fn expect_point(point: Option<Vec3>, expected: Point3) {
    let p = point.expect("point is set");
    for i in 0..3 {
        assert!((p[i] - expected[i]).abs() < 1e-9, "{p:?} != {expected:?}");
    }
}

fn expect_tail(model: &SkpModel) {
    let points = &model.root().construction_points;
    assert_eq!(points.len(), 1);
    assert_eq!(points[0].position, [101.0, 102.0, 103.0]);
}

#[test]
fn free_endpoints_and_frame_survive_parsing() {
    let model = parse(fixture());
    let dims = &model.root().dimensions;
    assert_eq!(dims.len(), 2);
    expect_point(dims[0].a, A);
    expect_point(dims[0].b, B);
    assert_eq!(dims[0].offset, -2.0);
    expect_point(dims[0].plane_x, [1.0, 0.0, 0.0]);
    expect_point(dims[0].normal, [0.0, 0.0, 1.0]);
    assert!(dims[0].offset_vector.is_none()); // free/aligned mode: do not invent an axis
    expect_point(dims[1].a, C);
    expect_point(dims[1].b, D);
    expect_tail(&model);
}

#[test]
fn inline_vertices_and_later_backrefs_keep_archive_aligned() {
    for large in [false, true] {
        let mut bytes = fixture();
        let font = font_slot(&bytes);
        // Inline class declaration, new object of that class (short/big form), then reuse those
        // vertices in the next dimension (short/big backrefs).
        attach(&mut bytes, D, &tag(font + 3, large));
        attach(&mut bytes, C, &tag(font + 2, large));
        let new_tag = if large { 0x8000_0000 } else { 0x8000 } | (font + 1);
        attach(&mut bytes, B, &vertex(B, &tag(new_tag, large)));
        attach(&mut bytes, A, &vertex(A, VERTEX_CLASS));
        let model = parse(bytes);
        assert_eq!(model.root().dimensions.len(), 2, "large {large}");
        for dim in &model.root().dimensions {
            expect_point(dim.a, A);
            expect_point(dim.b, B);
        }
        expect_tail(&model);
    }
}

#[test]
fn forward_vertex_references_resolve_after_archive_walk() {
    let mut bytes = fixture();
    let font = font_slot(&bytes);
    // First dimension's B defines the vertex class and object. The second dimension then
    // allocates itself, followed by the vertex referenced by A.
    attach(&mut bytes, C, &vertex(C, &tag(0x8000 | (font + 1), false)));
    attach(&mut bytes, B, &vertex(B, VERTEX_CLASS));
    attach(&mut bytes, A, &tag(font + 4, true));
    let model = parse(bytes);
    let dims = &model.root().dimensions;
    assert_eq!(dims.len(), 2);
    expect_point(dims[0].a, C);
    expect_point(dims[0].b, B);
    expect_point(dims[1].a, C);
    expect_tail(&model);
}

#[test]
fn plane_axes_preserve_signed_offset_with_reversed_endpoints() {
    for axis in [1u32, 2, 3] {
        for reversed in [false, true] {
            let mut builder = create();
            let (p1, p2) = if reversed { (B, A) } else { (A, B) };
            builder.add_dimension(p1, p2, -2.0).unwrap();
            let mut bytes = builder.to_bytes().unwrap();
            let at = locate(&bytes, &connection(p2)) + 32 + 2 + 10;
            // After the second connection's paths: normal, X axis, constrained axis.
            let frame = concat(&[&f64s(&[0.0, -1.0, 0.0, 1.0, 0.0, 0.0]), &u32le(axis)]);
            bytes[at..at + frame.len()].copy_from_slice(&frame);
            let model = parse(bytes);
            assert_eq!(model.root().dimensions.len(), 1);
            let dim = &model.root().dimensions[0];
            expect_point(dim.normal, [0.0, -1.0, 0.0]);
            expect_point(dim.plane_x, [1.0, 0.0, 0.0]);
            match axis {
                1 => expect_point(dim.offset_vector, [0.0, 0.0, -2.0]),
                2 => expect_point(dim.offset_vector, [2.0, 0.0, 0.0]),
                _ => assert!(dim.offset_vector.is_none(), "axis {axis}"),
            }
        }
    }
}

#[test]
fn nested_paths_are_consumed_without_publishing_local_coordinates() {
    let mut bytes = fixture();
    // Replace the first connection's empty first path with one unresolved instance ref. Endpoint
    // B and all following entities must still parse.
    let at = locate(&bytes, &connection(A)) + 32 + 2 + 2;
    bytes[at] = 1;
    let path = tag(1234, true);
    bytes.splice(at + 4..at + 4, path);
    let model = parse(bytes);
    let dims = &model.root().dimensions;
    assert_eq!(dims.len(), 2);
    assert!(dims[0].a.is_none());
    expect_point(dims[0].b, B);
    expect_point(dims[1].a, C);
    expect_tail(&model);
}

#[test]
fn vector_offsets_survive_root_and_nested_round_trips() {
    // (a, b, offset vector, expected offset vector: its part perpendicular to a->b)
    let samples: [(Point3, Point3, Point3, Point3); 9] = [
        (
            [1.0, 2.0, 3.0],
            [11.0, 2.0, 3.0],
            [0.0, 0.0, 4.0],
            [0.0, 0.0, 4.0],
        ),
        (
            [11.0, 2.0, 3.0],
            [1.0, 2.0, 3.0],
            [0.0, 0.0, -4.0],
            [0.0, 0.0, -4.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [1.0, 2.0, 13.0],
            [-4.0, 0.0, 0.0],
            [-4.0, 0.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [4.0, 6.0, 8.0],
            [-4.0, 3.0, 0.0],
            [-4.0, 3.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [11.0, 2.0, 3.0],
            [7.0, -4.0, 0.0],
            [0.0, -4.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [1.0, 2.0, 13.0],
            [0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [11.0, 2.0, 3.0],
            [7.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [4.0, 6.0, 8.0],
            [3.0, 4.0, 5.0],
            [0.0, 0.0, 0.0],
        ),
        (
            [1.0, 2.0, 3.0],
            [11.0, 2.0, 3.0],
            [0.0, 0.0, 1e-12],
            [0.0, 0.0, 1e-12],
        ),
    ];
    let mut builder = create();
    let mut definition = builder
        .add_component_definition("Dimensions", &DefinitionOptions::default())
        .unwrap();
    for (a, b, offset, _) in samples {
        definition
            .add_dimension_with_offset_vector(a, b, offset)
            .unwrap();
    }
    let definition = definition.close().unwrap();
    builder
        .add_instance(definition, &InstanceOptions::default())
        .unwrap();
    for (a, b, offset, _) in samples {
        builder
            .add_dimension_with_offset_vector(a, b, offset)
            .unwrap();
    }
    let model = parse(builder.to_bytes().unwrap());
    assert_eq!(model.root().dimensions.len(), samples.len());
    assert_eq!(model.definitions.len(), 1);
    let nested = &model.definitions.values().next().unwrap().dimensions;
    assert_eq!(nested.len(), samples.len());
    for dims in [&model.root().dimensions, nested] {
        for (dim, &(a, b, _, expected)) in dims.iter().zip(&samples) {
            expect_point(dim.a, a);
            expect_point(dim.b, b);
            expect_point(dim.offset_vector, expected);
        }
    }
}

#[test]
fn invalid_vector_dimension_does_not_corrupt_following_records() {
    let (a, b) = (A, B);
    let mut builder = create();
    let mut definition = builder
        .add_component_definition("Dimensions", &DefinitionOptions::default())
        .unwrap();
    for bad in [f64::INFINITY, f64::NAN] {
        assert!(definition
            .add_dimension_with_offset_vector(a, b, [bad, 0.0, 0.0])
            .is_err());
    }
    assert!(definition
        .add_dimension_with_offset_vector(a, a, [0.0, 0.0, 1.0])
        .is_err());
    definition
        .add_dimension_with_offset_vector(a, b, [0.0, 0.0, 2.0])
        .unwrap();
    let definition = definition.close().unwrap();
    builder
        .add_instance(definition, &InstanceOptions::default())
        .unwrap();
    for bad in [f64::INFINITY, f64::NAN] {
        assert!(builder
            .add_dimension_with_offset_vector([bad, 0.0, 0.0], b, [0.0, 0.0, 1.0])
            .is_err());
    }
    builder
        .add_dimension_with_offset_vector(a, b, [0.0, 0.0, 3.0])
        .unwrap();
    let model = parse(builder.to_bytes().unwrap());
    assert_eq!(model.root().dimensions.len(), 1);
    assert_eq!(model.definitions.len(), 1);
    let nested = &model.definitions.values().next().unwrap().dimensions;
    assert_eq!(nested.len(), 1);
    expect_point(model.root().dimensions[0].offset_vector, [0.0, 0.0, 3.0]);
    expect_point(nested[0].offset_vector, [0.0, 0.0, 2.0]);
}

fn patch_attached(
    bytes: &mut Vec<u8>,
    marker_x: f64,
    conn_kind: u32,
    params: Point3,
    target_ref: &[u8],
    path_refs: &[&[u8]],
) {
    let needle = concat(&[
        &connection([marker_x, 0.0, 0.0]),
        &[0, 0, 0, 0],
        &u32le(0),
        &u32le(0),
    ]);
    let at = locate(bytes, &needle);
    let mut repl = concat(&[
        &u32le(conn_kind),
        &u32le(4),
        &point_bytes(params),
        target_ref,
        &[0, 0],
        &u32le(path_refs.len() as u32),
    ]);
    for pr in path_refs {
        repl.extend_from_slice(pr);
    }
    repl.extend_from_slice(&u32le(0));
    bytes.splice(at..at + needle.len(), repl);
}

#[test]
fn component_attached_dimension_paths_resolve_in_owner_space() {
    let mut b = create();
    let d_left = {
        let mut d = b
            .add_component_definition("LeftPost", &DefinitionOptions::default())
            .unwrap();
        d.add_polyline(
            &[[1.0, 2.0, 3.0], [11.0, 22.0, 33.0]],
            &PolylineOptions::default(),
        )
        .unwrap();
        d.close().unwrap()
    };
    let d_right = {
        let mut d = b
            .add_component_definition("RightPost", &DefinitionOptions::default())
            .unwrap();
        d.add_polyline(
            &[[2.0, 4.0, 6.0], [7.0, 9.0, 11.0]],
            &PolylineOptions::default(),
        )
        .unwrap();
        d.close().unwrap()
    };
    let d_inner = {
        let mut d = b
            .add_component_definition("InnerBlock", &DefinitionOptions::default())
            .unwrap();
        d.add_polyline(
            &[[1.0, 1.0, 1.0], [5.0, 7.0, 9.0]],
            &PolylineOptions::default(),
        )
        .unwrap();
        d.close().unwrap()
    };
    let d_outer = {
        let mut d = b
            .add_component_definition("OuterFrame", &DefinitionOptions::default())
            .unwrap();
        d.add_polyline(
            &[[0.0, 0.0, 0.0], [20.0, 0.0, 0.0]],
            &PolylineOptions::default(),
        )
        .unwrap();
        d.add_instance(
            d_inner,
            &InstanceOptions {
                name: Some("inner_inst".to_owned()),
                translation: [10.0, 20.0, 5.0],
                matrix3x3: Some([2.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 1.0, 0.0]),
                ..Default::default()
            },
        )
        .unwrap();
        d.add_dimension_with_options(
            [1001.0, 0.0, 0.0],
            [1002.0, 0.0, 0.0],
            [0.0, 0.0, 5.0],
            &DimensionOptions {
                text: "outer_to_inner".to_owned(),
                ..Default::default()
            },
        )
        .unwrap();
        d.add_dimension_with_options(
            [1003.0, 0.0, 0.0],
            [1004.0, 0.0, 0.0],
            [0.0, 0.0, 5.0],
            &DimensionOptions {
                text: "outer_own_to_inner".to_owned(),
                ..Default::default()
            },
        )
        .unwrap();
        d.close().unwrap()
    };
    let d_mir = {
        let mut d = b
            .add_component_definition("MirrorPlate", &DefinitionOptions::default())
            .unwrap();
        d.add_face(
            &[
                [1.0, 2.0, 3.0],
                [11.0, 2.0, 3.0],
                [11.0, 12.0, 3.0],
                [1.0, 12.0, 3.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
        d.add_construction_point([4.0, 5.0, 6.0], &GuideOptions::default())
            .unwrap();
        d.add_construction_line(
            [1.0, 2.0, 3.0],
            Some([11.0, 2.0, 3.0]),
            None,
            &GuideOptions::default(),
        )
        .unwrap();
        d.close().unwrap()
    };
    let c30 = (PI / 6.0).cos();
    let s30 = (PI / 6.0).sin();
    {
        let mut g = b
            .add_group(&GroupOptions {
                name: Some("PanelGroup".to_owned()),
                translation: [20.0, -30.0, 10.0],
                matrix3x3: Some([c30, 0.0, s30, 0.0, 1.0, 0.0, -s30, 0.0, c30]),
                ..Default::default()
            })
            .unwrap();
        g.add_polyline(
            &[[3.0, 4.0, 5.0], [13.0, 14.0, 15.0]],
            &PolylineOptions::default(),
        )
        .unwrap();
        g.close().unwrap();
    }

    b.add_instance(
        d_left,
        &InstanceOptions {
            name: Some("left_inst".to_owned()),
            translation: [100.0, 200.0, 30.0],
            matrix3x3: Some([0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        d_right,
        &InstanceOptions {
            name: Some("right_inst".to_owned()),
            translation: [300.0, -100.0, 40.0],
            matrix3x3: Some([-1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 1.0]),
            ..Default::default()
        },
    )
    .unwrap();
    let c45 = (PI / 4.0).cos();
    let s45 = (PI / 4.0).sin();
    b.add_instance(
        d_outer,
        &InstanceOptions {
            name: Some("outer_inst".to_owned()),
            translation: [-50.0, 40.0, 15.0],
            matrix3x3: Some([c45, -s45, 0.0, s45, c45, 0.0, 0.0, 0.0, 1.0]),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        d_mir,
        &InstanceOptions {
            name: Some("mirror_inst".to_owned()),
            translation: [50.0, -20.0, 5.0],
            matrix3x3: Some([-2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.5]),
            ..Default::default()
        },
    )
    .unwrap();
    b.add_instance(
        d_mir,
        &InstanceOptions {
            name: Some("uscale_inst".to_owned()),
            translation: [10.0, 20.0, 30.0],
            ..Default::default()
        },
    )
    .unwrap();

    for (label, x1, x2) in [
        ("root_component", 2001.0, 2002.0),
        ("root_nested_2lvl", 2003.0, 2004.0),
        ("root_group", 2005.0, 2006.0),
        ("root_mirrored_scaled", 2007.0, 2008.0),
        ("root_uniform_scale", 2009.0, 2010.0),
        ("root_two_components", 2011.0, 2012.0),
        ("root_mixed_free_comp", 2013.0, 2014.0),
        ("root_edge_mid_and_param", 2015.0, 2016.0),
        ("root_guide_and_face", 2017.0, 2018.0),
        ("root_bad_path", 2019.0, 2020.0),
    ] {
        b.add_dimension_with_options(
            [x1, 0.0, 0.0],
            [x2, 0.0, 0.0],
            [0.0, 0.0, 5.0],
            &DimensionOptions {
                text: label.to_owned(),
                ..Default::default()
            },
        )
        .unwrap();
    }
    b.add_construction_point([101.0, 102.0, 103.0], &GuideOptions::default())
        .unwrap();

    let mut bytes = b.to_bytes().unwrap();
    let xf_at = locate(&bytes, &f64s(&[10.0, 20.0, 30.0, 1.0]));
    bytes[xf_at + 24..xf_at + 32].copy_from_slice(&f64s(&[2.5]));

    let (e_left, v_left1, v_left2, v_right2, v_in1, v_in2, v_out2) = (16, 18, 19, 28, 35, 36, 44);
    let (inst_inner, v_mir1, v_mir2, v_mir3, face_mir, cpoint_mir, cline_mir) =
        (46, 59, 60, 62, 67, 76, 78);
    let (v_grp1, v_grp2, inst_grp, inst_left, inst_right, inst_outer, inst_mirror, inst_uscale) =
        (85, 86, 90, 91, 93, 95, 97, 99);

    patch_attached(
        &mut bytes,
        1001.0,
        2,
        [0.0; 3],
        &tag(v_in1, false),
        &[&tag(inst_inner, false)],
    );
    patch_attached(
        &mut bytes,
        1002.0,
        2,
        [0.0; 3],
        &tag(v_in2, false),
        &[&tag(inst_inner, false)],
    );
    patch_attached(&mut bytes, 1003.0, 2, [0.0; 3], &tag(v_out2, false), &[]);
    patch_attached(
        &mut bytes,
        1004.0,
        2,
        [0.0; 3],
        &tag(v_in2, false),
        &[&tag(inst_inner, false)],
    );

    patch_attached(
        &mut bytes,
        2001.0,
        2,
        [0.0; 3],
        &tag(v_left1, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2002.0,
        2,
        [0.0; 3],
        &tag(v_left2, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2003.0,
        2,
        [0.0; 3],
        &tag(v_in1, false),
        &[&tag(inst_outer, false), &tag(inst_inner, false)],
    );
    patch_attached(
        &mut bytes,
        2004.0,
        2,
        [0.0; 3],
        &tag(v_in2, false),
        &[&tag(inst_outer, false), &tag(inst_inner, false)],
    );
    patch_attached(
        &mut bytes,
        2005.0,
        2,
        [0.0; 3],
        &tag(v_grp1, false),
        &[&tag(inst_grp, false)],
    );
    patch_attached(
        &mut bytes,
        2006.0,
        2,
        [0.0; 3],
        &tag(v_grp2, false),
        &[&tag(inst_grp, false)],
    );
    patch_attached(
        &mut bytes,
        2007.0,
        2,
        [0.0; 3],
        &tag(v_mir1, false),
        &[&tag(inst_mirror, false)],
    );
    patch_attached(
        &mut bytes,
        2008.0,
        2,
        [0.0; 3],
        &tag(v_mir3, false),
        &[&tag(inst_mirror, false)],
    );
    patch_attached(
        &mut bytes,
        2009.0,
        2,
        [0.0; 3],
        &tag(v_mir1, false),
        &[&tag(inst_uscale, false)],
    );
    patch_attached(
        &mut bytes,
        2010.0,
        2,
        [0.0; 3],
        &tag(v_mir3, false),
        &[&tag(inst_uscale, false)],
    );
    patch_attached(
        &mut bytes,
        2011.0,
        2,
        [0.0; 3],
        &tag(v_left1, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2012.0,
        2,
        [0.0; 3],
        &tag(v_right2, false),
        &[&tag(inst_right, false)],
    );
    patch_attached(&mut bytes, 2013.0, 1, [7.0, 8.0, 9.0], &[0, 0], &[]);
    patch_attached(
        &mut bytes,
        2014.0,
        2,
        [0.0; 3],
        &tag(v_left2, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2015.0,
        4,
        [0.0; 3],
        &tag(e_left, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2016.0,
        5,
        [0.25, 0.0, 0.0],
        &tag(e_left, false),
        &[&tag(inst_left, false)],
    );
    patch_attached(
        &mut bytes,
        2017.0,
        3,
        [0.0; 3],
        &tag(cpoint_mir, false),
        &[&tag(inst_uscale, false)],
    );
    patch_attached(
        &mut bytes,
        2018.0,
        7,
        [0.2, 0.7, 0.0],
        &tag(face_mir, false),
        &[&tag(inst_uscale, false)],
    );
    patch_attached(
        &mut bytes,
        2019.0,
        2,
        [0.0; 3],
        &tag(v_mir2, false),
        &[&tag(9999, true)],
    );
    patch_attached(
        &mut bytes,
        2020.0,
        6,
        [3.0, 0.0, 0.0],
        &tag(cline_mir, false),
        &[&tag(inst_uscale, false)],
    );

    let model = parse(bytes);
    expect_tail(&model);
    let by_text: HashMap<&str, _> = model
        .root()
        .dimensions
        .iter()
        .map(|d| (d.text.as_str(), d))
        .collect();

    expect_point(by_text["root_component"].a, [98.0, 201.0, 33.0]);
    expect_point(by_text["root_component"].b, [78.0, 211.0, 63.0]);

    let s2 = std::f64::consts::SQRT_2 / 2.0;
    expect_point(
        by_text["root_nested_2lvl"].a,
        [-50.0 - 7.0 * s2, 40.0 + 31.0 * s2, 21.0],
    );
    expect_point(
        by_text["root_nested_2lvl"].b,
        [-50.0 + 9.0 * s2, 40.0 + 31.0 * s2, 27.0],
    );

    expect_point(
        by_text["root_group"].a,
        [
            20.0 + 3.0 * c30 + 5.0 * s30,
            -26.0,
            10.0 - 3.0 * s30 + 5.0 * c30,
        ],
    );
    expect_point(
        by_text["root_group"].b,
        [
            20.0 + 13.0 * c30 + 15.0 * s30,
            -16.0,
            10.0 - 13.0 * s30 + 15.0 * c30,
        ],
    );

    expect_point(by_text["root_mirrored_scaled"].a, [48.0, -14.0, 6.5]);
    expect_point(by_text["root_mirrored_scaled"].b, [28.0, 16.0, 6.5]);

    expect_point(by_text["root_uniform_scale"].a, [27.5, 55.0, 82.5]);
    expect_point(by_text["root_uniform_scale"].b, [52.5, 80.0, 82.5]);

    expect_point(by_text["root_two_components"].a, [98.0, 201.0, 33.0]);
    expect_point(by_text["root_two_components"].b, [293.0, -109.0, 51.0]);

    expect_point(by_text["root_mixed_free_comp"].a, [7.0, 8.0, 9.0]);
    expect_point(by_text["root_mixed_free_comp"].b, [78.0, 211.0, 63.0]);

    expect_point(by_text["root_edge_mid_and_param"].a, [88.0, 206.0, 48.0]);
    expect_point(by_text["root_edge_mid_and_param"].b, [93.0, 203.5, 40.5]);

    expect_point(by_text["root_guide_and_face"].a, [35.0, 62.5, 90.0]);
    expect_point(by_text["root_guide_and_face"].b, [32.5, 72.5, 82.5]);

    assert!(by_text["root_bad_path"].a.is_none());
    expect_point(by_text["root_bad_path"].b, [35.0, 55.0, 82.5]);

    let outer_def = model
        .definitions
        .values()
        .find(|d| d.name == "OuterFrame")
        .expect("OuterFrame definition");
    let outer_by_text: HashMap<&str, _> = outer_def
        .dimensions
        .iter()
        .map(|d| (d.text.as_str(), d))
        .collect();
    expect_point(outer_by_text["outer_to_inner"].a, [12.0, 19.0, 6.0]);
    expect_point(outer_by_text["outer_to_inner"].b, [20.0, 11.0, 12.0]);
    expect_point(outer_by_text["outer_own_to_inner"].a, [20.0, 0.0, 0.0]);
    expect_point(outer_by_text["outer_own_to_inner"].b, [20.0, 11.0, 12.0]);
}

#[test]
fn capilla_quiroz_classic_dimensions_all_resolve() {
    let model = parse(read_fixture("capilla_quiroz_v17.skp"));
    let dims = &model.root().dimensions;
    assert_eq!(dims.len(), 28);
    assert_eq!(
        dims.iter()
            .filter(|d| d.a.is_none() || d.b.is_none())
            .count(),
        0
    );
    let expected_mid = [-312.4080734876256, 19.749055477327147, 39.179562728371565];
    expect_point(dims[12].b, expected_mid);
    expect_point(dims[13].a, expected_mid);
}
