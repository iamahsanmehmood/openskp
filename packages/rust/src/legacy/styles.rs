//! Classic (SketchUp 2020 and older) model styles (`CSkpStyle` objects in the
//! file tail; `legacy.cpp`'s `read_model_styles`, #739).

use crate::internal::{read_u16, read_u32, RawStyle};
use crate::model::StyleItem;

use super::reader::R;

const GUID_LEN: usize = 16;

fn spell_ryu_general(abs_sci: &str, neg: bool) -> String {
    let (mant, exp_str) = abs_sci.split_once('e').unwrap_or((abs_sci, "0"));
    let exp10: i32 = exp_str.parse().unwrap_or(0);
    let digits: String = mant.chars().filter(|&c| c != '.').collect();
    let digits = digits.trim_end_matches('0');
    let digits = if digits.is_empty() { "0" } else { digits };

    let sci_mant = if digits.len() == 1 {
        digits.to_owned()
    } else {
        format!("{}.{}", &digits[..1], &digits[1..])
    };
    let exp_sign = if exp10 >= 0 { '+' } else { '-' };
    let sci = format!("{sci_mant}e{exp_sign}{:02}", exp10.unsigned_abs());

    let chosen = if (-10..=30).contains(&exp10) {
        let dlen = digits.len() as i32;
        let fixed = if exp10 >= dlen - 1 {
            format!("{digits}{}", "0".repeat((exp10 - dlen + 1) as usize))
        } else if exp10 >= 0 {
            let split = (exp10 + 1) as usize;
            format!("{}.{}", &digits[..split], &digits[split..])
        } else {
            format!("0.{}{digits}", "0".repeat((-exp10 - 1) as usize))
        };
        if fixed.len() <= sci.len() {
            fixed
        } else {
            sci
        }
    } else {
        sci
    };

    if neg {
        format!("-{chosen}")
    } else {
        chosen
    }
}

fn spell_f32(value: f32) -> String {
    if value.is_nan() {
        return "nan".to_owned();
    }
    let neg = value.is_sign_negative();
    if value.is_infinite() {
        return if neg { "-inf" } else { "inf" }.to_owned();
    }
    let abs = value.abs();
    if abs == 0.0 {
        return if neg { "-0" } else { "0" }.to_owned();
    }
    spell_ryu_general(&format!("{abs:e}"), neg)
}

fn spell_f64(value: f64) -> String {
    if value.is_nan() {
        return "nan".to_owned();
    }
    let neg = value.is_sign_negative();
    if value.is_infinite() {
        return if neg { "-inf" } else { "inf" }.to_owned();
    }
    let abs = value.abs();
    if abs == 0.0 {
        return if neg { "-0" } else { "0" }.to_owned();
    }
    spell_ryu_general(&format!("{abs:e}"), neg)
}

fn read_style_value(r: &mut R<'_>, ty: u32) -> Option<String> {
    match ty {
        1 => Some(if r.u8().ok()? != 0 { "1" } else { "0" }.to_owned()),
        3 => Some((r.u16().ok()? as i16).to_string()),
        4 | 5 => Some((r.u32().ok()? as i32).to_string()),
        6 => {
            let value = f32::from_bits(r.u32().ok()?);
            Some(spell_f32(value))
        }
        7 => Some(spell_f64(r.f64().ok()?)),
        _ => None,
    }
}

fn style_head_precedes(data: &[u8], at: usize) -> bool {
    const CLASS: &[u8] = b"CSkpStyle";
    let tag_ends_at = |q: usize| -> bool {
        if q < 2 {
            return false;
        }
        if data[q - 1] & 0x80 != 0 {
            data[q - 1] != 0xFF || data[q - 2] != 0xFF
        } else {
            q >= CLASS.len() && &data[q - CLASS.len()..q] == CLASS
        }
    };
    let null_attrs_end_at =
        |q: usize| -> bool { q >= 2 && data[q - 1] == 0 && data[q - 2] == 0 && tag_ends_at(q - 2) };

    if at < GUID_LEN {
        return false;
    }
    let guid = at - GUID_LEN;
    if null_attrs_end_at(guid) {
        return true;
    }
    for k in 0..=8usize {
        if guid > k
            && (data[guid - k - 1].count_ones() as usize) == k
            && null_attrs_end_at(guid - k - 1)
        {
            return true;
        }
    }
    false
}

fn read_style_string(r: &mut R<'_>) -> Option<String> {
    const MAX_CHARS: usize = 4096;
    if !r.marker() || r.p + 4 > r.d.len() {
        return None;
    }
    let mut chars = usize::from(r.d[r.p + 3]);
    if chars == 255 {
        if r.p + 6 > r.d.len() {
            return None;
        }
        chars = usize::from(read_u16(r.d, r.p + 4).ok()?);
    }
    if chars > MAX_CHARS {
        return None;
    }
    r.utf16().ok()
}

fn read_model_style(data: &[u8], at: usize) -> Option<(RawStyle, usize)> {
    const MIN_OPTIONS: u32 = 8;
    const MAX_OPTIONS: u32 = 512;
    const MIN_ID: u32 = 1000;
    const MAX_ID: u32 = 0xFFFF;
    const MAX_VALUES: u32 = 4;

    if !style_head_precedes(data, at) {
        return None;
    }
    let mut r = R::new(data, at);
    read_style_string(&mut r)?;
    r.u32().ok()?;
    let name = read_style_string(&mut r)?;
    let description = read_style_string(&mut r)?;
    let mut style = RawStyle {
        name,
        description,
        ..Default::default()
    };
    let count = r.u32().ok()?;
    if !(MIN_OPTIONS..=MAX_OPTIONS).contains(&count) {
        return None;
    }
    let mut last_id = 0u32;
    for _ in 0..count {
        let id = r.u32().ok()?;
        let values = r.u32().ok()?;
        if !(MIN_ID..=MAX_ID).contains(&id) || id <= last_id || values > MAX_VALUES {
            return None;
        }
        last_id = id;
        for j in 0..values {
            let ty = r.u32().ok()?;
            let value_at = r.p;
            let value = read_style_value(&mut r, ty)?;
            if j > 0 {
                continue;
            }
            if (id == 2002 || id == 2003) && (ty == 4 || ty == 5) {
                let n = read_u32(data, value_at).ok()?;
                let c = [n as u8, (n >> 8) as u8, (n >> 16) as u8];
                if id == 2002 {
                    style.front_color = Some(c);
                } else {
                    style.back_color = Some(c);
                }
            }
            style.items.insert(
                id as i32,
                StyleItem {
                    r#type: ty as i32,
                    value,
                },
            );
        }
    }
    Some((style, r.p))
}

pub(crate) fn read_model_styles(data: &[u8], tail: usize) -> Vec<RawStyle> {
    let mut styles: Vec<RawStyle> = Vec::new();
    let mut guids: Vec<[u8; GUID_LEN]> = Vec::new();
    let mut i = tail.max(GUID_LEN);
    while i + 3 <= data.len() {
        if data[i] == 0xFF && data[i + 1] == 0xFE && data[i + 2] == 0xFF {
            if let Some((style, end)) = read_model_style(data, i) {
                let mut guid = [0u8; GUID_LEN];
                guid.copy_from_slice(&data[i - GUID_LEN..i]);
                guids.push(guid);
                styles.push(style);
                i = end;
                continue;
            }
        }
        i += 1;
    }
    if styles.len() < 2 {
        if let Some(first) = styles.first_mut() {
            first.active = true;
        }
        return styles;
    }
    let copy = styles.len() - 1;
    styles[copy].working_copy = true;
    let mut current = copy;
    for idx in 0..copy {
        if guids[idx] == guids[copy] {
            current = idx;
            break;
        }
    }
    if current == copy {
        for idx in 0..copy {
            if styles[idx].name == styles[copy].name {
                current = idx;
                break;
            }
        }
    }
    if current == copy && copy == 1 {
        current = 0;
    }
    if current == copy {
        return styles;
    }
    styles[current].active = true;
    styles[current].modified = styles[current].items != styles[copy].items;
    styles
}
