//! Texture-projection and matrix helpers for code that builds its own geometry
//! from a parsed model (Python's `openskp.transforms`).
//!
//! The 4x4 matrices here are column-major (element `(row, col)` is at index
//! `col * 4 + row`), unlike the 13-value [`Instance::matrix`](crate::Instance::matrix);
//! [`instance_matrix_to_4x4`] converts.

use crate::face_groups;
use crate::model::Vec3;

pub use crate::face_groups::UV_VERTICAL_TOLERANCE;

/// Metres in one of SketchUp's inches.
pub const INCHES_TO_METRES: f64 = 0.0254;

/// The 4x4 identity.
pub const IDENTITY_MATRIX: [f64; 16] = [
    1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0,
];

/// The plane basis `(xr, yr)` SketchUp projects a face's texture with, from
/// the face's unit normal. For a projected texture, pass
/// [`Face::uv_projection`](crate::Face::uv_projection), normalized, instead.
///
/// `xr` is `normalize(Z x n)` and `yr` is `n x xr`. A face whose tilt sine is
/// below [`UV_VERTICAL_TOLERANCE`] counts as horizontal: it uses the world
/// `(X, Y)` axes when it looks up and `(-X, Y)` when it looks down.
pub fn face_uv_basis(normal: Vec3) -> (Vec3, Vec3) {
    face_groups::face_uv_basis(&normal)
}

/// The UV of point `p` (inches, in the face's own space) on a face with the
/// plane basis of [`face_uv_basis`].
///
/// `uv_transform` is [`Face::uv_transform`](crate::Face::uv_transform) or its
/// back counterpart, `None` for the default projection. `tile_w` and `tile_h`
/// are the texture's size in inches ([`Texture::width`](crate::Texture::width)
/// and `height`).
pub fn compute_face_uv(
    p: Vec3,
    xr: Vec3,
    yr: Vec3,
    uv_transform: Option<&[f64; 9]>,
    tile_w: f64,
    tile_h: f64,
) -> (f64, f64) {
    let inv = uv_transform.map(face_groups::invert_3x3);
    face_groups::compute_face_uv(&p, &xr, &yr, inv.as_ref(), tile_w, tile_h)
}

/// An [`Instance::matrix`](crate::Instance::matrix) as a column-major 4x4
/// matrix, in inches, with the scale term folded in.
///
/// Accepts 13 values, 12 (no scale term), none at all (the identity) or a
/// 4x4 matrix, which is returned as it is. `None` for any other length.
pub fn instance_matrix_to_4x4(matrix: &[f64]) -> Option<[f64; 16]> {
    let (m, s) = match matrix.len() {
        0 => return Some(IDENTITY_MATRIX),
        16 => return matrix.try_into().ok(),
        12 => (matrix, 1.0),
        13 => (matrix, matrix[12]),
        _ => return None,
    };
    let mut out = IDENTITY_MATRIX;
    for row in 0..3 {
        for col in 0..3 {
            out[col * 4 + row] = m[row * 3 + col] * s;
        }
        out[12 + row] = m[9 + row] * s;
    }
    Some(out)
}

/// `a x b` of two column-major 4x4 matrices (apply `b`, then `a`).
pub fn multiply_matrices(a: &[f64; 16], b: &[f64; 16]) -> [f64; 16] {
    let mut out = [0.0; 16];
    for row in 0..4 {
        for col in 0..4 {
            out[col * 4 + row] = (0..4).map(|k| a[k * 4 + row] * b[col * 4 + k]).sum();
        }
    }
    out
}

/// Applies a column-major affine 4x4 matrix to a point.
pub fn transform_point(m: &[f64; 16], p: Vec3) -> Vec3 {
    [0, 1, 2].map(|r| m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r])
}

/// The translation of a column-major 4x4 matrix.
pub fn decompose_translation(m: &[f64; 16]) -> Vec3 {
    [m[12], m[13], m[14]]
}

/// Whether every element is within `tolerance` of the identity's.
pub fn is_identity(m: &[f64; 16], tolerance: f64) -> bool {
    m.iter()
        .zip(&IDENTITY_MATRIX)
        .all(|(a, b)| (a - b).abs() <= tolerance)
}

/// SketchUp's Z-up point in a Y-up system: `(x, z, -y)`.
pub fn z_up_to_y_up(p: Vec3) -> Vec3 {
    [p[0], p[2], -p[1]]
}

/// A point in inches, in metres.
pub fn inches_to_metres(p: Vec3) -> Vec3 {
    p.map(|c| c * INCHES_TO_METRES)
}
