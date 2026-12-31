//! Removes unused definitions, materials, tags, empty tag folders, styles and
//! thumbnails from SketchUp 2021+ `.skp` files (docs/PURGE.md).
//!
//! Port of the Python package's `purge.py`. Every kept record and archive
//! entry is copied byte for byte, without rebuilding the model. References are
//! found by scanning the bytes for their tag, which can find too many but never
//! too few: when unsure, something is kept.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::io;
use std::ops::AddAssign;
use std::path::{Path, PathBuf};

use crate::create_vff::archive::{integrity_word_from_crcs, ZIP_LOCAL};
use crate::deflate::deflate_raw;
use crate::errors::SkpParseError;
use crate::inflate::inflate_raw;
use crate::internal::xml::{attr_opt, find_open_tag};
use crate::json_export::JsonValue;
use crate::zip::crc32;

const T_SIZE_HIGH: u16 = 0x0063; // upper 32 bits of the enclosing container's size
const T_MODEL: u16 = 0x01F4; // model.dat's single top-level record
const T_MATERIALS: u16 = 0x01F7;
const T_LAYERS: u16 = 0x01F8;
const T_DEFINITIONS: u16 = 0x01F9;
const T_STYLES: u16 = 0x0206;
const T_SCENES: u16 = 0x0207;
const T_DEFINITION_WRAPPER: u16 = 0x1770;
const T_DEFINITION_LIST: u16 = 0x1771;
const T_DEFINITION: u16 = 0x157C;
const T_ENTITY: u16 = 0x05DC;
const T_ENTITY_ID: u16 = 0x05DE;

const T_MATERIAL_MANAGER: u16 = 0x30D4;
const T_MATERIAL_LIST: u16 = 0x30D5;
const T_MATERIAL_SELECTED: u16 = 0x30D6;
const T_MATERIAL: u16 = 0x32C8;
const T_MATERIAL_OWNER: u16 = 0x32CA;
const T_MATERIAL_FOLDER: u16 = 0x32CC;

const T_LAYER_MANAGER: u16 = 0x3A98;
const T_LAYER_LIST: u16 = 0x3A99;
const T_LAYER_ACTIVE: u16 = 0x3A9A;
const T_FOLDER_ROOT: u16 = 0x3A9B;
const T_LAYER: u16 = 0x3C8C;
const T_LAYER_NAME: u16 = 0x3C8D;
const T_LAYER_MATERIAL: u16 = 0x3C8F;
const T_FOLDER: u16 = 0x3E80;
const T_FOLDER_FOLDERS: u16 = 0x3E83;
const T_FOLDER_LAYERS: u16 = 0x3E84;

const T_STYLE_MANAGER: u16 = 0x6978;
const T_STYLE_LIST: u16 = 0x6979;
const T_STYLE_ACTIVE: u16 = 0x697A;
const T_STYLE_WORKING: u16 = 0x697B;
const T_STYLE: u16 = 0x6B6C;
const T_STYLE_FOLDER: u16 = 0x6B6F;

const T_SCENE_MANAGER: u16 = 0x6D60;
const T_SCENE_LIST: u16 = 0x6D61;
const T_SCENE: u16 = 0x7148;
const T_SCENE_HIDDEN_ENTITIES: u16 = 0x714B;
const T_SCENE_STYLE: u16 = 0x714C;
const T_SCENE_HIDDEN_LAYERS: u16 = 0x7150;
const T_SCENE_HIDDEN_FOLDERS: u16 = 0x7159;

const LIMIT_32: u64 = 1 << 32;
const ZIP_CENTRAL_SIG: u32 = 0x0201_4B50;
const ZIP_LOCAL_SIG: u32 = 0x0403_4B50;
const ZIP_END_SIG: u32 = 0x0605_4B50;
const ZIP64_END_SIG: u32 = 0x0606_4B50;
const ZIP64_LOCATOR_SIG: u32 = 0x0706_4B50;
/// The empty ZIP64 field SketchUp puts in every local header.
const ZIP64_EXTRA: [u8; 20] = [1, 0, 16, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
/// 1980-01-01, the date SketchUp writes.
const ZIP_DATE: u16 = 0x0020;

/// Why a file was not purged. The input file is never touched.
#[derive(Debug)]
#[non_exhaustive]
pub enum PurgeError {
    /// Not a SketchUp 2021+ file: older ones are not supported.
    NotSupported(String),
    /// The output path is the input file.
    SameFile(PathBuf),
    /// The file is damaged, or too large to purge in memory.
    Damaged(SkpParseError),
    Io(io::Error),
}

impl fmt::Display for PurgeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            PurgeError::NotSupported(what) => write!(
                f,
                "{what} is not a SketchUp 2021+ file; purge does not support older files yet"
            ),
            PurgeError::SameFile(path) => {
                write!(f, "Refusing to overwrite input file: {}", path.display())
            }
            PurgeError::Damaged(e) => e.fmt(f),
            PurgeError::Io(e) => e.fmt(f),
        }
    }
}

impl std::error::Error for PurgeError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            PurgeError::Damaged(e) => Some(e),
            PurgeError::Io(e) => Some(e),
            _ => None,
        }
    }
}

impl From<io::Error> for PurgeError {
    fn from(e: io::Error) -> Self {
        PurgeError::Io(e)
    }
}

fn bad(message: impl fmt::Display) -> PurgeError {
    PurgeError::Damaged(SkpParseError::new(format!("cannot purge: {message}")))
}

/// What [`purge`] or [`purge_file`] found and removed.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct PurgeResult {
    /// The input file, for [`purge_file`].
    pub input_path: Option<PathBuf>,
    /// The output file, for [`purge_file`].
    pub output_path: Option<PathBuf>,
    /// False for a dry run.
    pub written: bool,
    pub input_bytes: u64,
    pub output_bytes: Option<u64>,
    /// Size of `model.dat`, uncompressed.
    pub model_data_bytes_before: u64,
    pub model_data_bytes_after: u64,
    pub definitions_before: usize,
    pub definitions_removed: usize,
    pub definition_bytes_removed: u64,
    pub materials_before: usize,
    pub materials_removed: usize,
    pub archive_entries_removed: usize,
    /// Things worth knowing that did not stop the purge.
    pub notes: Vec<String>,
    pub tags_before: usize,
    pub tags_removed: usize,
    /// Tag folders, without the root one.
    pub tag_folders_before: usize,
    pub tag_folders_removed: usize,
    pub styles_before: usize,
    pub styles_removed: usize,
}

fn path_json(path: Option<&PathBuf>) -> JsonValue {
    path.map_or(JsonValue::Null, |p| p.display().to_string().into())
}

impl PurgeResult {
    /// All fields, under the names Python's `PurgeResult.to_dict()` has.
    pub fn to_json(&self) -> JsonValue {
        let mut out = JsonValue::object();
        out.set("input_path", path_json(self.input_path.as_ref()));
        out.set("output_path", path_json(self.output_path.as_ref()));
        out.set("written", self.written);
        out.set("input_bytes", self.input_bytes as i64);
        let output_bytes = self.output_bytes.map(|n| JsonValue::Int(n as i64));
        out.set("output_bytes", output_bytes.unwrap_or_default());
        let mut notes = JsonValue::array();
        for note in &self.notes {
            notes.push(note.as_str());
        }
        for (name, n) in [
            ("model_data_bytes_before", self.model_data_bytes_before),
            ("model_data_bytes_after", self.model_data_bytes_after),
            ("definitions_before", self.definitions_before as u64),
            ("definitions_removed", self.definitions_removed as u64),
            ("definition_bytes_removed", self.definition_bytes_removed),
            ("materials_before", self.materials_before as u64),
            ("materials_removed", self.materials_removed as u64),
            (
                "archive_entries_removed",
                self.archive_entries_removed as u64,
            ),
        ] {
            out.set(name, n as i64);
        }
        out.set("notes", notes);
        for (name, n) in [
            ("tags_before", self.tags_before),
            ("tags_removed", self.tags_removed),
            ("tag_folders_before", self.tag_folders_before),
            ("tag_folders_removed", self.tag_folders_removed),
            ("styles_before", self.styles_before),
            ("styles_removed", self.styles_removed),
        ] {
            out.set(name, n as i64);
        }
        out
    }

    /// The report `openskp purge` prints.
    pub fn format_text(&self) -> String {
        let name = |path: &Option<PathBuf>| {
            path.as_ref()
                .map_or_else(|| "<buffer>".to_owned(), |p| p.display().to_string())
        };
        let row = |label: &str, before: usize, removed: usize, rest: &str| {
            format!(
                "{label:<13} {} -> {} ({} {rest})",
                thousands(before),
                thousands(before - removed),
                thousands(removed)
            )
        };
        let mut lines = vec![
            format!(
                "Input:        {} ({})",
                name(&self.input_path),
                format_bytes(self.input_bytes)
            ),
            format!(
                "Model data:   {} -> {}",
                format_bytes(self.model_data_bytes_before),
                format_bytes(self.model_data_bytes_after)
            ),
            row(
                "Definitions:",
                self.definitions_before,
                self.definitions_removed,
                &format!("unused, {}", format_bytes(self.definition_bytes_removed)),
            ),
            row(
                "Materials:",
                self.materials_before,
                self.materials_removed,
                "unused",
            ),
            row("Tags:", self.tags_before, self.tags_removed, "unused"),
            row(
                "Tag folders:",
                self.tag_folders_before,
                self.tag_folders_removed,
                "empty",
            ),
            row("Styles:", self.styles_before, self.styles_removed, "unused"),
            format!(
                "Other files:  {} removed",
                thousands(self.archive_entries_removed)
            ),
        ];
        lines.push(if self.written {
            let size = self
                .output_bytes
                .map_or_else(|| "-".to_owned(), format_bytes);
            format!("Output:       {} ({size})", name(&self.output_path))
        } else {
            "Output:       not written (dry run)".to_owned()
        });
        lines.extend(self.notes.iter().map(|n| format!("Note:         {n}")));
        lines.join("\n")
    }
}

fn thousands(n: usize) -> String {
    let digits = n.to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    out
}

fn format_bytes(n: u64) -> String {
    const K: f64 = 1024.0;
    let value = n as f64;
    if value >= K * K * K {
        format!("{:.2} GB", value / (K * K * K))
    } else if value >= K * K {
        format!("{:.1} MB", value / (K * K))
    } else if value >= K {
        format!("{:.1} KB", value / K)
    } else {
        format!("{n} B")
    }
}

/// What [`purge_check`] found: how much of the model data is unused
/// definitions.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct PurgeCheck {
    /// The file, for [`purge_check_file`].
    pub input_path: Option<PathBuf>,
    /// Size of `model.dat`, uncompressed.
    pub model_data_bytes: u64,
    pub definitions: usize,
    pub unused_definitions: usize,
    pub unused_definition_bytes: u64,
}

impl PurgeCheck {
    /// Share of `model.dat` taken by unused definitions, from 0.0 to 1.0.
    pub fn unused_share(&self) -> f64 {
        if self.model_data_bytes == 0 {
            return 0.0;
        }
        self.unused_definition_bytes as f64 / self.model_data_bytes as f64
    }

    /// Whether [`unused_share`](Self::unused_share) is above `min_share` (0.3
    /// means 30 %).
    pub fn worth_purging(&self, min_share: f64) -> bool {
        self.unused_share() > min_share
    }

    /// All fields and `unused_share`, under the names Python's
    /// `PurgeCheck.to_dict()` has.
    pub fn to_json(&self) -> JsonValue {
        let mut out = JsonValue::object();
        out.set("input_path", path_json(self.input_path.as_ref()));
        out.set("model_data_bytes", self.model_data_bytes as i64);
        out.set("definitions", self.definitions as i64);
        out.set("unused_definitions", self.unused_definitions as i64);
        out.set(
            "unused_definition_bytes",
            self.unused_definition_bytes as i64,
        );
        out.set("unused_share", self.unused_share());
        out
    }
}

// ── Archive ──────────────────────────────────────────────────────────────

fn u16_at(b: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(
        b.get(at..at.checked_add(2)?)?.try_into().ok()?,
    ))
}

fn u32_at(b: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(
        b.get(at..at.checked_add(4)?)?.try_into().ok()?,
    ))
}

fn usize64_at(b: &[u8], at: usize) -> Option<usize> {
    let bytes = b.get(at..at.checked_add(8)?)?.try_into().ok()?;
    usize::try_from(u64::from_le_bytes(bytes)).ok()
}

/// One archive entry, still compressed.
struct Entry<'a> {
    raw_name: &'a [u8],
    name: String,
    flag: u16,
    method: u16,
    crc: u32,
    size: usize,
    internal_attr: u16,
    compressed: &'a [u8],
}

impl Entry<'_> {
    fn inflate(&self) -> Result<Vec<u8>, PurgeError> {
        let plain = match self.method {
            0 => self.compressed.to_vec(),
            8 => inflate_raw(self.compressed, self.size).map_err(|e| {
                bad(format!(
                    "the archive entry '{}' is damaged ({e:?})",
                    self.name
                ))
            })?,
            other => {
                return Err(bad(format!(
                    "unsupported ZIP compression method {other} on '{}'",
                    self.name
                )))
            }
        };
        if plain.len() != self.size {
            return Err(bad(format!(
                "archive entry '{}' uncompressed size mismatch",
                self.name
            )));
        }
        if crc32(&plain) != self.crc {
            return Err(bad(format!("archive entry '{}' CRC mismatch", self.name)));
        }
        Ok(plain)
    }
}

/// The entries of the archive that starts at `start`, in the order of its
/// central directory.
fn read_entries(raw: &[u8], start: usize) -> Result<Vec<Entry<'_>>, PurgeError> {
    let lowest = start.max(raw.len().saturating_sub(22 + 0xFFFF));
    let end = (lowest..=raw.len().saturating_sub(22))
        .rev()
        .find(|&p| {
            u32_at(raw, p) == Some(ZIP_END_SIG)
                && u16_at(raw, p + 20).is_some_and(|n| p + 22 + usize::from(n) == raw.len())
        })
        .ok_or_else(|| bad("the archive inside the file has no central directory"))?;
    let directory = || -> Option<(usize, usize, usize)> {
        let count = u16_at(raw, end + 10)?;
        let size = u32_at(raw, end + 12)?;
        let offset = u32_at(raw, end + 16)?;
        let locator = end.checked_sub(20).filter(|&at| at >= start);
        if count == u16::MAX || size == u32::MAX || offset == u32::MAX {
            if let Some(at) = locator.filter(|&at| u32_at(raw, at) == Some(ZIP64_LOCATOR_SIG)) {
                let relative = usize64_at(raw, at + 8)?;
                let at = [start.checked_add(relative)?, relative]
                    .into_iter()
                    .find(|&at| u32_at(raw, at) == Some(ZIP64_END_SIG))?;
                return Some((
                    usize64_at(raw, at + 32)?,
                    usize64_at(raw, at + 40)?,
                    usize64_at(raw, at + 48)?,
                ));
            }
        }
        Some((usize::from(count), size as usize, offset as usize))
    };
    let (count, size, offset) =
        directory().ok_or_else(|| bad("the archive central directory is damaged"))?;
    // Offsets count from the start of the archive; some writers count from the
    // start of the file.
    let base = [start, 0]
        .into_iter()
        .find(|base| {
            base.checked_add(offset).is_some_and(|at| {
                at.checked_add(size).is_some_and(|e| e <= raw.len())
                    && (count == 0 || u32_at(raw, at) == Some(ZIP_CENTRAL_SIG))
            })
        })
        .ok_or_else(|| bad("the archive central directory offset is invalid"))?;
    let central = &raw[base + offset..base + offset + size];
    let mut entries = Vec::new();
    let mut pos = 0;
    for _ in 0..count {
        let (entry, next) = read_entry(raw, start, central, pos)?;
        entries.push(entry);
        pos = next;
    }
    Ok(entries)
}

fn read_entry<'a>(
    raw: &'a [u8],
    start: usize,
    central: &[u8],
    pos: usize,
) -> Result<(Entry<'a>, usize), PurgeError> {
    let damaged = || bad("the archive central directory is damaged");
    let head = central
        .get(pos..)
        .and_then(|rest| rest.get(..46))
        .filter(|head| u32_at(head, 0) == Some(ZIP_CENTRAL_SIG))
        .ok_or_else(damaged)?;
    let short = |at| u16_at(head, at).unwrap_or_default();
    let long = |at| u32_at(head, at).unwrap_or_default();
    let (name_len, extra_len) = (usize::from(short(28)), usize::from(short(30)));
    let extra_at = pos + 46 + name_len;
    let next = extra_at + extra_len + usize::from(short(32));
    if next > central.len() {
        return Err(bad("a central directory record is truncated"));
    }
    // 32-bit fields that are full have their value in the ZIP64 extra field.
    let mut fields = [long(24), long(20), long(42)].map(|v| v as usize);
    let mut extra = &central[extra_at..extra_at + extra_len];
    while let (Some(tag), Some(size)) = (u16_at(extra, 0), u16_at(extra, 2)) {
        let Some(body) = extra.get(4..4 + usize::from(size)) else {
            break;
        };
        if tag == 1 {
            let mut at = 0;
            for field in fields.iter_mut().filter(|f| **f == u32::MAX as usize) {
                if let Some(value) = usize64_at(body, at) {
                    *field = value;
                    at += 8;
                }
            }
            break;
        }
        extra = &extra[4 + usize::from(size)..];
    }
    let [size, compressed_size, offset] = fields;
    let local = [start.checked_add(offset), Some(offset)]
        .into_iter()
        .flatten()
        .find(|&at| u32_at(raw, at) == Some(ZIP_LOCAL_SIG))
        .ok_or_else(|| bad("an archive entry has no local header"))?;
    let slices = || -> Option<(&'a [u8], &'a [u8])> {
        let name_at = local + 30;
        let name_end = name_at + usize::from(u16_at(raw, local + 26)?);
        let data_at = name_end + usize::from(u16_at(raw, local + 28)?);
        Some((
            raw.get(name_at..name_end)?,
            raw.get(data_at..data_at.checked_add(compressed_size)?)?,
        ))
    };
    let (raw_name, compressed) = slices().ok_or_else(|| bad("an archive entry is cut short"))?;
    let name = match std::str::from_utf8(raw_name) {
        Ok(name) => name.to_owned(),
        Err(_) => raw_name.iter().map(|&b| char::from(b)).collect(),
    };
    let entry = Entry {
        raw_name,
        name,
        flag: short(8) & !0x0008, // sizes are in the header, not after the data
        method: short(10),
        crc: long(16),
        size,
        internal_attr: short(36),
        compressed,
    };
    Ok((entry, next))
}

/// Header, archive and `model.dat` of a 2021+ file.
struct Input<'a> {
    header: &'a [u8],
    entries: Vec<Entry<'a>>,
    model: Vec<u8>,
}

fn find(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack.windows(needle.len()).position(|w| w == needle)
}

const VFF_MARKER: &[u8] = b"VFF\x08\x00\x01\x00";

fn read_input<'a>(raw: &'a [u8], label: &str) -> Result<Input<'a>, PurgeError> {
    let head = &raw[..raw.len().min(4096)];
    let start = find(head, ZIP_LOCAL)
        .filter(|_| find(head, VFF_MARKER).is_some())
        .ok_or_else(|| PurgeError::NotSupported(label.to_owned()))?;
    let entries = read_entries(raw, start)?;
    let named = |name: &str| entries.iter().find(|e| e.name == name);
    let (Some(model), Some(_)) = (named("model.dat"), named("meta/meta.dat")) else {
        return Err(bad("the file has no model.dat or no meta/meta.dat"));
    };
    if model.size as u64 >= LIMIT_32 {
        return Err(bad(
            "model.dat is 4 GiB or larger; the Python package can purge such a file",
        ));
    }
    let model = model.inflate()?;
    Ok(Input {
        header: &raw[..start],
        entries,
        model,
    })
}

/// The purged file: `header`, then `entries` with their bytes as they are,
/// except for a new `model.dat`.
fn write_archive(
    input: &Input<'_>,
    entries: &[&Entry<'_>],
    model: &[u8],
    notes: &mut Vec<String>,
) -> Result<Vec<u8>, PurgeError> {
    let too_large = || bad("the purged file would be 4 GiB or larger");
    let fits = |n: usize| {
        u32::try_from(n)
            .ok()
            .filter(|&n| n < u32::MAX)
            .ok_or_else(too_large)
    };
    let mut out = input.header.to_vec();
    let mut central = Vec::new();
    let mut crcs = Vec::with_capacity(entries.len());
    for entry in entries {
        let rewritten = (entry.name == "model.dat").then(|| deflate_raw(model, 6));
        let (flag, method, crc, size, data) = match &rewritten {
            Some(data) => (0, 8, crc32(model), model.len(), data.as_slice()),
            None => (
                entry.flag,
                entry.method,
                entry.crc,
                entry.size,
                entry.compressed,
            ),
        };
        let offset = fits(out.len() - input.header.len())?;
        // The part both headers share: flags to name length.
        let mut common = Vec::with_capacity(22);
        for v in [flag, method, 0, ZIP_DATE] {
            common.extend_from_slice(&v.to_le_bytes());
        }
        for v in [crc, fits(data.len())?, fits(size)?] {
            common.extend_from_slice(&v.to_le_bytes());
        }
        common.extend_from_slice(&(entry.raw_name.len() as u16).to_le_bytes());

        out.extend_from_slice(ZIP_LOCAL);
        out.extend_from_slice(&45u16.to_le_bytes()); // version needed
        out.extend_from_slice(&common);
        out.extend_from_slice(&(ZIP64_EXTRA.len() as u16).to_le_bytes());
        out.extend_from_slice(entry.raw_name);
        out.extend_from_slice(&ZIP64_EXTRA);
        out.extend_from_slice(data);

        central.extend_from_slice(&ZIP_CENTRAL_SIG.to_le_bytes());
        for v in [0u16, 20] {
            central.extend_from_slice(&v.to_le_bytes()); // made by, version needed
        }
        central.extend_from_slice(&common);
        for v in [0, 0, 0, entry.internal_attr, 0, 0] {
            central.extend_from_slice(&v.to_le_bytes()); // extra, comment, disk, attributes
        }
        central.extend_from_slice(&offset.to_le_bytes());
        central.extend_from_slice(entry.raw_name);
        crcs.push(crc);
    }
    let count = u16::try_from(entries.len()).map_err(|_| too_large())?;
    let central_at = fits(out.len() - input.header.len())?;
    let central_size = fits(central.len())?;
    out.extend_from_slice(&central);
    out.extend_from_slice(&ZIP_END_SIG.to_le_bytes());
    for v in [0, 0, count, count] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&central_size.to_le_bytes());
    out.extend_from_slice(&central_at.to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());

    let word_at = find(input.header, VFF_MARKER).map(|at| at + 9);
    match word_at.and_then(|at| Some((at, u32_at(input.header, at)?))) {
        Some((at, stored)) => {
            let old: Vec<u32> = input.entries.iter().map(|e| e.crc).collect();
            if integrity_word_from_crcs(&old) != stored {
                notes.push(
                    "the input's integrity word does not follow the known rule; \
                     the output's was written by that rule"
                        .to_owned(),
                );
            }
            out[at..at + 4].copy_from_slice(&integrity_word_from_crcs(&crcs).to_le_bytes());
        }
        None => notes.push("the file header has no integrity word; none was written".to_owned()),
    }
    Ok(out)
}

// ── Records ──────────────────────────────────────────────────────────────

/// A record's tag and payload.
type Field<'a> = (u16, &'a [u8]);

/// The records in `buf`, or `None` if they do not fill it exactly.
fn children(buf: &[u8]) -> Option<Vec<Field<'_>>> {
    let mut out = Vec::new();
    let mut rest = buf;
    while !rest.is_empty() {
        let (tag, size) = (u16_at(rest, 0)?, u32_at(rest, 2)? as usize);
        out.push((tag, rest.get(6..size.checked_add(6)?)?));
        rest = &rest[6 + size..];
    }
    Some(out)
}

/// The payload of the only record in `buf`, if it is a `tag`.
fn only_child(buf: &[u8], tag: u16) -> Option<Vec<Field<'_>>> {
    match children(buf)?[..] {
        [(t, body)] if t == tag => children(body),
        _ => None,
    }
}

fn pack(out: &mut Vec<u8>, tag: u16, payload: &[u8]) {
    out.extend_from_slice(&tag.to_le_bytes());
    // Never larger than the record it comes from, or than model.dat.
    out.extend_from_slice(&(payload.len() as u32).to_le_bytes());
    out.extend_from_slice(payload);
}

fn packed(tag: u16, payload: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(payload.len() + 6);
    pack(&mut out, tag, payload);
    out
}

/// A 1 to 8 byte little-endian id.
fn id_of(bytes: &[u8]) -> Option<u64> {
    if bytes.is_empty() || bytes.len() > 8 {
        return None;
    }
    Some(
        bytes
            .iter()
            .rev()
            .fold(0, |id, &b| (id << 8) | u64::from(b)),
    )
}

/// The id bytes of an entity with these fields.
fn direct_id<'a>(fields: &[Field<'a>]) -> Option<&'a [u8]> {
    fields.iter().find_map(|&(tag, body)| match tag {
        T_ENTITY => match children(body) {
            Some(sub) => sub
                .into_iter()
                .find(|&(t, b)| t == T_ENTITY_ID && id_of(b).is_some())
                .map(|(_, b)| b),
            None => id_of(body).map(|_| body),
        },
        T_ENTITY_ID => id_of(body).map(|_| body),
        _ => None,
    })
}

/// The id of a definition or material, which may lie in a base record. Broken
/// records after it do not matter.
fn nested_id(payload: &[u8], depth: usize) -> Option<u64> {
    if depth > 24 {
        return None;
    }
    let mut kids = Vec::new();
    let mut rest = payload;
    while let (Some(tag), Some(size)) = (u16_at(rest, 0), u32_at(rest, 2)) {
        let Some(body) = (size as usize)
            .checked_add(6)
            .and_then(|end| rest.get(6..end))
        else {
            break;
        };
        kids.push((tag, body));
        rest = &rest[6 + body.len()..];
    }
    let direct = kids.iter().find_map(|&(tag, body)| match tag {
        T_ENTITY_ID => id_of(body),
        T_ENTITY if u16_at(body, 0) == Some(T_ENTITY_ID) => {
            let size = u32_at(body, 2)? as usize;
            id_of(body.get(6..size.checked_add(6)?)?)
        }
        _ => None,
    });
    direct.or_else(|| {
        kids.iter()
            .filter(|(tag, _)| matches!(tag, 0x07D0 | 0x1388..=0x138D))
            .find_map(|(_, body)| nested_id(body, depth + 1))
    })
}

fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

/// Calls `found` with every position whose two bytes may be a tag, and the
/// bytes after it.
fn scan(buf: &[u8], mut found: impl FnMut(u16, &[u8])) {
    for w in 0..buf.len().saturating_sub(5) {
        found(u16::from_le_bytes([buf[w], buf[w + 1]]), &buf[w + 2..]);
    }
}

/// The id after a tag, from the bytes that follow it.
fn scanned_id(rest: &[u8]) -> Option<u64> {
    let size = u32_at(rest, 0).filter(|size| (1..=8).contains(size))?;
    id_of(rest.get(4..4 + size as usize)?)
}

/// The string after a tag, from the bytes that follow it.
fn scanned_text(rest: &[u8], longest: u32) -> Option<&[u8]> {
    let size = u32_at(rest, 0).filter(|size| (1..=longest).contains(size))?;
    rest.get(4..4 + size as usize)
}

/// What a stretch of the model data refers to.
#[derive(Default)]
struct Refs {
    definitions: BTreeSet<u64>,
    materials: BTreeSet<u64>,
    layers: BTreeSet<u64>,
    thumbnails: BTreeSet<String>,
    material_folders: BTreeSet<String>,
}

impl Refs {
    fn of(buf: &[u8], definitions_only: bool) -> Self {
        let mut refs = Refs::default();
        scan(buf, |tag, rest| match tag {
            0x1967 => refs.definitions.extend(scanned_id(rest)),
            _ if definitions_only => {}
            0x07D1 | 0x0DAF => refs.materials.extend(scanned_id(rest)),
            0x07D2 => refs.layers.extend(scanned_id(rest)),
            0x232A => {
                if let Some(path) = scanned_text(rest, 1024) {
                    let path = path.strip_prefix(b"./").unwrap_or(path);
                    if path.starts_with(b"thumbnails/") {
                        refs.thumbnails.insert(text(path));
                    }
                }
            }
            T_MATERIAL_FOLDER => refs
                .material_folders
                .extend(scanned_text(rest, 512).map(text)),
            _ => {}
        });
        refs
    }
}

impl AddAssign for Refs {
    fn add_assign(&mut self, other: Self) {
        self.definitions.extend(other.definitions);
        self.materials.extend(other.materials);
        self.layers.extend(other.layers);
        self.thumbnails.extend(other.thumbnails);
        self.material_folders.extend(other.material_folders);
    }
}

// ── Survey ───────────────────────────────────────────────────────────────

struct Definition<'a> {
    /// `None` for one whose id was not found. It is kept.
    id: Option<u64>,
    record: &'a [u8],
}

/// The definitions section and the containers around it.
struct DefinitionList<'a> {
    /// Whether 7117, 7017 and F901 begin with a size word.
    size_words: [bool; 3],
    items: Vec<Definition<'a>>,
}

struct Survey<'a> {
    model_size_word: bool,
    /// Top-level records before and after the definitions.
    before: Vec<Field<'a>>,
    after: Vec<Field<'a>>,
    list: Option<DefinitionList<'a>>,
    refs: BTreeMap<u64, Refs>,
    /// What the model itself refers to.
    root: Refs,
}

struct Container {
    /// As declared: may lie outside the file.
    end: usize,
    /// Where the payload starts, after the size word.
    body: usize,
    size_word: bool,
}

/// A container that may be larger than 4 GiB: a `0063` record at its start then
/// has the upper half of the size.
fn container(md: &[u8], pos: usize, expected: u16) -> Result<Container, PurgeError> {
    let (Some(tag), Some(low)) = (u16_at(md, pos), u32_at(md, pos + 2)) else {
        return Err(bad(format!("model data ends early at offset {pos}")));
    };
    if tag != expected {
        return Err(bad(format!(
            "expected record {expected:04x} at offset {pos}, found {tag:04x}"
        )));
    }
    let size_word = u16_at(md, pos + 6) == Some(T_SIZE_HIGH) && u32_at(md, pos + 8) == Some(4);
    let high = size_word
        .then(|| u32_at(md, pos + 12))
        .flatten()
        .unwrap_or(0);
    let size = (u64::from(high) << 32) | u64::from(low);
    let end = usize::try_from(size)
        .unwrap_or(usize::MAX)
        .saturating_add(pos + 6);
    Ok(Container {
        end,
        body: pos + if size_word { 16 } else { 6 },
        size_word,
    })
}

fn survey(md: &[u8], definitions_only: bool) -> Result<Survey<'_>, PurgeError> {
    let model = container(md, 0, T_MODEL)?;
    if model.end != md.len() {
        return Err(bad(format!(
            "the model data is {} bytes but its top record says {}; the file is damaged",
            md.len(),
            model.end
        )));
    }
    let mut out = Survey {
        model_size_word: model.size_word,
        before: Vec::new(),
        after: Vec::new(),
        list: None,
        refs: BTreeMap::new(),
        root: Refs::default(),
    };
    // The record at `pos` and the position after it.
    let record = |pos: usize, end: usize| -> Result<(u16, &[u8], usize), PurgeError> {
        let (Some(tag), Some(size)) = (u16_at(&md[..end], pos), u32_at(&md[..end], pos + 2)) else {
            return Err(bad(format!("model data ends early at offset {pos}")));
        };
        let next = (pos + 6).checked_add(size as usize);
        next.filter(|&next| next <= end)
            .map(|next| (tag, &md[pos + 6..next], next))
            .ok_or_else(|| {
                bad(format!(
                    "a record at offset {pos} declares more bytes than the file holds"
                ))
            })
    };
    let mut pos = model.body;
    while pos < model.end {
        if u16_at(md, pos) != Some(T_DEFINITIONS) {
            let (tag, body, next) = record(pos, model.end)?;
            // What only lists materials, tags and styles does not use them.
            if !matches!(tag, T_MATERIALS | T_LAYERS | T_STYLES) {
                let mut refs = Refs::of(body, definitions_only);
                if tag == T_SCENES {
                    refs.layers.clear(); // a scene hides tags, it does not use them
                }
                out.root += refs;
            }
            let section = match out.list {
                None => &mut out.before,
                Some(_) => &mut out.after,
            };
            section.push((tag, body));
            pos = next;
            continue;
        }
        if out.list.is_some() {
            return Err(bad("the file has two definition sections"));
        }
        let section = container(md, pos, T_DEFINITIONS)?;
        let wrapper = container(md, section.body, T_DEFINITION_WRAPPER)?;
        let list = container(md, wrapper.body, T_DEFINITION_LIST)?;
        if list.end != wrapper.end || wrapper.end != section.end || section.end > model.end {
            return Err(bad(
                "the definitions section holds more than the list of definitions",
            ));
        }
        let mut items = Vec::new();
        pos = list.body;
        while pos < list.end {
            let (tag, body, next) = record(pos, list.end)?;
            if tag != T_DEFINITION {
                return Err(bad(format!(
                    "unexpected record {tag:04x} in the list of definitions"
                )));
            }
            let id = nested_id(body, 0);
            let mut refs = Refs::of(body, definitions_only);
            match id {
                None => out.root += refs,
                Some(id) => {
                    refs.definitions.remove(&id);
                    if out.refs.insert(id, refs).is_some() {
                        return Err(bad(format!("two definitions share the id {id}")));
                    }
                }
            }
            items.push(Definition {
                id,
                record: &md[pos..next],
            });
            pos = next;
        }
        out.list = Some(DefinitionList {
            size_words: [list.size_word, wrapper.size_word, section.size_word],
            items,
        });
    }
    Ok(out)
}

impl<'a> Survey<'a> {
    /// The definitions placed in the model, directly or inside another one.
    fn used(&self) -> BTreeSet<u64> {
        let mut used = BTreeSet::new();
        let mut open: Vec<u64> = self.root.definitions.iter().copied().collect();
        while let Some(id) = open.pop() {
            if let Some(refs) = self.refs.get(&id) {
                if used.insert(id) {
                    open.extend(&refs.definitions);
                }
            }
        }
        used
    }

    fn definitions(&self) -> &[Definition<'a>] {
        self.list.as_ref().map_or(&[], |list| &list.items)
    }

    fn unused<'s>(&'s self, used: &'s BTreeSet<u64>) -> impl Iterator<Item = &'s Definition<'a>> {
        self.definitions()
            .iter()
            .filter(|d| d.id.is_some_and(|id| !used.contains(&id)))
    }
}

// ── Filters: each returns None for a layout it does not know ─────────────

#[derive(Default)]
struct Materials {
    payload: Vec<u8>,
    before: usize,
    removed: Vec<String>,
    kept: Vec<String>,
}

fn filter_materials(payload: &[u8], used: &BTreeSet<u64>) -> Option<Materials> {
    let manager = only_child(payload, T_MATERIAL_MANAGER)?;
    let selected: BTreeSet<u64> = manager
        .iter()
        .filter(|(tag, _)| *tag == T_MATERIAL_SELECTED)
        .filter_map(|(_, body)| id_of(body))
        .collect();
    let mut out = Materials::default();
    let mut kept_ids = BTreeSet::new();
    let mut lists = Vec::new();
    for &(_, body) in manager.iter().filter(|(tag, _)| *tag == T_MATERIAL_LIST) {
        let mut list = Vec::new();
        for (tag, record) in children(body)? {
            if tag != T_MATERIAL {
                pack(&mut list, tag, record);
                continue;
            }
            out.before += 1;
            let id = nested_id(record, 0);
            let (Some(fields), Some(id)) = (children(record), id) else {
                pack(&mut list, tag, record);
                kept_ids.extend(id);
                continue;
            };
            let field = |tag| fields.iter().find(|(t, _)| *t == tag).map(|(_, b)| *b);
            let folder = text(field(T_MATERIAL_FOLDER).unwrap_or_default());
            // Owner 0 is a paint material; others belong to a tag or an image.
            let paint = field(T_MATERIAL_OWNER) == Some(&[0]);
            if used.contains(&id) || selected.contains(&id) || !paint {
                pack(&mut list, tag, record);
                kept_ids.insert(id);
                out.kept.push(folder);
            } else {
                out.removed.push(folder);
            }
        }
        lists.push(list);
    }
    let mut lists = lists.iter();
    let mut rebuilt = Vec::new();
    for (tag, body) in manager {
        match tag {
            T_MATERIAL_LIST => pack(&mut rebuilt, tag, lists.next()?),
            // SketchUp refuses a file whose selected material is missing.
            T_MATERIAL_SELECTED if id_of(body).is_some_and(|id| !kept_ids.contains(&id)) => {}
            _ => pack(&mut rebuilt, tag, body),
        }
    }
    out.payload = packed(T_MATERIAL_MANAGER, &rebuilt);
    Some(out)
}

/// `raw` (runs of a length byte and an id) without the ids `keep` refuses, and
/// how many are left.
fn filter_ids(raw: &[u8], keep: impl Fn(u64) -> bool) -> Option<(Vec<u8>, usize)> {
    let (mut out, mut kept) = (Vec::with_capacity(raw.len()), 0);
    let mut rest = raw;
    while let Some(&size) = rest.first() {
        let run = rest.get(..1 + usize::from(size))?;
        if keep(id_of(&run[1..])?) {
            out.extend_from_slice(run);
            kept += 1;
        }
        rest = &rest[run.len()..];
    }
    Some((out, kept))
}

#[derive(Default)]
struct Layers {
    payload: Vec<u8>,
    before: usize,
    folders_before: usize,
    removed_ids: BTreeSet<u64>,
    folders_removed: usize,
    removed_folder_ids: BTreeSet<u64>,
    /// Archive folders of the removed and the kept tags' colours.
    removed_materials: Vec<String>,
    kept_materials: Vec<String>,
}

impl Layers {
    /// A tag folder without the removed tags and without empty folders, or an
    /// inner `None` when nothing is left of it.
    fn filter_folder(
        &mut self,
        body: &[u8],
        kept: &BTreeSet<u64>,
        depth: usize,
    ) -> Option<Option<Vec<u8>>> {
        if depth > 256 {
            return None;
        }
        let fields = children(body)?;
        let mut has_content = false;
        let mut rebuilt = Vec::new();
        for &(tag, value) in &fields {
            match tag {
                T_FOLDER_FOLDERS => {
                    let mut folders = Vec::new();
                    for (tag, body) in children(value)? {
                        if tag != T_FOLDER {
                            pack(&mut folders, tag, body);
                            has_content = true;
                        } else {
                            self.folders_before += 1;
                            if let Some(folder) = self.filter_folder(body, kept, depth + 1)? {
                                pack(&mut folders, tag, &folder);
                                has_content = true;
                            }
                        }
                    }
                    pack(&mut rebuilt, tag, &folders);
                }
                T_FOLDER_LAYERS => {
                    let (ids, count) = filter_ids(value, |id| kept.contains(&id))?;
                    has_content |= count > 0;
                    pack(&mut rebuilt, tag, &ids);
                }
                _ => {
                    // A folder with something unknown in it stays.
                    let known = matches!(tag, T_ENTITY | 0x3E81 | 0x3E82 | 0x3E85);
                    has_content |= !known && !value.is_empty();
                    pack(&mut rebuilt, tag, value);
                }
            }
        }
        if depth > 0 && !has_content {
            self.folders_removed += 1;
            self.removed_folder_ids
                .extend(direct_id(&fields).and_then(id_of));
            return Some(None);
        }
        Some(Some(rebuilt))
    }
}

fn material_folders(buf: &[u8]) -> Vec<String> {
    let mut out = Vec::new();
    scan(buf, |tag, rest| {
        if tag == T_MATERIAL_FOLDER {
            out.extend(scanned_text(rest, 512).map(text));
        }
    });
    out
}

fn filter_layers(payload: &[u8], used: &BTreeSet<u64>) -> Option<Layers> {
    let manager = only_child(payload, T_LAYER_MANAGER)?;
    let name_of = |fields: &[Field<'_>]| {
        let name = fields.iter().find(|(tag, _)| *tag == T_LAYER_NAME);
        name.map(|(_, body)| text(body)).unwrap_or_default()
    };
    // Layer0 (Untagged), or the first tag if none has that name.
    let mut untagged: Option<&[u8]> = None;
    let mut lists = Vec::new();
    for &(_, body) in manager.iter().filter(|(tag, _)| *tag == T_LAYER_LIST) {
        lists.push(children(body)?);
    }
    for &(_, record) in lists.iter().flatten().filter(|(tag, _)| *tag == T_LAYER) {
        let fields = children(record).unwrap_or_default();
        if let Some(id) = direct_id(&fields) {
            if untagged.is_none() || name_of(&fields) == "Layer0" {
                untagged = Some(id);
            }
        }
    }
    let untagged = untagged?;

    let mut out = Layers::default();
    let mut kept = BTreeSet::new();
    let mut filtered = Vec::new();
    for list in lists {
        let mut rebuilt = Vec::new();
        for (tag, record) in list {
            if tag != T_LAYER {
                pack(&mut rebuilt, tag, record);
                continue;
            }
            out.before += 1;
            let Some(fields) = children(record) else {
                pack(&mut rebuilt, tag, record);
                out.kept_materials.extend(material_folders(record));
                continue;
            };
            let folders = fields
                .iter()
                .filter(|(tag, _)| *tag == T_LAYER_MATERIAL)
                .flat_map(|(_, body)| material_folders(body));
            match direct_id(&fields).and_then(id_of) {
                Some(id)
                    if name_of(&fields) != "Layer0"
                        && Some(id) != id_of(untagged)
                        && !used.contains(&id) =>
                {
                    out.removed_ids.insert(id);
                    out.removed_materials.extend(folders);
                }
                id => {
                    pack(&mut rebuilt, tag, record);
                    kept.extend(id);
                    out.kept_materials.extend(folders);
                }
            }
        }
        filtered.push(rebuilt);
    }
    if kept.is_empty() {
        return None;
    }

    let mut filtered = filtered.iter();
    let mut rebuilt = Vec::new();
    for (tag, body) in manager {
        match tag {
            T_LAYER_LIST => pack(&mut rebuilt, tag, filtered.next()?),
            T_LAYER_ACTIVE if id_of(body).is_some_and(|id| !kept.contains(&id)) => {
                pack(&mut rebuilt, tag, untagged);
            }
            T_FOLDER_ROOT => {
                let mut roots = Vec::new();
                for (tag, body) in children(body)? {
                    if tag == T_FOLDER {
                        pack(&mut roots, tag, &out.filter_folder(body, &kept, 0)??);
                    } else {
                        pack(&mut roots, tag, body);
                    }
                }
                pack(&mut rebuilt, tag, &roots);
            }
            _ => pack(&mut rebuilt, tag, body),
        }
    }
    out.payload = packed(T_LAYER_MANAGER, &rebuilt);
    Some(out)
}

/// The fields of every scene in a scenes section.
fn scene_fields(payload: &[u8]) -> Vec<Field<'_>> {
    let mut level = children(payload).unwrap_or_default();
    for tag in [T_SCENE_MANAGER, T_SCENE_LIST, T_SCENE] {
        level = level
            .into_iter()
            .filter(|(t, _)| *t == tag)
            .flat_map(|(_, body)| children(body).unwrap_or_default())
            .collect();
    }
    level
}

/// A scenes section whose scenes no longer name what was removed.
fn filter_scenes(
    payload: &[u8],
    entities: &BTreeSet<u64>,
    layers: &BTreeSet<u64>,
    folders: &BTreeSet<u64>,
) -> Option<Vec<u8>> {
    /// The new payload of a field, or `None` to keep it.
    type Leaf<'a> = &'a dyn Fn(u16, &[u8]) -> Option<Vec<u8>>;
    fn rebuild(payload: &[u8], path: &[u16], leaf: Leaf<'_>) -> Option<Vec<u8>> {
        let mut out = Vec::with_capacity(payload.len());
        for (tag, body) in children(payload)? {
            match path.split_first() {
                Some((&step, rest)) if step == tag => {
                    pack(&mut out, tag, &rebuild(body, rest, leaf)?);
                }
                None => pack(&mut out, tag, leaf(tag, body).as_deref().unwrap_or(body)),
                _ => pack(&mut out, tag, body),
            }
        }
        Some(out)
    }
    let path = [T_SCENE_MANAGER, T_SCENE_LIST, T_SCENE];
    rebuild(payload, &path, &|tag, body| {
        let removed = match tag {
            T_SCENE_HIDDEN_ENTITIES => entities,
            T_SCENE_HIDDEN_LAYERS => layers,
            T_SCENE_HIDDEN_FOLDERS => folders,
            _ => return None,
        };
        filter_ids(body, |id| !removed.contains(&id)).map(|(ids, _)| ids)
    })
}

#[derive(Default)]
struct Styles {
    payload: Vec<u8>,
    before: usize,
    removed_count: usize,
    removed: Vec<String>,
    kept: Vec<String>,
}

fn filter_styles(payload: &[u8], scene_styles: &BTreeSet<u64>) -> Option<Styles> {
    let manager = only_child(payload, T_STYLE_MANAGER)?;
    let folder_of = |fields: &[Field<'_>]| {
        let folder = fields.iter().find(|(tag, _)| *tag == T_STYLE_FOLDER);
        folder.map(|(_, body)| text(body)).unwrap_or_default()
    };
    let mut out = Styles::default();
    let mut used = scene_styles.clone();
    for &(tag, body) in &manager {
        match tag {
            T_STYLE_ACTIVE => used.extend(id_of(body)),
            // The active style's working copy, with a folder of its own.
            T_STYLE_WORKING => out.kept.extend(
                children(body)
                    .unwrap_or_default()
                    .iter()
                    .filter(|(tag, _)| *tag == T_STYLE)
                    .map(|(_, style)| folder_of(&children(style).unwrap_or_default())),
            ),
            _ => {}
        }
    }
    if used.is_empty() {
        return None;
    }
    let mut rebuilt = Vec::new();
    for (tag, body) in manager {
        if tag != T_STYLE_LIST {
            pack(&mut rebuilt, tag, body);
            continue;
        }
        let mut list = Vec::new();
        for (tag, record) in children(body)? {
            if tag != T_STYLE {
                pack(&mut list, tag, record);
                continue;
            }
            out.before += 1;
            let fields = children(record).unwrap_or_default();
            let id = direct_id(&fields).and_then(id_of);
            if id.is_none_or(|id| used.contains(&id)) {
                pack(&mut list, tag, record);
                out.kept.push(folder_of(&fields));
            } else {
                out.removed_count += 1;
                out.removed.push(folder_of(&fields));
            }
        }
        pack(&mut rebuilt, tag, &list);
    }
    // Never leave a model without a style.
    if out.before > 0 && out.removed_count == out.before {
        return None;
    }
    out.payload = packed(T_STYLE_MANAGER, &rebuilt);
    Some(out)
}

// ── Archive folders ──────────────────────────────────────────────────────

/// The `name` of a `material.xml`, unescaped.
fn material_xml_name(xml: &str) -> Option<String> {
    let tag = find_open_tag(xml.as_bytes(), 0, "material", true)?;
    attr_opt(&xml.as_bytes()[tag.attrs], "name")
}

/// `%20` and the like decoded.
fn unquote(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        let hex = bytes
            .get(i + 1..i + 3)
            .filter(|h| bytes[i] == b'%' && h.iter().all(u8::is_ascii_hexdigit))
            .and_then(|h| std::str::from_utf8(h).ok())
            .and_then(|h| u8::from_str_radix(h, 16).ok());
        out.push(hex.unwrap_or(bytes[i]));
        i += if hex.is_some() { 3 } else { 1 };
    }
    text(&out)
}

/// The folders of `kind` (`materials/` or `styles/`) an XML file names, as
/// written and unquoted.
fn folders_in_xml(xml: &str, kind: &str) -> Vec<String> {
    let mut out = Vec::new();
    for (i, _) in xml.match_indices(kind) {
        let rest = &xml[i + kind.len()..];
        if let Some(end) = rest.find(['/', '"', '<', '>']) {
            if end > 0 && rest[end..].starts_with('/') {
                out.push(rest[..end].to_owned());
                out.push(unquote(&rest[..end]));
            }
        }
    }
    out
}

/// `X` of `materials/X/material.xml`.
fn folder_of_entry<'n>(name: &'n str, kind: &str, file: &str) -> Option<&'n str> {
    let folder = name.strip_prefix(kind)?.strip_suffix(file)?;
    let folder = folder.strip_suffix('/')?;
    (!folder.contains('/')).then_some(folder)
}

/// The archive folders to drop: those of removed records that no kept record
/// and no kept XML file names.
fn droppable(
    removed: &[String],
    kept: &BTreeSet<String>,
    xml: &BTreeMap<String, String>,
    kind: &str,
    by_name: bool,
) -> BTreeSet<String> {
    let mut drop = BTreeSet::new();
    for folder in removed.iter().filter(|f| !f.is_empty()) {
        if kept.contains(folder) {
            continue;
        }
        if !by_name || xml.contains_key(folder) {
            drop.insert(folder.clone());
            continue;
        }
        // No such folder: it may be the material's name instead.
        let mut named = xml
            .iter()
            .filter(|(_, xml)| material_xml_name(xml).as_ref() == Some(folder))
            .map(|(folder, _)| folder);
        if let (Some(only), None) = (named.next(), named.next()) {
            if !kept.contains(only) {
                drop.insert(only.clone());
            }
        }
    }
    let shared: BTreeSet<String> = xml
        .iter()
        .filter(|(folder, _)| !drop.contains(*folder))
        .flat_map(|(_, xml)| folders_in_xml(xml, kind))
        .collect();
    drop.retain(|folder| !shared.contains(folder));
    drop
}

// ── Entry points ─────────────────────────────────────────────────────────

/// Options of [`purge`] and [`purge_file`].
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct PurgeOptions {
    /// Only report what would be removed.
    pub dry_run: bool,
}

/// How much of a SketchUp 2021+ file is unused definitions, to decide whether
/// to [`purge`] it.
///
/// It finds the same unused definitions as a dry run, but does not look at
/// materials, tags, styles and thumbnails.
pub fn purge_check(data: &[u8]) -> Result<PurgeCheck, PurgeError> {
    check(data, "input")
}

/// [`purge_check`] of a file.
pub fn purge_check_file(path: impl AsRef<Path>) -> Result<PurgeCheck, PurgeError> {
    let path = path.as_ref();
    let mut check = check(&std::fs::read(path)?, &path.display().to_string())?;
    check.input_path = Some(path.to_owned());
    Ok(check)
}

fn check(data: &[u8], label: &str) -> Result<PurgeCheck, PurgeError> {
    let input = read_input(data, label)?;
    let survey = survey(&input.model, true)?;
    let used = survey.used();
    Ok(PurgeCheck {
        input_path: None,
        model_data_bytes: input.model.len() as u64,
        definitions: survey.definitions().len(),
        unused_definitions: survey.unused(&used).count(),
        unused_definition_bytes: survey.unused(&used).map(|d| d.record.len() as u64).sum(),
    })
}

/// Removes what nothing in the model uses from a SketchUp 2021+ file: component
/// and group definitions, paint materials, tags, empty tag folders, styles, and
/// the archive entries only those needed.
///
/// Returns the purged file, or `None` for a dry run, and what was removed.
/// `model.dat` must be smaller than 4 GiB.
pub fn purge(
    data: &[u8],
    options: &PurgeOptions,
) -> Result<(Option<Vec<u8>>, PurgeResult), PurgeError> {
    run(data, options, "input")
}

/// [`purge`] from file to file. `src` is never changed, and is refused as
/// `dst`; without a `dst` it is a dry run. `dst` is replaced only once the
/// purged file is complete.
pub fn purge_file(
    src: impl AsRef<Path>,
    dst: Option<&Path>,
    options: &PurgeOptions,
) -> Result<PurgeResult, PurgeError> {
    let src = src.as_ref();
    if let Some(dst) = dst {
        let same = match (src.canonicalize(), dst.canonicalize()) {
            (Ok(a), Ok(b)) => a == b,
            _ => src == dst,
        };
        if same {
            return Err(PurgeError::SameFile(dst.to_owned()));
        }
    }
    let options = PurgeOptions {
        dry_run: options.dry_run || dst.is_none(),
    };
    let data = std::fs::read(src)?;
    let (purged, mut result) = run(&data, &options, &src.display().to_string())?;
    result.input_path = Some(src.to_owned());
    result.output_path = dst.map(Path::to_owned);
    if let (Some(purged), Some(dst)) = (purged, dst) {
        let mut tmp = dst.as_os_str().to_owned();
        tmp.push(".purge-tmp");
        let tmp = PathBuf::from(tmp);
        let written = std::fs::write(&tmp, purged).and_then(|()| std::fs::rename(&tmp, dst));
        if let Err(e) = written {
            let _ = std::fs::remove_file(&tmp);
            return Err(e.into());
        }
    }
    Ok(result)
}

fn run(
    data: &[u8],
    options: &PurgeOptions,
    label: &str,
) -> Result<(Option<Vec<u8>>, PurgeResult), PurgeError> {
    let input = read_input(data, label)?;
    let survey = survey(&input.model, false)?;
    let used = survey.used();
    let mut result = PurgeResult {
        input_bytes: data.len() as u64,
        model_data_bytes_before: input.model.len() as u64,
        definitions_before: survey.definitions().len(),
        definitions_removed: survey.unused(&used).count(),
        definition_bytes_removed: survey.unused(&used).map(|d| d.record.len() as u64).sum(),
        ..Default::default()
    };

    let mut in_use = Refs::default();
    let root = &survey.root;
    let kept_refs = survey.refs.iter().filter(|(id, _)| used.contains(id));
    for refs in std::iter::once(root).chain(kept_refs.map(|(_, refs)| refs)) {
        in_use.materials.extend(&refs.materials);
        in_use.layers.extend(&refs.layers);
        in_use.thumbnails.extend(refs.thumbnails.iter().cloned());
    }
    let dropped_thumbnails: BTreeSet<&String> = survey
        .refs
        .iter()
        .filter(|(id, _)| !used.contains(id))
        .flat_map(|(_, refs)| &refs.thumbnails)
        .filter(|name| !in_use.thumbnails.contains(*name))
        .collect();

    // Every top-level record but the definitions, `None` where it stays.
    let sections: Vec<Field<'_>> = survey.before.iter().chain(&survey.after).copied().collect();
    let mut changed: Vec<Option<Vec<u8>>> = vec![None; sections.len()];
    let mut kept_folders = survey.root.material_folders.clone();
    let mut removed_folders = Vec::new();
    let mut removed_layers = BTreeSet::new();
    let mut removed_layer_folders = BTreeSet::new();
    for (&(tag, body), slot) in sections.iter().zip(&mut changed) {
        if tag == T_MATERIALS {
            let Some(materials) = filter_materials(body, &in_use.materials) else {
                result.notes.push(
                    "materials were left as they are: their record has an unknown layout"
                        .to_owned(),
                );
                kept_folders.extend(material_folders(body));
                continue;
            };
            result.materials_before += materials.before;
            result.materials_removed += materials.removed.len();
            kept_folders.extend(materials.kept);
            removed_folders.extend(materials.removed);
            *slot = Some(materials.payload);
        } else if tag == T_LAYERS {
            let Some(layers) = filter_layers(body, &in_use.layers) else {
                result.notes.push(
                    "tags were left as they are: their record has an unknown layout".to_owned(),
                );
                kept_folders.extend(material_folders(body));
                continue;
            };
            result.tags_before += layers.before;
            result.tags_removed += layers.removed_ids.len();
            result.tag_folders_before += layers.folders_before;
            result.tag_folders_removed += layers.folders_removed;
            removed_layers.extend(layers.removed_ids);
            removed_layer_folders.extend(layers.removed_folder_ids);
            kept_folders.extend(layers.kept_materials);
            removed_folders.extend(layers.removed_materials);
            *slot = Some(layers.payload);
        }
    }

    // Scenes: the styles they use, and what they hide that is now gone.
    let scenes = || sections.iter().filter(|(tag, _)| *tag == T_SCENES);
    let (mut scene_styles, mut hidden) = (BTreeSet::new(), BTreeSet::new());
    for (tag, body) in scenes().flat_map(|(_, body)| scene_fields(body)) {
        match tag {
            T_SCENE_STYLE => scene_styles.extend(id_of(body)),
            T_SCENE_HIDDEN_ENTITIES => {
                let mut rest = body;
                while let Some(run) = rest
                    .first()
                    .and_then(|&n| rest.get(..1 + usize::from(n)))
                    .filter(|run| id_of(&run[1..]).is_some())
                {
                    hidden.extend(id_of(&run[1..]));
                    rest = &rest[run.len()..];
                }
            }
            _ => {}
        }
    }
    let mut removed_entities = BTreeSet::new();
    if !hidden.is_empty() {
        for definition in survey.unused(&used) {
            scan(definition.record, |tag, rest| {
                if tag == T_ENTITY_ID {
                    removed_entities.extend(scanned_id(rest).filter(|id| hidden.contains(id)));
                }
            });
        }
    }
    if !(removed_entities.is_empty()
        && removed_layers.is_empty()
        && removed_layer_folders.is_empty())
    {
        for (&(tag, body), slot) in sections.iter().zip(&mut changed) {
            if tag == T_SCENES {
                *slot = filter_scenes(
                    body,
                    &removed_entities,
                    &removed_layers,
                    &removed_layer_folders,
                );
            }
        }
    }

    let mut kept_style_folders = BTreeSet::new();
    let mut removed_style_folders = Vec::new();
    for (&(tag, body), slot) in sections.iter().zip(&mut changed) {
        if tag != T_STYLES {
            continue;
        }
        let Some(styles) = filter_styles(body, &scene_styles) else {
            result.notes.push(
                "styles were left as they are: their record has an unknown layout".to_owned(),
            );
            continue;
        };
        result.styles_before += styles.before;
        result.styles_removed += styles.removed_count;
        kept_style_folders.extend(styles.kept);
        removed_style_folders.extend(styles.removed);
        *slot = Some(styles.payload);
    }

    let xml_files = |kind: &str, file: &str| -> Result<BTreeMap<String, String>, PurgeError> {
        let mut out = BTreeMap::new();
        for entry in &input.entries {
            if let Some(folder) = folder_of_entry(&entry.name, kind, file) {
                out.insert(folder.to_owned(), text(&entry.inflate()?));
            }
        }
        Ok(out)
    };
    let material_xml = xml_files("materials/", "material.xml")?;
    let style_xml = xml_files("styles/", "style.xml")?;
    let drop_materials = droppable(
        &removed_folders,
        &kept_folders,
        &material_xml,
        "materials/",
        true,
    );
    let drop_styles = droppable(
        &removed_style_folders,
        &kept_style_folders,
        &style_xml,
        "styles/",
        false,
    );
    let dropped = |name: &String| {
        let mut parts = name.splitn(3, '/');
        let drop = match (parts.next(), parts.next(), parts.next()) {
            (Some("materials"), Some(folder), Some(_)) => drop_materials.contains(folder),
            (Some("styles"), Some(folder), Some(_)) => drop_styles.contains(folder),
            _ => false,
        };
        drop || dropped_thumbnails.contains(name)
    };
    let kept_entries: Vec<&Entry<'_>> =
        input.entries.iter().filter(|e| !dropped(&e.name)).collect();
    result.archive_entries_removed = input.entries.len() - kept_entries.len();

    // Put model.dat together again, from the inside out.
    let mut parts = sections
        .iter()
        .zip(&changed)
        .map(|(&(tag, body), new)| (tag, new.as_deref().unwrap_or(body)));
    let size_word = |payload: usize, has_word: bool| payload + if has_word { 10 } else { 0 };
    let head = |out: &mut Vec<u8>, tag: u16, size: usize, has_word: bool| {
        // Purging only shrinks a model.dat that was below 4 GiB.
        out.extend_from_slice(&tag.to_le_bytes());
        out.extend_from_slice(&(size as u32).to_le_bytes());
        if has_word {
            pack(out, T_SIZE_HIGH, &[0; 4]);
        }
    };
    let mut payload = Vec::with_capacity(input.model.len());
    for (tag, body) in parts.by_ref().take(survey.before.len()) {
        pack(&mut payload, tag, body);
    }
    if let Some(list) = &survey.list {
        let is_kept = |d: &&Definition<'_>| d.id.is_none_or(|id| used.contains(&id));
        let kept = || list.items.iter().filter(is_kept);
        let [list_word, wrapper_word, section_word] = list.size_words;
        let records: usize = kept().map(|d| d.record.len()).sum();
        let list_size = size_word(records, list_word);
        let wrapper_size = size_word(6 + list_size, wrapper_word);
        let section_size = size_word(6 + wrapper_size, section_word);
        head(&mut payload, T_DEFINITIONS, section_size, section_word);
        head(
            &mut payload,
            T_DEFINITION_WRAPPER,
            wrapper_size,
            wrapper_word,
        );
        head(&mut payload, T_DEFINITION_LIST, list_size, list_word);
        for definition in kept() {
            payload.extend_from_slice(definition.record);
        }
    }
    for (tag, body) in parts {
        pack(&mut payload, tag, body);
    }
    let mut model = Vec::with_capacity(payload.len() + 16);
    let model_size = size_word(payload.len(), survey.model_size_word);
    head(&mut model, T_MODEL, model_size, survey.model_size_word);
    model.extend_from_slice(&payload);
    result.model_data_bytes_after = model.len() as u64;
    if options.dry_run {
        return Ok((None, result));
    }
    let out = write_archive(&input, &kept_entries, &model, &mut result.notes)?;
    result.written = true;
    result.output_bytes = Some(out.len() as u64);
    Ok((Some(out), result))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn material_names_come_from_the_material_element() {
        let xml = r#"<?xml?><mat:materials name="no"/><mat:material xmlns="x" filename="f" name="A &amp; B" type="0">"#;
        assert_eq!(material_xml_name(xml).as_deref(), Some("A & B"));
        assert_eq!(material_xml_name("<mat:material id=\"1\">"), None);
    }

    #[test]
    fn xml_folders_are_read_as_written_and_unquoted() {
        let xml = r#"<i path="materials/My%20Wood/a.png"/><j p="materials/x"/>"#;
        assert_eq!(folders_in_xml(xml, "materials/"), ["My%20Wood", "My Wood"]);
        assert_eq!(unquote("100%"), "100%");
    }

    #[test]
    fn report_numbers_have_separators() {
        assert_eq!(thousands(0), "0");
        assert_eq!(thousands(999), "999");
        assert_eq!(thousands(1_234_567), "1,234,567");
        assert_eq!(format_bytes(1023), "1023 B");
        assert_eq!(format_bytes(1536), "1.5 KB");
    }

    #[test]
    fn malformed_id_runs_are_refused() {
        assert_eq!(
            filter_ids(&[1, 5, 2, 0, 1], |id| id != 5),
            Some((vec![2, 0, 1], 1))
        );
        assert_eq!(filter_ids(&[0], |_| true), None);
        assert_eq!(filter_ids(&[9, 1, 1, 1, 1, 1, 1, 1, 1, 1], |_| true), None);
        assert_eq!(filter_ids(&[3, 1], |_| true), None);
    }
}
