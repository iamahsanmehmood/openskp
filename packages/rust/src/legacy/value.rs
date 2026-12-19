//! Classic MFC archive decoded value types (`legacy.cpp`'s `V`).
//!
//! What: holds the decoded entity payloads, slot-table entry and value handle
//! types shared by the legacy archive walker and PostScript-quality raw model
//! assembly.
//!
//! Why: the walker keeps hundreds of thousands of these values alive in the
//! archive slot table. High-frequency mesh kinds live inline in a compact
//! `LegacyValue` enum (48 bytes on 64-bit) while rare/large payloads are
//! boxed behind `LegacyRich`, cutting classic parse peak RAM by more than half.

use std::collections::HashMap;
use std::rc::Rc;

use crate::internal::RawArcFrame;
use crate::model::{AttributeValue, Dimension, ParsedAttrDict, TextEntity, Vec3};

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

/// The rare string payload of a classic object (names and typed text); boxed
/// as a group because mesh objects (edge, edge-use, loop, vertex, face) carry
/// none of it yet make up the vast majority of the archive slot table.
///
/// Why: keeping seven empty `String`s inline would waste 168 bytes on every
/// vertex, edge, edge-use, loop and face slot.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyStrings {
    pub name: String,
    /// Definition only.
    pub description: String,
    pub label: String,
    pub line_style: String,
    pub text: String,
    pub guid: String,
    pub tex_file: String,
}

/// The rare spatial payload of a classic object (faces, instances, Ftc,
/// construction lines, arcs); boxed for the same reason as [`LegacyStrings`].
///
/// Why: plane/xf/UV vectors, projection directions, construction-line bounds
/// and arc frames are only needed by a small minority of slots, so boxing
/// them removes hundreds of inline bytes from every mesh slot.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacySpatial {
    pub plane: Vec<f64>,
    pub xf: Vec<f64>,
    pub uvf: Vec<f64>,
    pub uvb: Vec<f64>,
    pub front_projected: bool,
    pub back_projected: bool,
    pub front_projection: Option<Vec3>,
    pub back_projection: Option<Vec3>,
    /// Construction line only: its normalized direction, and its bounded
    /// segment's start/end (unset when unbounded in that direction).
    pub direction: Vec3,
    pub start: Option<Vec3>,
    pub end: Option<Vec3>,
    /// Arc curve only.
    pub arc: RawArcFrame,
}

/// Attribute dictionary payload of a `CAttributeNamed`, boxed out of the
/// common mesh object.
///
/// Why: dictionaries are rare and carry two heap-backed collections, so an
/// inline pair would bloat every vertex/edge/face slot.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyDictData {
    pub entries: ParsedAttrDict,
    pub typed_entries: Vec<(String, AttributeValue)>,
}

/// Child lists used by containers, faces and loops; boxed as a group so mesh
/// leaves do not carry three empty `Vec`s inline.
///
/// Why: each `Vec` costs 24 inline bytes and most slots are leaves that use
/// none of the three lists.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LegacyRelations {
    pub loops: Vec<Rc<LegacyValue>>,
    pub uses: Vec<Rc<LegacyValue>>,
    pub ents: Vec<LegacyObject>,
}

/// Boxed payload for rare or large decoded entity kinds (C++ `V`): material,
/// layer, definition, instance, face, dictionary, annotation and similar.
///
/// What: carries the full flat field set only for kinds that need it; common
/// mesh kinds are projected out into [`LegacyValue`]'s inline variants.
///
/// Why: faces, materials, layers, instances and annotations are a small
/// fraction of classic slots, so boxing them behind `LegacyValue::Rich` keeps
/// the per-slot enum at 48 bytes while preserving every rare payload field
/// byte-for-byte.
#[derive(Debug, Clone, PartialEq)]
pub struct LegacyRich {
    pub k: LegacyKind,
    /// Dimension only (boxed, so mesh vertices do not carry it).
    pub dimension: Option<Box<LegacyDimension>>,
    pub annotation_text: Option<Box<LegacyText>>,
    pub xyz: Vec3,
    pub v1: u64,
    pub v2: u64,
    /// Edge only: the slot of its parent Curve, and the curve itself on the
    /// edge that first points at it (a back-ref to a curve already read
    /// carries none).
    pub curve: Option<u64>,
    pub curve_value: Option<Rc<LegacyValue>>,
    pub edge: u64,
    pub def: u64,
    /// Slot of this entity's CAttributeContainer, or `None` when it has none
    /// (slot 0 is a legitimate slot, so it cannot double as "absent").
    pub attrs: Option<u64>,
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
    pub strings: Option<Box<LegacyStrings>>,
    pub spatial: Option<Box<LegacySpatial>>,
    pub dict: Option<Box<LegacyDictData>>,
    pub relations: Option<Box<LegacyRelations>>,
    pub blob: Option<Box<[u8]>>,
}

impl Default for LegacyRich {
    fn default() -> Self {
        Self {
            k: LegacyKind::None,
            dimension: None,
            annotation_text: None,
            xyz: [0.0; 3],
            v1: 0,
            v2: 0,
            curve: None,
            curve_value: None,
            edge: 0,
            def: 0,
            attrs: None,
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
            strings: None,
            spatial: None,
            dict: None,
            relations: None,
            blob: None,
        }
    }
}

impl LegacyRich {
    /// Why: returns the same empty default for compact variants as the old flat struct.
    pub fn strings(&self) -> &LegacyStrings {
        static EMPTY: std::sync::OnceLock<LegacyStrings> = std::sync::OnceLock::new();
        self.strings
            .as_deref()
            .unwrap_or_else(|| EMPTY.get_or_init(LegacyStrings::default))
    }

    pub fn strings_mut(&mut self) -> &mut LegacyStrings {
        self.strings
            .get_or_insert_with(|| Box::new(LegacyStrings::default()))
    }

    /// Why: preserves the old zeroed spatial payload for compact variants.
    pub fn spatial(&self) -> &LegacySpatial {
        static EMPTY: std::sync::OnceLock<LegacySpatial> = std::sync::OnceLock::new();
        self.spatial
            .as_deref()
            .unwrap_or_else(|| EMPTY.get_or_init(LegacySpatial::default))
    }

    pub fn spatial_mut(&mut self) -> &mut LegacySpatial {
        self.spatial
            .get_or_insert_with(|| Box::new(LegacySpatial::default()))
    }

    /// Why: preserves the old empty dictionary payload for compact variants.
    pub fn dict(&self) -> &LegacyDictData {
        static EMPTY: std::sync::OnceLock<LegacyDictData> = std::sync::OnceLock::new();
        self.dict
            .as_deref()
            .unwrap_or_else(|| EMPTY.get_or_init(LegacyDictData::default))
    }

    pub fn dict_mut(&mut self) -> &mut LegacyDictData {
        self.dict
            .get_or_insert_with(|| Box::new(LegacyDictData::default()))
    }

    /// Why: only rich face values carry child loops; other kinds expose an empty slice.
    pub fn loops(&self) -> &[Rc<LegacyValue>] {
        self.relations
            .as_deref()
            .map(|r| r.loops.as_slice())
            .unwrap_or(&[])
    }

    /// Why: loops keep ordered edge uses inline, while rich loops retain their boxed relations.
    pub fn uses(&self) -> &[Rc<LegacyValue>] {
        self.relations
            .as_deref()
            .map(|r| r.uses.as_slice())
            .unwrap_or(&[])
    }

    /// Why: only rich containers carry entity lists; other kinds expose an empty slice.
    pub fn ents(&self) -> &[LegacyObject] {
        self.relations
            .as_deref()
            .map(|r| r.ents.as_slice())
            .unwrap_or(&[])
    }

    pub fn relations_mut(&mut self) -> &mut LegacyRelations {
        self.relations
            .get_or_insert_with(|| Box::new(LegacyRelations::default()))
    }

    /// Why: only rich blobs carry bytes; other kinds expose an empty slice.
    pub fn blob_bytes(&self) -> &[u8] {
        self.blob.as_deref().unwrap_or(&[])
    }
}

/// Compact inline edge payload for the high-frequency `CEdge` slot kind.
///
/// Why: edges are a large share of classic slots; packing draw flags and the
/// curve slot sentinel inline keeps the whole `LegacyValue` enum at <= 48
/// bytes on 64-bit.
#[derive(Debug, Clone, PartialEq)]
pub struct LegacyEdge {
    pub v1: u64,
    pub v2: u64,
    /// Parent curve slot, or the private `NO_CURVE` sentinel when the edge has
    /// no curve. Slot numbers are small file indices, so `u64::MAX` is an
    /// unambiguous marker.
    pub curve: u64,
    pub curve_value: Option<Rc<LegacyValue>>,
    pub layer: i32,
    /// Drawbase material id, read from the archive's 16-bit material field.
    pub mat: u16,
    /// Bit-packed `hidden`, `casts_shadows`, `receives_shadows`, `soft` and
    /// `smooth` nonzero flags.
    pub flags: u8,
}

const NO_CURVE: u64 = u64::MAX;
const EDGE_HIDDEN: u8 = 1 << 0;
const EDGE_CASTS_SHADOWS: u8 = 1 << 1;
const EDGE_RECEIVES_SHADOWS: u8 = 1 << 2;
const EDGE_SOFT: u8 = 1 << 3;
const EDGE_SMOOTH: u8 = 1 << 4;

impl LegacyEdge {
    /// Why: `NO_CURVE` is an inline sentinel chosen to keep `LegacyEdge` small
    /// while preserving the absent/present distinction of the old `Option`,
    /// encoding the optional curve slot inline without growing the enum past
    /// 48 bytes.
    pub fn curve(&self) -> Option<u64> {
        (self.curve != NO_CURVE).then_some(self.curve)
    }
}

/// One decoded entity of the MFC object graph (C++ `V`), stored compactly.
///
/// What: high-frequency geometry slots (`Vertex`, `Edge`, `EdgeUse`, `Loop`,
/// `Curve`) are small inline variants; rarer/larger classes keep the boxed
/// [`LegacyRich`] payload.
///
/// Why: classic files allocate one value per entity in the slot table, so
/// dropping `size_of::<LegacyValue>()` from 888 bytes to 48 bytes saves
/// hundreds of megabytes on 50k-150k face models and lets them fit the 256 MiB
/// wasm32 sandbox.
#[derive(Debug, Clone, PartialEq, Default)]
pub enum LegacyValue {
    /// No decoded payload (`LegacyKind::None`).
    #[default]
    Empty,
    /// `CVertex`: one 3D point.
    Vertex(Vec3),
    /// `CEdge`: vertices, curve reference, layer, material and draw flags.
    Edge(LegacyEdge),
    /// `CEdgeUse`: edge slot and orientation bit.
    EdgeUse { edge: u64, sense: bool },
    /// `CLoop`: ordered edge-use children.
    Loop { uses: Vec<Rc<LegacyValue>> },
    /// `CCurve`: plain curve with no decoded payload beyond its kind.
    Curve,
    /// Any rarer/larger kind, kept in its full boxed form.
    Rich(Box<LegacyRich>),
}

fn empty_strings() -> &'static LegacyStrings {
    static EMPTY: std::sync::OnceLock<LegacyStrings> = std::sync::OnceLock::new();
    EMPTY.get_or_init(LegacyStrings::default)
}

fn empty_spatial() -> &'static LegacySpatial {
    static EMPTY: std::sync::OnceLock<LegacySpatial> = std::sync::OnceLock::new();
    EMPTY.get_or_init(LegacySpatial::default)
}

fn empty_dict() -> &'static LegacyDictData {
    static EMPTY: std::sync::OnceLock<LegacyDictData> = std::sync::OnceLock::new();
    EMPTY.get_or_init(LegacyDictData::default)
}

impl LegacyValue {
    /// Converts the reader's full draft payload into its compact slot form,
    /// moving child lists out instead of cloning them.
    ///
    /// Why: the archive reader always fills a flat `LegacyRich`, but the slot
    /// table keeps values for the whole parse; projecting the common mesh kinds
    /// here is what drops retained memory from 888 bytes per slot to 48.
    pub(crate) fn from_boxed_rich(mut rich: Box<LegacyRich>) -> Self {
        match rich.k {
            LegacyKind::Vertex => Self::Vertex(rich.xyz),
            LegacyKind::Edge => Self::Edge(LegacyEdge {
                v1: rich.v1,
                v2: rich.v2,
                curve: rich.curve.unwrap_or(NO_CURVE),
                curve_value: rich.curve_value.take(),
                layer: rich.layer,
                mat: rich.mat as u16,
                flags: (u8::from(rich.hidden != 0) * EDGE_HIDDEN)
                    | (u8::from(rich.casts_shadows != 0) * EDGE_CASTS_SHADOWS)
                    | (u8::from(rich.receives_shadows != 0) * EDGE_RECEIVES_SHADOWS)
                    | (u8::from(rich.soft != 0) * EDGE_SOFT)
                    | (u8::from(rich.smooth != 0) * EDGE_SMOOTH),
            }),
            LegacyKind::EdgeUse => Self::EdgeUse {
                edge: rich.edge,
                sense: rich.sense,
            },
            LegacyKind::Loop => Self::Loop {
                uses: rich
                    .relations
                    .take()
                    .map(|relations| relations.uses)
                    .unwrap_or_default(),
            },
            LegacyKind::Curve => Self::Curve,
            _ => Self::Rich(rich),
        }
    }

    /// Why: callers dispatch on the compact variant without matching every enum arm.
    pub fn kind(&self) -> LegacyKind {
        match self {
            Self::Empty => LegacyKind::None,
            Self::Vertex(_) => LegacyKind::Vertex,
            Self::Edge(_) => LegacyKind::Edge,
            Self::EdgeUse { .. } => LegacyKind::EdgeUse,
            Self::Loop { .. } => LegacyKind::Loop,
            Self::Curve => LegacyKind::Curve,
            Self::Rich(r) => r.k,
        }
    }

    fn rich(&self) -> Option<&LegacyRich> {
        match self {
            Self::Rich(r) => Some(r),
            _ => None,
        }
    }

    pub fn strings(&self) -> &LegacyStrings {
        match self {
            Self::Rich(r) => r.strings(),
            _ => empty_strings(),
        }
    }

    pub fn spatial(&self) -> &LegacySpatial {
        match self {
            Self::Rich(r) => r.spatial(),
            _ => empty_spatial(),
        }
    }

    pub fn dict(&self) -> &LegacyDictData {
        match self {
            Self::Rich(r) => r.dict(),
            _ => empty_dict(),
        }
    }

    pub fn loops(&self) -> &[Rc<LegacyValue>] {
        self.rich().map(LegacyRich::loops).unwrap_or(&[])
    }

    pub fn uses(&self) -> &[Rc<LegacyValue>] {
        match self {
            Self::Loop { uses } => uses,
            _ => self.rich().map(LegacyRich::uses).unwrap_or(&[]),
        }
    }

    pub fn ents(&self) -> &[LegacyObject] {
        self.rich().map(LegacyRich::ents).unwrap_or(&[])
    }

    pub fn blob_bytes(&self) -> &[u8] {
        self.rich().map(LegacyRich::blob_bytes).unwrap_or(&[])
    }

    /// Why: vertices store their point inline while rich kinds read the flat payload.
    pub fn xyz(&self) -> Vec3 {
        match self {
            Self::Vertex(v) => *v,
            _ => self.rich().map(|r| r.xyz).unwrap_or([0.0; 3]),
        }
    }

    /// Why: edges store endpoint slots inline while rich kinds retain the flat field.
    pub fn v1(&self) -> u64 {
        match self {
            Self::Edge(e) => e.v1,
            _ => self.rich().map(|r| r.v1).unwrap_or(0),
        }
    }

    /// Why: edges store endpoint slots inline while rich kinds retain the flat field.
    pub fn v2(&self) -> u64 {
        match self {
            Self::Edge(e) => e.v2,
            _ => self.rich().map(|r| r.v2).unwrap_or(0),
        }
    }

    /// Why: edge-uses store their edge slot inline while rich kinds retain the flat field.
    pub fn edge(&self) -> u64 {
        match self {
            Self::EdgeUse { edge, .. } => *edge,
            _ => self.rich().map(|r| r.edge).unwrap_or(0),
        }
    }

    /// Why: edge-uses store orientation inline while rich kinds retain the flat field.
    pub fn sense(&self) -> bool {
        match self {
            Self::EdgeUse { sense, .. } => *sense,
            _ => self.rich().is_some_and(|r| r.sense),
        }
    }

    pub fn curve(&self) -> Option<u64> {
        match self {
            Self::Edge(e) => e.curve(),
            _ => self.rich().and_then(|r| r.curve),
        }
    }

    /// Why: edge curve payloads are rare, so the edge keeps only the optional shared handle.
    pub fn curve_value(&self) -> Option<&Rc<LegacyValue>> {
        match self {
            Self::Edge(e) => e.curve_value.as_ref(),
            _ => self.rich().and_then(|r| r.curve_value.as_ref()),
        }
    }

    /// Why: only rich definition/instance values carry a definition slot.
    pub fn def(&self) -> u64 {
        self.rich().map(|r| r.def).unwrap_or(0)
    }

    /// Why: only rich values can reference an attribute container.
    pub fn attrs(&self) -> Option<u64> {
        self.rich().and_then(|r| r.attrs)
    }

    /// Why: only rich SketchUp 3-5 material values carry an inline texture flag.
    pub fn inline_tex(&self) -> bool {
        self.rich().is_some_and(|r| r.inline_tex)
    }

    /// Why: only rich face/instance values carry the camera-facing flag.
    pub fn faces_camera(&self) -> bool {
        self.rich().is_some_and(|r| r.faces_camera)
    }

    /// Why: only rich face/instance values carry the sun-shadow flag.
    pub fn shadows_face_sun(&self) -> bool {
        self.rich().is_some_and(|r| r.shadows_face_sun)
    }

    /// Why: only rich instance values carry the scale-mask bits.
    pub fn no_scale_mask(&self) -> u32 {
        self.rich().map(|r| r.no_scale_mask).unwrap_or(0)
    }

    /// Why: only rich instance values distinguish groups from components.
    pub fn is_group(&self) -> bool {
        self.rich().is_some_and(|r| r.is_group)
    }

    /// Why: only rich instance values carry colorization state.
    pub fn colorized(&self) -> bool {
        self.rich().is_some_and(|r| r.colorized)
    }

    /// Why: only rich instance values carry the colorization type.
    pub fn colorize_type(&self) -> i32 {
        self.rich().map(|r| r.colorize_type).unwrap_or(0)
    }

    /// Why: edges store their material inline while rich values read the flat field.
    pub fn mat(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.mat),
            _ => self.rich().map(|r| r.mat).unwrap_or(0),
        }
    }

    /// Why: only rich face/texture values carry a back material.
    pub fn back_mat(&self) -> i32 {
        self.rich().map(|r| r.back_mat).unwrap_or(0)
    }

    /// Why: edges store their layer inline while rich values read the flat field.
    pub fn layer(&self) -> i32 {
        match self {
            Self::Edge(e) => e.layer,
            _ => self.rich().map(|r| r.layer).unwrap_or(0),
        }
    }

    /// Why: edges pack hidden state into flags while rich values keep the flat field.
    pub fn hidden(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.flags & EDGE_HIDDEN != 0),
            _ => self.rich().map(|r| r.hidden).unwrap_or(0),
        }
    }

    /// Why: edges pack the shadow flag while rich values keep the old default of 1.
    pub fn casts_shadows(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.flags & EDGE_CASTS_SHADOWS != 0),
            _ => self.rich().map(|r| r.casts_shadows).unwrap_or(1),
        }
    }

    /// Why: edges pack the shadow flag while rich values keep the old default of 1.
    pub fn receives_shadows(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.flags & EDGE_RECEIVES_SHADOWS != 0),
            _ => self.rich().map(|r| r.receives_shadows).unwrap_or(1),
        }
    }

    /// Why: edges pack softness into flags while rich values keep the flat field.
    pub fn soft(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.flags & EDGE_SOFT != 0),
            _ => self.rich().map(|r| r.soft).unwrap_or(0),
        }
    }

    /// Why: edges pack smoothness into flags while rich values keep the flat field.
    pub fn smooth(&self) -> i32 {
        match self {
            Self::Edge(e) => i32::from(e.flags & EDGE_SMOOTH != 0),
            _ => self.rich().map(|r| r.smooth).unwrap_or(0),
        }
    }

    /// Why: rich colors carry RGB channels; compact variants expose the old default 128.
    pub fn r(&self) -> i32 {
        self.rich().map(|r| r.r).unwrap_or(128)
    }

    /// Why: rich colors carry RGB channels; compact variants expose the old default 128.
    pub fn g(&self) -> i32 {
        self.rich().map(|r| r.g).unwrap_or(128)
    }

    /// Why: rich colors carry RGB channels; compact variants expose the old default 128.
    pub fn b(&self) -> i32 {
        self.rich().map(|r| r.b).unwrap_or(128)
    }

    /// Why: rich colors carry alpha; compact variants expose the old default 255.
    pub fn a(&self) -> i32 {
        self.rich().map(|r| r.a).unwrap_or(255)
    }

    /// Why: only rich materials/colors carry opacity.
    pub fn opacity(&self) -> f64 {
        self.rich().map(|r| r.opacity).unwrap_or(0.0)
    }

    /// Why: only rich textures carry width scale.
    pub fn tw(&self) -> f64 {
        self.rich().map(|r| r.tw).unwrap_or(0.0)
    }

    /// Why: only rich textures carry height scale.
    pub fn th(&self) -> f64 {
        self.rich().map(|r| r.th).unwrap_or(0.0)
    }

    /// Why: only rich material/texture values carry a DIB slot.
    pub fn tex_dib(&self) -> u64 {
        self.rich().map(|r| r.tex_dib).unwrap_or(0)
    }

    /// Why: dimensions are rare, so their decoded data stays boxed in rich values.
    pub fn dimension(&self) -> Option<&LegacyDimension> {
        self.rich().and_then(|r| r.dimension.as_deref())
    }

    /// Why: annotations are rare, so their decoded text stays boxed in rich values.
    pub fn annotation_text(&self) -> Option<&LegacyText> {
        self.rich().and_then(|r| r.annotation_text.as_deref())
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
