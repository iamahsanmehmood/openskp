//! The VFF (2021+) reader: ZIP container, material/style XML, and the
//! model.dat record walk (`core.cpp`).
//!
//! What: collects raw metadata and geometry from VFF `model.dat`, with both
//! whole-model (`full_parse`) and visitor (`stream_parse`) entry points.
//!
//! Why: `stream_parse` materialises one `7C15` definition at a time so peak
//! memory follows the largest definition rather than the entire file.

use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use super::build_model::{build_model, definition, resolve_layers};
use super::bytes::{
    parse_flat, parse_tlv_recursive, tag_at, tlv_headers_slice, u32_at, wrapped_model_records,
    TlvHeader,
};
use super::geometry::{
    collect_definitions, collect_geometry, collect_layers_with_styles, collect_line_styles,
    collect_material_ids, collect_model_attribute_dictionaries, extract_attribute_dictionaries,
    SpanNode, TlvView,
};
use super::pages_dimensions::{
    assign_vff_annotations, find_page_node, has_vff_annotations, parse_camera, parse_pages,
    parse_shadow_info, scan_vertex_positions,
};
use super::strconv::{c_stod, c_stoi, c_stoll, c_stoul_digits};
use super::vff::{extract_version, is_legacy, read_meta_info, valid_header, MetaInfo};
use super::xml::{attr, attributes, find_element, find_open_tag, find_screenimage};
use super::{
    string_property, text, ErrorKind, RawDefinition, RawMaterial, RawParsed, RawStyle, RawTexture,
    TlvNode,
};
use crate::errors::SkpParseError;
use crate::legacy::parse_legacy;
use crate::model::{
    Color3, EntityId, ParsedAttrDict, ParsedAttrDictionaries, StyleItem, StyleWatermark, Vec3,
    ViewCamera,
};
use crate::observability::{
    emit_log, emit_progress, LogLevel, ParseOptions, ParseStage, PROGRESS_INTERVAL,
};
use crate::parser::{ModelHeader, SkpVisitor};
use crate::zip::{ZipArchive, ZipFileStat};

// ── ZIP access ──────────────────────────────────────────────────────────

struct Zip<'a> {
    z: ZipArchive<'a>,
    /// Entry names (C strings, as miniz reports them), directories excluded.
    names: Vec<Vec<u8>>,
    archive_len: u64,
}

// A ZIP entry's declared uncompressed size is untrusted central-directory
// metadata - it can be set independently of what the compressed stream
// actually decompresses to, and even when genuine, DEFLATE can expand highly
// compressible data by three orders of magnitude. Real production model.dat
// entries are observed at ~10x compression, so both limits below leave
// generous headroom for legitimate files while rejecting the kind of
// declared-size lie or extreme ratio a genuine file would never need.
const MAX_UNCOMPRESSED_ENTRY_BYTES: u64 = 16 * 1024 * 1024 * 1024; // 16 GB
const MAX_COMPRESSION_RATIO: u64 = 1000;
const RATIO_CHECK_THRESHOLD_BYTES: u64 = 1024 * 1024; // 1 MB

fn validate_entry_size(s: &ZipFileStat, archive_len: u64) -> Result<(), SkpParseError> {
    let declared = s.uncomp_size;
    if declared == 0 {
        return Ok(());
    }
    let name = s.filename_str();
    if declared > usize::MAX as u64 {
        return Err(SkpParseError::at_stage(
            format!(
                "ZIP entry '{name}' declares {declared} bytes, exceeding addressable memory limits"
            ),
            ParseStage::ZipExtract,
        ));
    }
    if declared > MAX_UNCOMPRESSED_ENTRY_BYTES {
        return Err(SkpParseError::at_stage(
            format!(
                "ZIP entry '{name}' declares {declared} bytes uncompressed, exceeding the \
                 {MAX_UNCOMPRESSED_ENTRY_BYTES}-byte safety ceiling"
            ),
            ParseStage::ZipExtract,
        ));
    }
    if declared >= RATIO_CHECK_THRESHOLD_BYTES {
        let compressed = s.comp_size.min(archive_len);
        if compressed == 0 || declared / compressed > MAX_COMPRESSION_RATIO {
            return Err(SkpParseError::at_stage(
                format!(
                    "ZIP entry '{name}' declares an implausible compression ratio ({declared} bytes from \
                     {} bytes compressed) - likely a decompression bomb",
                    s.comp_size
                ),
                ParseStage::ZipExtract,
            ));
        }
    }
    Ok(())
}

impl<'a> Zip<'a> {
    fn new(d: &'a [u8]) -> Result<Self, SkpParseError> {
        let z = ZipArchive::new(d).map_err(|e| {
            SkpParseError::at_stage("Invalid ZIP container", ParseStage::ZipExtract).with_cause(e)
        })?;
        let mut names = Vec::new();
        for i in 0..z.len() as u32 {
            if let Ok(s) = z.stat(i) {
                if !s.is_directory {
                    names.push(s.filename);
                }
            }
        }
        Ok(Zip {
            z,
            names,
            archive_len: d.len() as u64,
        })
    }

    /// The entry's bytes, `None` when it is missing or fails to extract; an
    /// error when its declared size fails the safety checks.
    fn get(&self, name: &[u8]) -> Result<Option<Vec<u8>>, SkpParseError> {
        let Some(i) = self.z.locate(name) else {
            return Ok(None);
        };
        let Ok(s) = self.z.stat(i) else {
            return Ok(None);
        };
        validate_entry_size(&s, self.archive_len)?;
        Ok(self.z.extract(i).ok())
    }
}

fn zip_offset(d: &[u8]) -> Option<usize> {
    let mut i = 0;
    while i + 4 <= d.len() && i < 4096 {
        if d[i] == b'P' && d[i + 1] == b'K' && d[i + 2] == 3 && d[i + 3] == 4 {
            return Some(i);
        }
        i += 1;
    }
    None
}

fn integer(s: &str, fallback: i32) -> i32 {
    if s.is_empty() {
        fallback
    } else {
        c_stoi(s).unwrap_or(fallback)
    }
}

fn number(s: &str, fallback: f64) -> f64 {
    if s.is_empty() {
        fallback
    } else {
        c_stod(s).unwrap_or(fallback)
    }
}

fn basename(s: &[u8]) -> Vec<u8> {
    match s.iter().rposition(|&c| c == b'/') {
        Some(p) => s[p + 1..].to_vec(),
        None => s.to_vec(),
    }
}

fn concat(parts: &[&[u8]]) -> Vec<u8> {
    parts.concat()
}

// ── XML entities ────────────────────────────────────────────────────────

/// Decodes the 5 predefined XML entities plus numeric character references
/// (`&#39;`, `&#x27;`) in a raw attribute value extracted without a real XML
/// parser. A real material name legitimately contains "<"/">" - SketchUp's own
/// "&lt;auto&gt;" default-material naming - so without this such names come
/// through still escaped. A single left-to-right pass, not five sequential
/// replacements: sequential replacement would double-decode "&amp;lt;" into
/// "<" instead of the correct "&lt;".
#[cfg(test)]
pub fn decode_xml_entities(value: &str) -> String {
    text(&decode_xml_entities_bytes(value.as_bytes()))
}

/// [`decode_xml_entities`] on raw bytes. Numeric references are UTF-8 encoded
/// with the C++'s byte arithmetic (a 64-bit `unsigned long`); one that
/// overflows is left as-is.
pub fn decode_xml_entities_bytes(v: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(v.len());
    let mut i = 0;
    while i < v.len() {
        if v[i] != b'&' {
            out.push(v[i]);
            i += 1;
            continue;
        }
        // &(lt|gt|amp|apos|quot|#[0-9]+|#[xX][0-9a-fA-F]+);
        let rest = &v[i + 1..];
        let named: [(&[u8], u8); 5] = [
            (b"lt", b'<'),
            (b"gt", b'>'),
            (b"amp", b'&'),
            (b"apos", b'\''),
            (b"quot", b'"'),
        ];
        if let Some(&(name, ch)) = named
            .iter()
            .find(|(n, _)| rest.starts_with(n) && rest.get(n.len()) == Some(&b';'))
        {
            out.push(ch);
            i += 1 + name.len() + 1;
            continue;
        }
        if rest.first() == Some(&b'#') {
            let (digits_at, hex) = match rest.get(1) {
                Some(b'x' | b'X') => (2, true),
                _ => (1, false),
            };
            let mut j = digits_at;
            while j < rest.len()
                && if hex {
                    rest[j].is_ascii_hexdigit()
                } else {
                    rest[j].is_ascii_digit()
                }
            {
                j += 1;
            }
            if j > digits_at && rest.get(j) == Some(&b';') {
                let whole = &v[i..i + 1 + j + 1];
                match c_stoul_digits(&rest[digits_at..j], if hex { 16 } else { 10 }) {
                    Some(cp) => encode_utf8_like_cpp(cp, &mut out),
                    None => out.extend_from_slice(whole), // malformed numeric reference - left as-is
                }
                i += 1 + j + 1;
                continue;
            }
        }
        out.push(b'&');
        i += 1;
    }
    out
}

fn encode_utf8_like_cpp(cp: u64, out: &mut Vec<u8>) {
    if cp <= 0x7F {
        out.push(cp as u8);
    } else if cp <= 0x7FF {
        out.push((0xC0 | (cp >> 6)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    } else if cp <= 0xFFFF {
        out.push((0xE0 | (cp >> 12)) as u8);
        out.push((0x80 | ((cp >> 6) & 0x3F)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    } else {
        out.push((0xF0 | (cp >> 18)) as u8);
        out.push((0x80 | ((cp >> 12) & 0x3F)) as u8);
        out.push((0x80 | ((cp >> 6) & 0x3F)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    }
}

// ── materials ───────────────────────────────────────────────────────────

fn strip_leading_rel_prefix(raw: &str) -> String {
    let normalized = raw.replace('\\', "/");
    let mut s = normalized.trim();
    loop {
        if let Some(rest) = s.strip_prefix("./") {
            s = rest;
        } else if let Some(rest) = s.strip_prefix('/') {
            s = rest;
        } else {
            break;
        }
    }
    s.to_owned()
}

fn material_xml(zip: &Zip, path: &[u8], xml: &[u8]) -> Result<Option<RawMaterial>, SkpParseError> {
    let Some(tag) = find_open_tag(xml, 0, "material", true) else {
        return Ok(None);
    };
    let a = &xml[tag.attrs];
    let mut out = RawMaterial {
        name: super::xml::attr_opt(a, "name").unwrap_or_else(|| "unknown".into()),
        ..Default::default()
    };
    out.r = integer(&attr(a, "colorRed"), 128);
    out.g = integer(&attr(a, "colorGreen"), 128);
    out.b = integer(&attr(a, "colorBlue"), 128);
    if attr(a, "useTrans") == "1" {
        out.transparency = (1.0 - number(&attr(a, "trans"), 0.0)).clamp(0.0, 1.0);
    }
    out.colorized = attr(a, "type") == "2";
    out.colorize_type = integer(&attr(a, "colorizeType"), 0);
    if let Some(tt) = find_open_tag(xml, 0, "texture", true) {
        let ta = &xml[tt.attrs];
        let avg_raw = attr(ta, "avgColor");
        let avg_trimmed = avg_raw.trim();
        let avg_color =
            if !avg_trimmed.is_empty() && avg_trimmed.bytes().all(|b| b.is_ascii_digit()) {
                avg_trimmed.parse::<u32>().ok().map(|v| {
                    [
                        (v & 0xFF) as u8,
                        ((v >> 8) & 0xFF) as u8,
                        ((v >> 16) & 0xFF) as u8,
                        ((v >> 24) & 0xFF) as u8,
                    ]
                })
            } else {
                None
            };
        let mut t = RawTexture {
            filename: attr(ta, "textureFilename"),
            x_scale: number(&attr(ta, "xScale"), 0.0),
            y_scale: number(&attr(ta, "yScale"), 0.0),
            data: None,
            avg_color,
        };
        let folder: &[u8] = match path.iter().rposition(|&c| c == b'/') {
            Some(s) => &path[..s],
            None => b"",
        };

        // 1. Image named by textureFilename.
        if !t.filename.is_empty() {
            let fn_clean = strip_leading_rel_prefix(&t.filename);
            let fn_candidates = [
                if folder.is_empty() {
                    t.filename.as_bytes().to_vec()
                } else {
                    concat(&[folder, b"/", t.filename.as_bytes()])
                },
                if folder.is_empty() || fn_clean.is_empty() {
                    fn_clean.as_bytes().to_vec()
                } else {
                    concat(&[folder, b"/", fn_clean.as_bytes()])
                },
                fn_clean.as_bytes().to_vec(),
            ];
            for cand in &fn_candidates {
                if !cand.is_empty() {
                    t.data = zip.get(cand)?;
                    if t.data.is_some() {
                        break;
                    }
                }
            }
        }

        // 2. <mat:images><mat:image path="..."> (same folder or another material's folder).
        if t.data.is_none() {
            let img_scope = match find_element(xml, 0, "images").and_then(|el| el.body) {
                Some(r) => &xml[r],
                None => xml,
            };
            let mut from = 0;
            while let Some(im) = find_open_tag(img_scope, from, "image", false) {
                let next_from = im.end.saturating_add(1).min(img_scope.len());
                if next_from <= from && from >= img_scope.len() {
                    break;
                }
                from = next_from;
                let ip = strip_leading_rel_prefix(&attr(&img_scope[im.attrs], "path"));
                if ip.is_empty() {
                    continue;
                }
                let ip_b = ip.as_bytes();
                let candidates = [
                    if folder.is_empty() {
                        ip_b.to_vec()
                    } else {
                        concat(&[folder, b"/", ip_b])
                    },
                    ip_b.to_vec(),
                ];
                for c in &candidates {
                    if !c.is_empty() {
                        t.data = zip.get(c)?;
                        if t.data.is_some() {
                            if t.filename.is_empty() {
                                t.filename = text(&basename(c));
                            }
                            break;
                        }
                    }
                }
                if t.data.is_some() {
                    break;
                }
            }
        }

        // 3. Folder fallback — never pick a file listed by <mat:pbrMR> or thumbnail.*.
        if t.data.is_none() {
            let mut excluded: BTreeSet<Vec<u8>> = BTreeSet::new();
            if let Some(pbr_body) = find_element(xml, 0, "pbrMR").and_then(|el| el.body) {
                let slice = &xml[pbr_body];
                let mut pos = 0;
                while let Some(lt_rel) = slice[pos..].iter().position(|&c| c == b'<') {
                    let lt = pos + lt_rel;
                    let Some(gt_rel) = slice[lt + 1..].iter().position(|&c| c == b'>') else {
                        break;
                    };
                    let gt = lt + 1 + gt_rel;
                    let tag_inner = &slice[lt + 1..gt];
                    if !tag_inner.starts_with(b"/") {
                        for key in ["path", "file_name"] {
                            let rel = strip_leading_rel_prefix(&attr(tag_inner, key));
                            if !rel.is_empty() {
                                let rb = rel.as_bytes();
                                excluded.insert(rb.to_vec());
                                if !folder.is_empty() {
                                    excluded.insert(concat(&[folder, b"/", rb]));
                                }
                            }
                        }
                    }
                    pos = gt + 1;
                }
            }

            let prefix = if folder.is_empty() {
                Vec::new()
            } else {
                concat(&[folder, b"/"])
            };
            for n in &zip.names {
                if !n.starts_with(&prefix) || n.as_slice() == path || n.ends_with(b"/") {
                    continue;
                }
                let base = basename(n);
                let base_low: Vec<u8> = base.iter().map(|c| c.to_ascii_lowercase()).collect();
                if base_low.ends_with(b".xml")
                    || base_low == b"thumbnail"
                    || base_low.starts_with(b"thumbnail.")
                {
                    continue;
                }
                if excluded.contains(n.as_slice()) || excluded.contains(base.as_slice()) {
                    continue;
                }
                t.data = zip.get(n)?;
                if t.data.is_some() {
                    if t.filename.is_empty() {
                        t.filename = text(&base);
                    }
                    break;
                }
            }
        }
        out.texture = Some(t);
    }
    Ok(Some(out))
}

// ── styles ──────────────────────────────────────────────────────────────

/// Watermarks of style.xml item 5001: `<screenimage>` entries, each naming its
/// image inside the SKP ZIP. Image bytes are filled in by the caller.
fn style_watermarks(wmlist: &[u8]) -> Vec<StyleWatermark> {
    let mut out = Vec::new();
    let mut from = 0;
    while let Some(m) = find_screenimage(wmlist, from) {
        from = m.end;
        let a = &wmlist[m.attrs.clone()];
        let mut w = StyleWatermark {
            attributes: attributes(a),
            ..Default::default()
        };
        w.attributes.remove("name");
        w.name = attr(a, "name");
        if w.name == "<MODEL SPACE>" {
            continue; // separator between under- and overlays
        }
        let body = m.body.map(|b| &wmlist[b]).unwrap_or(&[]);
        if let Some(im) = find_open_tag(body, 0, "image", true) {
            let ia = &body[im.attrs];
            w.image_path = attr(ia, "path");
            w.file_name = attr(ia, "file_name");
        }
        out.push(w);
    }
    out
}

fn style_xml(xml: &[u8]) -> Option<RawStyle> {
    let st = find_open_tag(xml, 0, "style", true)?;
    let sa = &xml[st.attrs];
    let mut o = RawStyle {
        name: attr(sa, "name"),
        description: attr(sa, "desc"),
        ..Default::default()
    };
    let mut from = 0;
    while let Some(item) = find_element(xml, from, "item") {
        from = item.end;
        let id = integer(&attr(&xml[item.attrs.clone()], "id"), -1);
        if id < 0 {
            continue;
        }
        let body = item.body.map(|b| &xml[b]).unwrap_or(&[]);
        let Some(v) = find_element(body, 0, "variant") else {
            continue;
        };
        let raw = v.body.map(|b| &body[b]).unwrap_or(&[]);
        let trimmed = trim_ws(raw);
        let it = StyleItem {
            r#type: integer(&attr(&body[v.attrs], "type"), 0),
            value: text(trimmed),
        };
        // Faces: 2002 front, 2003 back, as signed-int32 ABGR (R in the low
        // byte); variant type 4 in current SketchUp, 5 in older files. The
        // 4000-series items are background/sky/ground, not face colors.
        if id == 2002 || id == 2003 {
            if let Some(n) = c_stoll(&it.value) {
                let n = n as u32;
                let c = [n as u8, (n >> 8) as u8, (n >> 16) as u8];
                if id == 2002 {
                    o.front_color = Some(c);
                } else {
                    o.back_color = Some(c);
                }
            }
        }
        o.items.insert(id, it);
    }
    if let Some(wm) = o.items.get(&5001) {
        o.watermarks = style_watermarks(wm.value.as_bytes());
    }
    Some(o)
}

fn trim_ws(s: &[u8]) -> &[u8] {
    let ws = |c: &u8| matches!(c, b' ' | b'\t' | b'\r' | b'\n');
    let Some(first) = s.iter().position(|c| !ws(c)) else {
        return &[];
    };
    let last = s.iter().rposition(|c| !ws(c)).unwrap_or(first);
    &s[first..=last]
}

/// Style catalog (model.dat record 0602 > 7869). 7969 lists the model's
/// styles as 6C6B entries (DC05 > DE05 entity id, 6F6B name = the style's
/// folder under styles/), 7A69 holds the current style's id, 7B69 the
/// current style's working copy (its own 6C6B, folder "<name>_1"), and 7C69
/// is 1 when the current style was edited without updating it.
#[derive(Default)]
struct CurrentStyle {
    folder: String,
    working_copy: String,
    modified: bool,
}

fn current_style(catalog: &[u8]) -> CurrentStyle {
    fn field<'a>(entry: &'a [u8], tag: &str) -> Option<&'a [u8]> {
        parse_flat(entry)
            .into_iter()
            .find(|(t, _)| *t == tag)
            .map(|(_, v)| v)
    }
    let mut listed: Vec<(&[u8], String)> = Vec::new();
    let mut current_id: Option<&[u8]> = None;
    let mut out = CurrentStyle::default();
    for (tag, value) in parse_flat(catalog) {
        if tag == "7969" {
            for (t, entry) in parse_flat(value) {
                if t != "6C6B" {
                    continue;
                }
                let name = field(entry, "6F6B");
                let id = field(entry, "DC05").and_then(|ids| field(ids, "DE05"));
                if let (Some(name), Some(id)) = (name, id) {
                    listed.push((id, text(name)));
                }
            }
        } else if tag == "7A69" {
            current_id = Some(value);
        } else if tag == "7C69" {
            out.modified = !value.is_empty() && value[0] != 0;
        } else if tag == "7B69" {
            for (t, entry) in parse_flat(value) {
                if t == "6C6B" {
                    if let Some(name) = field(entry, "6F6B") {
                        out.working_copy = text(name);
                    }
                }
            }
        }
    }
    for (id, name) in listed {
        if current_id == Some(id) {
            out.folder = name;
        }
    }
    out
}

/// The model's current view (FA01 > 34BC); unset without eye and target.
fn view_camera(record: &[u8]) -> Option<ViewCamera> {
    let raw = parse_camera(record);
    let (eye, target) = (raw.eye?, raw.target?);
    let mut cam = ViewCamera {
        eye,
        target,
        ..Default::default()
    };
    if let Some(up) = raw.up {
        cam.up = up;
    }
    cam.fov = raw.fov;
    cam.parallel = raw.parallel;
    cam.ortho_height = raw.ortho_height;
    Some(cam)
}

fn tlv_walk_err(e: super::Error) -> SkpParseError {
    SkpParseError::at_stage(e.message.into_owned(), ParseStage::TlvWalk)
}

/// VFF model.dat wraps the file's definition list inside container tags
/// F901 -> 7017 -> 7117 -> 7C15. Unwrapping it into individual 7C15 headers
/// upfront bounds memory to one definition at a time (Python's
/// `_unwrap_definitions_container`, Issue #264).
fn unwrap_definitions_container(
    data: &[u8],
    offset: usize,
    size: usize,
) -> Result<Vec<TlvHeader>, SkpParseError> {
    let mut level = tlv_headers_slice(data, offset + 6, offset + 6 + size).map_err(tlv_walk_err)?;
    for expected in ["7017", "7117"] {
        let Some(h) = level
            .iter()
            .find(|h| tag_is(data, h.offset as usize, expected))
            .copied()
        else {
            return Ok(Vec::new());
        };
        let c_off = h.offset as usize;
        let c_size = h.size as usize;
        level = tlv_headers_slice(data, c_off + 6, c_off + 6 + c_size).map_err(tlv_walk_err)?;
    }
    Ok(level
        .into_iter()
        .filter(|h| tag_is(data, h.offset as usize, "7C15"))
        .collect())
}

fn model_records(data: &[u8]) -> Result<Vec<TlvHeader>, SkpParseError> {
    if let Some(wrapped) = wrapped_model_records(
        data.len() as u64,
        |p| u16::from_le_bytes([data[p as usize], data[p as usize + 1]]),
        |p| u32_at(data, p as usize + 2),
    ) {
        return Ok(wrapped);
    }
    let mut hs = tlv_headers_slice(data, 0, data.len()).map_err(tlv_walk_err)?;
    if hs.len() == 1 && data[hs[0].offset as usize] == 0xf4 && data[hs[0].offset as usize + 1] == 1
    {
        let off = hs[0].offset as usize;
        let sz = hs[0].size as usize;
        hs = tlv_headers_slice(data, off + 6, off + 6 + sz).map_err(tlv_walk_err)?;
    }
    let mut expanded = Vec::with_capacity(hs.len());
    for h in hs {
        if tag_is(data, h.offset as usize, "F901") {
            let defs = unwrap_definitions_container(data, h.offset as usize, h.size as usize)?;
            if !defs.is_empty() {
                expanded.extend(defs);
                continue;
            }
        }
        expanded.push(h);
    }
    Ok(expanded)
}

fn tag_is(data: &[u8], offset: usize, tag: &str) -> bool {
    tag_at(data, offset).is_ok_and(|t| t == tag)
}

// ── the parse ───────────────────────────────────────────────────────────

/// Reads a whole .skp buffer: legacy (pre-2021) files go to the legacy reader,
/// VFF files are read here.
pub fn full_parse(data: &[u8], o: &ParseOptions) -> Result<RawParsed, SkpParseError> {
    emit_log(
        o,
        LogLevel::Information,
        &format!("Parsing buffer ({} bytes)", data.len()),
    );
    if !valid_header(data) {
        return Err(SkpParseError::at_stage(
            "Not a valid SketchUp file (bad header magic)",
            ParseStage::Header,
        ));
    }
    if is_legacy(data) {
        emit_log(
            o,
            LogLevel::Debug,
            "Detected legacy MFC container; routing to legacy walker",
        );
        return parse_legacy(data, o);
    }
    let mut p = RawParsed {
        version: extract_version(data),
        ..Default::default()
    };
    let Some(off) = zip_offset(data) else {
        return Err(SkpParseError::at_stage(
            "No ZIP container found",
            ParseStage::ZipExtract,
        ));
    };
    let zip = Zip::new(&data[off..])?;

    let mut raw_materials = Vec::new();
    for n in &zip.names {
        if !(n.starts_with(b"materials/") && n.len() >= 12 && n.ends_with(b"material.xml")) {
            continue;
        }
        let Some(b) = zip.get(n)? else { continue };
        let Some(m) = material_xml(&zip, n, &b)? else {
            continue;
        };
        let folder_end = n[10..]
            .iter()
            .position(|&c| c == b'/')
            .map(|k| 10 + k)
            .unwrap_or(n.len());
        let folder = text(&n[10..folder_end]);
        raw_materials.push((folder, Arc::new(m)));
    }

    for n in &zip.names {
        if !(n.starts_with(b"styles/") && n.len() >= 9 && n.ends_with(b"style.xml")) {
            continue;
        }
        let Some(b) = zip.get(n)? else { continue };
        let Some(mut s) = style_xml(&b) else { continue };
        if n.len() > 17 {
            s.folder = text(&n[7..n.len() - 10]); // styles/<folder>/style.xml
        }
        // A style's own images sit in its folder ("./2.jpg"); the current
        // style's watermark images are at the ZIP root
        // ("watermarks/Watermark1.jpg").
        for w in &mut s.watermarks {
            let mut path = w.image_path.as_str();
            while let Some(rest) = path.strip_prefix("./") {
                path = rest;
            }
            let path = path.trim_start_matches('/');
            if path.is_empty() {
                continue;
            }
            for candidate in [format!("styles/{}/{}", s.folder, path), path.to_owned()] {
                w.image = zip.get(candidate.as_bytes())?;
                if w.image.is_some() {
                    break;
                }
            }
        }
        p.styles.push(s);
    }

    let Some(model) = zip.get(b"model.dat")? else {
        return Err(SkpParseError::at_stage(
            "model.dat not found in ZIP container",
            ParseStage::ZipExtract,
        ));
    };
    let hs = model_records(&model)?;

    // Vertex positions only anchor dimensions and texts to geometry; a model
    // with neither record needs no vertex index.
    let has_annotations = has_vff_annotations(&model);

    let mut vertex_positions: BTreeMap<String, Vec3> = BTreeMap::new();
    let mut layer_folder_to_name: BTreeMap<String, String> = BTreeMap::new();
    let mut page_node: Option<TlvNode> = None;
    let mut current = CurrentStyle::default();
    let mut model_properties = ParsedAttrDict::new();
    let mut line_styles: BTreeMap<EntityId, String> = BTreeMap::new();
    let mut layer_styles: BTreeMap<String, EntityId> = BTreeMap::new();
    let total = hs.len() as u64;

    for (i, h) in hs.iter().enumerate() {
        let i = i as u64;
        let mut tag = String::new();
        let step = (|| -> Result<bool, super::Error> {
            // Use checked conversions: on wasm32 a malformed or wrap-recovered
            // 32-bit length must not truncate into a smaller in-buffer range.
            let Some(rec_start) = usize::try_from(h.offset).ok() else {
                return Ok(false);
            };
            let Some(rec_size) = usize::try_from(h.size).ok() else {
                return Ok(false);
            };
            let Some(rec_end) = rec_start
                .checked_add(6)
                .and_then(|start| start.checked_add(rec_size))
            else {
                return Ok(false);
            };
            if rec_end > model.len() {
                return Ok(false);
            }
            // Definitions (`7C15`) are the only records big enough for the
            // full TLV tree to dominate parse memory (a single 22k-face
            // definition expands to over 550k nodes), so they are streamed in
            // place instead of materialised.
            if rec_start + 2 <= model.len()
                && model[rec_start] == 0x7c
                && model[rec_start + 1] == 0x15
            {
                tag = "7C15".to_owned();
                let record = SpanNode::try_new(&model, rec_start, rec_size, 0)?;
                collect_layers_with_styles(
                    std::iter::once(record),
                    &mut p.layer_id_to_name,
                    &mut p.layer_hidden,
                    &mut layer_styles,
                    Some(&mut layer_folder_to_name),
                )?;
                collect_line_styles(std::iter::once(record), &mut line_styles)?;
                collect_material_ids(std::iter::once(record), &mut p.material_id_to_name)?;
                collect_definitions(std::iter::once(record), &mut p.definitions)?;
                if has_annotations {
                    scan_vertex_positions(std::iter::once(record), &mut vertex_positions)?;
                }
                if page_node.is_none() {
                    if let Some(page) = find_page_node(record)? {
                        page_node = Some(TlvNode {
                            offset: 0,
                            size: page.payload().len() as u64,
                            tag: page.tag(),
                            children: Vec::new(),
                            payload: page.payload().to_vec(),
                        });
                    }
                }
                return Ok(true);
            }
            let one = parse_tlv_recursive(&model, rec_start, rec_end)?;
            let Some(first) = one.first() else {
                return Ok(false);
            };
            tag = first.tag.as_str().to_owned();
            // The model's current view: FA01 > 34BC.
            if first.tag == "FA01" {
                for (t, record) in parse_flat(&first.payload) {
                    if t == "BC34" {
                        p.camera = view_camera(record);
                    }
                }
            }
            // The model's shadow settings: 0402 > 9065.
            if first.tag == "0402" {
                for (t, record) in parse_flat(&first.payload) {
                    if t == "9065" {
                        p.shadow_info = parse_shadow_info(record);
                    }
                }
            }
            // The model's own behavior (the root's scale-grip mask):
            // 0E02 > 581B > 5A1B, as on a definition.
            if first.tag == "0E02" {
                for (t, behavior) in parse_flat(&first.payload) {
                    if t != "581B" {
                        continue;
                    }
                    for (field, v) in parse_flat(behavior) {
                        if field == "5A1B" && v.len() == 4 {
                            p.root.no_scale_mask = u32::from_le_bytes([v[0], v[1], v[2], v[3]]);
                        }
                    }
                }
            }
            // SketchUp's own model-info dictionary (name, description, ...).
            if first.tag == "0902" {
                let mut dicts = ParsedAttrDictionaries::new();
                extract_attribute_dictionaries(&first.payload, &mut dicts);
                if let Some(properties) = dicts.remove("ModelProperties") {
                    model_properties = properties;
                }
            }
            if first.tag == "0602" {
                for (t, catalog) in parse_flat(&first.payload) {
                    if t == "7869" {
                        current = current_style(catalog);
                    }
                }
            }
            collect_layers_with_styles(
                &one,
                &mut p.layer_id_to_name,
                &mut p.layer_hidden,
                &mut layer_styles,
                Some(&mut layer_folder_to_name),
            )?;
            collect_line_styles(&one, &mut line_styles)?;
            collect_material_ids(&one, &mut p.material_id_to_name)?;
            collect_definitions(&one, &mut p.definitions)?;
            if has_annotations {
                scan_vertex_positions(std::iter::once(first), &mut vertex_positions)?;
            }
            if page_node.is_none() {
                page_node = find_page_node(first)?.cloned();
            }
            if first.tag == "F601" {
                collect_geometry(&first.children, &mut p.root.builder)?;
                collect_model_attribute_dictionaries(first, &mut p.model_attribute_dicts)?;
                p.root.parsed_dictionaries = p.model_attribute_dicts.clone();
            }
            Ok(true)
        })();
        match step {
            Ok(true) => {}
            Ok(false) => {
                emit_log(
                    o,
                    LogLevel::Debug,
                    &format!("Failed to parse record at offset {}", h.offset),
                );
                continue;
            }
            Err(e) => {
                let msg = if e.kind == ErrorKind::DepthLimit {
                    e.message.to_string()
                } else {
                    "Failed while processing record".to_owned()
                };
                return Err(SkpParseError::with_context(
                    msg,
                    Some(ParseStage::TlvWalk),
                    Some(i),
                    Some(total),
                    Some(tag),
                    Some(h.offset),
                    None,
                    Some(Arc::new(e)),
                ));
            }
        }
        if i.is_multiple_of(PROGRESS_INTERVAL) || i + 1 == total {
            emit_progress(o, ParseStage::TlvWalk, i + 1, total);
        }
    }
    for s in &mut p.styles {
        s.active = !current.folder.is_empty() && s.folder == current.folder;
        s.modified = s.active && current.modified;
        s.working_copy = !current.working_copy.is_empty() && s.folder == current.working_copy;
    }
    // Units, name and description (meta/meta.dat) - VFF-only.
    let meta = match zip.get(b"meta/meta.dat") {
        Ok(Some(meta)) => read_meta_info(&meta),
        Ok(None) => MetaInfo::default(),
        Err(_) => {
            emit_log(
                o,
                LogLevel::Debug,
                "Failed to read units from meta/meta.dat",
            );
            MetaInfo::default()
        }
    };
    p.units = meta.units;
    p.model_name = meta
        .name
        .unwrap_or_else(|| string_property(&model_properties, "Name"));
    p.model_description = meta
        .description
        .unwrap_or_else(|| string_property(&model_properties, "Description"));
    match parse_pages(page_node.as_ref()) {
        Ok(pages) => p.pages = pages,
        Err(_) => emit_log(o, LogLevel::Debug, "Failed to parse pages"),
    }
    if has_annotations {
        assign_vff_annotations(&model, &vertex_positions, &mut p);
    }
    p.face_colors = model_face_colors(&model);
    p.color_by_tag = model_color_by_tag(&model);
    drop(model);
    for (layer_name, sid) in layer_styles {
        if let Some(ls_name) = line_styles.get(&sid) {
            p.layer_line_styles.insert(layer_name, ls_name.clone());
        }
    }
    let mut real_folders = BTreeSet::new();
    for folder in p.material_id_to_name.values() {
        real_folders.insert(folder.clone());
    }
    for (folder, m) in raw_materials {
        let exact_tag = layer_folder_to_name.get(&folder);
        let is_tag = (exact_tag.is_some() || m.name.starts_with("Layer_"))
            && !real_folders.contains(&folder);
        if is_tag {
            let tag_name = exact_tag.cloned().unwrap_or_else(|| m.name[6..].to_owned());
            if !p.layer_colors.contains_key(&tag_name) {
                p.layer_order.push(tag_name.clone());
            }
            let rgb = [m.r as u8, m.g as u8, m.b as u8];
            p.layer_colors.insert(tag_name.clone(), rgb);
            p.layer_hidden.entry(tag_name).or_insert(false);
        } else {
            p.add_material(Arc::clone(&m));
            if !folder.is_empty() {
                p.materials_by_folder.insert(folder, m);
            }
        }
    }
    if let std::collections::btree_map::Entry::Vacant(e) = p.layer_id_to_name.entry(1) {
        e.insert("Layer0".into());
        p.layer_default_id = Some(1);
    }
    if !p.layer_colors.contains_key("Layer0") {
        p.layer_order.push("Layer0".into());
        p.layer_colors.insert("Layer0".into(), [136, 136, 136]);
    }
    p.layer_hidden.entry("Layer0".into()).or_insert(false);
    emit_log(
        o,
        LogLevel::Information,
        &format!("Parse complete: {} defs", p.definitions.len()),
    );
    Ok(p)
}

fn record_error(e: super::Error, tag: String, h: &TlvHeader, i: u64, total: u64) -> SkpParseError {
    let msg = if e.kind == ErrorKind::DepthLimit {
        e.message.to_string()
    } else {
        "Failed while processing record".to_owned()
    };
    SkpParseError::with_context(
        msg,
        Some(ParseStage::TlvWalk),
        Some(i),
        Some(total),
        Some(tag),
        Some(h.offset),
        None,
        Some(Arc::new(e)),
    )
}

fn emit_buffered_model<V: SkpVisitor + ?Sized>(
    model: crate::model::SkpModel,
    visitor: &mut V,
) -> Result<(), SkpParseError> {
    let header = ModelHeader::from_model(&model);
    let root = model.root().clone();
    visitor.on_header(header)?;
    for (id, def) in model.definitions {
        visitor.on_definition(id, def)?;
    }
    visitor.on_root(root)
}

/// Streaming counterpart of [`full_parse`] + [`build_model`]: streams one
/// public [`crate::model::Definition`] per `7C15` record (built from the
/// borrowed [`SpanNode`] and dropped right after its callback) for
/// annotation-free 2021+ VFF files, and falls back to the buffered path for
/// classic MFC files (SketchUp 3–2020) and VFF files with `5BCC` dimension or
/// `55F0` text annotations so callback values stay identical.
pub(crate) fn stream_parse<V: SkpVisitor + ?Sized>(
    data: &[u8],
    o: &ParseOptions,
    visitor: &mut V,
) -> Result<(), SkpParseError> {
    emit_log(
        o,
        LogLevel::Information,
        &format!("Parsing buffer ({} bytes)", data.len()),
    );
    if !valid_header(data) {
        return Err(SkpParseError::at_stage(
            "Not a valid SketchUp file (bad header magic)",
            ParseStage::Header,
        ));
    }
    if is_legacy(data) {
        emit_log(
            o,
            LogLevel::Debug,
            "Detected legacy MFC container; routing to legacy walker",
        );
        let parsed = parse_legacy(data, o)?;
        return emit_buffered_model(build_model(parsed, o), visitor);
    }
    let Some(off) = zip_offset(data) else {
        return Err(SkpParseError::at_stage(
            "No ZIP container found",
            ParseStage::ZipExtract,
        ));
    };
    let zip = Zip::new(&data[off..])?;
    let mut p = RawParsed {
        version: extract_version(data),
        ..Default::default()
    };

    let mut raw_materials = Vec::new();
    for n in &zip.names {
        if !(n.starts_with(b"materials/") && n.len() >= 12 && n.ends_with(b"material.xml")) {
            continue;
        }
        let Some(b) = zip.get(n)? else { continue };
        let Some(m) = material_xml(&zip, n, &b)? else {
            continue;
        };
        let folder_end = n[10..]
            .iter()
            .position(|&c| c == b'/')
            .map(|k| 10 + k)
            .unwrap_or(n.len());
        let folder = text(&n[10..folder_end]);
        raw_materials.push((folder, Arc::new(m)));
    }

    for n in &zip.names {
        if !(n.starts_with(b"styles/") && n.len() >= 9 && n.ends_with(b"style.xml")) {
            continue;
        }
        let Some(b) = zip.get(n)? else { continue };
        let Some(mut s) = style_xml(&b) else { continue };
        if n.len() > 17 {
            s.folder = text(&n[7..n.len() - 10]);
        }
        for w in &mut s.watermarks {
            let mut path = w.image_path.as_str();
            while let Some(rest) = path.strip_prefix("./") {
                path = rest;
            }
            let path = path.trim_start_matches('/');
            if path.is_empty() {
                continue;
            }
            for candidate in [format!("styles/{}/{}", s.folder, path), path.to_owned()] {
                w.image = zip.get(candidate.as_bytes())?;
                if w.image.is_some() {
                    break;
                }
            }
        }
        p.styles.push(s);
    }

    let Some(model) = zip.get(b"model.dat")? else {
        return Err(SkpParseError::at_stage(
            "model.dat not found in ZIP container",
            ParseStage::ZipExtract,
        ));
    };
    // Annotation assignment needs the definitions graph and global vertex
    // index, so keep the buffered path for the rare annotated VFF file.
    // Callback values remain identical; the streaming win applies to the
    // annotation-free geometry that dominates large models.
    if has_vff_annotations(&model) {
        drop(model);
        let parsed = full_parse(data, o)?;
        return emit_buffered_model(build_model(parsed, o), visitor);
    }

    let hs = model_records(&model)?;
    let mut layer_folder_to_name: BTreeMap<String, String> = BTreeMap::new();
    let mut page_node: Option<TlvNode> = None;
    let mut current = CurrentStyle::default();
    let mut model_properties = ParsedAttrDict::new();
    let mut line_styles: BTreeMap<EntityId, String> = BTreeMap::new();
    let mut layer_styles: BTreeMap<String, EntityId> = BTreeMap::new();
    let total = hs.len() as u64;

    // Pass 1: metadata only (skip 7C15 geometry so its TLV tree is never
    // materialised), then emit the header before any definition.
    for (i, h) in hs.iter().enumerate() {
        let i = i as u64;
        let mut tag = String::new();
        let step = (|| -> Result<bool, super::Error> {
            let Some(rec_start) = usize::try_from(h.offset).ok() else {
                return Ok(false);
            };
            let Some(rec_size) = usize::try_from(h.size).ok() else {
                return Ok(false);
            };
            let Some(rec_end) = rec_start
                .checked_add(6)
                .and_then(|start| start.checked_add(rec_size))
            else {
                return Ok(false);
            };
            if rec_end > model.len() {
                return Ok(false);
            }
            if rec_start + 2 <= model.len()
                && model[rec_start] == 0x7c
                && model[rec_start + 1] == 0x15
            {
                tag = "7C15".to_owned();
                return Ok(true);
            }
            let one = parse_tlv_recursive(&model, rec_start, rec_end)?;
            let Some(first) = one.first() else {
                return Ok(false);
            };
            tag = first.tag.as_str().to_owned();
            if first.tag == "FA01" {
                for (t, record) in parse_flat(&first.payload) {
                    if t == "BC34" {
                        p.camera = view_camera(record);
                    }
                }
            }
            // The model's shadow settings: 0402 > 9065.
            if first.tag == "0402" {
                for (t, record) in parse_flat(&first.payload) {
                    if t == "9065" {
                        p.shadow_info = parse_shadow_info(record);
                    }
                }
            }
            if first.tag == "0E02" {
                for (t, behavior) in parse_flat(&first.payload) {
                    if t != "581B" {
                        continue;
                    }
                    for (field, v) in parse_flat(behavior) {
                        if field == "5A1B" && v.len() == 4 {
                            p.root.no_scale_mask = u32::from_le_bytes([v[0], v[1], v[2], v[3]]);
                        }
                    }
                }
            }
            if first.tag == "0902" {
                let mut dicts = ParsedAttrDictionaries::new();
                extract_attribute_dictionaries(&first.payload, &mut dicts);
                if let Some(properties) = dicts.remove("ModelProperties") {
                    model_properties = properties;
                }
            }
            if first.tag == "0602" {
                for (t, catalog) in parse_flat(&first.payload) {
                    if t == "7869" {
                        current = current_style(catalog);
                    }
                }
            }
            collect_layers_with_styles(
                &one,
                &mut p.layer_id_to_name,
                &mut p.layer_hidden,
                &mut layer_styles,
                Some(&mut layer_folder_to_name),
            )?;
            collect_line_styles(&one, &mut line_styles)?;
            collect_material_ids(&one, &mut p.material_id_to_name)?;
            if page_node.is_none() {
                page_node = find_page_node(first)?.cloned();
            }
            if first.tag == "F601" {
                collect_model_attribute_dictionaries(first, &mut p.model_attribute_dicts)?;
                p.root.parsed_dictionaries = p.model_attribute_dicts.clone();
            }
            Ok(true)
        })();
        match step {
            Ok(true) => {}
            Ok(false) => {
                emit_log(
                    o,
                    LogLevel::Debug,
                    &format!("Failed to parse record at offset {}", h.offset),
                );
                continue;
            }
            Err(e) => return Err(record_error(e, tag, h, i, total)),
        }
        if i.is_multiple_of(PROGRESS_INTERVAL) || i + 1 == total {
            emit_progress(o, ParseStage::TlvWalk, i + 1, total);
        }
    }

    for s in &mut p.styles {
        s.active = !current.folder.is_empty() && s.folder == current.folder;
        s.modified = s.active && current.modified;
        s.working_copy = !current.working_copy.is_empty() && s.folder == current.working_copy;
    }
    let meta = match zip.get(b"meta/meta.dat") {
        Ok(Some(meta)) => read_meta_info(&meta),
        Ok(None) => MetaInfo::default(),
        Err(_) => {
            emit_log(
                o,
                LogLevel::Debug,
                "Failed to read units from meta/meta.dat",
            );
            MetaInfo::default()
        }
    };
    p.units = meta.units;
    p.model_name = meta
        .name
        .unwrap_or_else(|| string_property(&model_properties, "Name"));
    p.model_description = meta
        .description
        .unwrap_or_else(|| string_property(&model_properties, "Description"));
    match parse_pages(page_node.as_ref()) {
        Ok(pages) => p.pages = pages,
        Err(_) => emit_log(o, LogLevel::Debug, "Failed to parse pages"),
    }
    p.face_colors = model_face_colors(&model);
    p.color_by_tag = model_color_by_tag(&model);
    for (layer_name, sid) in layer_styles {
        if let Some(ls_name) = line_styles.get(&sid) {
            p.layer_line_styles.insert(layer_name, ls_name.clone());
        }
    }
    let mut real_folders = BTreeSet::new();
    for folder in p.material_id_to_name.values() {
        real_folders.insert(folder.clone());
    }
    for (folder, m) in raw_materials {
        let exact_tag = layer_folder_to_name.get(&folder);
        let is_tag = (exact_tag.is_some() || m.name.starts_with("Layer_"))
            && !real_folders.contains(&folder);
        if is_tag {
            let tag_name = exact_tag.cloned().unwrap_or_else(|| m.name[6..].to_owned());
            if !p.layer_colors.contains_key(&tag_name) {
                p.layer_order.push(tag_name.clone());
            }
            let rgb = [m.r as u8, m.g as u8, m.b as u8];
            p.layer_colors.insert(tag_name.clone(), rgb);
            p.layer_hidden.entry(tag_name).or_insert(false);
        } else {
            p.add_material(Arc::clone(&m));
            if !folder.is_empty() {
                p.materials_by_folder.insert(folder, m);
            }
        }
    }
    if let std::collections::btree_map::Entry::Vacant(e) = p.layer_id_to_name.entry(1) {
        e.insert("Layer0".into());
        p.layer_default_id = Some(1);
    }
    if !p.layer_colors.contains_key("Layer0") {
        p.layer_order.push("Layer0".into());
        p.layer_colors.insert("Layer0".into(), [136, 136, 136]);
    }
    p.layer_hidden.entry("Layer0".into()).or_insert(false);

    let layer_names = p.layer_id_to_name.clone();
    let mut root_raw = std::mem::take(&mut p.root);
    let header_model = build_model(p, o);
    let header = ModelHeader::from_model(&header_model);
    drop(header_model);
    visitor.on_header(header)?;

    // Pass 2: stream one definition at a time from its 7C15 span; the public
    // Definition is moved into the callback and dropped before the next
    // record is read. Only the root definition is retained for on_root.
    for (i, h) in hs.iter().enumerate() {
        let i = i as u64;
        let mut tag = String::new();
        let step = (|| -> Result<Option<Vec<(EntityId, RawDefinition)>>, super::Error> {
            let Some(rec_start) = usize::try_from(h.offset).ok() else {
                return Ok(None);
            };
            let Some(rec_size) = usize::try_from(h.size).ok() else {
                return Ok(None);
            };
            let Some(rec_end) = rec_start
                .checked_add(6)
                .and_then(|start| start.checked_add(rec_size))
            else {
                return Ok(None);
            };
            if rec_end > model.len() {
                return Ok(None);
            }
            if rec_start + 2 <= model.len()
                && model[rec_start] == 0x7c
                && model[rec_start + 1] == 0x15
            {
                tag = "7C15".to_owned();
                let record = SpanNode::try_new(&model, rec_start, rec_size, 0)?;
                let mut defs = BTreeMap::new();
                collect_definitions(std::iter::once(record), &mut defs)?;
                return Ok(Some(defs.into_iter().collect()));
            }
            let one = parse_tlv_recursive(&model, rec_start, rec_end)?;
            let Some(first) = one.first() else {
                return Ok(None);
            };
            tag = first.tag.as_str().to_owned();
            let mut defs = BTreeMap::new();
            collect_definitions(&one, &mut defs)?;
            if first.tag == "F601" {
                collect_geometry(&first.children, &mut root_raw.builder)?;
            }
            Ok(Some(defs.into_iter().collect()))
        })();
        let defs = match step {
            Ok(Some(defs)) => defs,
            Ok(None) => {
                emit_log(
                    o,
                    LogLevel::Debug,
                    &format!("Failed to parse record at offset {}", h.offset),
                );
                continue;
            }
            Err(e) => return Err(record_error(e, tag, h, i, total)),
        };
        for (id, mut raw) in defs {
            resolve_layers(&mut raw, &layer_names, o);
            let def = definition(id, raw, &layer_names);
            visitor.on_definition(id, def)?;
        }
        if i.is_multiple_of(PROGRESS_INTERVAL) || i + 1 == total {
            emit_progress(o, ParseStage::TlvWalk, i + 1, total);
        }
    }
    resolve_layers(&mut root_raw, &layer_names, o);
    visitor.on_root(definition(0, root_raw, &layer_names))?;
    emit_log(o, LogLevel::Information, "Streaming parse complete");
    Ok(())
}

const FACE_FRONT_TAG: [u8; 6] = [0x5C, 0x73, 0x04, 0x00, 0x00, 0x00];
const FACE_BACK_TAG: [u8; 6] = [0x5D, 0x73, 0x04, 0x00, 0x00, 0x00];

fn model_face_colors(model_dat: &[u8]) -> Option<(Color3, Color3)> {
    let len = model_dat.len();
    let mut at = 0;
    while at + 20 <= len {
        if model_dat[at..at + 6] == FACE_FRONT_TAG && model_dat[at + 10..at + 16] == FACE_BACK_TAG {
            return Some((
                [model_dat[at + 6], model_dat[at + 7], model_dat[at + 8]],
                [model_dat[at + 16], model_dat[at + 17], model_dat[at + 18]],
            ));
        }
        at += 1;
    }
    None
}

fn model_color_by_tag(model_dat: &[u8]) -> bool {
    let len = model_dat.len();
    let mut at = 0;
    while at + 12 <= len {
        if model_dat[at] == 0xFB
            && model_dat[at + 1] == 0x01
            && model_dat[at + 6] == 0x3C
            && model_dat[at + 7] == 0x73
        {
            let outer_len = u32::from_le_bytes([
                model_dat[at + 2],
                model_dat[at + 3],
                model_dat[at + 4],
                model_dat[at + 5],
            ]) as usize;
            let inner_len = u32::from_le_bytes([
                model_dat[at + 8],
                model_dat[at + 9],
                model_dat[at + 10],
                model_dat[at + 11],
            ]) as usize;
            if outer_len >= 6 && outer_len - 6 == inner_len && inner_len <= len - (at + 12) {
                let mut p = at + 12;
                let end = p + inner_len;
                while p + 6 <= end {
                    let tag = u16::from_le_bytes([model_dat[p], model_dat[p + 1]]);
                    let sz = u32::from_le_bytes([
                        model_dat[p + 2],
                        model_dat[p + 3],
                        model_dat[p + 4],
                        model_dat[p + 5],
                    ]) as usize;
                    p += 6;
                    if sz > end - p {
                        break;
                    }
                    if tag == 0x7347 && sz == 1 && model_dat[p] <= 1 {
                        return model_dat[p] == 1;
                    }
                    p += sz;
                }
            }
        }
        at += 1;
    }
    false
}
