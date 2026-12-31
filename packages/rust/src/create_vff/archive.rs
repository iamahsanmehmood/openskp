//! The VFF container: the embedded ZIP archive and its header integrity word.
//!
//! A SketchUp file starts with two UTF-16 header string records, then 13 bytes
//! whose last four are an integrity word, then the ZIP archive. SketchUp 2025
//! writes every entry as a local header with a 20-byte ZIP64
//! extended-information extra field (two zero u64s), DEFLATE for `.dat`/`.xml`
//! (ZIP flag `0x0006`) and stored DEFLATE for images (flag `0x0000`), no data
//! descriptor, a DOS date of `0x0020`, and a UTF-8 name. The central directory
//! repeats the fields without the extra field; XML entries carried with flags
//! `0x0006` have internal attributes 1.
//!
//! The integrity word follows the SketchUp 2025/2026 rule: for the `n` archive
//! entries in archive order, take each entry's CRC-32, subtract 42 from the
//! odd-indexed ones, replace the value in the slot of `meta/meta.dat` with a
//! constant derived from `ceil(n/2)` and the last four bytes of `meta.dat`,
//! lay the values out evens-first, and CRC-32 the `meta.dat` bytes before its
//! last four followed by that table.

use crate::deflate::deflate_raw;
use crate::inflate::inflate_raw;
use crate::zip::{crc32, crc32_update};

pub const ZIP_LOCAL: &[u8; 4] = b"PK\x03\x04";
const ZIP_CENTRAL: &[u8; 4] = b"PK\x01\x02";
const LOCAL_HEADER_SIZE: usize = 30;
const ZIP_END: &[u8; 4] = b"PK\x05\x06";

// Template `model.dat` files are user-supplied, so treat their ZIP metadata as
// untrusted: cap each entry and the total declared expansion, and reject the
// declared-size lie / extreme-ratio shape of a decompression bomb.
const MAX_TEMPLATE_ENTRY_BYTES: usize = 2 * 1024 * 1024 * 1024;
const MAX_TEMPLATE_TOTAL_BYTES: u64 = 4 * 1024 * 1024 * 1024;
const MAX_TEMPLATE_COMPRESSION_RATIO: u64 = 1000;
const RATIO_CHECK_THRESHOLD_BYTES: u64 = 1024 * 1024;

/// Local header version needed (4.5, ZIP64).
const VERSION_NEEDED: u16 = 45;
/// Central directory version needed as SketchUp writes it.
const CENTRAL_VERSION_NEEDED: u16 = 20;
/// DOS date 1980-01-01, what SketchUp writes (time 0).
const DOS_DATE: u16 = 0x0020;
/// The 20-byte ZIP64 extra: tag 0x0001, length 16, two zero u64s.
const ZIP64_EXTRA: [u8; 20] = [
    0x01, 0x00, 0x10, 0x00, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
];

/// One archive member: name, uncompressed bytes and its ZIP flags.
#[derive(Clone, Debug, PartialEq)]
pub struct ZipEntry {
    pub name: String,
    pub data: Vec<u8>,
    pub flag: u16,
    /// `1` for an `.xml` entry carried with flags `0x0006`, else `0`.
    pub internal_attr: u16,
}

impl ZipEntry {
    /// A new entry whose internal attribute follows the XML rule.
    pub fn new(name: impl Into<String>, data: impl Into<Vec<u8>>, flag: u16) -> Self {
        let name = name.into();
        let internal_attr = if flag != 0 && name.ends_with(".xml") {
            1
        } else {
            0
        };
        ZipEntry {
            name,
            data: data.into(),
            flag,
            internal_attr,
        }
    }

    /// zlib level matching the flag word SketchUp uses.
    pub fn level(&self) -> u32 {
        match self.flag {
            0x0002 => 9,
            0x0000 => 0,
            _ => 1,
        }
    }
}

/// Decompress one entry payload.
pub fn decompress_entry(raw: &[u8], method: u16, limit: usize) -> Result<Vec<u8>, String> {
    match method {
        0 => Ok(raw.to_vec()),
        8 => inflate_raw(raw, limit).map_err(|error| format!("{error:?}")),
        other => Err(format!("unsupported ZIP compression method {other}")),
    }
}

/// Read the local-header chain of the archive starting at `offset`.
pub fn read_zip(data: &[u8], offset: usize) -> Result<Vec<ZipEntry>, String> {
    let mut entries = Vec::new();
    let mut pos = offset;
    let mut total_uncompressed = 0u64;
    while pos.checked_add(4).and_then(|end| data.get(pos..end)) == Some(&ZIP_LOCAL[..]) {
        let header_end = pos
            .checked_add(LOCAL_HEADER_SIZE)
            .filter(|end| *end <= data.len())
            .ok_or_else(|| "truncated ZIP local header".to_owned())?;
        let flag = u16::from_le_bytes([data[pos + 6], data[pos + 7]]);
        let method = u16::from_le_bytes([data[pos + 8], data[pos + 9]]);
        let crc = u32::from_le_bytes([
            data[pos + 14],
            data[pos + 15],
            data[pos + 16],
            data[pos + 17],
        ]);
        let compressed_size = u32::from_le_bytes([
            data[pos + 18],
            data[pos + 19],
            data[pos + 20],
            data[pos + 21],
        ]) as usize;
        let uncompressed_size = u32::from_le_bytes([
            data[pos + 22],
            data[pos + 23],
            data[pos + 24],
            data[pos + 25],
        ]) as usize;
        let name_length = u16::from_le_bytes([data[pos + 26], data[pos + 27]]) as usize;
        let extra_length = u16::from_le_bytes([data[pos + 28], data[pos + 29]]) as usize;
        let name_start = header_end;
        let name_end = name_start
            .checked_add(name_length)
            .ok_or_else(|| "ZIP entry name overflows the address space".to_owned())?;
        let body_start = name_end
            .checked_add(extra_length)
            .ok_or_else(|| "ZIP entry extra field overflows the address space".to_owned())?;
        let Some(body_end) = body_start.checked_add(compressed_size) else {
            return Err("truncated ZIP entry".to_owned());
        };
        if body_end > data.len() {
            return Err("truncated ZIP entry".to_owned());
        }
        let name = String::from_utf8(data[name_start..name_end].to_vec())
            .map_err(|_| "ZIP entry name is not UTF-8".to_owned())?;
        if uncompressed_size > MAX_TEMPLATE_ENTRY_BYTES {
            return Err(format!(
                "ZIP entry {name:?} declares {uncompressed_size} bytes uncompressed, exceeding the \
                 {MAX_TEMPLATE_ENTRY_BYTES}-byte template safety ceiling"
            ));
        }
        let declared = uncompressed_size as u64;
        total_uncompressed = total_uncompressed
            .checked_add(declared)
            .filter(|total| *total <= MAX_TEMPLATE_TOTAL_BYTES)
            .ok_or_else(|| {
                format!(
                    "ZIP archive declares more than {MAX_TEMPLATE_TOTAL_BYTES} bytes uncompressed"
                )
            })?;
        if declared >= RATIO_CHECK_THRESHOLD_BYTES {
            let compressed = compressed_size as u64;
            if compressed == 0 || declared / compressed > MAX_TEMPLATE_COMPRESSION_RATIO {
                return Err(format!(
                    "ZIP entry {name:?} declares an implausible compression ratio ({declared} bytes \
                     from {compressed_size} bytes compressed) - likely a decompression bomb"
                ));
            }
        }
        let body = decompress_entry(
            &data[body_start..body_end],
            method,
            uncompressed_size.max(1),
        )?;
        if crc32(&body) != crc {
            return Err(format!("CRC mismatch in ZIP entry {name:?}"));
        }
        entries.push(ZipEntry::new(name, body, flag));
        pos = body_end;
    }
    if entries.is_empty() {
        return Err("no ZIP archive found".to_owned());
    }
    Ok(entries)
}

/// Encode `entries` in the layout SketchUp 2025 writes.
pub fn build_zip(entries: &[ZipEntry]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut central = Vec::new();
    for entry in entries {
        let name = entry.name.as_bytes();
        let compressed = deflate_raw(&entry.data, entry.level());
        let crc = crc32(&entry.data);
        let offset = out.len() as u32;

        out.extend_from_slice(ZIP_LOCAL);
        out.extend_from_slice(&VERSION_NEEDED.to_le_bytes());
        out.extend_from_slice(&entry.flag.to_le_bytes());
        out.extend_from_slice(&8u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&DOS_DATE.to_le_bytes());
        out.extend_from_slice(&crc.to_le_bytes());
        out.extend_from_slice(&(compressed.len() as u32).to_le_bytes());
        out.extend_from_slice(&(entry.data.len() as u32).to_le_bytes());
        out.extend_from_slice(&(name.len() as u16).to_le_bytes());
        out.extend_from_slice(&(ZIP64_EXTRA.len() as u16).to_le_bytes());
        out.extend_from_slice(name);
        out.extend_from_slice(&ZIP64_EXTRA);
        out.extend_from_slice(&compressed);

        central.extend_from_slice(ZIP_CENTRAL);
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&CENTRAL_VERSION_NEEDED.to_le_bytes());
        central.extend_from_slice(&entry.flag.to_le_bytes());
        central.extend_from_slice(&8u16.to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes());
        central.extend_from_slice(&DOS_DATE.to_le_bytes());
        central.extend_from_slice(&crc.to_le_bytes());
        central.extend_from_slice(&(compressed.len() as u32).to_le_bytes());
        central.extend_from_slice(&(entry.data.len() as u32).to_le_bytes());
        central.extend_from_slice(&(name.len() as u16).to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes()); // extra length
        central.extend_from_slice(&0u16.to_le_bytes()); // comment length
        central.extend_from_slice(&0u16.to_le_bytes()); // disk number
        central.extend_from_slice(&entry.internal_attr.to_le_bytes());
        central.extend_from_slice(&0u32.to_le_bytes()); // external attributes
        central.extend_from_slice(&offset.to_le_bytes());
        central.extend_from_slice(name);
    }
    let end_offset = out.len() as u32;
    out.extend_from_slice(&central);
    out.extend_from_slice(ZIP_END);
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
    out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
    out.extend_from_slice(&(central.len() as u32).to_le_bytes());
    out.extend_from_slice(&end_offset.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    out
}

// ── Integrity word ───────────────────────────────────────────────────────

const POLYNOMIAL: u32 = 0xEDB8_8320;

fn crc_table() -> &'static [u32; 256] {
    use std::sync::OnceLock;
    static TABLE: OnceLock<[u32; 256]> = OnceLock::new();
    TABLE.get_or_init(|| {
        let mut table = [0u32; 256];
        for (index, slot) in table.iter_mut().enumerate() {
            let mut value = index as u32;
            for _ in 0..8 {
                value = if value & 1 != 0 {
                    (value >> 1) ^ POLYNOMIAL
                } else {
                    value >> 1
                };
            }
            *slot = value;
        }
        table
    })
}

/// Reflected CRC-32 register after `data`: no pre- or post-inversion.
fn crc_register(data: &[u8], start: u32) -> u32 {
    let table = crc_table();
    let mut register = start;
    for &byte in data {
        register = (register >> 8) ^ table[((register ^ u32::from(byte)) & 0xFF) as usize];
    }
    register
}

fn rewind_register_bit(register: u32, bit: u32) -> u32 {
    let flag = register >> 31;
    let shifted = (register ^ if flag != 0 { POLYNOMIAL } else { 0 }) << 1;
    shifted | (flag ^ bit)
}

fn rewind_register_byte(register: u32, byte: u8) -> u32 {
    let mut register = register;
    for shift in (0..8).rev() {
        register = rewind_register_bit(register, u32::from((byte >> shift) & 1));
    }
    register
}

fn history_constant(k: usize) -> Result<u32, String> {
    if k < 1 {
        return Err("k must be positive".to_owned());
    }
    if k == 1 {
        return Ok(0xFFFF_FFFF);
    }
    let mut value = 0u32;
    let mut remaining = k - 2;
    while remaining > 0 {
        value = rewind_register_byte(
            rewind_register_byte(
                rewind_register_byte(rewind_register_byte(value ^ 0xFFFF_FFFF, 0), 0),
                0,
            ),
            0,
        );
        remaining -= 1;
    }
    Ok(value)
}

fn meta_slot_value(meta: &[u8], k: usize) -> Result<u32, String> {
    if meta.len() < 4 {
        return Err("meta/meta.dat is shorter than 4 bytes".to_owned());
    }
    Ok(history_constant(k)? ^ crc_register(&meta[meta.len() - 4..], 0))
}

/// The u32 integrity word for `entries`, in archive order.
pub fn integrity_word(entries: &[ZipEntry]) -> Result<u32, String> {
    let meta_index = entries
        .iter()
        .position(|entry| entry.name == "meta/meta.dat")
        .ok_or_else(|| "archive has no meta/meta.dat".to_owned())?;
    let meta = &entries[meta_index].data;
    let n = entries.len();
    let mut words: Vec<u32> = entries
        .iter()
        .enumerate()
        .map(|(index, entry)| {
            let crc = crc32(&entry.data);
            if index % 2 == 0 {
                crc
            } else {
                crc.wrapping_sub(42)
            }
        })
        .collect();
    words[meta_index] = meta_slot_value(meta, n.div_ceil(2))?;
    let mut table = Vec::with_capacity(n * 4);
    for index in (0..n).step_by(2) {
        table.extend_from_slice(&words[index].to_le_bytes());
    }
    for index in (1..n).step_by(2) {
        table.extend_from_slice(&words[index].to_le_bytes());
    }
    let mut hashed = meta[..meta.len() - 4].to_vec();
    hashed.extend_from_slice(&table);
    Ok(crc32(&hashed))
}

/// The integrity word from the entries' CRC-32s alone, in archive order: the
/// same as [`integrity_word`] when `meta/meta.dat` is the first entry, and
/// right wherever it is.
pub fn integrity_word_from_crcs(crcs: &[u32]) -> u32 {
    let mut word = 0;
    for crc in crcs.iter().step_by(2) {
        word = !crc_register(&crc.to_le_bytes(), word);
    }
    for crc in crcs.iter().skip(1).step_by(2) {
        word = crc32_update(word, &crc.wrapping_sub(42).to_le_bytes());
    }
    word
}

fn header_word_offset(data: &[u8]) -> Option<usize> {
    const MARKER: &[u8] = b"VFF\x08\x00\x01\x00";
    data.windows(MARKER.len())
        .position(|window| window == MARKER)
        .map(|start| start + 9)
}

/// Offset of the VFF trailer header (just before the ZIP archive).
pub fn header_offset(data: &[u8]) -> Option<usize> {
    header_word_offset(data).map(|offset| offset - 9)
}

/// The integrity word currently stored in the 13-byte VFF header block.
pub fn stored_integrity_word(data: &[u8]) -> Result<u32, String> {
    let offset = header_word_offset(data)
        .ok_or_else(|| "not a VFF container (no 13-byte header)".to_owned())?;
    let end = offset
        .checked_add(4)
        .ok_or_else(|| "truncated VFF header".to_owned())?;
    let bytes = data
        .get(offset..end)
        .ok_or_else(|| "truncated VFF header".to_owned())?;
    Ok(u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
}

/// Whether the stored header word matches the archive it describes.
pub fn verify_integrity(data: &[u8]) -> Result<bool, String> {
    let offset = data
        .windows(4)
        .position(|window| window == ZIP_LOCAL)
        .ok_or_else(|| "no embedded ZIP archive".to_owned())?;
    let entries = read_zip(data, offset)?;
    Ok(stored_integrity_word(data)? == integrity_word(&entries)?)
}

/// Assemble a complete VFF file: `header` (through the revision) + ZIP.
pub fn build_skp(header: &[u8], entries: &[ZipEntry]) -> Result<Vec<u8>, String> {
    if entries.last().map(|entry| entry.name.as_str()) != Some("model.dat") {
        return Err("model.dat must be the last archive entry".to_owned());
    }
    let word = integrity_word(entries)?;
    let offset = header_word_offset(header)
        .ok_or_else(|| "not a VFF container (no 13-byte header)".to_owned())?;
    let mut patched = header.to_vec();
    if offset + 4 > patched.len() {
        return Err("truncated VFF header".to_owned());
    }
    patched[offset..offset + 4].copy_from_slice(&word.to_le_bytes());
    let mut out = patched;
    out.extend_from_slice(&build_zip(entries));
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn zip_round_trip() {
        let entries = vec![
            ZipEntry::new("meta/meta.dat", vec![1u8, 2, 3, 4, 5], 0x0006),
            ZipEntry::new("model.dat", vec![9u8; 1000], 0x0006),
        ];
        let archive = build_zip(&entries);
        let Some(offset) = archive.windows(4).position(|window| window == ZIP_LOCAL) else {
            panic!("built archive has no local header");
        };
        let Ok(decoded) = read_zip(&archive, offset) else {
            panic!("built archive cannot be read back");
        };
        assert_eq!(decoded, entries);
    }

    #[test]
    fn integrity_word_shapes_meta_slot() {
        let entries = vec![
            ZipEntry::new("meta/meta.dat", vec![1u8, 2, 3, 4], 0x0006),
            ZipEntry::new("model.dat", vec![9u8; 100], 0x0006),
        ];
        let Ok(word) = integrity_word(&entries) else {
            panic!("integrity word should be computable");
        };
        assert_ne!(word, 0);
        assert_eq!(header_word_offset(b"VFF\x08\x00\x01\x00\0\0\0\0"), Some(9));
    }
}
