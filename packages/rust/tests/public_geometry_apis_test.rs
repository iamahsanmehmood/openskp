//! The helpers importers need to rebuild geometry and placements themselves:
//! UV basis and evaluation, texture projection directions, dimension axes and
//! 4x4 instance matrices (the Rust side of Python's
//! `test_freecad_public_apis.py`).

mod common;

use common::{f64s, read_fixture, tlv};
use openskp::create_vff::{create_vff, VffCreateOptions};
use openskp::transforms::{
    decompose_translation, is_identity, multiply_matrices, transform_point, IDENTITY_MATRIX,
};
use openskp::{
    compute_face_uv, face_uv_basis, instance_matrix_to_4x4, parse_skp, zip, Definition, Face,
    FaceOptions, Instance, ParseOptions, SkpModel,
};

fn parse(data: &[u8]) -> SkpModel {
    parse_skp(data, &ParseOptions::default()).unwrap()
}

fn definitions(m: &SkpModel) -> impl Iterator<Item = &Definition> {
    std::iter::once(m.root()).chain(m.definitions.values())
}

fn close(a: &[f64], b: &[f64]) {
    assert_eq!(a.len(), b.len());
    for (x, y) in a.iter().zip(b) {
        assert!((x - y).abs() < 1e-12, "{a:?} != {b:?}");
    }
}

/// A 2021+ file with three square faces, one 10 inches wide every 20.
fn three_faces() -> Vec<u8> {
    let mut b = create_vff(VffCreateOptions::default()).unwrap();
    for x in [0.0, 20.0, 40.0] {
        b.add_face(
            &[
                [x, 0.0, 0.0],
                [x + 10.0, 0.0, 0.0],
                [x + 10.0, 10.0, 0.0],
                [x, 10.0, 0.0],
            ],
            &FaceOptions::default(),
        )
        .unwrap();
    }
    b.to_bytes().unwrap()
}

/// Rewrites `model.dat` record by record: `edit` gets each record's path of
/// tags and may change its payload, and is asked before its children are.
fn rewrite_model_dat(file: &[u8], edit: &mut dyn FnMut(&[String], &mut Vec<u8>)) -> Vec<u8> {
    const CONTAINERS: &[&str] = &[
        "F401", "F601", "8813", "8B13", "F901", "7017", "7117", "7C15", "AC0D", "D007",
    ];
    fn walk(
        buf: &[u8],
        path: &mut Vec<String>,
        edit: &mut dyn FnMut(&[String], &mut Vec<u8>),
    ) -> Vec<u8> {
        let mut out = Vec::new();
        let mut p = 0;
        while p + 6 <= buf.len() {
            let tag = format!("{:02X}{:02X}", buf[p], buf[p + 1]);
            let size = u32::from_le_bytes(buf[p + 2..p + 6].try_into().unwrap()) as usize;
            let mut payload = buf[p + 6..p + 6 + size].to_vec();
            path.push(tag.clone());
            if CONTAINERS.contains(&tag.as_str()) {
                payload = walk(&payload, path, edit);
            }
            edit(path, &mut payload);
            path.pop();
            out.extend(tlv(&tag, &payload));
            p += 6 + size;
        }
        out.extend_from_slice(&buf[p..]);
        out
    }
    let start = file.windows(4).position(|w| w == b"PK\x03\x04").unwrap();
    let archive = zip::ZipArchive::new(&file[start..]).unwrap();
    let entries: Vec<(String, Vec<u8>)> = (0..archive.len() as u32)
        .map(|i| {
            let name = archive.stat(i).unwrap().filename_str();
            let data = archive.extract(i).unwrap();
            let data = if name == "model.dat" {
                walk(&data, &mut Vec::new(), edit)
            } else {
                data
            };
            (name, data)
        })
        .collect();
    let entries: Vec<(&str, &[u8])> = entries
        .iter()
        .map(|(n, d)| (n.as_str(), d.as_slice()))
        .collect();
    let mut out = file[..start].to_vec();
    out.extend(zip::write_zip(&entries));
    out
}

#[test]
fn uv_basis_and_evaluation() {
    let x = [1.0, 0.0, 0.0];
    let y = [0.0, 1.0, 0.0];
    assert_eq!(face_uv_basis([0.0, 0.0, 1.0]), (x, y));
    assert_eq!(face_uv_basis([1e-5, 0.0, 1.0]), (x, y));
    assert_eq!(face_uv_basis([0.0, 0.0, -1.0]), ([-1.0, 0.0, 0.0], y));
    let (xr, yr) = face_uv_basis([1.0, 0.0, 0.0]);
    close(&xr, &y);
    close(&yr, &[0.0, 0.0, 1.0]);

    let (u, v) = compute_face_uv([12.0, 24.0, 36.0], x, y, None, 12.0, 24.0);
    close(&[u, v], &[1.0, 1.0]);
    // Texture space to face plane: twice the size, moved by (2, 4).
    let placed = [2.0, 0.0, 0.0, 0.0, 2.0, 0.0, 2.0, 4.0, 1.0];
    let (u, v) = compute_face_uv([10.0, 12.0, 0.0], x, y, Some(&placed), 4.0, 4.0);
    close(&[u, v], &[1.0, 1.0]);
}

#[test]
fn classic_faces_carry_their_projection_direction() {
    for name in [
        "legacy_attribute_dictionaries_2017.skp",
        "legacy_attribute_dictionaries_2018.skp",
    ] {
        let m = parse(&read_fixture(name));
        let projected: Vec<&Face> = definitions(&m)
            .flat_map(|d| d.faces.values())
            .filter(|f| f.uv_projection.is_some() || f.uv_projection_back.is_some())
            .collect();
        assert_eq!(projected.len(), 53, "{name}");
        for f in projected {
            assert!(f.uv_projection.is_none() || f.uv_projected);
            assert!(f.uv_projection_back.is_none() || f.uv_projected_back);
        }
    }
}

#[test]
fn vff_faces_carry_their_projection_direction() {
    let identity = f64s(&[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]);
    let side = |tag: &str, flags: u32, direction: [f64; 3]| {
        let fields = [
            tlv("1427", &flags.to_le_bytes()),
            tlv("1527", &identity),
            tlv("1627", &f64s(&direction)),
        ];
        tlv(tag, &tlv("1327", &fields.concat()))
    };
    let placement = |sides: &[u8]| tlv("DD05", &tlv("B136", &tlv("B236", &tlv("1027", sides))));
    let blocks = [
        placement(
            &[
                side("1127", 2, [0.0, 0.0, 1.0]),
                side("1227", 3, [0.6, 0.8, 0.0]),
            ]
            .concat(),
        ),
        // Not projected, whatever direction is stored.
        placement(&side("1127", 1, [1.0, 0.0, 0.0])),
        // Projected, with no usable direction.
        placement(&side("1127", 2, [0.0; 3])),
    ];
    let mut next = 0;
    let file = rewrite_model_dat(&three_faces(), &mut |path, payload| {
        if path.ends_with(&["AC0D".into(), "D007".into(), "DC05".into()]) {
            payload.extend_from_slice(&blocks[next]);
            next += 1;
        }
    });
    assert_eq!(next, 3);

    let m = parse(&file);
    let faces: Vec<&Face> = m.root().faces.values().collect();
    assert_eq!(faces.len(), 3);
    assert!(faces[0].uv_projected && faces[0].uv_projected_back);
    assert_eq!(faces[0].uv_projection, Some([0.0, 0.0, 1.0]));
    assert_eq!(faces[0].uv_projection_back, Some([0.6, 0.8, 0.0]));
    assert!(!faces[1].uv_projected);
    assert_eq!(faces[1].uv_projection, None);
    assert!(faces[1].uv_transform.is_some());
    assert!(faces[2].uv_projected);
    assert_eq!(faces[2].uv_projection, None);
}

#[test]
fn dimensions_carry_their_axis() {
    let axes = |name: &str| -> Vec<u32> {
        let m = parse(&read_fixture(name));
        assert_eq!(m.unresolved_dimension_count(), 0, "{name}");
        m.root().dimensions.iter().map(|d| d.axis).collect()
    };
    assert_eq!(axes("annotation_colors_2018.skp"), [1, 1]);
    assert_eq!(axes("annotation_colors_2027.skp"), [1, 1]);
    let mut all = axes("capilla_quiroz_v17.skp");
    all.sort_unstable();
    all.dedup();
    assert_eq!(all, [0, 1, 2]);
}

/// A linear dimension record; `None` end points name a vertex that is not in
/// the file.
fn dimension(a: Option<[f64; 3]>, b: Option<[f64; 3]>, axis: u32) -> Vec<u8> {
    let end = |point: Option<[f64; 3]>| {
        let fields = match point {
            Some(p) => [tlv("0952", &1u32.to_le_bytes()), tlv("0A52", &f64s(&p))].concat(),
            None => {
                let missing = tlv("FC53", &tlv("FD53", &999_999_999u32.to_le_bytes()));
                [tlv("0952", &2u32.to_le_bytes()), tlv("0B52", &missing)].concat()
            }
        };
        tlv("0852", &fields)
    };
    let fields = [
        tlv("CD5B", &end(a)),
        tlv("CE5B", &end(b)),
        tlv("CF5B", &f64s(&[0.0, 0.0, 1.0])),
        tlv("D05B", &f64s(&[1.0, 0.0, 0.0])),
        tlv("D15B", &axis.to_le_bytes()),
        tlv("D25B", &f64s(&[5.0])),
    ];
    tlv("CC5B", &fields.concat())
}

#[test]
fn dimensions_without_an_end_point_are_counted() {
    let mut done = false;
    let file = rewrite_model_dat(&three_faces(), &mut |path, payload| {
        if !done && path.ends_with(&["F601".into(), "8813".into()]) {
            done = true;
            payload.extend(dimension(Some([0.0; 3]), Some([10.0, 0.0, 0.0]), 2));
            payload.extend(dimension(Some([0.0; 3]), None, 1));
            payload.extend(dimension(None, None, 0));
        }
    });
    assert!(done);
    let m = parse(&file);
    assert_eq!(m.root().dimensions.len(), 1);
    assert_eq!(m.root().dimensions[0].axis, 2);
    assert_eq!(m.dimensions.len(), 1);
    assert_eq!(m.dimensions[0].axis, 2);
    assert_eq!(m.root().unresolved_dimension_count, 2);
    assert_eq!(m.unresolved_dimension_count(), 2);
}

#[test]
fn instance_matrices_become_column_major_4x4() {
    assert_eq!(instance_matrix_to_4x4(&[]), Some(IDENTITY_MATRIX));
    assert!(is_identity(&IDENTITY_MATRIX, 1e-9));
    // Rotated, scaled unevenly, mirrored and moved, with a scale term of 1/4.
    let m13 = [
        1.6, -1.8, 0.25, 1.2, 2.4, -0.5, 0.0, 0.0, -1.5, 10.0, -20.0, 30.0, 0.25,
    ];
    let a = instance_matrix_to_4x4(&m13).unwrap();
    let p = [1.0, 2.0, 3.0];
    let expected = [0, 1, 2].map(|r| {
        let row = &m13[r * 3..];
        0.25 * (row[0] * p[0] + row[1] * p[1] + row[2] * p[2] + m13[9 + r])
    });
    close(&transform_point(&a, p), &expected);
    close(&decompose_translation(&a), &[2.5, -5.0, 7.5]);
    assert!(!is_identity(&a, 1e-9));

    let b = instance_matrix_to_4x4(&[
        0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 2.0, 5.0, 7.0, -3.0, 2.0,
    ])
    .unwrap();
    close(
        &transform_point(&multiply_matrices(&a, &b), p),
        &transform_point(&a, transform_point(&b, p)),
    );

    // Without the scale term, and already 4x4.
    let unscaled = instance_matrix_to_4x4(&m13[..12]).unwrap();
    close(&decompose_translation(&unscaled), &[10.0, -20.0, 30.0]);
    assert_eq!(instance_matrix_to_4x4(&a), Some(a));
    assert_eq!(instance_matrix_to_4x4(&[1.0; 9]), None);
    assert_eq!(instance_matrix_to_4x4(&[1.0; 14]), None);

    let placed = Instance {
        matrix: m13.to_vec(),
        ..Default::default()
    };
    assert_eq!(placed.matrix4x4(), Some(a));
}
