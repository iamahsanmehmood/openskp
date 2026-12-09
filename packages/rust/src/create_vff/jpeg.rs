//! PNG and 8-bit JPEG average RGB decoding for VFF textured materials.
//!
//! Mirrors `openskp.create_vff._average_color` (Pillow): PNGs go through
//! [`crate::glb_textures::decode_png_rgba`], with Pillow's 16-bit greyscale
//! high-byte rule handled up front. Baseline (`SOF0`), extended (`SOF1`), and
//! progressive (`SOF2`) JPEGs use libjpeg's integer ISLOW 2D IDCT, triangle
//! chroma upsampling, and fixed-point YCbCr-to-RGB conversion so the average
//! matches SketchUp and the other OpenSKP writers.

use crate::glb_textures::{decode_png_rgba, MAX_DECODE_TEXTURE_PIXELS};
use crate::inflate::zlib_decompress_capped;

const PNG_SIG: &[u8; 8] = b"\x89PNG\r\n\x1a\n";

/// Average RGB `(r, g, b)` of a PNG or JPEG image, `[128, 128, 128]` when the
/// stream is corrupt or unsupported.
pub(crate) fn average_texture_rgb(image: &[u8]) -> [u8; 3] {
    if image.starts_with(PNG_SIG) {
        if let Some(grey16) = png_grey16_average(image) {
            return grey16;
        }
        if let Ok(decoded) = decode_png_rgba(image) {
            let count = decoded.width as usize * decoded.height as usize;
            if count > 0 && decoded.rgba.len() >= count * 4 {
                let mut red = 0u64;
                let mut green = 0u64;
                let mut blue = 0u64;
                for index in 0..count {
                    let pixel = &decoded.rgba[index * 4..index * 4 + 4];
                    red += u64::from(pixel[0]);
                    green += u64::from(pixel[1]);
                    blue += u64::from(pixel[2]);
                }
                return [
                    (red / count as u64) as u8,
                    (green / count as u64) as u8,
                    (blue / count as u64) as u8,
                ];
            }
        }
        return [128, 128, 128];
    }
    jpeg_average_rgb(image).unwrap_or([128, 128, 128])
}

fn read_u32_be(data: &[u8], offset: usize) -> Option<u32> {
    let bytes = data.get(offset..offset + 4)?;
    Some(u32::from_be_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
}

fn paeth(a: u8, b: u8, c: u8) -> u8 {
    let p = i32::from(a) + i32::from(b) - i32::from(c);
    let pa = (p - i32::from(a)).abs();
    let pb = (p - i32::from(b)).abs();
    let pc = (p - i32::from(c)).abs();
    if pa <= pb && pa <= pc {
        a
    } else if pb <= pc {
        b
    } else {
        c
    }
}

/// Pillow's `I;16`/`I` greyscale rule: the average is the mean of `value >> 8`
/// (clamped to `0..=255`), not a rescale of the full 16-bit value.
fn png_grey16_average(data: &[u8]) -> Option<[u8; 3]> {
    if data.len() < 33 {
        return None;
    }
    if read_u32_be(data, 8)? != 13 || read_u32_be(data, 12)? != 0x4948_4452 {
        return None;
    }
    let width = read_u32_be(data, 16)? as usize;
    let height = read_u32_be(data, 20)? as usize;
    let bit_depth = data[24];
    let color_type = data[25];
    let compression = data[26];
    let filter = data[27];
    let interlace = data[28];
    if color_type != 0 || bit_depth != 16 || compression != 0 || filter != 0 || interlace != 0 {
        return None;
    }
    if width == 0 || height == 0 {
        return Some([128, 128, 128]);
    }
    if width as u64 * height as u64 > MAX_DECODE_TEXTURE_PIXELS {
        return Some([128, 128, 128]);
    }

    let mut idat = Vec::new();
    let mut pos = 8usize;
    while pos + 8 <= data.len() {
        let len = read_u32_be(data, pos)? as usize;
        let kind = read_u32_be(data, pos + 4)?;
        if len > data.len() - pos - 12 {
            return None;
        }
        let body = &data[pos + 8..pos + 8 + len];
        if kind == 0x4944_4154 {
            idat.extend_from_slice(body);
        } else if kind == 0x4945_4e44 {
            break;
        }
        pos += 12 + len;
    }
    if idat.is_empty() {
        return None;
    }

    let row_bytes = width.checked_mul(2)?;
    let expected = height.checked_mul(row_bytes + 1)?;
    let inflated = zlib_decompress_capped(&idat, expected).ok()?;
    if inflated.len() < expected {
        return None;
    }

    let mut prev_row = vec![0u8; row_bytes];
    let mut curr_row = vec![0u8; row_bytes];
    let mut cursor = 0usize;
    let mut sum_g = 0u64;
    for _ in 0..height {
        let filter = *inflated.get(cursor)?;
        cursor += 1;
        let src = inflated.get(cursor..cursor + row_bytes)?;
        cursor += row_bytes;
        for i in 0..row_bytes {
            let left = if i >= 2 { curr_row[i - 2] } else { 0 };
            let up = prev_row[i];
            let up_left = if i >= 2 { prev_row[i - 2] } else { 0 };
            curr_row[i] = match filter {
                0 => src[i],
                1 => src[i].wrapping_add(left),
                2 => src[i].wrapping_add(up),
                3 => src[i].wrapping_add(((u16::from(left) + u16::from(up)) >> 1) as u8),
                4 => src[i].wrapping_add(paeth(left, up, up_left)),
                _ => return None,
            };
        }
        for x in 0..width {
            // High byte = value >> 8.
            sum_g += u64::from(curr_row[x * 2]);
        }
        std::mem::swap(&mut prev_row, &mut curr_row);
    }
    let average = (sum_g / (width as u64 * height as u64)) as u8;
    Some([average, average, average])
}

const ZIGZAG: [usize; 64] = [
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20,
    13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59,
    52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
];

struct HuffTable {
    max_code: [i32; 18],
    val_offset: [i32; 18],
    vals: Vec<u8>,
}

fn build_huff_table(counts: &[u8], vals: &[u8]) -> HuffTable {
    let mut max_code = [-1i32; 18];
    let mut val_offset = [0i32; 18];
    let mut code = 0i32;
    let mut val_idx = 0i32;
    for len in 1..=16usize {
        let count = i32::from(counts[len - 1]);
        if count > 0 {
            val_offset[len] = val_idx - code;
            val_idx += count;
            code += count;
            max_code[len] = code - 1;
        }
        code <<= 1;
    }
    HuffTable {
        max_code,
        val_offset,
        vals: vals.to_vec(),
    }
}

struct Component {
    id: u8,
    h: usize,
    v: usize,
    q_id: usize,
    blocks_x: usize,
    blocks_y: usize,
    coeffs: Vec<i32>,
    pixels: Vec<u8>,
    dc_pred: i32,
}

fn clamp_u8(value: i32) -> u8 {
    value.clamp(0, 255) as u8
}

fn clamp_coord(value: i32, max: i32) -> i32 {
    value.clamp(0, max)
}

/// libjpeg `jpeg_idct_islow` exact 13-bit fixed-point 8x8 IDCT.
fn idct_islow(
    coeffs: &[i32],
    base: usize,
    qt: &[i32; 64],
    out: &mut [u8],
    stride: usize,
    offset: usize,
) {
    let mut ws = [0i32; 64];
    for col in 0..8usize {
        let c0 = coeffs[base + col].wrapping_mul(qt[col]);
        let c1 = coeffs[base + 8 + col].wrapping_mul(qt[8 + col]);
        let c2 = coeffs[base + 16 + col].wrapping_mul(qt[16 + col]);
        let c3 = coeffs[base + 24 + col].wrapping_mul(qt[24 + col]);
        let c4 = coeffs[base + 32 + col].wrapping_mul(qt[32 + col]);
        let c5 = coeffs[base + 40 + col].wrapping_mul(qt[40 + col]);
        let c6 = coeffs[base + 48 + col].wrapping_mul(qt[48 + col]);
        let c7 = coeffs[base + 56 + col].wrapping_mul(qt[56 + col]);

        if (c1 | c2 | c3 | c4 | c5 | c6 | c7) == 0 {
            let dc = c0.wrapping_shl(2);
            for row in 0..8 {
                ws[row * 8 + col] = dc;
            }
            continue;
        }

        let mut z1 = c2.wrapping_add(c6).wrapping_mul(4433);
        let mut tmp2 = z1.wrapping_add(c6.wrapping_mul(-15137));
        let mut tmp3 = z1.wrapping_add(c2.wrapping_mul(6270));
        let mut tmp0 = c0.wrapping_add(c4).wrapping_shl(13);
        let mut tmp1 = c0.wrapping_sub(c4).wrapping_shl(13);

        let tmp10 = tmp0.wrapping_add(tmp3);
        let tmp13 = tmp0.wrapping_sub(tmp3);
        let tmp11 = tmp1.wrapping_add(tmp2);
        let tmp12 = tmp1.wrapping_sub(tmp2);

        tmp0 = c7;
        tmp1 = c5;
        tmp2 = c3;
        tmp3 = c1;

        z1 = tmp0.wrapping_add(tmp3);
        let mut z2 = tmp1.wrapping_add(tmp2);
        let mut z3 = tmp0.wrapping_add(tmp2);
        let mut z4 = tmp1.wrapping_add(tmp3);
        let z5 = z3.wrapping_add(z4).wrapping_mul(9633);

        tmp0 = tmp0.wrapping_mul(2446);
        tmp1 = tmp1.wrapping_mul(16819);
        tmp2 = tmp2.wrapping_mul(25172);
        tmp3 = tmp3.wrapping_mul(12299);
        z1 = z1.wrapping_mul(-7373);
        z2 = z2.wrapping_mul(-20995);
        z3 = z3.wrapping_mul(-16069).wrapping_add(z5);
        z4 = z4.wrapping_mul(-3196).wrapping_add(z5);

        tmp0 = tmp0.wrapping_add(z1).wrapping_add(z3);
        tmp1 = tmp1.wrapping_add(z2).wrapping_add(z4);
        tmp2 = tmp2.wrapping_add(z2).wrapping_add(z3);
        tmp3 = tmp3.wrapping_add(z1).wrapping_add(z4);

        ws[col] = tmp10.wrapping_add(tmp3).wrapping_add(1024) >> 11;
        ws[56 + col] = tmp10.wrapping_sub(tmp3).wrapping_add(1024) >> 11;
        ws[8 + col] = tmp11.wrapping_add(tmp2).wrapping_add(1024) >> 11;
        ws[48 + col] = tmp11.wrapping_sub(tmp2).wrapping_add(1024) >> 11;
        ws[16 + col] = tmp12.wrapping_add(tmp1).wrapping_add(1024) >> 11;
        ws[40 + col] = tmp12.wrapping_sub(tmp1).wrapping_add(1024) >> 11;
        ws[24 + col] = tmp13.wrapping_add(tmp0).wrapping_add(1024) >> 11;
        ws[32 + col] = tmp13.wrapping_sub(tmp0).wrapping_add(1024) >> 11;
    }

    for row in 0..8usize {
        let r = row * 8;
        let w0 = ws[r];
        let w1 = ws[r + 1];
        let w2 = ws[r + 2];
        let w3 = ws[r + 3];
        let w4 = ws[r + 4];
        let w5 = ws[r + 5];
        let w6 = ws[r + 6];
        let w7 = ws[r + 7];
        let dst = offset + row * stride;

        if (w1 | w2 | w3 | w4 | w5 | w6 | w7) == 0 {
            let dc = clamp_u8((w0.wrapping_add(16) >> 5) + 128);
            for k in 0..8 {
                out[dst + k] = dc;
            }
            continue;
        }

        let mut z1 = w2.wrapping_add(w6).wrapping_mul(4433);
        let tmp2 = z1.wrapping_add(w6.wrapping_mul(-15137));
        let tmp3 = z1.wrapping_add(w2.wrapping_mul(6270));
        let tmp0 = w0.wrapping_add(w4).wrapping_shl(13);
        let tmp1 = w0.wrapping_sub(w4).wrapping_shl(13);

        let tmp10 = tmp0.wrapping_add(tmp3);
        let tmp13 = tmp0.wrapping_sub(tmp3);
        let tmp11 = tmp1.wrapping_add(tmp2);
        let tmp12 = tmp1.wrapping_sub(tmp2);

        let mut z3 = w7.wrapping_add(w3);
        let mut z4 = w5.wrapping_add(w1);
        let z5 = z3.wrapping_add(z4).wrapping_mul(9633);
        z1 = w7.wrapping_add(w1).wrapping_mul(-7373);
        let z2 = w5.wrapping_add(w3).wrapping_mul(-20995);
        z3 = z3.wrapping_mul(-16069).wrapping_add(z5);
        z4 = z4.wrapping_mul(-3196).wrapping_add(z5);

        let tmp0 = w7.wrapping_mul(2446).wrapping_add(z1).wrapping_add(z3);
        let tmp1 = w5.wrapping_mul(16819).wrapping_add(z2).wrapping_add(z4);
        let tmp2 = w3.wrapping_mul(25172).wrapping_add(z2).wrapping_add(z3);
        let tmp3 = w1.wrapping_mul(12299).wrapping_add(z1).wrapping_add(z4);

        let vals = [
            tmp10.wrapping_add(tmp3),
            tmp11.wrapping_add(tmp2),
            tmp12.wrapping_add(tmp1),
            tmp13.wrapping_add(tmp0),
            tmp13.wrapping_sub(tmp0),
            tmp12.wrapping_sub(tmp1),
            tmp11.wrapping_sub(tmp2),
            tmp10.wrapping_sub(tmp3),
        ];
        for (k, value) in vals.iter().enumerate() {
            out[dst + k] = clamp_u8((value.wrapping_add(131072) >> 18) + 128);
        }
    }
}

fn sample_component(
    comp: &Component,
    x: usize,
    y: usize,
    max_h: usize,
    max_v: usize,
    width: usize,
    height: usize,
) -> u8 {
    let stride = comp.blocks_x * 8;
    let cw = (width * comp.h).div_ceil(max_h) as i32;
    let ch = (height * comp.v).div_ceil(max_v) as i32;
    if comp.h == max_h && comp.v == max_v {
        return comp.pixels[y * stride + x];
    }
    if comp.h * 2 == max_h && comp.v == max_v {
        let cx = (x >> 1) as i32;
        let near = comp.pixels[y * stride + clamp_coord(cx, cw - 1) as usize];
        let far_idx = if x & 1 == 0 { cx - 1 } else { cx + 1 };
        let far = comp.pixels[y * stride + clamp_coord(far_idx, cw - 1) as usize];
        return ((3 * i32::from(near) + i32::from(far) + 2) >> 2) as u8;
    }
    if comp.h * 2 == max_h && comp.v * 2 == max_v {
        let cx = (x >> 1) as i32;
        let cy = (y >> 1) as i32;
        let fx = clamp_coord(if x & 1 == 0 { cx - 1 } else { cx + 1 }, cw - 1) as usize;
        let fy = clamp_coord(if y & 1 == 0 { cy - 1 } else { cy + 1 }, ch - 1) as usize;
        let nx = clamp_coord(cx, cw - 1) as usize;
        let ny = clamp_coord(cy, ch - 1) as usize;
        let p00 = i32::from(comp.pixels[ny * stride + nx]);
        let p10 = i32::from(comp.pixels[ny * stride + fx]);
        let p01 = i32::from(comp.pixels[fy * stride + nx]);
        let p11 = i32::from(comp.pixels[fy * stride + fx]);
        let bias = if (x ^ y) & 1 == 0 { 8 } else { 7 };
        return ((9 * p00 + 3 * p10 + 3 * p01 + p11 + bias) >> 4) as u8;
    }
    let sx = clamp_coord(((x * comp.h) / max_h) as i32, cw - 1) as usize;
    let sy = clamp_coord(((y * comp.v) / max_v) as i32, ch - 1) as usize;
    comp.pixels[sy * stride + sx]
}

struct BitReader<'a> {
    data: &'a [u8],
    pos: usize,
    bit_buf: u8,
    bit_cnt: u32,
    hit_marker: bool,
}

impl BitReader<'_> {
    fn reset(&mut self) {
        self.bit_buf = 0;
        self.bit_cnt = 0;
        self.hit_marker = false;
    }

    fn next_bit(&mut self) -> u8 {
        if self.bit_cnt == 0 {
            if self.hit_marker || self.pos >= self.data.len() {
                return 0;
            }
            let byte = self.data[self.pos];
            self.pos += 1;
            if byte == 0xff {
                if self.pos >= self.data.len() {
                    self.hit_marker = true;
                    return 0;
                }
                let next = self.data[self.pos];
                if next == 0x00 {
                    self.pos += 1;
                } else {
                    self.hit_marker = true;
                    self.pos -= 1;
                    return 0;
                }
            }
            self.bit_buf = byte;
            self.bit_cnt = 8;
        }
        self.bit_cnt -= 1;
        (self.bit_buf >> self.bit_cnt) & 1
    }

    fn receive_bits(&mut self, count: u32) -> i32 {
        let mut value = 0i32;
        for _ in 0..count {
            value = (value << 1) | i32::from(self.next_bit());
        }
        value
    }

    fn receive_extend(&mut self, count: u32) -> i32 {
        if count == 0 {
            return 0;
        }
        let value = self.receive_bits(count);
        if value < 1 << (count - 1) {
            value + (-1 << count) + 1
        } else {
            value
        }
    }

    fn decode_huff(&mut self, table: &HuffTable) -> Option<u8> {
        let mut code = i32::from(self.next_bit());
        let mut len = 1usize;
        while len <= 16 && code > table.max_code[len] {
            code = (code << 1) | i32::from(self.next_bit());
            len += 1;
        }
        if len > 16 {
            return None;
        }
        let index = code + table.val_offset[len];
        if index < 0 {
            return None;
        }
        table.vals.get(index as usize).copied()
    }
}

struct ScanParams {
    progressive: bool,
    ss: usize,
    se: usize,
    ah: i32,
    al: i32,
}

fn decode_block(
    reader: &mut BitReader<'_>,
    comp: &mut Component,
    dc_table: Option<&HuffTable>,
    ac_table: Option<&HuffTable>,
    params: &ScanParams,
    block_idx: usize,
    eob_run: &mut u32,
) -> Option<()> {
    let ScanParams {
        progressive,
        ss,
        se,
        ah,
        al,
    } = *params;
    let base = block_idx * 64;
    let coeffs = &mut comp.coeffs;
    if !progressive {
        let t = reader.decode_huff(dc_table?)?;
        let diff = reader.receive_extend(u32::from(t));
        comp.dc_pred = comp.dc_pred.wrapping_add(diff);
        coeffs[base] = comp.dc_pred;
        let mut k = 1usize;
        while k < 64 {
            let rs = reader.decode_huff(ac_table?)?;
            let r = usize::from(rs >> 4);
            let s = u32::from(rs & 0x0f);
            if s == 0 {
                if r == 15 {
                    k += 16;
                    continue;
                }
                break;
            }
            k += r;
            if k >= 64 {
                break;
            }
            coeffs[base + ZIGZAG[k]] = reader.receive_extend(s);
            k += 1;
        }
    } else if ss == 0 {
        if ah == 0 {
            let t = reader.decode_huff(dc_table?)?;
            let diff = reader.receive_extend(u32::from(t));
            comp.dc_pred = comp.dc_pred.wrapping_add(diff);
            coeffs[base] = comp.dc_pred << al;
        } else if reader.next_bit() != 0 {
            coeffs[base] |= 1 << al;
        }
    } else if ah == 0 {
        if *eob_run > 0 {
            *eob_run -= 1;
            return Some(());
        }
        let mut k = ss;
        while k <= se {
            let rs = reader.decode_huff(ac_table?)?;
            let r = usize::from(rs >> 4);
            let s = u32::from(rs & 0x0f);
            if s == 0 {
                if r == 15 {
                    k += 16;
                    continue;
                }
                let extra = if r > 0 {
                    reader.receive_bits(r as u32)
                } else {
                    0
                };
                *eob_run = ((1i32 << r) + extra - 1) as u32;
                break;
            }
            k += r;
            if k > se {
                break;
            }
            coeffs[base + ZIGZAG[k]] = reader.receive_extend(s) << al;
            k += 1;
        }
    } else {
        let p1 = 1i32 << al;
        let m1 = -1i32 << al;
        let mut k = ss;
        if *eob_run == 0 {
            while k <= se {
                let rs = reader.decode_huff(ac_table?)?;
                let mut r = usize::from(rs >> 4);
                let s = rs & 0x0f;
                let mut new_coeff = 0i32;
                if s != 0 {
                    new_coeff = if reader.next_bit() != 0 { p1 } else { m1 };
                } else if r != 15 {
                    let extra = if r > 0 {
                        reader.receive_bits(r as u32)
                    } else {
                        0
                    };
                    *eob_run = ((1i32 << r) + extra) as u32;
                    break;
                }
                while k <= se {
                    let z_idx = base + ZIGZAG[k];
                    if coeffs[z_idx] != 0 {
                        if reader.next_bit() != 0 && (coeffs[z_idx] & p1) == 0 {
                            coeffs[z_idx] = coeffs[z_idx].wrapping_add(if coeffs[z_idx] >= 0 {
                                p1
                            } else {
                                m1
                            });
                        }
                    } else {
                        if r == 0 {
                            break;
                        }
                        r -= 1;
                    }
                    k += 1;
                }
                if new_coeff != 0 && k <= se {
                    coeffs[base + ZIGZAG[k]] = new_coeff;
                }
                k += 1;
            }
        }
        if *eob_run > 0 {
            while k <= se {
                let z_idx = base + ZIGZAG[k];
                if coeffs[z_idx] != 0 && reader.next_bit() != 0 && (coeffs[z_idx] & p1) == 0 {
                    coeffs[z_idx] =
                        coeffs[z_idx].wrapping_add(if coeffs[z_idx] >= 0 { p1 } else { m1 });
                }
                k += 1;
            }
            *eob_run -= 1;
        }
    }
    Some(())
}

fn jpeg_average_rgb(data: &[u8]) -> Option<[u8; 3]> {
    let n = data.len();
    if n < 4 || data[0] != 0xff || data[1] != 0xd8 {
        return None;
    }

    let mut q_tables: [Option<[i32; 64]>; 4] = [None, None, None, None];
    let mut dc_tables: [Option<HuffTable>; 4] = [None, None, None, None];
    let mut ac_tables: [Option<HuffTable>; 4] = [None, None, None, None];
    let mut width = 0usize;
    let mut height = 0usize;
    let mut progressive = false;
    let mut restart_interval = 0usize;
    let mut adobe_transform: Option<u8> = None;
    let mut has_jfif = false;
    let mut components: Vec<Component> = Vec::new();
    let mut max_h = 1usize;
    let mut max_v = 1usize;
    let mut mcus_x = 0usize;
    let mut mcus_y = 0usize;

    let mut pos = 2usize;
    while pos < n {
        if data[pos] != 0xff {
            pos += 1;
            continue;
        }
        while pos < n && data[pos] == 0xff {
            pos += 1;
        }
        if pos >= n {
            break;
        }
        let marker = data[pos];
        pos += 1;
        if marker == 0xd9 {
            break;
        }
        if marker == 0x00 || marker == 0x01 || (0xd0..=0xd8).contains(&marker) {
            continue;
        }
        if pos + 2 > n {
            return None;
        }
        let seg_len = (usize::from(data[pos]) << 8) | usize::from(data[pos + 1]);
        if seg_len < 2 || pos + seg_len > n {
            return None;
        }
        let seg_start = pos + 2;
        let seg_end = pos + seg_len;

        if marker == 0xe0 && seg_len >= 7 {
            if data[seg_start..seg_start + 5] == *b"JFIF\0" {
                has_jfif = true;
            }
        } else if marker == 0xee && seg_len >= 14 {
            if data[seg_start..seg_start + 5] == *b"Adobe" {
                adobe_transform = Some(data[seg_start + 11]);
            }
        } else if marker == 0xdb {
            let mut p = seg_start;
            while p < seg_end {
                let info = *data.get(p)?;
                p += 1;
                let precision = info >> 4;
                let id = usize::from(info & 0x0f);
                if id > 3 {
                    return None;
                }
                let mut table = [0i32; 64];
                if precision == 0 {
                    if p + 64 > seg_end {
                        return None;
                    }
                    for &zig in &ZIGZAG {
                        table[zig] = i32::from(data[p]);
                        p += 1;
                    }
                } else if precision == 1 {
                    if p + 128 > seg_end {
                        return None;
                    }
                    for &zig in &ZIGZAG {
                        table[zig] = (i32::from(data[p]) << 8) | i32::from(data[p + 1]);
                        p += 2;
                    }
                } else {
                    return None;
                }
                q_tables[id] = Some(table);
            }
        } else if marker == 0xc4 {
            let mut p = seg_start;
            while p < seg_end {
                if p + 17 > seg_end {
                    return None;
                }
                let info = data[p];
                p += 1;
                let class = info >> 4;
                let id = usize::from(info & 0x0f);
                if (class != 0 && class != 1) || id > 3 {
                    return None;
                }
                let counts = data.get(p..p + 16)?;
                p += 16;
                let total: usize = counts.iter().map(|&count| usize::from(count)).sum();
                if p + total > seg_end {
                    return None;
                }
                let vals = data.get(p..p + total)?;
                p += total;
                let table = build_huff_table(counts, vals);
                if class == 0 {
                    dc_tables[id] = Some(table);
                } else {
                    ac_tables[id] = Some(table);
                }
            }
        } else if marker == 0xdd {
            if seg_len != 4 {
                return None;
            }
            restart_interval =
                (usize::from(data[seg_start]) << 8) | usize::from(data[seg_start + 1]);
        } else if marker == 0xc0 || marker == 0xc1 || marker == 0xc2 {
            if seg_len < 8 {
                return None;
            }
            progressive = marker == 0xc2;
            let precision = data[seg_start];
            if precision != 8 {
                return None;
            }
            height = (usize::from(data[seg_start + 1]) << 8) | usize::from(data[seg_start + 2]);
            width = (usize::from(data[seg_start + 3]) << 8) | usize::from(data[seg_start + 4]);
            let num_comp = usize::from(data[seg_start + 5]);
            if width == 0
                || height == 0
                || width as u64 * height as u64 > MAX_DECODE_TEXTURE_PIXELS
                || (num_comp != 1 && num_comp != 3)
                || seg_len != 8 + num_comp * 3
            {
                return None;
            }
            components.clear();
            max_h = 1;
            max_v = 1;
            for i in 0..num_comp {
                let cid = data[seg_start + 6 + i * 3];
                let hv = data[seg_start + 7 + i * 3];
                let q_id = usize::from(data[seg_start + 8 + i * 3]);
                let h = usize::from(hv >> 4);
                let v = usize::from(hv & 0x0f);
                if !(1..=4).contains(&h) || !(1..=4).contains(&v) || q_id > 3 {
                    return None;
                }
                max_h = max_h.max(h);
                max_v = max_v.max(v);
                components.push(Component {
                    id: cid,
                    h,
                    v,
                    q_id,
                    blocks_x: 0,
                    blocks_y: 0,
                    coeffs: Vec::new(),
                    pixels: Vec::new(),
                    dc_pred: 0,
                });
            }
            mcus_x = width.div_ceil(max_h * 8);
            mcus_y = height.div_ceil(max_v * 8);
            for comp in &mut components {
                comp.blocks_x = mcus_x * comp.h;
                comp.blocks_y = mcus_y * comp.v;
                let total_blocks = comp.blocks_x * comp.blocks_y;
                if total_blocks as u64 * 64 > MAX_DECODE_TEXTURE_PIXELS * 4 {
                    return None;
                }
                comp.coeffs = vec![0i32; total_blocks * 64];
            }
        } else if marker == 0xda {
            if components.is_empty() || seg_len < 6 {
                return None;
            }
            let ns = usize::from(data[seg_start]);
            if ns == 0 || ns > components.len() || seg_len != 6 + ns * 2 {
                return None;
            }
            let mut scan: Vec<(usize, usize, usize)> = Vec::with_capacity(ns);
            for i in 0..ns {
                let cs = data[seg_start + 1 + i * 2];
                let tdta = data[seg_start + 2 + i * 2];
                let index = components.iter().position(|comp| comp.id == cs)?;
                scan.push((index, usize::from(tdta >> 4), usize::from(tdta & 0x0f)));
            }
            let ss = usize::from(data[seg_start + 1 + ns * 2]);
            let se = usize::from(data[seg_start + 2 + ns * 2]);
            let ahal = data[seg_start + 3 + ns * 2];
            let ah = i32::from(ahal >> 4);
            let al = i32::from(ahal & 0x0f);

            let mut reader = BitReader {
                data,
                pos: seg_end,
                bit_buf: 0,
                bit_cnt: 0,
                hit_marker: false,
            };
            let mut eob_run = 0u32;
            for &(index, _, _) in &scan {
                components[index].dc_pred = 0;
            }

            let params = ScanParams {
                progressive,
                ss,
                se,
                ah,
                al,
            };
            let mut mcu_idx = 0usize;
            let consume_restart = |reader: &mut BitReader<'_>,
                                   components: &mut [Component],
                                   scan: &[(usize, usize, usize)],
                                   eob_run: &mut u32,
                                   mcu_idx: usize| {
                if restart_interval > 0 && mcu_idx > 0 && mcu_idx.is_multiple_of(restart_interval) {
                    reader.reset();
                    *eob_run = 0;
                    for &(index, _, _) in scan {
                        components[index].dc_pred = 0;
                    }
                    while reader.pos + 1 < n
                        && data[reader.pos] == 0xff
                        && data[reader.pos + 1] == 0xff
                    {
                        reader.pos += 1;
                    }
                    if reader.pos + 1 < n
                        && data[reader.pos] == 0xff
                        && (0xd0..=0xd7).contains(&data[reader.pos + 1])
                    {
                        reader.pos += 2;
                    }
                }
            };

            let result = (|| -> Option<()> {
                if ns == 1 {
                    let (index, dc_id, ac_id) = scan[0];
                    let blocks_w = width.div_ceil((max_h / components[index].h) * 8);
                    let blocks_h = height.div_ceil((max_v / components[index].v) * 8);
                    for by in 0..blocks_h {
                        for bx in 0..blocks_w {
                            consume_restart(
                                &mut reader,
                                &mut components,
                                &scan,
                                &mut eob_run,
                                mcu_idx,
                            );
                            mcu_idx += 1;
                            let comp = &mut components[index];
                            let block_idx = by * comp.blocks_x + bx;
                            decode_block(
                                &mut reader,
                                comp,
                                dc_tables[dc_id].as_ref(),
                                ac_tables[ac_id].as_ref(),
                                &params,
                                block_idx,
                                &mut eob_run,
                            )?;
                        }
                    }
                } else {
                    for my in 0..mcus_y {
                        for mx in 0..mcus_x {
                            consume_restart(
                                &mut reader,
                                &mut components,
                                &scan,
                                &mut eob_run,
                                mcu_idx,
                            );
                            mcu_idx += 1;
                            for &(index, dc_id, ac_id) in &scan {
                                let comp_h = components[index].h;
                                let comp_v = components[index].v;
                                for vy in 0..comp_v {
                                    for hx in 0..comp_h {
                                        let bx = mx * comp_h + hx;
                                        let by = my * comp_v + vy;
                                        let comp = &mut components[index];
                                        let block_idx = by * comp.blocks_x + bx;
                                        decode_block(
                                            &mut reader,
                                            comp,
                                            dc_tables[dc_id].as_ref(),
                                            ac_tables[ac_id].as_ref(),
                                            &params,
                                            block_idx,
                                            &mut eob_run,
                                        )?;
                                    }
                                }
                            }
                        }
                    }
                }
                Some(())
            })();
            result?;
            pos = reader.pos;
            continue;
        }

        pos = seg_end;
    }

    if width == 0 || height == 0 || components.is_empty() {
        return None;
    }

    for comp in &mut components {
        let qt = q_tables[comp.q_id]?;
        let stride = comp.blocks_x * 8;
        comp.pixels = vec![0u8; stride * comp.blocks_y * 8];
        for by in 0..comp.blocks_y {
            for bx in 0..comp.blocks_x {
                let block_idx = by * comp.blocks_x + bx;
                idct_islow(
                    &comp.coeffs,
                    block_idx * 64,
                    &qt,
                    &mut comp.pixels,
                    stride,
                    by * 8 * stride + bx * 8,
                );
            }
        }
    }

    let count = width * height;
    if components.len() == 1 {
        let comp = &components[0];
        let stride = comp.blocks_x * 8;
        let mut sum_g = 0u64;
        for y in 0..height {
            let row = y * stride;
            for x in 0..width {
                sum_g += u64::from(comp.pixels[row + x]);
            }
        }
        let average = (sum_g / count as u64) as u8;
        return Some([average, average, average]);
    }

    let is_rgb = !has_jfif
        && (adobe_transform == Some(0)
            || (adobe_transform.is_none()
                && components[0].id == 0x52
                && components[1].id == 0x47
                && components[2].id == 0x42));

    let mut sum_r = 0u64;
    let mut sum_g = 0u64;
    let mut sum_b = 0u64;
    for y in 0..height {
        for x in 0..width {
            let c0 = sample_component(&components[0], x, y, max_h, max_v, width, height);
            let c1 = sample_component(&components[1], x, y, max_h, max_v, width, height);
            let c2 = sample_component(&components[2], x, y, max_h, max_v, width, height);
            if is_rgb {
                sum_r += u64::from(c0);
                sum_g += u64::from(c1);
                sum_b += u64::from(c2);
            } else {
                let cb = i32::from(c1) - 128;
                let cr = i32::from(c2) - 128;
                let r = i32::from(c0) + ((91881 * cr + 32768) >> 16);
                let g = i32::from(c0) - ((22554 * cb + 46802 * cr + 32768) >> 16);
                let b = i32::from(c0) + ((116130 * cb + 32768) >> 16);
                sum_r += u64::from(clamp_u8(r));
                sum_g += u64::from(clamp_u8(g));
                sum_b += u64::from(clamp_u8(b));
            }
        }
    }
    Some([
        (sum_r / count as u64) as u8,
        (sum_g / count as u64) as u8,
        (sum_b / count as u64) as u8,
    ])
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;

    use super::average_texture_rgb;

    fn fixture(name: &str) -> Vec<u8> {
        let path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("tests/fixtures/vff")
            .join(name);
        std::fs::read(&path).unwrap_or_else(|error| panic!("{}: {error}", path.display()))
    }

    // Expected values come from Pillow (`Image.convert("RGB")` channel means) for
    // the deterministic gradient in `tests/fixtures/vff/source.png`.
    #[test]
    fn matches_pillow_average_for_jpeg_variants() {
        assert_eq!(
            average_texture_rgb(&fixture("baseline_444.jpg")),
            [119, 118, 139]
        );
        assert_eq!(
            average_texture_rgb(&fixture("baseline_420.jpg")),
            [119, 118, 140]
        );
        assert_eq!(
            average_texture_rgb(&fixture("progressive_420.jpg")),
            [119, 118, 140]
        );
        assert_eq!(average_texture_rgb(&fixture("grey.jpg")), [120, 120, 120]);
    }

    #[test]
    fn matches_pillow_average_for_png() {
        assert_eq!(average_texture_rgb(&fixture("source.png")), [118, 118, 139]);
    }

    #[test]
    fn falls_back_to_mid_grey_for_garbage() {
        assert_eq!(average_texture_rgb(b"not an image"), [128, 128, 128]);
        assert_eq!(average_texture_rgb(b"\xff\xd8\xff\xe0"), [128, 128, 128]);
    }
}
