//! Reader infrastructure shared by the VFF reader, the legacy reader and the
//! scene builders (`internal.hpp`).
//!
//! Public (but `#[doc(hidden)]` from the crate root) so integration tests and
//! sibling modules can reach the same internals the C++ tests include.

use std::borrow::Cow;
use std::collections::BTreeMap;
use std::fmt;
use std::sync::Arc;

use crate::model::{
    CoEdge, Color3, ConstructionLine, ConstructionPoint, Dimension, EntityId,
    OrderedAttributeDictList, ParsedAttrDict, ParsedAttrDictionaries, ParsedAttribute,
    SectionPlane, ShadowInfo, StringDictionaries, StyleItem, StyleWatermark, TextEntity, Vec3,
    ViewCamera,
};

pub mod build_model;
pub mod bytes;
pub mod core;
pub mod geometry;
pub mod pages_dimensions;
pub mod strconv;
pub mod transforms;
pub mod vff;
pub mod xml;

pub(crate) use self::build_model::{build_model, build_pages};
pub(crate) use self::bytes::{read_f64, read_i32, read_u16, read_u32};
pub(crate) use self::core::{full_parse, stream_parse};
pub(crate) use self::transforms::{
    fold_scale, multiply_matrices, transform_determinant, transform_normal, transform_point,
};
pub(crate) use self::vff::{extract_version, is_legacy};
pub(crate) use crate::observability::{emit_log, emit_progress};

#[cfg(test)]
pub(crate) use self::bytes::{
    parse_tlv_recursive, parse_varint, tlv_headers, tlv_headers_slice, wrapped_model_records,
    TlvHeader,
};
#[cfg(test)]
pub(crate) use self::core::decode_xml_entities;
#[cfg(test)]
pub(crate) use self::geometry::{collect_definitions, collect_geometry, collect_layers};
#[cfg(test)]
pub(crate) use self::pages_dimensions::{
    assign_vff_annotations_with_limit, compose_instance_world, parse_dimensions, parse_pages,
};
#[cfg(test)]
pub(crate) use self::vff::{read_meta_info, valid_header};
#[cfg(test)]
pub(crate) use crate::legacy::{
    find_count_after_v20_filler, find_empty_root_after_v20_filler, legacy_connection_paths,
    legacy_instance_has_guid, read_legacy_attribute_value, read_legacy_entity_list,
    scan_pages_for_layers, LegacyEntityListResult, LegacySlotEntry, LegacySlotTable,
};

// ── internal error (the C++ std::exception family) ──────────────────────

/// Which standard exception the C++ code would have thrown.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ErrorKind {
    /// `std::out_of_range`
    OutOfRange,
    /// `std::overflow_error`
    Overflow,
    /// `std::invalid_argument`
    InvalidArgument,
    /// Hard recursion/nesting depth limit exceeded
    DepthLimit,
    /// `std::runtime_error` (and anything else)
    Runtime,
}

/// An internal failure: a bounds-checked read past the end, a varint wider
/// than 64 bits, or a reader giving up (`std::runtime_error`). Readers return
/// it; the parse entry points wrap it into an `SkpParseError` cause.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error {
    pub kind: ErrorKind,
    pub message: Cow<'static, str>,
}

impl Error {
    pub fn new(kind: ErrorKind, message: impl Into<Cow<'static, str>>) -> Self {
        Self {
            kind,
            message: message.into(),
        }
    }

    pub fn out_of_range(message: impl Into<Cow<'static, str>>) -> Self {
        Self::new(ErrorKind::OutOfRange, message)
    }

    pub fn overflow(message: impl Into<Cow<'static, str>>) -> Self {
        Self::new(ErrorKind::Overflow, message)
    }

    pub fn invalid_argument(message: impl Into<Cow<'static, str>>) -> Self {
        Self::new(ErrorKind::InvalidArgument, message)
    }

    pub fn depth_limit(message: impl Into<Cow<'static, str>>) -> Self {
        Self::new(ErrorKind::DepthLimit, message)
    }

    pub fn runtime(message: impl Into<Cow<'static, str>>) -> Self {
        Self::new(ErrorKind::Runtime, message)
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for Error {}

/// Result of an internal reader step.
pub type Result<T, E = Error> = std::result::Result<T, E>;

// ── TLV tree ────────────────────────────────────────────────────────────

/// A TLV tag as its 4 upper-case hex digits in byte order (bytes `F4 01` are
/// `"F401"`), stored inline. Compares directly against `&str`.
#[derive(Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Default)]
pub struct Tag([u8; 4]);

const HEX: &[u8; 16] = b"0123456789ABCDEF";

impl Tag {
    /// The tag of the two raw bytes `b0 b1`.
    pub const fn from_bytes(b0: u8, b1: u8) -> Self {
        Tag([
            HEX[(b0 >> 4) as usize],
            HEX[(b0 & 15) as usize],
            HEX[(b1 >> 4) as usize],
            HEX[(b1 & 15) as usize],
        ])
    }

    /// The tag text (`""` for a default tag).
    pub fn as_str(&self) -> &str {
        let n = self.0.iter().position(|&b| b == 0).unwrap_or(4);
        std::str::from_utf8(&self.0[..n]).unwrap_or("")
    }
}

impl From<&str> for Tag {
    fn from(s: &str) -> Self {
        let mut t = [0u8; 4];
        for (d, b) in t.iter_mut().zip(s.bytes()) {
            *d = b;
        }
        Tag(t)
    }
}

impl PartialEq<str> for Tag {
    fn eq(&self, other: &str) -> bool {
        self.as_str() == other
    }
}

impl PartialEq<&str> for Tag {
    fn eq(&self, other: &&str) -> bool {
        self.as_str() == *other
    }
}

impl fmt::Display for Tag {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl fmt::Debug for Tag {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self.as_str())
    }
}

/// One TLV record: container tags carry `children`, everything else (and a
/// container whose payload does not parse) carries `payload`.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct TlvNode {
    pub offset: u64,
    pub size: u64,
    pub tag: Tag,
    pub children: Vec<TlvNode>,
    pub payload: Vec<u8>,
}

impl TlvNode {
    /// A leaf with a payload (test / builder convenience).
    #[cfg(test)]
    pub fn leaf(tag: &str, payload: Vec<u8>) -> Self {
        TlvNode {
            tag: Tag::from(tag),
            payload,
            ..Default::default()
        }
    }

    /// A container with children (test / builder convenience).
    #[cfg(test)]
    pub fn container(tag: &str, children: Vec<TlvNode>) -> Self {
        TlvNode {
            tag: Tag::from(tag),
            children,
            ..Default::default()
        }
    }
}

// ── raw parse results ───────────────────────────────────────────────────

/// A face's boundary loops: almost every face has zero or one loop, so the
/// common case keeps the co-edges inline in one `Vec` and only a face with
/// holes (or a malformed empty loop) pays for the outer `Vec`.
#[derive(Debug, Clone, PartialEq)]
pub enum FaceLoops {
    Single(Vec<CoEdge>),
    Multi(Vec<Vec<CoEdge>>),
}

impl Default for FaceLoops {
    fn default() -> Self {
        Self::Single(Vec::new())
    }
}

/// Iterator over a face's loops as co-edge slices.
pub enum FaceLoopsIter<'a> {
    Single(Option<&'a [CoEdge]>),
    Multi(std::slice::Iter<'a, Vec<CoEdge>>),
}

impl<'a> Iterator for FaceLoopsIter<'a> {
    type Item = &'a [CoEdge];

    fn next(&mut self) -> Option<Self::Item> {
        match self {
            Self::Single(loop_slice) => loop_slice.take(),
            Self::Multi(loops) => loops.next().map(Vec::as_slice),
        }
    }
}

impl FaceLoops {
    /// Appends one loop, keeping the single-loop representation for the
    /// common case without dropping empty loops (a malformed legacy face can
    /// still carry one and its loop count is part of the model).
    pub fn push_loop(&mut self, co: Vec<CoEdge>) {
        match self {
            Self::Single(existing) if existing.is_empty() => {
                if co.is_empty() {
                    *self = Self::Multi(vec![co]);
                } else {
                    *self = Self::Single(co);
                }
            }
            Self::Single(existing) => {
                let first = std::mem::take(existing);
                *self = Self::Multi(vec![first, co]);
            }
            Self::Multi(loops) => loops.push(co),
        }
    }

    /// Number of loops, matching `Vec<Vec<CoEdge>>::len` (the default empty
    /// `Single` has zero loops).
    pub fn len(&self) -> usize {
        match self {
            Self::Single(co) => usize::from(!co.is_empty()),
            Self::Multi(loops) => loops.len(),
        }
    }

    /// The first loop, if any.
    pub fn first(&self) -> Option<&[CoEdge]> {
        match self {
            Self::Single(co) => (!co.is_empty()).then_some(co.as_slice()),
            Self::Multi(loops) => loops.first().map(Vec::as_slice),
        }
    }

    /// Iterates the loops as co-edge slices.
    pub fn iter(&self) -> FaceLoopsIter<'_> {
        match self {
            Self::Single(co) => FaceLoopsIter::Single((!co.is_empty()).then_some(co.as_slice())),
            Self::Multi(loops) => FaceLoopsIter::Multi(loops.iter()),
        }
    }

    /// Expands to the public `Vec<Vec<CoEdge>>` form.
    pub fn into_vec(self) -> Vec<Vec<CoEdge>> {
        match self {
            Self::Single(co) => {
                if co.is_empty() {
                    Vec::new()
                } else {
                    vec![co]
                }
            }
            Self::Multi(loops) => loops,
        }
    }
}

impl From<Vec<Vec<CoEdge>>> for FaceLoops {
    fn from(loops: Vec<Vec<CoEdge>>) -> Self {
        let mut out = Self::Single(Vec::new());
        for co in loops {
            out.push_loop(co);
        }
        out
    }
}

/// The rare texture-placement payload of a face: only painted faces carry
/// one, so boxing the whole group costs `RawFace` a single pointer instead of
/// 200-plus inline bytes on every face in the model.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawFaceUv {
    pub transform: Option<[f64; 9]>,
    pub transform_back: Option<[f64; 9]>,
    pub projected: bool,
    pub projected_back: bool,
    pub projection: Option<Vec3>,
    pub projection_back: Option<Vec3>,
}

impl RawFaceUv {
    pub fn is_empty(&self) -> bool {
        self.transform.is_none()
            && self.transform_back.is_none()
            && !self.projected
            && !self.projected_back
            && self.projection.is_none()
            && self.projection_back.is_none()
    }
}

/// A face's attribute dictionaries, boxed because most faces carry none.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawFaceAttrs {
    pub attribute_dicts: ParsedAttrDictionaries,
    pub typed_attribute_dicts: OrderedAttributeDictList,
}

impl RawFaceAttrs {
    pub fn is_empty(&self) -> bool {
        self.attribute_dicts.is_empty() && self.typed_attribute_dicts.is_empty()
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct RawFace {
    pub loops: FaceLoops,
    pub normal: Vec3,
    pub material_id: Option<EntityId>,
    pub back_material_id: Option<EntityId>,
    pub uv: Option<Box<RawFaceUv>>,
    pub hidden: bool,
    /// The raw layer id (Python port's `Face.layer`); `None` when the record
    /// carries none. VFF faces resolve their public `Face::layer` name from
    /// this id in build_model; classic faces keep it empty, matching the C++
    /// contract.
    pub layer_id: Option<EntityId>,
    pub persistent_id: u64,
    pub attribute: Option<Box<RawFaceAttrs>>,
}

impl Default for RawFace {
    fn default() -> Self {
        Self {
            loops: FaceLoops::default(),
            normal: [0.0, 0.0, 1.0],
            material_id: None,
            back_material_id: None,
            uv: None,
            hidden: false,
            layer_id: None,
            persistent_id: 0,
            attribute: None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawInstance {
    pub persistent_id: String,
    pub offset: u64,
    pub id: Option<EntityId>,
    pub ref_guid: String,
    pub name: String,
    pub ref_idx: Option<EntityId>,
    pub material_id: Option<EntityId>,
    pub matrix: Vec<f64>,
    pub layer: String,
    /// The "dynamic_attributes" dictionary only, stringified.
    pub properties: BTreeMap<String, String>,
    /// Every named dictionary, values typed.
    pub attribute_dicts: ParsedAttrDictionaries,
    pub typed_attribute_dicts: OrderedAttributeDictList,
    pub hidden: bool,
    pub is_group: bool,
}

/// The analytic frame of a Curve that is one arc.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct RawArcFrame {
    pub center: Vec3,
    pub normal: Vec3,
    pub x_axis: Vec3,
    pub y_axis: Vec3,
    pub start_angle: f64,
    pub end_angle: f64,
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct GeometryBuilder {
    pub vertices: BTreeMap<EntityId, Vec3>,
    pub edges: BTreeMap<EntityId, (Option<EntityId>, Option<EntityId>)>,
    pub edge_flags: BTreeMap<EntityId, i32>,
    /// Edge id -> entity id of the Curve the edge belongs to (Edge#curve).
    pub edge_curves: BTreeMap<EntityId, EntityId>,
    /// Edge id -> raw layer id (VFF `D007 > D207`; Python's `edge_layers`).
    pub edge_layers: BTreeMap<EntityId, EntityId>,
    /// Classic-only: edge archive slot -> persistent entity id (`None` on VFF,
    /// where `edges` keys are already persistent ids).
    pub edge_pids: Option<BTreeMap<EntityId, u64>>,
    /// Curve id -> its analytic arc, for the curves that are arcs.
    pub arc_curves: BTreeMap<EntityId, RawArcFrame>,
    pub faces: BTreeMap<EntityId, RawFace>,
    /// Face entity ids in the order they were first encountered in the source
    /// file (VFF TLV order or classic entity order). `faces` above is a
    /// `BTreeMap` (sorted by `EntityId`), so `build_local_face_groups`
    /// iterates this vector instead to match Python's insertion-ordered dict.
    pub face_order: Vec<EntityId>,
    pub instances: Vec<RawInstance>,
    pub section_planes: Vec<SectionPlane>,
    /// Entity id of the section plane that cuts these entities (tag 1394).
    pub active_section_plane_id: Option<EntityId>,
    pub texts: Vec<TextEntity>,
    pub dimensions: Vec<Dimension>,
    pub unresolved_dimension_count: usize,
    pub construction_lines: Vec<ConstructionLine>,
    pub construction_points: Vec<ConstructionPoint>,
}

/// A string entry of an attribute dictionary; `""` when it is absent or not a
/// string.
pub fn string_property(dict: &ParsedAttrDict, key: &str) -> String {
    match dict.get(key) {
        Some(ParsedAttribute::String(s)) => s.clone(),
        _ => String::new(),
    }
}

/// A stored texture projection direction, or `None` when it has no length.
pub fn projection_direction(v: Vec3) -> Option<Vec3> {
    (v[0] * v[0] + v[1] * v[1] + v[2] * v[2] > 1e-18).then_some(v)
}

impl GeometryBuilder {
    /// Inserts or replaces a face, preserving first-encounter order in
    /// `face_order` (matching Python's dict insertion semantics).
    pub fn add_face(&mut self, id: EntityId, face: RawFace) {
        if self.faces.insert(id, face).is_none() {
            self.face_order.push(id);
        }
    }
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawDefinition {
    pub guid: String,
    pub name: String,
    pub description: String,
    pub always_faces_camera: bool,
    pub shadows_face_sun: bool,
    pub no_scale_mask: u32,
    pub is_image: bool,
    pub is_group: bool,
    pub builder: GeometryBuilder,
    pub parsed_dictionaries: ParsedAttrDictionaries,
    pub typed_dictionaries: OrderedAttributeDictList,
}

impl RawDefinition {
    /// The implicit root definition (`{"ROOT", "ROOT_MODEL"}`).
    pub fn root() -> Self {
        Self {
            guid: "ROOT".into(),
            name: "ROOT_MODEL".into(),
            ..Default::default()
        }
    }
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawTexture {
    pub filename: String,
    pub x_scale: f64,
    pub y_scale: f64,
    pub data: Option<Vec<u8>>,
    pub avg_color: Option<[u8; 4]>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct RawMaterial {
    pub name: String,
    pub r: i32,
    pub g: i32,
    pub b: i32,
    pub a: i32,
    pub transparency: f64,
    pub colorized: bool,
    pub colorize_type: i32,
    pub texture: Option<RawTexture>,
    pub attribute_dicts: ParsedAttrDictionaries,
    pub typed_attribute_dicts: OrderedAttributeDictList,
}

impl Default for RawMaterial {
    fn default() -> Self {
        Self {
            name: String::new(),
            r: 128,
            g: 128,
            b: 128,
            a: 255,
            transparency: 1.0,
            colorized: false,
            colorize_type: 0,
            texture: None,
            attribute_dicts: BTreeMap::new(),
            typed_attribute_dicts: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct RawStyle {
    pub name: String,
    pub description: String,
    pub front_color: Option<Color3>,
    pub back_color: Option<Color3>,
    pub items: BTreeMap<i32, StyleItem>,
    pub watermarks: Vec<StyleWatermark>,
    pub folder: String,
    pub active: bool,
    pub working_copy: bool,
    pub modified: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct RawPage {
    pub name: String,
    pub eye: Option<Vec3>,
    pub target: Option<Vec3>,
    pub up: Option<Vec3>,
    pub fov: f64,
    pub parallel: bool,
    pub ortho_height: f64,
    pub hidden_layer_ids: Vec<EntityId>,
    pub hidden_entity_ids: Vec<EntityId>,
    pub selected: bool,
    pub capture_flags: Option<u32>,
    pub active_section_plane_id: Option<EntityId>,
    pub shadow_info: Option<ShadowInfo>,
}

impl Default for RawPage {
    fn default() -> Self {
        Self {
            name: String::new(),
            eye: None,
            target: None,
            up: None,
            fov: 35.0,
            parallel: false,
            ortho_height: 0.0,
            hidden_layer_ids: Vec::new(),
            hidden_entity_ids: Vec::new(),
            selected: false,
            capture_flags: None,
            active_section_plane_id: None,
            shadow_info: None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct RawDimension {
    pub a: Vec3,
    pub b: Vec3,
    pub offset: f64,
    pub plane_x: Option<Vec3>,
    pub normal: Option<Vec3>,
    pub offset_vector: Option<Vec3>,
    pub axis: u32,
    pub layer: String,
    pub material_id: Option<EntityId>,
    pub hidden: bool,
    pub text: String,
}

/// A view camera record (34BC), as scenes and the model's current view store
/// it.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RawCamera {
    pub eye: Option<Vec3>,
    pub target: Option<Vec3>,
    pub up: Option<Vec3>,
    pub fov: f64,
    pub parallel: bool,
    pub ortho_height: f64,
}

impl Default for RawCamera {
    fn default() -> Self {
        Self {
            eye: None,
            target: None,
            up: None,
            fov: 35.0,
            parallel: false,
            ortho_height: 0.0,
        }
    }
}

/// Everything a reader (VFF or legacy) extracts, before build_model /
/// build_scene_raw / build_instanced_scene_raw shape it.
#[derive(Debug, Clone, PartialEq)]
pub struct RawParsed {
    pub model_name: String,
    pub model_description: String,
    pub version: String,
    /// The model's unit-system string from meta/meta.dat (VFF only).
    pub units: Option<String>,
    pub layer_colors: BTreeMap<String, Color3>,
    /// Layer names in the order first encountered in the file -
    /// `layer_colors` is sorted by name, so this is the only place file order
    /// survives.
    pub layer_order: Vec<String>,
    /// Layer visibility: VFF from the layer manager's 8E3C byte, legacy from
    /// the CLayer record.
    pub layer_hidden: BTreeMap<String, bool>,
    pub layer_line_styles: BTreeMap<String, String>,
    pub layer_attribute_dictionaries: BTreeMap<String, StringDictionaries>,
    pub layer_parsed_dictionaries: BTreeMap<String, ParsedAttrDictionaries>,
    pub layer_typed_dictionaries: BTreeMap<String, OrderedAttributeDictList>,
    pub layer_id_to_name: BTreeMap<EntityId, String>,
    /// The id the reader gave the default layer when no record named one
    /// (VFF: `1 → "Layer0"`, as Python's `layer_id_to_name[1]`); a layer's
    /// own id comes before it.
    pub layer_default_id: Option<EntityId>,
    pub pages: Vec<RawPage>,
    pub camera: Option<ViewCamera>,
    pub shadow_info: Option<ShadowInfo>,
    pub unread_root_entities: usize,
    pub dimensions: Vec<RawDimension>,
    pub material_id_to_name: BTreeMap<EntityId, String>,
    /// Materials by name. The same `Arc` may also sit in
    /// `materials_by_folder`; identity (`Arc::ptr_eq`) matters to build_model.
    pub materials: BTreeMap<String, Arc<RawMaterial>>,
    /// The keys of `materials` in file order.
    pub material_order: Vec<String>,
    pub materials_by_folder: BTreeMap<String, Arc<RawMaterial>>,
    pub styles: Vec<RawStyle>,
    pub face_colors: Option<(Color3, Color3)>,
    pub color_by_tag: bool,
    pub definitions: BTreeMap<EntityId, RawDefinition>,
    pub root: RawDefinition,
    /// Dictionaries attached to the model entity itself (F601 > 8813 > D007 >
    /// DC05).
    pub model_attribute_dicts: ParsedAttrDictionaries,
    pub model_typed_attribute_dicts: OrderedAttributeDictList,
}

impl RawParsed {
    /// Adds a material under its name. A repeated name replaces the earlier
    /// material and keeps its place in the order.
    pub fn add_material(&mut self, material: Arc<RawMaterial>) {
        let name = material.name.clone();
        if self.materials.insert(name.clone(), material).is_none() {
            self.material_order.push(name);
        }
    }
}

impl Default for RawParsed {
    fn default() -> Self {
        Self {
            model_name: String::new(),
            model_description: String::new(),
            version: "unknown".into(),
            units: None,
            layer_colors: BTreeMap::new(),
            layer_order: Vec::new(),
            layer_hidden: BTreeMap::new(),
            layer_line_styles: BTreeMap::new(),
            layer_attribute_dictionaries: BTreeMap::new(),
            layer_parsed_dictionaries: BTreeMap::new(),
            layer_typed_dictionaries: BTreeMap::new(),
            layer_id_to_name: BTreeMap::new(),
            layer_default_id: None,
            pages: Vec::new(),
            camera: None,
            shadow_info: None,
            unread_root_entities: 0,
            dimensions: Vec::new(),
            material_id_to_name: BTreeMap::new(),
            materials: BTreeMap::new(),
            material_order: Vec::new(),
            materials_by_folder: BTreeMap::new(),
            styles: Vec::new(),
            face_colors: None,
            color_by_tag: false,
            definitions: BTreeMap::new(),
            root: RawDefinition::root(),
            model_attribute_dicts: BTreeMap::new(),
            model_typed_attribute_dicts: Vec::new(),
        }
    }
}

/// Lossy UTF-8 text of raw bytes (the C++ keeps them as a byte string).
pub fn text(p: &[u8]) -> String {
    String::from_utf8_lossy(p).into_owned()
}

/// Upper-case hex of raw bytes.
pub fn hex_upper(p: &[u8]) -> String {
    let mut s = String::with_capacity(p.len() * 2);
    for &b in p {
        s.push(HEX[(b >> 4) as usize] as char);
        s.push(HEX[(b & 15) as usize] as char);
    }
    s
}

/// Canonical uppercase, unhyphenated UUID from 16 Windows-order GUID bytes.
pub fn guid_from_windows_bytes(bytes: &[u8]) -> Result<String> {
    if bytes.len() != 16 {
        return Err(Error::invalid_argument(
            "GUID must contain exactly 16 bytes",
        ));
    }
    const ORDER: [usize; 16] = [3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15];
    let mut out = String::with_capacity(32);
    for idx in ORDER {
        let b = bytes[idx];
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    Ok(out)
}
