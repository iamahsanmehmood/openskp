//! Per-face texture placement for the VFF writer.
//!
//! SketchUp stores a positioned texture as a projective 3x3 matrix in the
//! face's attribute block (`0x05dd > 0x36b1 > 0x36b2 > 0x2710 > 0x2711`
//! front / `0x2712` back -> `0x2713 > 0x2715`). This module turns the
//! caller-facing "pin" form (three model points and the tile-space UV each
//! one lands on) into the matrix SketchUp 2025 writes, and wraps it in the
//! record tree.

use super::tlv::{f64s, u32_bytes, Record};

pub const IDENTITY_MATRIX: [f64; 9] = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];

pub const T_UV_COORDS: u16 = 0x2710;
pub const T_UV_EMPTY: u16 = 0x36B0;
pub const T_UV_FRONT: u16 = 0x2711;
pub const T_UV_BACK: u16 = 0x2712;
pub const T_UV_SIDE: u16 = 0x2713;
pub const T_UV_FLAGS: u16 = 0x2714;
pub const T_UV_MATRIX: u16 = 0x2715;
pub const T_UV_OFFSET: u16 = 0x2716;
pub const T_UV_PINS: u16 = 0x2717;

/// The (xr, yr) plane basis SketchUp projects textures with.
pub fn face_uv_basis(normal: [f64; 3]) -> ([f64; 3], [f64; 3]) {
    let [nx, ny, nz] = normal;
    let (cx, cy) = (-ny, nx);
    let length = (cx * cx + cy * cy).sqrt();
    if length < 1e-3 {
        let xr = [if nz >= 0.0 { 1.0 } else { -1.0 }, 0.0, 0.0];
        let yr = [0.0, 1.0, 0.0];
        (xr, yr)
    } else {
        let xr = [cx / length, cy / length, 0.0];
        let yr = [
            ny * xr[2] - nz * xr[1],
            nz * xr[0] - nx * xr[2],
            nx * xr[1] - ny * xr[0],
        ];
        (xr, yr)
    }
}

/// Inverse of a row-major 3x3; fails on a singular matrix.
pub fn invert3(matrix: &[f64; 9]) -> Result<[f64; 9], String> {
    let [a, b, c, d, e, f, g, h, i] = *matrix;
    let det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    if det.abs() < 1e-15 {
        return Err("texture placement is degenerate (singular matrix)".to_owned());
    }
    Ok([
        (e * i - f * h) / det,
        (c * h - b * i) / det,
        (b * f - c * e) / det,
        (f * g - d * i) / det,
        (a * i - c * g) / det,
        (c * d - a * f) / det,
        (d * h - e * g) / det,
        (b * g - a * h) / det,
        (a * e - b * d) / det,
    ])
}

fn solve_affine(points: &[(f64, f64)], values: &[f64; 3]) -> Result<(f64, f64, f64), String> {
    if points.len() != 3 {
        return Err("texture positioning needs exactly 3 (point, uv) pairs".to_owned());
    }
    let [(x0, y0), (x1, y1), (x2, y2)] = [points[0], points[1], points[2]];
    let det = x0 * (y1 - y2) - y0 * (x1 - x2) + (x1 * y2 - x2 * y1);
    if det.abs() < 1e-15 {
        return Err("texture pins must not be collinear".to_owned());
    }
    let [v0, v1, v2] = *values;
    let a = (v0 * (y1 - y2) - y0 * (v1 - v2) + (v1 * y2 - v2 * y1)) / det;
    let b = (x0 * (v1 - v2) - v0 * (x1 - x2) + (x1 * v2 - x2 * v1)) / det;
    let c = (x0 * (y1 * v2 - y2 * v1) - y0 * (x1 * v2 - x2 * v1) + v0 * (x1 * y2 - x2 * y1)) / det;
    Ok((a, b, c))
}

/// The stored 9-double matrix for three model-point/UV pins (UV in tiles).
pub fn uv_matrix_from_pins(
    pins: &[([f64; 3], [f64; 2])],
    normal: [f64; 3],
    tile_width: f64,
    tile_height: f64,
) -> Result<[f64; 9], String> {
    if !tile_width.is_finite() || !tile_height.is_finite() {
        return Err("a textured material needs a finite applied size".to_owned());
    }
    if tile_width.abs() < 1e-12 || tile_height.abs() < 1e-12 {
        return Err("a textured material needs a non-zero applied size".to_owned());
    }
    if pins.len() != 3 {
        return Err("texture positioning needs exactly 3 (point, uv) pairs".to_owned());
    }
    for (point, uv) in pins {
        if !point.iter().all(|value| value.is_finite()) || !uv.iter().all(|value| value.is_finite())
        {
            return Err("texture pins must contain only finite numbers".to_owned());
        }
    }
    if !normal.iter().all(|value| value.is_finite()) {
        return Err("face normal must contain only finite numbers".to_owned());
    }
    let (xr, yr) = face_uv_basis(normal);
    let plane_points: Vec<(f64, f64)> = pins
        .iter()
        .map(|(point, _)| {
            let x = point[0] * xr[0] + point[1] * xr[1] + point[2] * xr[2];
            let y = point[0] * yr[0] + point[1] * yr[1] + point[2] * yr[2];
            (x, y)
        })
        .collect();
    let qx = [
        pins[0].1[0] * tile_width,
        pins[1].1[0] * tile_width,
        pins[2].1[0] * tile_width,
    ];
    let qy = [
        pins[0].1[1] * tile_height,
        pins[1].1[1] * tile_height,
        pins[2].1[1] * tile_height,
    ];
    let (a, b, e) = solve_affine(&plane_points, &qx)?;
    let (c, d, f) = solve_affine(&plane_points, &qy)?;
    let inverse = [a, c, 0.0, b, d, 0.0, e, f, 1.0];
    invert3(&inverse)
}

fn side(matrix: &[f64; 9], positioned: bool) -> Record {
    Record::container(
        T_UV_SIDE,
        vec![
            Record::leaf(T_UV_FLAGS, u32_bytes(u32::from(positioned))),
            Record::leaf(T_UV_MATRIX, f64s(matrix)),
            Record::leaf(T_UV_OFFSET, f64s(&[0.0, 0.0, 0.0])),
            Record::leaf(T_UV_PINS, Vec::new()),
        ],
    )
}

/// The `0x2710` coordinates record holding a face's texture placement.
pub fn uv_attribute(front: Option<&[f64; 9]>, back: Option<&[f64; 9]>) -> Record {
    Record::container(
        T_UV_COORDS,
        vec![
            Record::leaf(T_UV_EMPTY, Vec::new()),
            Record::container(
                T_UV_FRONT,
                vec![side(front.unwrap_or(&IDENTITY_MATRIX), front.is_some())],
            ),
            Record::container(
                T_UV_BACK,
                vec![side(back.unwrap_or(&IDENTITY_MATRIX), back.is_some())],
            ),
        ],
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identity_round_trip() {
        let matrix = uv_matrix_from_pins(
            &[
                ([0.0, 0.0, 0.0], [0.0, 0.0]),
                ([10.0, 0.0, 0.0], [1.0, 0.0]),
                ([0.0, 10.0, 0.0], [0.0, 1.0]),
            ],
            [0.0, 0.0, 1.0],
            10.0,
            10.0,
        );
        let Ok(matrix) = matrix else {
            panic!("identity pins should produce a matrix");
        };
        for (a, b) in matrix.iter().zip(IDENTITY_MATRIX.iter()) {
            assert!((a - b).abs() < 1e-12);
        }
    }

    #[test]
    fn degenerate_pins_fail() {
        let result = uv_matrix_from_pins(
            &[
                ([0.0, 0.0, 0.0], [0.0, 0.0]),
                ([0.0, 0.0, 0.0], [1.0, 0.0]),
                ([0.0, 0.0, 0.0], [0.0, 1.0]),
            ],
            [0.0, 0.0, 1.0],
            10.0,
            10.0,
        );
        assert!(result.is_err());
    }
}
