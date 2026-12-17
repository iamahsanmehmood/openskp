//! Legacy (pre-2021 MFC `CArchive`) reader: SketchUp 3 through 2020
//! (`legacy.cpp`).
//!
//! A classic .skp is one MFC object graph: every object is written in full
//! the first time anything points at it and back-referenced by its store-map
//! slot afterwards. The walk starts at the material manager (or, with no
//! materials, at the layer list), recovers the archive's absolute slot base,
//! then reads materials, layers, component definitions and the root entity
//! list in file order. Scenes are read from the document tail afterwards.
//!
//! Beyond the C++ reader this port also surfaces what the Python reader does
//! (`legacy.py`): each edge's own layer ([`GeometryBuilder::edge_layers`]),
//! each face's raw layer id ([`RawFace::layer_id`]) and attribute values with
//! their full SketchUp type (`Time`, `Length`, `Point3d`, `Vector3d`, nested
//! `Array`).

mod archive;
mod pages;
mod reader;
mod styles;

use std::collections::{BTreeMap, HashMap, HashSet};
use std::rc::Rc;
use std::sync::Arc;

use crate::errors::SkpParseError;
use crate::internal::{
    extract_version, read_f64, read_u16, read_u32, string_property, transform_point, Error,
    GeometryBuilder, RawArcFrame, RawDefinition, RawFace, RawFaceAttrs, RawFaceUv, RawInstance,
    RawMaterial, RawParsed, RawTexture, Result,
};
use crate::model::{
    stringify_attr_dict, stringify_attr_dictionaries, AttributeValue, CoEdge, Color3,
    ConstructionLine, ConstructionPoint, Dimension, EntityId, OrderedAttributeDict,
    OrderedAttributeDictList, ParsedAttrDict, ParsedAttrDictionaries, SectionPlane, TextEntity,
    Vec3, ViewCamera,
};
use crate::observability::{emit_log, emit_progress, LogLevel, ParseOptions, ParseStage};

pub use self::pages::scan_pages_for_layers;

use self::archive::{
    bootstrap_two_materials, probe_layer_anchor_bases, walk_with_bases, Archive, WalkResult,
};
use self::reader::{header_major, R};
#[cfg(test)]
use crate::model::ParsedAttribute;

// The trailing GUID looked plausible as a class-schema gate at first
// (CComponentInstance schema >= 5, CGroup schema >= 1), but it doesn't
// generalize: a v7 file's CComponentInstance reports schema 6, well above
// that threshold, yet has no GUID; CGroup reports schema 1 on every version
// tested (v3 through 2025), so a schema gate is always true for it and would
// force the read even on pre-2014 files. Forcing the 16-byte read anyway
// silently eats bytes belonging to the next sibling's own tag - the exact bug
// openskp#284/#310 root-caused in the Python reader. The file's own version
// number is the only signal that actually holds (matches Python's legacy.py
// `_read_instance`; openskp#391).
pub fn legacy_instance_has_guid(ver: i32) -> bool {
    ver >= 14
}

// SketchUp 3 (header "{3.0.x}") predates several fields every later file
// carries. The differences are gated on `ver < FIRST_V4` and were calibrated
// byte-by-byte on one real SketchUp-written V3 file (a synthetic model saved
// down through SketchUp's own version export) - not on a corpus - so they are
// exactly what that file proves and no more (openskp#284, #407; matches
// Python's legacy.py `_FIRST_V4`). SketchUp 4 and 5 have layout differences of
// their own (openskp#284): see FIRST_DIB_OBJECT, FIRST_NAMED_INSTANCE and the
// version checks in draw(), the CCamera/CThumbnail/CDimensionLinear/
// CComponentDefinition readers.
pub(crate) const FIRST_V4: i32 = 4;

// The texture image became a first-class CDib object (store-map slot, entity
// preamble) in SketchUp 6. SketchUp 3, 4 and 5 write it as a bare inline
// subtype/length/bytes record straight after the material's flag word.
pub(crate) const FIRST_DIB_OBJECT: i32 = 6;

// First version whose instances and groups carry a name string (SketchUp 3
// and 4 files have none; where the name is optional the reader checks for
// one).
pub(crate) const FIRST_NAMED_INSTANCE: i32 = 5;

// CCustomLineStyle was added with tag line styles in SketchUp 2019, which
// writes its entity preamble twice; SketchUp 2020 and later write it once.
pub(crate) const FIRST_SINGLE_PREAMBLE_LINE_STYLE: i32 = 20;

// ── decoded objects ──────────────────────────────────────────────────────

/// Which entity a decoded [`LegacyValue`] is (C++ `V::k`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default)]
pub enum LegacyKind {
    /// An object this port reads only to stay aligned (camera, thumbnail,
    /// font).
    #[default]
    None,
    Vertex,
    Edge,
    Curve,
    ArcCurve,
    EdgeUse,
    Loop,
    Face,
    Attrs,
    Dict,
    Layer,
    Material,
    Dib,
    Ftc,
    Image,
    Relationship,
    ConstructionLine,
    ConstructionPoint,
    SectionPlane,
    Dimension,
    Text,
    Definition,
    Instance,
}

/// One decoded entity of the MFC object graph (C++ `V`): material, layer,
/// component, edge, face, ... - `k` says which, and only the fields that kind
/// uses are filled.
/// One attached connection of a classic `CDimensionLinear`: the target entity
/// (vertex, edge, construction point/line, or face), its connection kind and
/// parameters, and the instance path from the dimension's owner down to the
/// target (outermost first).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyDimConnection {
    pub kind: u32,
    pub target: LegacyPathEntry,
    pub path: Vec<LegacyPathEntry>,
    pub params: Vec3,
}

/// A legacy dimension's decoded geometry, and the raw refs/connections of its
/// endpoints, resolved in the dimension's owner coordinates once the whole
/// archive is read.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyDimension {
    pub geometry: Dimension,
    pub connect1: Option<u64>,
    pub connect2: Option<u64>,
    pub connection1: Option<LegacyDimConnection>,
    pub connection2: Option<LegacyDimConnection>,
}

/// Raw face-UV anchor carried by a `conn_kind == 7` legacy `CText`, resolved
/// once the whole archive is read.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyFaceAnchor {
    pub face: u64,
    pub path: Vec<u64>,
    pub params: Vec3,
}

/// An instance on the path a classic annotation reaches its anchor through:
/// `walker` when `slot` is already the walker's (an instance the annotation
/// wrote in full), else a FILE store-map index, which can point forward and is
/// translated through the burn bands once the whole archive is read.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct LegacyPathEntry {
    pub slot: u64,
    pub walker: bool,
}

/// A legacy text annotation's decoded geometry and optional vertex/face ref.
/// One attached to a vertex stores no point: `vertex` is the vertex and
/// `vertex_path` the instances it is reached through, outermost first (empty
/// when the vertex is in the label's own entity list).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyText {
    pub geometry: TextEntity,
    pub vertex: Option<u64>,
    pub vertex_path: Vec<LegacyPathEntry>,
    pub face_anchor: Option<LegacyFaceAnchor>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct LegacyValue {
    pub k: LegacyKind,
    pub name: String,
    /// Definition only.
    pub description: String,
    pub label: String,
    pub line_style: String,
    pub text: String,
    /// Dimension only (boxed, so mesh vertices do not carry it).
    pub dimension: Option<Box<LegacyDimension>>,
    pub annotation_text: Option<Box<LegacyText>>,
    pub guid: String,
    pub xyz: Vec3,
    /// Construction line only: its normalized direction, and its bounded
    /// segment's start/end (unset when unbounded in that direction).
    pub direction: Vec3,
    pub start: Option<Vec3>,
    pub end: Option<Vec3>,
    pub plane: Vec<f64>,
    pub xf: Vec<f64>,
    pub uvf: Vec<f64>,
    pub uvb: Vec<f64>,
    pub front_projected: bool,
    pub back_projected: bool,
    pub front_projection: Option<Vec3>,
    pub back_projection: Option<Vec3>,
    pub v1: u64,
    pub v2: u64,
    /// Edge only: the slot of its parent Curve, and the curve itself on the
    /// edge that first points at it (a back-ref to a curve already read
    /// carries none).
    pub curve: Option<u64>,
    pub curve_value: Option<Rc<LegacyValue>>,
    /// Arc curve only.
    pub arc: RawArcFrame,
    pub edge: u64,
    pub def: u64,
    /// Slot of this entity's CAttributeContainer, or `None` when it has none
    /// (slot 0 is a legitimate slot, so it cannot double as "absent").
    pub attrs: Option<u64>,
    /// Dictionary (CAttributeNamed) only: its own typed key/value pairs.
    pub entries: ParsedAttrDict,
    pub typed_entries: Vec<(String, AttributeValue)>,
    pub tex_dib: u64,
    /// SketchUp 3-5: the texture image sits inline (bytes in `blob`), no
    /// store slot.
    pub inline_tex: bool,
    pub sense: bool,
    pub faces_camera: bool,
    pub shadows_face_sun: bool,
    pub no_scale_mask: u32,
    pub is_group: bool,
    pub colorized: bool,
    pub colorize_type: i32,
    pub mat: i32,
    pub back_mat: i32,
    pub layer: i32,
    pub hidden: i32,
    pub casts_shadows: i32,
    pub receives_shadows: i32,
    pub soft: i32,
    pub smooth: i32,
    pub r: i32,
    pub g: i32,
    pub b: i32,
    pub a: i32,
    pub opacity: f64,
    pub tw: f64,
    pub th: f64,
    pub tex_file: String,
    pub blob: Vec<u8>,
    pub loops: Vec<Rc<LegacyValue>>,
    pub uses: Vec<Rc<LegacyValue>>,
    pub ents: Vec<LegacyObject>,
}

impl Default for LegacyValue {
    fn default() -> Self {
        Self {
            k: LegacyKind::None,
            name: String::new(),
            description: String::new(),
            label: String::new(),
            line_style: String::new(),
            text: String::new(),
            dimension: None,
            annotation_text: None,
            guid: String::new(),
            xyz: [0.0; 3],
            direction: [0.0; 3],
            start: None,
            end: None,
            plane: Vec::new(),
            xf: Vec::new(),
            uvf: Vec::new(),
            uvb: Vec::new(),
            front_projected: false,
            back_projected: false,
            front_projection: None,
            back_projection: None,
            v1: 0,
            v2: 0,
            curve: None,
            curve_value: None,
            arc: RawArcFrame::default(),
            edge: 0,
            def: 0,
            attrs: None,
            entries: ParsedAttrDict::new(),
            typed_entries: Vec::new(),
            tex_dib: 0,
            inline_tex: false,
            sense: false,
            faces_camera: false,
            shadows_face_sun: false,
            no_scale_mask: 0,
            is_group: false,
            colorized: false,
            colorize_type: 0,
            mat: 0,
            back_mat: 0,
            layer: 0,
            hidden: 0,
            casts_shadows: 1,
            receives_shadows: 1,
            soft: 0,
            smooth: 0,
            r: 128,
            g: 128,
            b: 128,
            a: 255,
            opacity: 0.0,
            tw: 0.0,
            th: 0.0,
            tex_file: String::new(),
            blob: Vec::new(),
            loops: Vec::new(),
            uses: Vec::new(),
            ents: Vec::new(),
        }
    }
}

/// One object read off the archive (C++ `tuple<slot, class name, V>`): a null
/// reference has an empty `name`; a back-ref into the unwalked pre-model
/// region is named `"premodel"`, one into a burned connection-point band
/// `"reserved"`.
#[derive(Debug, Clone, PartialEq)]
pub struct LegacyObject {
    pub slot: u64,
    pub name: Rc<str>,
    pub v: Option<Rc<LegacyValue>>,
}

impl LegacyObject {
    pub(crate) fn null() -> Self {
        LegacyObject {
            slot: 0,
            name: Rc::from(""),
            v: None,
        }
    }
}

/// One legacy MFC archive slot-table entry: either a class declaration
/// (`cls`, `name`/`schema` identify the class, `v` unused) or a read object
/// (`v` holds its decoded value, possibly `None` for object kinds this port
/// doesn't decode). Public so [`scan_pages_for_layers`] is unit-testable
/// without the full archive type.
#[derive(Debug, Clone, PartialEq)]
pub struct LegacySlotEntry {
    pub cls: bool,
    pub name: Rc<str>,
    pub schema: i32,
    pub v: Option<Rc<LegacyValue>>,
}

impl Default for LegacySlotEntry {
    fn default() -> Self {
        LegacySlotEntry {
            cls: false,
            name: Rc::from(""),
            schema: 0,
            v: None,
        }
    }
}

/// A minimal view into an archive's slot-table bookkeeping - the only pieces
/// the page (scene) scanner needs. The real reader wraps its own archive's
/// tables; a test can hand-build just the entries a case needs.
pub struct LegacySlotTable<'a> {
    pub slots: &'a mut HashMap<u64, LegacySlotEntry>,
    pub class_slot: &'a mut HashMap<String, u64>,
    pub next: &'a mut u64,
}

impl LegacySlotTable<'_> {
    pub fn alloc(&mut self, e: LegacySlotEntry) -> u64 {
        let s = *self.next;
        *self.next += 1;
        self.slots.insert(s, e);
        s
    }
}

// ── dimension connection paths ───────────────────────────────────────────

// One entity-reference tag at `q`, advancing it: null, a plain 2-byte
// back-reference, or the 0x7fff big-tag escape. A "new object" form is an
// error here.
fn read_plain_entity_ref(d: &[u8], q: &mut usize) -> Result<Option<u64>> {
    if *q + 2 > d.len() {
        return Err(Error::runtime("legacy archive truncated"));
    }
    let tag = read_u16(d, *q)?;
    *q += 2;
    if tag == 0 {
        return Ok(None);
    }
    if tag == 0x7fff {
        if *q + 4 > d.len() {
            return Err(Error::runtime("legacy archive truncated"));
        }
        let big = read_u32(d, *q)?;
        *q += 4;
        if big & 0x8000_0000 != 0 {
            return Err(Error::runtime("entity ref is a new object"));
        }
        return Ok(Some(u64::from(big)));
    }
    if tag == 0xffff || tag & 0x8000 != 0 {
        return Err(Error::runtime("entity ref is a new object"));
    }
    Ok(Some(u64::from(tag)))
}

/// What follows a legacy linear dimension's connection ref (openskp#384 /
/// #412): `[entity ref][u32 n1][n1 refs][u32 n2][n2 refs]` - the instance
/// paths of the anchored entity.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct LegacyPathResult {
    pub extra: Option<u64>,
    pub first: Vec<Option<u64>>,
    pub second: Vec<Option<u64>>,
    /// Whether each entry of `first` / `second` was an object written in full.
    pub first_new: Vec<bool>,
    pub second_new: Vec<bool>,
    pub next: usize,
}

/// Whether the text whose font ends at `pos` is anchored to an entity: after
/// the two screen-fraction f64s comes the connection block, `[u32 type][u32 4]
/// [point3d]`, and a type other than 0 or 1 (2, 4, 5 and 7 seen; see
/// docs/dimension-record-notes.md) anchors the label. Matches Python's
/// `_anchored_connection`.
pub(crate) fn anchored_text_connection(d: &[u8], pos: usize) -> bool {
    if pos + 24 > d.len() || read_u32(d, pos + 20).ok() != Some(4) {
        return false;
    }
    read_u32(d, pos + 16).is_ok_and(|t| (2..=15).contains(&t))
}

/// A legacy definition's entity list, read by [`read_legacy_entity_list`]:
/// each item's slot and class name, and the offset just past the list.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
#[cfg(test)]
pub struct LegacyEntityListResult {
    pub items: Vec<(u64, String)>,
    pub next: usize,
}

/// Reads a legacy definition's entity list of `count` items at `pos`, with an
/// archive of SketchUp version `ver` over `slots`. Exposed, like
/// [`scan_pages_for_layers`], so the list's bookkeeping is unit-testable: an
/// instance a text label's connection path writes in full is one of the
/// list's items whether or not the list names it again.
#[cfg(test)]
pub fn read_legacy_entity_list(
    data: &[u8],
    pos: usize,
    ver: i32,
    count: u32,
    table: LegacySlotTable,
) -> Result<LegacyEntityListResult> {
    let mut ar = Archive::new(data, ver);
    ar.r.p = pos;
    ar.slots = std::mem::take(table.slots);
    ar.class_slot = std::mem::take(table.class_slot);
    ar.next = *table.next;
    let res = ar.entity_list(count, false);
    *table.slots = std::mem::take(&mut ar.slots);
    *table.class_slot = std::mem::take(&mut ar.class_slot);
    *table.next = ar.next;
    let items = res?
        .into_iter()
        .map(|o| (o.slot, o.name.to_string()))
        .collect();
    Ok(LegacyEntityListResult {
        items,
        next: ar.r.p,
    })
}

/// Reads a dimension connection's instance paths from `pos`.
/// `read_new_object(at)` is called for a path entry MFC wrote in full (the
/// first time anything pointed at it) and returns `(slot, position just past
/// the object)`.
///
/// A dimension on loose geometry has a null ref and two empty lists (ten zero
/// bytes, which the old fixed 42/82-byte blocks skipped); one anchored to a
/// vertex inside nested components carries a ref per component, and a
/// fixed-size read slid off the record by exactly those refs - silently
/// truncating the ROOT entity list after it. Matches Python's
/// `_connection_paths` (openskp#384; found again on a real SketchUp 2017
/// cabinet, #412).
pub fn legacy_connection_paths<F>(
    data: &[u8],
    pos: usize,
    mut read_new_object: F,
) -> Result<LegacyPathResult>
where
    F: FnMut(usize) -> Result<(u64, usize)>,
{
    let mut out = LegacyPathResult::default();
    let mut q = pos;
    out.extra = read_plain_entity_ref(data, &mut q)?;
    for list in 0..2 {
        if q + 4 > data.len() {
            return Err(Error::runtime("legacy archive truncated"));
        }
        let count = read_u32(data, q)?;
        q += 4;
        if count > 1000 {
            return Err(Error::runtime("implausible dimension path length"));
        }
        let (refs, written) = if list == 0 {
            (&mut out.first, &mut out.first_new)
        } else {
            (&mut out.second, &mut out.second_new)
        };
        for _ in 0..count {
            if q + 2 > data.len() {
                return Err(Error::runtime("legacy archive truncated"));
            }
            // MFC writes an object IN FULL the first time anything points at
            // it, so a path entry can be a whole NEW object (a dimension
            // serialized before the group it is anchored in). Read it like any
            // object so it is registered and the stream stays aligned.
            let tag = read_u16(data, q)?;
            let mut is_new = tag == 0xffff || (tag != 0x7fff && tag & 0x8000 != 0);
            if tag == 0x7fff {
                if q + 6 > data.len() {
                    return Err(Error::runtime("legacy archive truncated"));
                }
                is_new = read_u32(data, q + 2)? & 0x8000_0000 != 0;
            }
            if is_new {
                let (slot, next) = read_new_object(q)?;
                refs.push(Some(slot));
                q = next;
            } else {
                refs.push(read_plain_entity_ref(data, &mut q)?);
            }
            written.push(is_new);
        }
    }
    out.next = q;
    Ok(out)
}

// ── the SketchUp 2020 filler ─────────────────────────────────────────────

// Widest zero padding seen between the v20 filler's empty string and the
// count that follows it (9 and 13 bytes occur in real files; the ceiling
// leaves room without letting the probe wander into unrelated records).
pub(crate) const MAX_V20_FILLER_PAD: usize = 29;

/// Result of [`find_count_after_v20_filler`]: the recovered count and the
/// offset just past it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg(test)]
pub struct V20FillerHit {
    pub count: u32,
    pub next: usize,
}

/// Locates the count that follows a v20 filler record, given the offset the
/// bad count was read from. Pure byte logic, exposed for tests.
///
/// SketchUp 2020 (v20) writes an extra, undocumented record ahead of some
/// counts that v17 does not have, which leaves the reader a few bytes early
/// and makes it read garbage as the count. The filler is an empty UTF-16
/// string record followed by zero padding:
///
/// ```text
///   <ff fe ff> <u8 0>        empty string
///   <zero padding>           runs up to the real count
/// ```
///
/// Rather than hard-code an offset (the number of bytes before the marker
/// differs per call site), locate the marker in the short window ahead, then
/// take the first plausible u32 that follows the padding. Only the EMPTY-
/// string form counts as filler: a real string here would mean genuine data,
/// and moving the cursor past it would corrupt the parse.
///
/// Returns `None` when the bytes do not match the filler layout.
#[cfg(test)]
pub fn find_count_after_v20_filler(d: &[u8], count_pos: usize, limit: u32) -> Option<V20FillerHit> {
    let marker_at = find_v20_filler_marker(d, count_pos)?;
    // The count sits past a run of zero padding whose length varies per call
    // site (9 and 13 bytes both occur in real files), but always lands at
    // marker_at + 4 + pad with pad % 4 == 1. Step through those candidate
    // offsets and take the first plausible u32.
    //
    // Deliberately NOT "scan forward to the first non-zero byte": a count that
    // is an exact multiple of 256 has a 0x00 low byte, which such a scan
    // cannot tell apart from padding, so it would skip into the count and
    // misalign every later read. Probing whole u32s at 4-byte strides never
    // inspects an individual byte, so those counts round-trip correctly.
    for pad in (1..=MAX_V20_FILLER_PAD).step_by(4) {
        let at = marker_at + 4 + pad;
        if at + 4 > d.len() {
            break;
        }
        let count = u32::from_le_bytes([d[at], d[at + 1], d[at + 2], d[at + 3]]);
        if count > 0 && count <= limit {
            return Some(V20FillerHit {
                count,
                next: at + 4,
            });
        }
    }
    None
}

/// The SketchUp 2020 layout of a model with NO component definitions AND no
/// root entities. [`find_count_after_v20_filler`] cannot see it: behind the
/// filler (an empty string record, then 13 bytes of padding) the only count is
/// the ROOT entity count, and it is 0, which that search skips as "no count".
///
/// Returns the offset of that root count (so the caller can put the cursor
/// there and read the zero), or `None` when the bytes are not that layout: the
/// empty string record has to sit within 12 bytes of `count_pos`, and the 13
/// padding bytes and the count behind it have to be all zero.
pub fn find_empty_root_after_v20_filler(d: &[u8], count_pos: usize) -> Option<usize> {
    let marker_at = find_v20_filler_marker(d, count_pos)?;
    let root_count_at = marker_at + 4 + 13;
    if root_count_at + 4 > d.len() {
        return None;
    }
    d[marker_at + 3..root_count_at + 4]
        .iter()
        .all(|&b| b == 0)
        .then_some(root_count_at)
}

/// The empty-string filler marker in the 12 bytes from `count_pos`, or `None`
/// (also when the string there is not empty: that is real data).
pub(crate) fn find_v20_filler_marker(d: &[u8], count_pos: usize) -> Option<usize> {
    let mut i = count_pos;
    while i + 4 <= d.len() && i < count_pos + 12 {
        if d[i] == 255 && d[i + 1] == 254 && d[i + 2] == 255 {
            return if d[i + 3] != 0 { None } else { Some(i) };
        }
        i += 1;
    }
    None
}

// ── attribute values ─────────────────────────────────────────────────────

/// Decodes one typed `CAttributeNamed` value of type `type_tag` starting at
/// `pos`; returns the value and the offset just past it. Exposed for tests.
#[cfg(test)]
pub fn read_legacy_attribute_value(
    data: &[u8],
    pos: usize,
    type_tag: u8,
) -> Result<(ParsedAttribute, usize)> {
    let mut r = R::new(data, pos);
    let v = r.attr_value(type_tag)?;
    Ok((v, r.p))
}

// ── RawParsed assembly ───────────────────────────────────────────────────

fn add_edge(
    b: &mut GeometryBuilder,
    s: u64,
    e: &LegacyValue,
    slots: &HashMap<u64, LegacySlotEntry>,
    pids: &HashMap<u64, u64>,
) -> Result<()> {
    let id = s as EntityId;
    if b.edges.contains_key(&id) {
        return Ok(());
    }
    for vid in [e.v1, e.v2] {
        match slots.get(&vid) {
            Some(LegacySlotEntry { v: Some(v), .. }) if v.k == LegacyKind::Vertex => {
                b.vertices.insert(vid as EntityId, v.xyz);
            }
            other => {
                let got = other.map(|ent| &*ent.name).unwrap_or("missing");
                return Err(Error::runtime(format!(
                    "edge {s} vertex pointer {vid} resolved to {got}"
                )));
            }
        }
    }
    b.edges
        .insert(id, (Some(e.v1 as EntityId), Some(e.v2 as EntityId)));
    if let Some(edge_pids) = b.edge_pids.as_mut() {
        if let Some(&pid) = pids.get(&s) {
            if pid != 0 {
                edge_pids.insert(id, pid);
            }
        }
    }
    let f = (if e.soft != 0 { 8 } else { 0 })
        | (if e.smooth != 0 { 16 } else { 0 })
        | (if e.casts_shadows != 0 { 2 } else { 0 })
        | (if e.receives_shadows != 0 { 4 } else { 0 })
        | i32::from(e.hidden != 0);
    b.edge_flags.insert(id, f);
    // The edge's own layer, from the same drawbase a face's layer comes from
    // (Python's `_add_edge`): only a non-default id is stored, so "no layered
    // edge in this file" stays distinguishable from "not read".
    if e.layer != 0 {
        b.edge_layers.insert(id, EntityId::from(e.layer));
    }
    // The edge's parent Curve (the CCurve/CArcCurve slot) and, if that curve is
    // an analytic arc, its frame: it arrives on the edge that first references
    // the CArcCurve; every later edge on the arc back-refs it.
    if let Some(curve) = e.curve {
        b.edge_curves.insert(id, curve as EntityId);
        if let Some(cv) = &e.curve_value {
            if cv.k == LegacyKind::ArcCurve {
                b.arc_curves.insert(curve as EntityId, cv.arc);
            }
        }
    }
    Ok(())
}

// SketchUp's Dynamic Components extension stores its data in an attribute
// dictionary literally named "dynamic_attributes"; every named dictionary of
// the entity's CAttributeContainer is kept, keyed by its declared name.
fn extract_legacy_attribute_dictionaries(
    attrs_slot: Option<u64>,
    slots: &HashMap<u64, LegacySlotEntry>,
) -> ParsedAttrDictionaries {
    let mut out = ParsedAttrDictionaries::new();
    let Some(slot) = attrs_slot else { return out };
    let Some(LegacySlotEntry {
        v: Some(container), ..
    }) = slots.get(&slot)
    else {
        return out;
    };
    for ent in &container.ents {
        let Some(ev) = &ent.v else { continue };
        if ev.k != LegacyKind::Dict {
            continue;
        }
        out.insert(ev.name.clone(), ev.entries.clone());
    }
    out
}

fn extract_legacy_typed_attribute_dictionaries(
    attrs_slot: Option<u64>,
    slots: &HashMap<u64, LegacySlotEntry>,
) -> OrderedAttributeDictList {
    let mut out = OrderedAttributeDictList::new();
    let Some(slot) = attrs_slot else { return out };
    let Some(LegacySlotEntry {
        v: Some(container), ..
    }) = slots.get(&slot)
    else {
        return out;
    };
    for ent in &container.ents {
        let Some(ev) = &ent.v else { continue };
        if ev.k != LegacyKind::Dict {
            continue;
        }
        out.push(OrderedAttributeDict {
            name: ev.name.clone(),
            entries: ev.typed_entries.clone(),
        });
    }
    out
}

/// A guide's layer slot as text, resolved to the name later like a face's;
/// `""` for the default layer (slot 0).
fn guide_layer(layer: i32) -> String {
    if layer == 0 {
        String::new()
    } else {
        layer.to_string()
    }
}

fn face_anchor_local_point(
    fval: &LegacyValue,
    params: Vec3,
    slots: &HashMap<u64, LegacySlotEntry>,
) -> Option<Vec3> {
    let [c0, c1, c2] = params;
    if !c0.is_finite() || !c1.is_finite() || !c2.is_finite() {
        return None;
    }
    if fval.k != LegacyKind::Face || fval.plane.len() < 3 || fval.loops.is_empty() {
        return None;
    }
    let outer = &fval.loops[0];
    if outer.uses.len() < 3 {
        return None;
    }
    let (nx, ny, nz) = (fval.plane[0], fval.plane[1], fval.plane[2]);
    if !nx.is_finite() || !ny.is_finite() || !nz.is_finite() {
        return None;
    }
    let n_len = (nx * nx + ny * ny + nz * nz).sqrt();
    if !n_len.is_finite() || n_len < 1e-12 {
        return None;
    }
    let (nhx, nhy, nhz) = (nx / n_len, ny / n_len, nz / n_len);
    let mut pts = Vec::with_capacity(outer.uses.len());
    for u in &outer.uses {
        let LegacySlotEntry { v: Some(eval), .. } = slots.get(&u.edge)? else {
            return None;
        };
        if eval.k != LegacyKind::Edge {
            return None;
        }
        let vs = if u.sense { eval.v2 } else { eval.v1 };
        let LegacySlotEntry { v: Some(vval), .. } = slots.get(&vs)? else {
            return None;
        };
        if vval.k != LegacyKind::Vertex {
            return None;
        }
        let [px, py, pz] = vval.xyz;
        if !px.is_finite() || !py.is_finite() || !pz.is_finite() {
            return None;
        }
        pts.push([px, py, pz]);
    }
    if pts.len() < 3 {
        return None;
    }
    let [p0x, p0y, p0z] = pts[0];
    let mut uh = None;
    for p in &pts[1..] {
        let (dx, dy, dz) = (p[0] - p0x, p[1] - p0y, p[2] - p0z);
        let u_len = (dx * dx + dy * dy + dz * dz).sqrt();
        if u_len.is_finite() && u_len >= 1e-12 {
            uh = Some([dx / u_len, dy / u_len, dz / u_len]);
            break;
        }
    }
    let [uhx, uhy, uhz] = uh?;
    let vhx = nhy * uhz - nhz * uhy;
    let vhy = nhz * uhx - nhx * uhz;
    let vhz = nhx * uhy - nhy * uhx;
    let (mut u_min, mut u_max) = (0.0_f64, 0.0_f64);
    let (mut v_min, mut v_max) = (0.0_f64, 0.0_f64);
    for p in &pts[1..] {
        let (dx, dy, dz) = (p[0] - p0x, p[1] - p0y, p[2] - p0z);
        let du = dx * uhx + dy * uhy + dz * uhz;
        let dv = dx * vhx + dy * vhy + dz * vhz;
        if du < u_min {
            u_min = du;
        }
        if du > u_max {
            u_max = du;
        }
        if dv < v_min {
            v_min = dv;
        }
        if dv > v_max {
            v_max = dv;
        }
    }
    let su = c0 * (u_max - u_min);
    let sv = c1 * (v_max - v_min);
    let pt = [
        p0x + su * uhx + sv * vhx + c2 * nhx,
        p0y + su * uhy + sv * vhy + c2 * nhy,
        p0z + su * uhz + sv * vhz + c2 * nhz,
    ];
    if !pt[0].is_finite() || !pt[1].is_finite() || !pt[2].is_finite() {
        return None;
    }
    Some(pt)
}

fn resolve_legacy_face_anchor(
    anchor: &LegacyFaceAnchor,
    slots: &HashMap<u64, LegacySlotEntry>,
) -> Option<Vec3> {
    let LegacySlotEntry { v: Some(fval), .. } = slots.get(&anchor.face)? else {
        return None;
    };
    let mut pt = face_anchor_local_point(fval, anchor.params, slots)?;
    for &inst_slot in anchor.path.iter().rev() {
        let LegacySlotEntry { v: Some(ival), .. } = slots.get(&inst_slot)? else {
            return None;
        };
        if ival.k != LegacyKind::Instance || ival.xf.len() < 13 {
            return None;
        }
        pt = transform_point(&ival.xf, pt);
        if !pt[0].is_finite() || !pt[1].is_finite() || !pt[2].is_finite() {
            return None;
        }
    }
    Some(pt)
}

fn resolve_dimension_endpoint(conn: &LegacyDimConnection, ar: &Archive) -> Option<Vec3> {
    let find = |slot: Option<u64>, kind: LegacyKind| -> Option<&LegacyValue> {
        let e = ar.slots.get(&slot?)?;
        if e.cls {
            return None;
        }
        let v = e.v.as_deref()?;
        (v.k == kind).then_some(v)
    };
    let target_slot = if conn.target.walker {
        Some(conn.target.slot)
    } else {
        ar.translate_ref(conn.target.slot)
    };
    let target_entry = ar.slots.get(&target_slot?)?;
    if target_entry.cls {
        return None;
    }
    let target = target_entry.v.as_deref()?;
    let mut point = match conn.kind {
        2 => (target.k == LegacyKind::Vertex).then_some(target.xyz)?,
        3 => (target.k == LegacyKind::ConstructionPoint).then_some(target.xyz)?,
        4 | 5 => {
            if target.k != LegacyKind::Edge {
                return None;
            }
            let v1 = find(Some(target.v1), LegacyKind::Vertex)?;
            let v2 = find(Some(target.v2), LegacyKind::Vertex)?;
            let t = if conn.kind == 4 { 0.5 } else { conn.params[0] };
            if !t.is_finite() {
                return None;
            }
            [
                v1.xyz[0] + t * (v2.xyz[0] - v1.xyz[0]),
                v1.xyz[1] + t * (v2.xyz[1] - v1.xyz[1]),
                v1.xyz[2] + t * (v2.xyz[2] - v1.xyz[2]),
            ]
        }
        6 => {
            if target.k != LegacyKind::ConstructionLine || !conn.params[0].is_finite() {
                return None;
            }
            let t = conn.params[0];
            [
                target.xyz[0] + t * target.direction[0],
                target.xyz[1] + t * target.direction[1],
                target.xyz[2] + t * target.direction[2],
            ]
        }
        7 => face_anchor_local_point(target, conn.params, &ar.slots)?,
        _ => return None,
    };
    if !point[0].is_finite() || !point[1].is_finite() || !point[2].is_finite() {
        return None;
    }
    for entry in conn.path.iter().rev() {
        let slot = if entry.walker {
            Some(entry.slot)
        } else {
            ar.translate_ref(entry.slot)
        };
        let instance = find(slot, LegacyKind::Instance)?;
        if instance.xf.len() < 12 {
            return None;
        }
        point = transform_point(&instance.xf, point);
        if !point[0].is_finite() || !point[1].is_finite() || !point[2].is_finite() {
            return None;
        }
    }
    Some(point)
}

/// The point of the vertex a classic text label is attached to, in the space of
/// the entity list the label is in: the vertex's own point, taken out through
/// the instances of the label's path. `None` when the label is attached to no
/// vertex, or the path can't be followed.
fn attached_text_point(text: &LegacyText, ar: &Archive) -> Option<Vec3> {
    let find = |slot: Option<u64>, kind: LegacyKind| -> Option<&LegacyValue> {
        let e = ar.slots.get(&slot?)?;
        if e.cls {
            return None;
        }
        let v = e.v.as_deref()?;
        (v.k == kind).then_some(v)
    };
    let mut point = find(text.vertex, LegacyKind::Vertex)?.xyz;
    for entry in text.vertex_path.iter().rev() {
        let slot = if entry.walker {
            Some(entry.slot)
        } else {
            ar.translate_ref(entry.slot)
        };
        let instance = find(slot, LegacyKind::Instance)?;
        if instance.xf.len() < 12 {
            return None;
        }
        point = transform_point(&instance.xf, point);
    }
    Some(point)
}

fn fill(b: &mut GeometryBuilder, ents: &[LegacyObject], ar: &Archive) -> Result<()> {
    let slots = &ar.slots;
    let pids = &ar.pids;
    for x in ents {
        let s = x.slot;
        let Some(v) = &x.v else { continue };
        match v.k {
            LegacyKind::Edge => add_edge(b, s, v, slots, pids)?,
            LegacyKind::ArcCurve => {
                b.arc_curves.insert(s as EntityId, v.arc);
            }
            LegacyKind::Face => {
                let mut f = RawFace {
                    normal: [v.plane[0], v.plane[1], v.plane[2]],
                    material_id: (v.mat != 0).then_some(EntityId::from(v.mat)),
                    back_material_id: (v.back_mat != 0).then_some(EntityId::from(v.back_mat)),
                    hidden: v.hidden != 0,
                    // The drawbase's own layer id (Python's `face['layer']`):
                    // always present in a classic record, 0 for the default.
                    layer_id: Some(EntityId::from(v.layer)),
                    persistent_id: pids.get(&s).copied().unwrap_or(0),
                    ..Default::default()
                };
                for lp in &v.loops {
                    let mut co = Vec::new();
                    for u in &lp.uses {
                        if let Some(LegacySlotEntry { v: Some(ev), .. }) = slots.get(&u.edge) {
                            add_edge(b, u.edge, ev, slots, pids)?;
                            co.push(CoEdge {
                                edge_id: u.edge as EntityId,
                                orientation: if u.sense { -1 } else { 1 },
                            });
                        }
                    }
                    f.loops.push_loop(co);
                }
                // A positioned/photo-fitted texture mapping
                // (CFaceTextureCoords) lives as a child of this face's
                // attribute container, alongside any CAttributeNamed
                // dictionaries.
                if let Some(LegacySlotEntry {
                    v: Some(container), ..
                }) = v.attrs.and_then(|a| slots.get(&a))
                {
                    for ent in &container.ents {
                        let Some(ev) = &ent.v else { continue };
                        if ev.k != LegacyKind::Ftc {
                            continue;
                        }
                        let mut face_uv = RawFaceUv {
                            projected: ev.front_projected,
                            projected_back: ev.back_projected,
                            ..Default::default()
                        };
                        if let Ok(m) = <[f64; 9]>::try_from(ev.uvf.as_slice()) {
                            face_uv.transform = Some(m);
                        }
                        if let Ok(m) = <[f64; 9]>::try_from(ev.uvb.as_slice()) {
                            face_uv.transform_back = Some(m);
                        }
                        face_uv.projection = ev.front_projection;
                        face_uv.projection_back = ev.back_projection;
                        if !face_uv.is_empty() {
                            f.uv = Some(Box::new(face_uv));
                        }
                        // SketchUp (and our 2021+ reader) uses the first
                        // CFaceTextureCoords record when a face carries more than one.
                        break;
                    }
                }
                let attrs = RawFaceAttrs {
                    attribute_dicts: extract_legacy_attribute_dictionaries(v.attrs, slots),
                    typed_attribute_dicts: extract_legacy_typed_attribute_dictionaries(
                        v.attrs, slots,
                    ),
                };
                if !attrs.is_empty() {
                    f.attribute = Some(Box::new(attrs));
                }
                b.add_face(s as EntityId, f);
            }
            LegacyKind::Instance => {
                let dicts = extract_legacy_attribute_dictionaries(v.attrs, slots);
                let typed_dicts = extract_legacy_typed_attribute_dictionaries(v.attrs, slots);
                let properties = dicts
                    .get("dynamic_attributes")
                    .map(stringify_attr_dict)
                    .unwrap_or_default();
                b.instances.push(RawInstance {
                    id: pids.get(&s).map(|&p| p as EntityId),
                    name: v.name.clone(),
                    ref_idx: Some(v.def as EntityId),
                    matrix: v.xf.clone(),
                    material_id: (v.mat != 0).then_some(EntityId::from(v.mat)),
                    layer: if v.layer != 0 {
                        v.layer.to_string()
                    } else {
                        String::new()
                    },
                    hidden: v.hidden != 0,
                    is_group: v.is_group,
                    properties,
                    attribute_dicts: dicts,
                    typed_attribute_dicts: typed_dicts,
                    ..Default::default()
                });
            }
            LegacyKind::Image => {
                // Placed exactly like an ordinary component instance; the
                // definition it points at is flagged is_image.
                b.instances.push(RawInstance {
                    id: pids.get(&s).map(|&p| p as EntityId),
                    ref_idx: Some(v.def as EntityId),
                    ref_guid: v.guid.clone(),
                    matrix: v.xf.clone(),
                    material_id: (v.mat != 0).then_some(EntityId::from(v.mat)),
                    layer: if v.layer != 0 {
                        v.layer.to_string()
                    } else {
                        String::new()
                    },
                    hidden: v.hidden != 0,
                    ..Default::default()
                });
            }
            LegacyKind::SectionPlane => {
                let mut sp = SectionPlane::default();
                if let Ok(p) = <[f64; 4]>::try_from(v.plane.as_slice()) {
                    sp.plane = p;
                }
                sp.name = v.name.clone();
                sp.label = v.label.clone();
                if v.layer != 0 {
                    sp.layer = v.layer.to_string();
                }
                sp.hidden = v.hidden != 0;
                sp.id = pids.get(&s).map(|&p| p as EntityId);
                b.section_planes.push(sp);
            }
            LegacyKind::Text => {
                let mut te = v
                    .annotation_text
                    .as_ref()
                    .map(|t| t.geometry.clone())
                    .unwrap_or_default();
                if te.point.is_none() {
                    if let Some(t) = v.annotation_text.as_deref() {
                        te.point = attached_text_point(t, ar);
                    }
                }
                if te.point.is_none() {
                    if let Some(fa) = v
                        .annotation_text
                        .as_ref()
                        .and_then(|t| t.face_anchor.as_ref())
                    {
                        te.point = resolve_legacy_face_anchor(fa, slots);
                    }
                }
                if v.layer != 0 {
                    te.layer = v.layer.to_string();
                }
                if v.mat != 0 {
                    te.material_id = Some(EntityId::from(v.mat));
                }
                te.text = v.text.clone();
                te.hidden = v.hidden != 0;
                b.texts.push(te);
            }
            LegacyKind::Dimension => {
                let decoded = v.dimension.as_deref().cloned().unwrap_or_default();
                let mut dim = decoded.geometry;
                // A connection point stored as a ref/path (possibly forward)
                // resolves now that the whole archive is read.
                let resolve = |point: &mut Option<Vec3>,
                               conn: Option<&LegacyDimConnection>,
                               r: Option<u64>| {
                    if point.is_some() {
                        return;
                    }
                    if let Some(c) = conn {
                        *point = resolve_dimension_endpoint(c, ar);
                        return;
                    }
                    if let Some(LegacySlotEntry { v: Some(pv), .. }) = r.and_then(|r| slots.get(&r))
                    {
                        if pv.k == LegacyKind::Vertex {
                            *point = Some(pv.xyz);
                        }
                    }
                };
                resolve(&mut dim.a, decoded.connection1.as_ref(), decoded.connect1);
                resolve(&mut dim.b, decoded.connection2.as_ref(), decoded.connect2);
                if v.layer != 0 {
                    dim.layer = v.layer.to_string();
                }
                if v.mat != 0 {
                    dim.material_id = Some(EntityId::from(v.mat));
                }
                dim.text = v.text.clone();
                dim.hidden = v.hidden != 0;
                if dim.a.is_none() || dim.b.is_none() {
                    b.unresolved_dimension_count += 1;
                }
                b.dimensions.push(dim);
            }
            LegacyKind::ConstructionLine => {
                b.construction_lines.push(ConstructionLine {
                    point: v.xyz,
                    direction: v.direction,
                    start: v.start,
                    end: v.end,
                    layer: guide_layer(v.layer),
                    hidden: v.hidden != 0,
                });
            }
            LegacyKind::ConstructionPoint => {
                b.construction_points.push(ConstructionPoint {
                    position: v.xyz,
                    layer: guide_layer(v.layer),
                    hidden: v.hidden != 0,
                });
            }
            _ => {}
        }
    }
    Ok(())
}

fn material(v: &LegacyValue, slots: &HashMap<u64, LegacySlotEntry>) -> RawMaterial {
    let mut x = RawMaterial {
        name: v.name.clone(),
        r: v.r,
        g: v.g,
        b: v.b,
        a: v.a,
        transparency: (1.0 - v.opacity).clamp(0.0, 1.0),
        colorized: v.colorized,
        colorize_type: v.colorize_type,
        texture: None,
        attribute_dicts: extract_legacy_attribute_dictionaries(v.attrs, slots),
        typed_attribute_dicts: extract_legacy_typed_attribute_dictionaries(v.attrs, slots),
    };
    if v.tex_dib != 0 || v.inline_tex {
        let mut t = RawTexture {
            filename: v.tex_file.clone(),
            x_scale: v.tw,
            y_scale: v.th,
            data: None,
            avg_color: None,
        };
        if v.inline_tex {
            t.data = Some(v.blob.clone());
        } else if let Some(LegacySlotEntry { v: Some(dib), .. }) = slots.get(&v.tex_dib) {
            t.data = Some(dib.blob.clone());
        }
        if t.filename.is_empty() {
            let png = t
                .data
                .as_ref()
                .is_some_and(|d| d.len() >= 4 && d[0] == 0x89);
            let tiff = t.data.as_ref().is_some_and(|d| {
                d.starts_with(&[0x49, 0x49, 0x2A, 0x00]) || d.starts_with(&[0x4D, 0x4D, 0x00, 0x2A])
            });
            let ext = if png {
                ".png"
            } else if tiff {
                ".tif"
            } else {
                ".jpg"
            };
            t.filename = format!("{}{}", v.name, ext);
        }
        x.texture = Some(t);
    }
    x
}

fn walk(data: &[u8]) -> Result<WalkResult<'_>> {
    let ver = match header_major(data) {
        Some(Ok(v)) => v,
        Some(Err(())) => return Err(Error::out_of_range("stoi")),
        None => return Err(Error::invalid_argument("stoi")),
    };

    // anchor: the material manager (u32 count right before the first
    // CMaterial new-class record); zero-material files have no CMaterial
    // record anywhere, so fall back to the first CLayer class record and
    // start at the layer-list marker just before it
    let mh = (0..data.len().saturating_sub(15)).find(|&i| {
        data[i] == 255
            && data[i + 1] == 255
            && read_u16(data, i + 4).ok() == Some(9)
            && &data[i + 6..i + 15] == b"CMaterial"
    });
    let (start, mc) = match mh {
        Some(mh) if mh >= 4 => {
            let mc = read_u32(data, mh - 4)?;
            if mc > 100000 {
                return Err(Error::runtime("implausible material count"));
            }
            (mh, mc)
        }
        _ => {
            let lh = (0..data.len().saturating_sub(12))
                .find(|&i| {
                    data[i] == 255
                        && data[i + 1] == 255
                        && read_u16(data, i + 4).ok() == Some(6)
                        && &data[i + 6..i + 12] == b"CLayer"
                })
                .ok_or_else(|| Error::runtime("no CMaterial or CLayer class record found"))?;
            // C++ size_t arithmetic wraps here, and the first read from the
            // wrapped offset throws out_of_range; fail the same way up front.
            let start = lh
                .checked_sub(if ver >= 17 {
                    9
                } else if ver < FIRST_V4 {
                    4
                } else {
                    8
                })
                .ok_or_else(|| Error::out_of_range("legacy archive truncated"))?;
            (start, 0)
        }
    };

    let bases = if mc >= 2 {
        vec![bootstrap_two_materials(data, ver, start)?]
    } else {
        probe_layer_anchor_bases(data, ver, start, mc)?
    };
    walk_with_bases(data, ver, start, mc, &bases)
}

/// Reads a classic (pre-2021) MFC-archive .skp buffer.
pub fn parse_legacy(data: &[u8], o: &ParseOptions) -> Result<RawParsed, SkpParseError> {
    emit_log(
        o,
        LogLevel::Information,
        &format!("Parsing legacy MFC container ({} bytes)", data.len()),
    );
    let mut out = RawParsed {
        version: extract_version(data),
        ..Default::default()
    };
    // Legacy (pre-2021 MFC) files carry no meta/meta.dat container - that's a
    // VFF/ZIP-only construct - so there is no known source for the model's
    // unit-system string here (out.units stays unset).
    let mut walked = walk(data).map_err(|e| {
        SkpParseError::at_stage("legacy .skp parse failed", ParseStage::LegacyWalk).with_cause(e)
    })?;
    out.unread_root_entities = walked.ar.unread_root_entities;
    if out.unread_root_entities != 0 {
        emit_log(
            o,
            LogLevel::Warning,
            &format!(
                "Classic .skp root entity list stopped early after {} entities ({} unread): this file was read only in part",
                walked.root.len(),
                out.unread_root_entities
            ),
        );
    }

    {
        let slots = &walked.ar.slots;
        for (slot, v) in &walked.materials {
            // C++ dereferences the value unconditionally; a material slot read
            // as a back-ref (never seen in a real file) is skipped here.
            let Some(v) = v else { continue };
            let x = Arc::new(material(v, slots));
            out.material_id_to_name
                .insert(*slot as EntityId, x.name.clone());
            out.add_material(x);
        }
        for (slot, l) in &walked.layers {
            out.layer_id_to_name
                .insert(*slot as EntityId, l.name.clone());
            if !out.layer_colors.contains_key(&l.name) {
                out.layer_order.push(l.name.clone());
            }
            out.layer_colors
                .insert(l.name.clone(), [l.r as u8, l.g as u8, l.b as u8]);
            out.layer_hidden.insert(l.name.clone(), l.hidden != 0);
            if !l.line_style.is_empty() {
                out.layer_line_styles
                    .insert(l.name.clone(), l.line_style.clone());
            }
            let dicts = extract_legacy_attribute_dictionaries(l.attrs, slots);
            let typed_dicts = extract_legacy_typed_attribute_dictionaries(l.attrs, slots);
            // Layer::attribute_dictionaries stays string-typed by design.
            if !dicts.is_empty() {
                out.layer_attribute_dictionaries
                    .insert(l.name.clone(), stringify_attr_dictionaries(&dicts));
                out.layer_parsed_dictionaries.insert(l.name.clone(), dicts);
            }
            if !typed_dicts.is_empty() {
                out.layer_typed_dictionaries
                    .insert(l.name.clone(), typed_dicts);
            }
        }
        if !out.layer_colors.contains_key("Layer0") {
            out.layer_order.push("Layer0".into());
            out.layer_colors.insert("Layer0".into(), [136, 136, 136]);
        }
        out.layer_hidden.entry("Layer0".into()).or_insert(false);

        // A classic file says "this definition is an Image" only by which kind
        // of entity places it (CImage), so collect those first.
        let image_def_ids: HashSet<u64> = slots
            .values()
            .filter(|s| !s.cls && &*s.name == "CImage")
            .filter_map(|s| s.v.as_ref().map(|v| v.def))
            .collect();
        for (&slot, s) in slots {
            if s.cls || &*s.name != "CComponentDefinition" {
                continue;
            }
            let Some(v) = &s.v else { continue };
            let mut d = RawDefinition {
                name: v.name.clone(),
                description: v.description.clone(),
                guid: v.guid.clone(),
                always_faces_camera: v.faces_camera,
                shadows_face_sun: v.shadows_face_sun,
                no_scale_mask: v.no_scale_mask,
                is_image: image_def_ids.contains(&slot),
                is_group: v.is_group,
                // the definition's own dictionaries (where SketchUp keeps a
                // dynamic component's formulas and options)
                parsed_dictionaries: extract_legacy_attribute_dictionaries(v.attrs, slots),
                typed_dictionaries: extract_legacy_typed_attribute_dictionaries(v.attrs, slots),
                ..Default::default()
            };
            d.builder.edge_pids = Some(BTreeMap::new());
            fill(&mut d.builder, &v.ents, &walked.ar).map_err(|e| {
                SkpParseError::at_stage(
                    "Failed while building component definitions",
                    ParseStage::LegacyDefs,
                )
                .with_definition_id(slot as i64)
                .with_cause(e)
            })?;
            out.definitions.insert(slot as EntityId, d);
        }
        out.root.builder.edge_pids = Some(BTreeMap::new());
        fill(&mut out.root.builder, &walked.root, &walked.ar).map_err(|e| {
            SkpParseError::at_stage(
                "Failed while building root entities",
                ParseStage::LegacyDefs,
            )
            .with_cause(e)
        })?;
    }
    out.camera = read_model_camera(data, walked.ar.walk_start);
    out.face_colors = model_face_colors(data, walked.ar.ver);
    out.color_by_tag = model_color_by_tag(data, walked.ar.ver);
    // The model's own dictionaries, which the root definition shares.
    let (mut model_dicts, model_typed_dicts) = premodel_dictionaries(data, walked.ar.ver);
    if let Some(properties) = model_dicts.remove(MODEL_PROPERTIES) {
        out.model_name = string_property(&properties, "Name");
        out.model_description = string_property(&properties, "Description");
    }
    if out.model_description.is_empty() {
        out.model_description = header_model_description(data).unwrap_or_default();
    }
    out.model_attribute_dicts = model_dicts;
    out.model_typed_attribute_dicts = model_typed_dicts.clone();
    out.root.no_scale_mask = root_no_scale_mask(data, walked.ar.ver);
    out.root.parsed_dictionaries = out.model_attribute_dicts.clone();
    out.root.typed_dictionaries = model_typed_dicts;

    // whole scene records first; the narrow scan only when the full reader
    // gives up on one
    let tail = walked.ar.r.p;
    out.pages = match pages::read_page_list(data, &walked.ar) {
        Some(pages) => pages,
        None => {
            let ar = &mut walked.ar;
            let table = LegacySlotTable {
                slots: &mut ar.slots,
                class_slot: &mut ar.class_slot,
                next: &mut ar.next,
            };
            scan_pages_for_layers(data, ar.r.p, table).unwrap_or_default()
        }
    };
    out.styles = styles::read_model_styles(data, tail);

    let n = out.definitions.len() as u64;
    emit_progress(o, ParseStage::LegacyDefs, n, n);
    emit_log(
        o,
        LogLevel::Information,
        &format!("Parse complete: {n} defs"),
    );
    Ok(out)
}

/// The root's scale-grip mask in a classic file (C++ #519): the u32 right
/// before the first UTF-16 string header (`FF FE FF`) after the version-map
/// terminator. A file saved by SketchUp itself puts a CDib thumbnail (PNG) in
/// between, so the distance from the terminator is not fixed: the thumbnail
/// is skipped first, then the string header anchors the field. SketchUp 3 to
/// 6 files predate scale-handle masks.
fn root_no_scale_mask(data: &[u8], ver: i32) -> u32 {
    if ver < 7 {
        return 0;
    }
    let marker: Vec<u8> = "End-Of-Version-Map".bytes().flat_map(|b| [b, 0]).collect();
    let Some(found) = find_bytes(data, &marker, 0, data.len()) else {
        return 0;
    };
    let start = found + marker.len();
    let mut scan = start;
    if find_bytes(data, b"CDib", start, start + 64).is_some() {
        // Skip the PNG: IEND plus its four-byte CRC.
        if let Some(iend) = find_bytes(data, b"IEND", start, data.len()) {
            scan = (iend + 8).min(data.len());
        }
    }
    match find_bytes(data, &[0xFF, 0xFE, 0xFF], scan, scan + 96) {
        Some(at) if at >= start + 4 => {
            u32::from_le_bytes([data[at - 4], data[at - 3], data[at - 2], data[at - 1]])
        }
        _ => 0,
    }
}

/// Finds `needle` in `hay[from..to]`, as an absolute offset.
fn find_bytes(hay: &[u8], needle: &[u8], from: usize, to: usize) -> Option<usize> {
    let to = to.min(hay.len());
    if from >= to || needle.len() > to - from {
        return None;
    }
    hay[from..to]
        .windows(needle.len())
        .position(|w| w == needle)
        .map(|i| from + i)
}

/// The view the model was saved on. The document prefix, ahead of the materials
/// at `end`, holds the model's own camera, and it is the file's first
/// `CCamera`, so it declares the class: the tag, the schema and the name, then
/// the body scenes use (see `read_page_camera`). `None` when there is none or
/// it is no usable view.
fn read_model_camera(data: &[u8], end: usize) -> Option<ViewCamera> {
    const CLASS: &[u8] = b"CCamera";
    const BODY: usize = 105; // up to the orthographic height
    let end = end.min(data.len());
    let mut i = 0;
    while i + 6 + CLASS.len() + BODY <= end {
        if data[i] != 0xFF
            || data[i + 1] != 0xFF
            || data[i + 3] != 0
            || data[i + 4] != 7
            || data[i + 5] != 0
            || &data[i + 6..i + 6 + CLASS.len()] != CLASS
        {
            i += 1;
            continue;
        }
        let at = i + 6 + CLASS.len();
        let vec = |offset: usize| -> Option<Vec3> {
            Some([
                read_f64(data, at + offset).ok()?,
                read_f64(data, at + offset + 8).ok()?,
                read_f64(data, at + offset + 16).ok()?,
            ])
        };
        let eye = vec(0)?;
        let target = vec(24)?;
        let up = vec(48)?;
        let parallel = data[at + 88] == 0;
        let fov = read_f64(data, at + 89).ok()?;
        let ortho_height = read_f64(data, at + 97).ok()?;
        let mut sight = 0.0;
        let mut up_sq = 0.0;
        let mut finite = fov.is_finite() && ortho_height.is_finite();
        for axis in 0..3 {
            finite =
                finite && eye[axis].is_finite() && target[axis].is_finite() && up[axis].is_finite();
            let d = target[axis] - eye[axis];
            sight += d * d;
            up_sq += up[axis] * up[axis];
        }
        if !finite
            || sight <= 0.0
            || up_sq <= 0.0
            || fov <= 0.0
            || fov >= 180.0
            || (parallel && ortho_height <= 0.0)
        {
            return None;
        }
        return Some(ViewCamera {
            eye,
            target,
            up,
            fov,
            parallel,
            ortho_height,
        });
    }
    None
}

/// The MODEL's own attribute dictionaries of a classic file (Python's
/// `_premodel_attribute_dictionaries`, #532).
///
/// They sit in the region before the material manager that the object walk
/// never visits (the model header: thumbnail, attribute containers, camera,
/// rendering options ...). A component saved as its own file keeps there what
/// SketchUp's Dynamic Components extension stored on the component's
/// definition (`dynamic_attributes` with the formulas and options the parts
/// refer to as `Name!Attr`), so a file of a dynamic component read without
/// them loses its top level.
///
/// The region is not walked, so the store-map numbering is learned from the
/// bytes: the first CAttributeContainer is a new-class record, followed by
/// its first CAttributeNamed new-class record (slots b, b+1, b+2); every later
/// dictionary is a class-ref to b+2, which gives b. Later containers are the
/// class-refs to b that read as one. Returns the dictionaries of every
/// container found, empty when there is none or the bytes do not read.
///
/// `ModelProperties` (Name, Description, IsDynamic, ...) is SketchUp's own
/// model-info record. It is stored in a container, but SketchUp's API does
/// not list it among the model's attribute dictionaries, so it is not one
/// here either.
pub(crate) fn premodel_attribute_dictionaries_pair(
    data: &[u8],
    ver: i32,
) -> (ParsedAttrDictionaries, OrderedAttributeDictList) {
    let (mut dicts, typed) = premodel_dictionaries(data, ver);
    dicts.remove(MODEL_PROPERTIES);
    (dicts, typed)
}

const MODEL_PROPERTIES: &str = "ModelProperties";

/// [`premodel_attribute_dictionaries_pair`] with the `ModelProperties` record
/// still among the parsed dictionaries (never among the typed ones).
fn premodel_dictionaries(
    data: &[u8],
    ver: i32,
) -> (ParsedAttrDictionaries, OrderedAttributeDictList) {
    let mut out = ParsedAttrDictionaries::new();
    let mut typed_out = OrderedAttributeDictList::new();

    // The region ends at the first record of the material manager, the
    // layers or the definitions, whichever comes first.
    let mut end = data.len();
    for name in [&b"CMaterial"[..], b"CLayer", b"CComponentDefinition"] {
        let mut tail = (name.len() as u16).to_le_bytes().to_vec();
        tail.extend_from_slice(name);
        let mut from = 0;
        while let Some(at) = find_bytes(data, &tail, from + 4, end) {
            if data[at - 4] == 0xFF && data[at - 3] == 0xFF {
                end = end.min(at - 4);
                break;
            }
            from = at - 3;
        }
    }

    const CONTAINER: &[u8] = b"\x13\x00CAttributeContainer";
    let mut cls = find_bytes(data, &[0xFF, 0xFF], 0, end);
    while let Some(c) = cls {
        if data.get(c + 4..c + 4 + CONTAINER.len()) == Some(CONTAINER) {
            break;
        }
        cls = find_bytes(data, &[0xFF, 0xFF], c + 1, end);
    }
    let Some(cls) = cls else {
        return (out, typed_out);
    };

    // A CAttributeNamed class-ref: <tag u16, high bit set> 00 00 [00 from
    // v17] <4 bytes> FF FE FF (the dictionary name's string marker). The most
    // frequent tag is b+2.
    let gap = if ver >= 17 { 5 } else { 4 };
    let mut counts: Vec<(u16, usize)> = Vec::new();
    let mut i = cls;
    while i + 2 + 2 + gap + 3 <= end {
        let ok = data[i] != 0
            && data[i + 1] & 0x80 != 0
            && data[i + 2] == 0
            && data[i + 3] == 0
            && (ver < 17 || data[i + 4] == 0)
            && data[i + 4 + gap..i + 4 + gap + 3] == [0xFF, 0xFE, 0xFF];
        if ok {
            let tag = u16::from_le_bytes([data[i], data[i + 1]]) & 0x7FFF;
            match counts.iter_mut().find(|(t, _)| *t == tag) {
                Some((_, n)) => *n += 1,
                None => counts.push((tag, 1)),
            }
        }
        i += 1;
    }
    // The first tag seen wins a tie, as Python's `max` over a dict does.
    let named_opt = counts
        .iter()
        .fold(None::<(u16, usize)>, |best, &(t, n)| match best {
            Some((_, bn)) if bn >= n => best,
            _ => Some((t, n)),
        })
        .map(|(t, _)| u64::from(t));
    let named = named_opt.unwrap_or(3);
    let base = named.saturating_sub(2).max(1);

    let mut ar = Archive::new(data, ver);
    ar.next = base;
    ar.base = base;
    let mut containers: Vec<u64> = Vec::new();
    ar.r.p = cls;
    match ar.object(None) {
        Ok(obj) if &*obj.name == "CAttributeContainer" && obj.v.is_some() => {
            containers.push(obj.slot)
        }
        Ok(_) => {}
        Err(_) => return (out, typed_out),
    }

    let first_has_children = containers
        .first()
        .and_then(|s| ar.slots.get(s))
        .and_then(|e| e.v.as_ref())
        .is_some_and(|v| !v.ents.is_empty());
    if !first_has_children {
        const NAMED_TAIL: &[u8] = b"\x0f\x00CAttributeNamed";
        let mut from = ar.r.p;
        while let Some(at) = find_bytes(data, NAMED_TAIL, from + 4, end) {
            if data[at - 4] == 0xFF && data[at - 3] == 0xFF {
                let nd_abs = at - 4;
                let back = if ver >= 17 { 5 } else { 4 };
                if nd_abs >= back {
                    let cand_ref =
                        u16::from_le_bytes([data[nd_abs - back], data[nd_abs - back + 1]]);
                    if (cand_ref & 0x8000) != 0 && cand_ref != 0xFFFF {
                        let recovered = u64::from(cand_ref & 0x7FFF);
                        ar.class_slot
                            .insert("CAttributeContainer".to_owned(), recovered);
                        ar.slots.insert(
                            recovered,
                            LegacySlotEntry {
                                cls: true,
                                name: Rc::from("CAttributeContainer"),
                                schema: 0,
                                v: None,
                            },
                        );
                        if named_opt.is_some() {
                            ar.next = named.saturating_sub(1).max(recovered + 1);
                        }
                    }
                }
                break;
            }
            from = at - 3;
        }
    }

    if let Some(&cslot) = ar.class_slot.get("CAttributeContainer") {
        let Ok(tag) = u16::try_from(0x8000 | cslot) else {
            return (out, typed_out);
        };
        let tag = tag.to_le_bytes();
        let mut pos = ar.r.p;
        while let Some(at) = find_bytes(data, &tag, pos, end) {
            let saved = ar.next;
            ar.r.p = at;
            match ar.object(None) {
                Ok(obj) => {
                    if &*obj.name == "CAttributeContainer" && obj.v.is_some() {
                        containers.push(obj.slot);
                    }
                    pos = ar.r.p.max(at + 1);
                }
                Err(_) => {
                    ar.next = saved;
                    pos = at + 1;
                }
            }
        }
    }
    let mut pos_by_name: HashMap<String, usize> = HashMap::new();
    for slot in containers {
        for (name, entries) in extract_legacy_attribute_dictionaries(Some(slot), &ar.slots) {
            out.entry(name).or_default().extend(entries);
        }
        for dict in extract_legacy_typed_attribute_dictionaries(Some(slot), &ar.slots) {
            if dict.name == MODEL_PROPERTIES {
                continue;
            }
            if let Some(&idx) = pos_by_name.get(&dict.name) {
                let dst: &mut OrderedAttributeDict = &mut typed_out[idx];
                for (k, v) in dict.entries {
                    if let Some(existing) = dst.entries.iter_mut().find(|(ek, _)| *ek == k) {
                        existing.1 = v;
                    } else {
                        dst.entries.push((k, v));
                    }
                }
            } else {
                let idx = typed_out.len();
                pos_by_name.insert(dict.name.clone(), idx);
                typed_out.push(dict);
            }
        }
    }
    (out, typed_out)
}

/// The description in the model header, the string right before the options
/// manager's first provider name. Files without a `ModelProperties` record
/// keep it only there.
fn header_model_description(data: &[u8]) -> Option<String> {
    let utf16 = |s: &str| -> Vec<u8> { s.encode_utf16().flat_map(u16::to_le_bytes).collect() };
    let marker = utf16("End-Of-Version-Map");
    let start = find_bytes(data, &marker, 0, data.len().min(8192))? + marker.len();
    for provider in ["NamedOptions", "UnitsOptions"] {
        let end = data.len().min(start + 16384);
        let Some(at) = find_bytes(data, &utf16(provider), start, end) else {
            continue;
        };
        // 8 bytes and the provider name's own string marker come between.
        let Some(header) = at.checked_sub(12).filter(|&h| h > start) else {
            continue;
        };
        if data[at - 4..at - 1] != [0xFF, 0xFE, 0xFF] {
            continue;
        }
        return (4..=(header - start).min(4100))
            .step_by(2)
            .map(|back| header - back)
            .filter(|&at| data[at..].starts_with(&[0xFF, 0xFE, 0xFF]))
            .find_map(|at| {
                let mut r = R::new(data, at);
                r.utf16().ok().filter(|_| r.p == header)
            });
    }
    None
}

fn face_colors_distance_after_camera(ver: i32) -> Option<usize> {
    match ver {
        4 => Some(50),
        5 => Some(61),
        6..=16 => Some(63),
        17 | 18 => Some(64),
        19 => Some(65),
        20 => Some(66),
        _ => None,
    }
}

fn color_by_tag_distance_after_camera(ver: i32) -> Option<usize> {
    match ver {
        4 | 5 => Some(29),
        6..=16 => Some(31),
        17 | 18 => Some(32),
        19 | 20 => Some(33),
        _ => None,
    }
}

fn camera_end_offset(data: &[u8], ver: i32) -> Option<usize> {
    let cam_end = (0..data.len().saturating_sub(12)).find_map(|i| {
        if data[i] == 0xFF
            && data[i + 1] == 0xFF
            && data[i + 4] == 0x07
            && data[i + 5] == 0x00
            && &data[i + 6..i + 13] == b"CCamera"
        {
            Some(i + 13)
        } else {
            None
        }
    })?;
    let mut p = cam_end;
    if p + 139 > data.len() {
        return None;
    }
    p += 139;
    if p + 4 > data.len() || data[p..p + 3] != [0xFF, 0xFE, 0xFF] {
        return None;
    }
    let mut n = usize::from(data[p + 3]);
    p += 4;
    if n == 0xFF {
        if p + 2 > data.len() {
            return None;
        }
        n = usize::from(u16::from_le_bytes([data[p], data[p + 1]]));
        p += 2;
        if n == 0xFFFF {
            if p + 4 > data.len() {
                return None;
            }
            n = u32::from_le_bytes([data[p], data[p + 1], data[p + 2], data[p + 3]]) as usize;
            p += 4;
        }
    }
    if n > (data.len() - p) / 2 {
        return None;
    }
    p += 2 * n;
    let tail = if ver >= 6 { 33 } else { 10 };
    if tail > data.len() - p {
        return None;
    }
    Some(p + tail)
}

fn model_face_colors(data: &[u8], ver: i32) -> Option<(Color3, Color3)> {
    let distance = face_colors_distance_after_camera(ver)?;
    let cam_end = camera_end_offset(data, ver)?;
    if distance > data.len() - cam_end {
        return None;
    }
    let at = cam_end + distance;
    if 8 > data.len() - at || data[at + 3] != 0xFF || data[at + 7] != 0xFF {
        return None;
    }
    Some((
        [data[at], data[at + 1], data[at + 2]],
        [data[at + 4], data[at + 5], data[at + 6]],
    ))
}

fn model_color_by_tag(data: &[u8], ver: i32) -> bool {
    let Some(distance) = color_by_tag_distance_after_camera(ver) else {
        return false;
    };
    let Some(cam_end) = camera_end_offset(data, ver) else {
        return false;
    };
    if distance >= data.len() - cam_end {
        return false;
    }
    let val = data[cam_end + distance];
    val <= 1 && val == 1
}
