//! The UVs of a projected texture run in the plane it is projected from, not in the face's own
//! plane (#954). Mirrors Python's `test_projected_textures.py`.

use std::collections::{BTreeMap, BTreeSet};

use super::common::{f64s, read_fixture};
use crate::create::{create, FaceOptions, Point3, TextureMaterialOptions, UvPoint};
use crate::create_vff::archive::{build_skp, read_zip, ZIP_LOCAL};
use crate::create_vff::{create_vff, VffCreateOptions, VffTextureOptions};
use crate::{build_instanced_scene, build_scene, parse_skp, ParseOptions};

/// A roof of two slopes that share the ridge y = 5, z = 5.
const ROOF: [[Point3; 4]; 2] = [
    [
        [0.0, 0.0, 0.0],
        [10.0, 0.0, 0.0],
        [10.0, 5.0, 5.0],
        [0.0, 5.0, 5.0],
    ],
    [
        [0.0, 5.0, 5.0],
        [10.0, 5.0, 5.0],
        [10.0, 10.0, 0.0],
        [0.0, 10.0, 0.0],
    ],
];

#[derive(Clone, Copy, Debug, PartialEq)]
enum Format {
    Classic,
    Vff,
}

/// Turns the front texture stored with `matrix` into one projected along `direction`. The writers
/// cannot make one, so the record is patched.
fn project_front(data: &mut [u8], matrix: &[f64; 9], direction: Point3, format: Format) {
    let needle = f64s(matrix);
    let at = data.windows(72).position(|w| w == needle).expect("matrix");
    data[at..at + 72].copy_from_slice(&f64s(&[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]));
    if format == Format::Vff {
        // 1427 flags, 1527 matrix, 1627 vector
        assert_eq!(data[at - 16..at - 14], [0x14, 0x27]);
        assert_eq!(data[at + 72..at + 74], [0x16, 0x27]);
        data[at - 10] |= 2;
        data[at + 78..at + 102].copy_from_slice(&f64s(&direction));
    } else {
        // CFaceTextureCoords: 24 floats, front pins, back pins, both flags
        data[at + 72..at + 96].copy_from_slice(&f64s(&direction));
        let mut pos = at + 192;
        for _ in 0..2 {
            let pins = u32::from_le_bytes(data[pos..pos + 4].try_into().unwrap());
            pos += 4 + 32 * pins as usize;
        }
        data[pos] |= 2;
    }
}

fn roof(format: Format, direction: Point3, back: bool) -> Vec<u8> {
    let image = read_fixture("vff/source.png");
    let faces = |material: i32| {
        ROOF.map(|quad| {
            let pins: Vec<UvPoint> = vec![
                (quad[0], [0.0, 0.0]),
                (quad[1], [1.0, 0.0]),
                (quad[3], [0.0, 1.0]),
            ];
            let options = FaceOptions {
                material: Some(material),
                front_uv: Some(pins.clone()),
                back_material: back.then_some(material),
                back_uv: back.then_some(pins),
                ..Default::default()
            };
            (quad, options)
        })
    };
    let mut data = match format {
        Format::Classic => {
            let mut b = create();
            let texture = TextureMaterialOptions {
                applied_width: Some(10.0),
                applied_height: Some(10.0),
                ..Default::default()
            };
            let m = b
                .add_texture_material_bytes("Map", &image, &texture)
                .unwrap();
            for (quad, options) in faces(m) {
                b.add_face(&quad, &options).unwrap();
            }
            b.to_bytes().unwrap()
        }
        Format::Vff => {
            let mut b = create_vff(VffCreateOptions::default()).unwrap();
            let texture = VffTextureOptions {
                applied_width: Some(10.0),
                applied_height: Some(10.0),
                ..Default::default()
            };
            let m = b
                .add_texture_material_bytes("Map", &image, &texture)
                .unwrap();
            for (quad, options) in faces(m) {
                b.add_face(&quad, &options).unwrap();
            }
            b.to_bytes().unwrap()
        }
    };
    let model = parse_skp(&data, &ParseOptions::default()).unwrap();
    assert_eq!(model.root().faces.len(), 2);
    for face in model.root().faces.values() {
        let matrix = face.uv_transform.unwrap();
        if format == Format::Vff {
            let start = data.windows(4).position(|w| w == ZIP_LOCAL).unwrap();
            let mut entries = read_zip(&data, start).unwrap();
            project_front(
                &mut entries.last_mut().unwrap().data,
                &matrix,
                direction,
                format,
            );
            data = build_skp(&data[..start], &entries).unwrap();
        } else {
            project_front(&mut data, &matrix, direction, format);
        }
    }
    data
}

/// UVs in thousandths of a tile.
type Uvs = BTreeSet<(i32, i32)>;

fn rounded(uv: &[f32]) -> (i32, i32) {
    let r = |v: f32| (v * 1000.0).round() as i32;
    (r(uv[0]), r(uv[1]))
}

/// (x, y) in inches -> the UVs emitted there on the front or back sides.
fn uvs(data: &[u8], back: bool) -> BTreeMap<(i32, i32), Uvs> {
    let mut out: BTreeMap<_, Uvs> = BTreeMap::new();
    for prim in build_scene(data, &ParseOptions::default())
        .unwrap()
        .glb_primitives
    {
        for (t, triangle) in prim.indices.chunks(3).enumerate() {
            if prim.back_triangles.contains(&(t as u32)) != back {
                continue;
            }
            for &i in triangle {
                let i = i as usize;
                // Positions are Y-up metres: (x, z, -y) of SketchUp's axes.
                let inches = |v: f32| (v / 0.0254).round() as i32;
                let at = (
                    inches(prim.positions[3 * i]),
                    inches(-prim.positions[3 * i + 2]),
                );
                out.entry(at)
                    .or_default()
                    .insert(rounded(&prim.uvs[2 * i..]));
            }
        }
    }
    out
}

/// The texture as seen from above: 10 inches a tile, straight across the ridge.
fn from_above() -> BTreeMap<(i32, i32), Uvs> {
    [0, 10]
        .into_iter()
        .flat_map(|x| [0, 5, 10].map(|y| ((x, y), Uvs::from([(x * 100, y * 100)]))))
        .collect()
}

#[test]
fn projected_texture_runs_on_across_the_ridge() {
    for format in [Format::Classic, Format::Vff] {
        for z in [1.0, 2.0] {
            let data = roof(format, [0.0, 0.0, z], false);
            assert_eq!(uvs(&data, false), from_above(), "{format:?}, length {z}");
        }
    }
}

#[test]
fn instanced_scene_has_the_same_uvs() {
    for format in [Format::Classic, Format::Vff] {
        let data = roof(format, [0.0, 0.0, 1.0], false);
        let scene = build_instanced_scene(&data, &ParseOptions::default()).unwrap();
        let seen: Uvs = scene
            .mesh_resources
            .iter()
            .flat_map(|r| &r.primitives)
            .filter(|p| p.back_triangles.is_empty())
            .flat_map(|p| p.uvs.chunks(2).map(rounded))
            .collect();
        let expected: Uvs = from_above().into_values().flatten().collect();
        assert_eq!(seen, expected, "{format:?}");
    }
}

#[test]
fn back_that_is_not_projected_keeps_the_face_plane() {
    for format in [Format::Classic, Format::Vff] {
        let data = roof(format, [0.0, 0.0, 1.0], true);
        assert_eq!(uvs(&data, false), from_above(), "{format:?}");
        let back = uvs(&data, true);
        // Each slope is pinned from its lower-left to its upper-right corner.
        assert_eq!(back[&(0, 0)], Uvs::from([(0, 0)]), "{format:?}");
        assert_eq!(
            back[&(10, 5)],
            Uvs::from([(1000, 0), (1000, 1000)]),
            "{format:?}"
        );
    }
}
