//! `ArchiveWriter` - the write-side mirror of the legacy reader's MFC `CArchive` slot/class-ref
//! bookkeeping, plus every entity record encoder the builder uses.

use std::collections::hash_map::RandomState;
use std::collections::HashMap;
use std::hash::{BuildHasher, Hasher};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

#[cfg(test)]
use super::blank_doc;
use super::blank_document::{pack_camera_body, BlankDocument, CameraBodyParams};
#[cfg(test)]
use super::blank_document::{pack_skfont_body, DEFAULT_FONT_NAME, DEFAULT_FONT_POINT_SIZE};
use super::geometry::{
    cross3, normalize3, plane_from_polygon, plane_tolerance, uv_matrix_for_face, wound_opposite,
};
use super::{
    AttributeValue, Color4, DimensionOptions, GuideOptions, Matrix3x3, OrderedAttributeDict,
    OrderedAttributeDictList, Point3, SectionPlaneOptions, SkpWriteError, TextOptions, UvPoint,
};
use crate::glb_textures::decode_png_rgba;

// ---------------------------------------------------------------------------------------------
// Class schema versions (ground truth from real SketchUp files unless noted).
// ---------------------------------------------------------------------------------------------

const LAYER_SCHEMA: u16 = 3;
const MATERIAL_SCHEMA: u16 = 12;
const DIB_SCHEMA: u16 = 3;
const DEFINITION_SCHEMA: u16 = 11;
const INSTANCE_SCHEMA: u16 = 6;
const GROUP_SCHEMA: u16 = 1;
/// UNVERIFIED - no real SketchUp-authored CImage sample was available. The reader never branches
/// on it, so this only affects whether real SketchUp accepts the file; it matches
/// `INSTANCE_SCHEMA` because CImage's read path always expects the trailing GUID, the same
/// "always present" shape CComponentInstance has.
const IMAGE_SCHEMA: u16 = 6;
const THUMBNAIL_SCHEMA: u16 = 1;
const FTC_SCHEMA: u16 = 4;
const ARC_CURVE_SCHEMA: u16 = 3;
const CCURVE_SCHEMA: u16 = 4;
const SECTION_PLANE_SCHEMA: u16 = 3;
const DIMENSION_LINEAR_SCHEMA: u16 = 6;
const SK_FONT_SCHEMA: u16 = 1;
const TEXT_SCHEMA: u16 = 9;
const CONSTRUCTION_LINE_SCHEMA: u16 = 1;
const CONSTRUCTION_POINT_SCHEMA: u16 = 0;
const VIEW_PAGE_SCHEMA: u16 = 13;
const PAGE_CAPTURE_ALL: u32 = 0x7F;

/// 64x32 plain light-grey RGB PNG matching Python's `create._scene_thumbnail_png()`.
/// SketchUp re-renders scene thumbnails itself; it only needs a valid PNG here.
const SCENE_THUMBNAIL_PNG: [u8; 120] = [
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x20, 0x08, 0x02, 0x00, 0x00, 0x00, 0x2D, 0xFF, 0xE9,
    0xD3, 0x00, 0x00, 0x00, 0x3F, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0xED, 0xCF, 0x31, 0x0D, 0x00,
    0x30, 0x0C, 0xC0, 0xB0, 0xF2, 0x47, 0x36, 0x58, 0x05, 0xB1, 0xC3, 0xAA, 0x14, 0x23, 0x48, 0xE6,
    0x1D, 0x37, 0x3A, 0xE0, 0x57, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
    0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03, 0x5A, 0x03,
    0x5A, 0x03, 0xDA, 0x02, 0x59, 0x77, 0xC1, 0x0F, 0xFB, 0x62, 0x1F, 0x32, 0x00, 0x00, 0x00, 0x00,
    0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
];

const SCENE_AXES_HEADER: [u8; 15] = [0x01, 0, 0, 0, 0, 0, 0, 0, 0x01, 0x01, 0, 0, 0, 0, 0];
const SCENE_AXES_DOUBLES: [f64; 12] = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
const SCENE_TAIL_FLAGS: [u8; 5] = [0x00, 0x00, 0x01, 0x01, 0x01];

/// The start/end distance parameter of a construction line unbounded on that side - real
/// SketchUp's own sentinel (`ConstructionLine#start`/`#end` return nil for it).
const CLINE_INFINITE: f64 = 1e30;

const ATTR_TYPE_NULL: u8 = 0x00;
const ATTR_TYPE_BYTE: u8 = 0x02;
const ATTR_TYPE_SHORT: u8 = 0x03;
const ATTR_TYPE_INT32: u8 = 0x04;
const ATTR_TYPE_FLOAT: u8 = 0x05;
const ATTR_TYPE_DOUBLE: u8 = 0x06;
const ATTR_TYPE_BOOL: u8 = 0x07;
const ATTR_TYPE_COLOR: u8 = 0x08;
const ATTR_TYPE_TIME: u8 = 0x09;
const ATTR_TYPE_STRING: u8 = 0x0A;
const ATTR_TYPE_ARRAY: u8 = 0x0B;
const ATTR_TYPE_LENGTH: u8 = 0x0C;
const ATTR_TYPE_POINT3D: u8 = 0x11;
const ATTR_TYPE_VECTOR3D: u8 = 0x12;

/// A definition record's 22-byte "base block" (after its preamble, before the embedded layer
/// list): all zero except offsets 3-4, the same 1,1 padding convention drawbase uses.
const DEFINITION_BASE_BLOCK: [u8; 22] = [
    0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
];

/// A face with no explicit texture positioning stores no CFaceTextureCoords at all, so this is
/// only used to fill the *other* side's slot when just one side is positioned.
const IDENTITY_UV_MATRIX: Matrix3x3 = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
const IDENTITY_MATRIX: Matrix3x3 = IDENTITY_UV_MATRIX;

// ---------------------------------------------------------------------------------------------
// Byte helpers.
// ---------------------------------------------------------------------------------------------

/// Little-endian appends onto a byte buffer.
pub(super) trait PutLe {
    fn put_u16(&mut self, v: u16);
    fn put_u32(&mut self, v: u32);
    fn put_f64(&mut self, v: f64);
    fn put_zeros(&mut self, n: usize);
}

impl PutLe for Vec<u8> {
    fn put_u16(&mut self, v: u16) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_u32(&mut self, v: u32) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_f64(&mut self, v: f64) {
        self.extend_from_slice(&v.to_le_bytes());
    }
    fn put_zeros(&mut self, n: usize) {
        self.resize(self.len() + n, 0);
    }
}

pub(super) fn read_u16_at(buf: &[u8], pos: usize) -> u16 {
    u16::from_le_bytes([buf[pos], buf[pos + 1]])
}

pub(super) fn write_u16_at(buf: &mut [u8], pos: usize, v: u16) {
    buf[pos..pos + 2].copy_from_slice(&v.to_le_bytes());
}

pub(super) fn write_u32_at(buf: &mut [u8], pos: usize, v: u32) {
    buf[pos..pos + 4].copy_from_slice(&v.to_le_bytes());
}

/// Renumber the u16 slot reference at `pos` by `shift`, keeping its 0x8000 class-ref tag bit.
/// Widens to the 6-byte escape form if the new slot lands at or past 0x7FFF: 0x7FFF is the
/// archive's big-tag escape marker and 0x8000|0x7FFF == 0xFFFF its new-class marker, so neither
/// can be an ordinary slot number. Returns how many bytes the field grew by (0 or 4).
pub(super) fn shift_ref(buf: &mut Vec<u8>, pos: usize, shift: i32) -> usize {
    let raw = read_u16_at(buf, pos);
    if raw == 0x7FFF && pos + 6 <= buf.len() {
        let raw32 = u32::from_le_bytes([buf[pos + 2], buf[pos + 3], buf[pos + 4], buf[pos + 5]]);
        let tag32 = raw32 & 0x8000_0000;
        let new_slot32 = ((raw32 & 0x7FFF_FFFF) as i32 + shift) as u32;
        write_u32_at(buf, pos + 2, tag32 | new_slot32);
        return 0;
    }
    let tag_bit = raw & 0x8000;
    let new_slot = i32::from(raw & 0x7FFF) + shift;
    if new_slot < 0x7FFF {
        write_u16_at(buf, pos, tag_bit | new_slot as u16);
        return 0;
    }
    let val = if tag_bit != 0 {
        0x8000_0000 | new_slot as u32
    } else {
        new_slot as u32
    };
    let mut replacement = vec![0xFF, 0x7F];
    replacement.extend_from_slice(&val.to_le_bytes());
    buf.splice(pos..pos + 2, replacement);
    4
}

pub(super) fn backref_bytes(slot: i32) -> Vec<u8> {
    if slot < 0x7FFF {
        (slot as u16).to_le_bytes().to_vec()
    } else {
        let mut out = Vec::with_capacity(6);
        out.put_u16(0x7FFF);
        out.put_u32(slot as u32);
        out
    }
}

/// A checked camera with its defaults filled in.
#[derive(Clone, Copy, Debug)]
pub(super) struct StoredCamera {
    pub eye: Point3,
    pub target: Point3,
    pub up: Point3,
    pub perspective: bool,
    pub fov: f64,
    pub ortho_height: f64,
}

impl StoredCamera {
    /// Body of the `CCamera` record of a scene or of the model's start view.
    pub fn body(&self) -> Vec<u8> {
        pack_camera_body(&CameraBodyParams {
            eye: self.eye,
            target: self.target,
            up: self.up,
            clip_near: 1.0,
            clip_far: 1000.0,
            perspective: self.perspective,
            fov: self.fov,
            ortho_height: self.ortho_height,
            ..CameraBodyParams::default()
        })
    }
}

#[derive(Clone, Debug)]
pub(super) struct StoredScene {
    pub name: String,
    pub camera: StoredCamera,
    pub hidden_layers: Vec<i32>,
}

/// CDib's image format tag from the file's own magic bytes: 4 for PNG, 1 for JPEG, 3 for TIFF.
pub(super) fn detect_image_subtype(image_bytes: &[u8]) -> Result<u32, SkpWriteError> {
    const PNG_SIG: [u8; 8] = [0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n'];
    if image_bytes.starts_with(&PNG_SIG) {
        Ok(4)
    } else if image_bytes.starts_with(&[0xFF, 0xD8, 0xFF]) {
        Ok(1)
    } else if image_bytes.starts_with(&[0x49, 0x49, 0x2A, 0x00])
        || image_bytes.starts_with(&[0x4D, 0x4D, 0x00, 0x2A])
    {
        Ok(3)
    } else {
        Err(SkpWriteError::new(
            "unrecognized image format - only PNG, JPEG, and TIFF textures are supported \
             (detected from the file's own magic bytes, not its extension)",
        ))
    }
}

// ---------------------------------------------------------------------------------------------
// GUIDs and timestamps.
// ---------------------------------------------------------------------------------------------

/// Where definition/instance GUIDs and definition timestamps come from.
#[derive(Clone, Debug)]
pub(super) enum IdSource {
    /// Random v4 GUIDs and the current time - what real files get.
    Random,
    /// Reproducible output for byte-exact tests: GUID `n` is bytes `n*16 + i` (with the v4
    /// version/variant bits applied) and every timestamp is fixed.
    Deterministic { next: u32, timestamp: u32 },
}

impl IdSource {
    pub fn guid(&mut self) -> [u8; 16] {
        let mut b = [0u8; 16];
        match self {
            IdSource::Random => {
                b[..8].copy_from_slice(&random_u64().to_le_bytes());
                b[8..].copy_from_slice(&random_u64().to_le_bytes());
            }
            IdSource::Deterministic { next, .. } => {
                let n = *next;
                *next = next.wrapping_add(1);
                for (i, byte) in (0u32..).zip(b.iter_mut()) {
                    *byte = (n.wrapping_mul(16).wrapping_add(i) & 0xFF) as u8;
                }
            }
        }
        b[6] = (b[6] & 0x0F) | 0x40; // RFC 4122 version 4
        b[8] = (b[8] & 0x3F) | 0x80; // RFC 4122 variant 10
        b
    }

    pub fn timestamp(&self) -> u32 {
        match self {
            IdSource::Random => SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_or(0, |d| d.as_secs() as u32),
            IdSource::Deterministic { timestamp, .. } => *timestamp,
        }
    }
}

/// 64 random bits from std alone: SipHash keyed by `RandomState`'s per-process random keys, over
/// a process-wide counter and the current time.
fn random_u64() -> u64 {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let mut hasher = RandomState::new().build_hasher();
    hasher.write_u64(COUNTER.fetch_add(1, Ordering::Relaxed));
    if let Ok(now) = SystemTime::now().duration_since(UNIX_EPOCH) {
        hasher.write_u128(now.as_nanos());
    }
    hasher.finish()
}

fn hex_digit(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

/// Legacy CArchive UUID fields use Windows GUID byte order, unlike the canonical string.
pub(super) fn archive_uuid(value: &str, ids: &mut IdSource) -> Result<[u8; 16], SkpWriteError> {
    let mut bytes = if value.is_empty() {
        ids.guid()
    } else {
        let raw = value.as_bytes();
        let mut hex = [0u8; 32];
        if raw.len() == 32 {
            hex.copy_from_slice(raw);
        } else if raw.len() == 36
            && raw[8] == b'-'
            && raw[13] == b'-'
            && raw[18] == b'-'
            && raw[23] == b'-'
        {
            let mut out_idx = 0;
            for (idx, &b) in raw.iter().enumerate() {
                if idx != 8 && idx != 13 && idx != 18 && idx != 23 {
                    hex[out_idx] = b;
                    out_idx += 1;
                }
            }
        } else {
            return Err(SkpWriteError::new(
                "GUID must contain 32 hex digits or use 8-4-4-4-12 notation",
            ));
        }
        let mut parsed = [0u8; 16];
        for (idx, slot) in parsed.iter_mut().enumerate() {
            let hi = hex_digit(hex[2 * idx])
                .ok_or_else(|| SkpWriteError::new("GUID contains a non-hex digit"))?;
            let lo = hex_digit(hex[2 * idx + 1])
                .ok_or_else(|| SkpWriteError::new("GUID contains a non-hex digit"))?;
            *slot = (hi << 4) | lo;
        }
        parsed
    };
    bytes[..4].reverse();
    bytes[4..6].reverse();
    bytes[6..8].reverse();
    Ok(bytes)
}

// ---------------------------------------------------------------------------------------------
// Shared write-side state and parameter bundles.
// ---------------------------------------------------------------------------------------------

/// Ordered list of named attribute dictionaries, in write order.
pub(super) type AttributeDictList = OrderedAttributeDictList;

/// Exact-coordinate key for vertex sharing. `-0.0` and `0.0` are one key, matching the C++
/// `std::map<Point3, int>` (which compares with `<`).
fn point_key(p: Point3) -> [u64; 3] {
    p.map(|v| if v == 0.0 { 0 } else { v.to_bits() })
}

/// The vertex/edge sharing state of one entity list (the root model or one definition).
#[derive(Debug, Default)]
pub(super) struct Topology {
    vertex_slots: HashMap<[u64; 3], i32>,
    /// (min vertex slot, max vertex slot) -> (edge slot, the edge's own first vertex slot).
    edges: HashMap<(i32, i32), (i32, i32)>,
}

#[derive(Clone, Copy, Debug, Default)]
pub(super) struct EdgeFlags {
    pub hidden: bool,
    pub soft: bool,
    pub smooth: bool,
}

/// Curve parameters shared by every edge of a circle/arc - see `write_arc_curve`.
#[derive(Clone, Copy, Debug)]
pub(super) struct ArcCurveParams {
    pub center: Point3,
    pub normal: Point3,
    /// The arc's fixed 0-angle reference direction (unit vector times radius).
    pub xaxis: Point3,
    pub start_angle: f64,
    pub end_angle: f64,
    pub yaxis: Point3,
    pub num_segments: u32,
}

/// The curve object an edge chain's edges share, declared inline by its first new edge.
#[derive(Clone, Copy, Debug)]
pub(super) enum ChainCurve<'a> {
    None,
    Arc(&'a ArcCurveParams),
    Polyline,
}

#[derive(Debug, Default)]
struct EdgeChain {
    edge_slots: Vec<i32>,
    edge_senses: Vec<u8>,
    new_entities: i32,
}

/// Everything about one face except its outer boundary points.
#[derive(Clone, Copy, Debug)]
pub(super) struct FaceSpec<'a> {
    pub material: i32,
    pub layer: i32,
    pub back_material: i32,
    pub hidden: bool,
    pub edges: EdgeFlags,
    pub front_uv: Option<&'a [UvPoint]>,
    pub back_uv: Option<&'a [UvPoint]>,
    pub attribute_dicts: &'a [OrderedAttributeDict],
    pub curve: Option<&'a ArcCurveParams>,
    pub holes: &'a [Vec<Point3>],
}

/// A texture image to embed: its bytes, the path string stored with it, and its CDib subtype.
#[derive(Clone, Copy, Debug)]
pub(super) struct TextureSource<'a> {
    pub bytes: &'a [u8],
    pub path: &'a str,
    pub subtype: u32,
}

/// One placement of a definition (component instance, group or image).
#[derive(Clone, Copy, Debug)]
pub(super) struct Placement<'a> {
    pub definition_slot: i32,
    pub name: &'a str,
    pub translation: Point3,
    pub matrix3x3: Option<Matrix3x3>,
    pub material: i32,
    pub layer: i32,
    pub attribute_dicts: &'a [OrderedAttributeDict],
    pub hidden: bool,
}

// ---------------------------------------------------------------------------------------------
// ArchiveWriter.
// ---------------------------------------------------------------------------------------------

#[derive(Clone, Debug)]
pub(super) struct ArchiveWriter {
    pub next_slot: i32,
    pub class_slot: HashMap<&'static str, i32>,
    pub next_pid: u64,
    attr_container_slot: i32,
    attribute_named_slot: i32,
    ccamera_slot: i32,
    dim_font_payload: Vec<u8>,
    pub buf: Vec<u8>,
    /// One CSkFont per file: serialized inline at the first dimension/text's font field and
    /// back-referenced afterwards (shared from `definition_writer` into `geometry_writer`).
    pub(super) dim_font_slot: Option<i32>,
}

impl ArchiveWriter {
    #[cfg(test)]
    pub fn new(next_slot: i32, class_slot: HashMap<&'static str, i32>, next_pid: u64) -> Self {
        let doc = blank_doc();
        Self::with_doc(
            next_slot,
            class_slot,
            next_pid,
            doc,
            pack_skfont_body(DEFAULT_FONT_NAME, DEFAULT_FONT_POINT_SIZE, 0, false, 1.0),
        )
    }

    pub fn with_doc(
        next_slot: i32,
        class_slot: HashMap<&'static str, i32>,
        next_pid: u64,
        doc: &BlankDocument,
        dim_font_payload: Vec<u8>,
    ) -> Self {
        ArchiveWriter {
            next_slot,
            class_slot,
            next_pid,
            attr_container_slot: doc.attr_container_slot,
            attribute_named_slot: doc.attribute_named_slot,
            ccamera_slot: doc.ccamera_slot,
            dim_font_payload,
            buf: Vec::new(),
            dim_font_slot: None,
        }
    }

    fn alloc(&mut self) -> i32 {
        let slot = self.next_slot;
        self.next_slot += 1;
        slot
    }

    pub fn alloc_pid(&mut self) -> u64 {
        let pid = self.next_pid;
        self.next_pid += 1;
        pid
    }

    /// Declares `class_name` on first use (or short-class-refs it afterwards) and always
    /// allocates a fresh object slot for the value that follows. Slot 0x7FFF is excluded from the
    /// short form (0x8000 | 0x7FFF == 0xFFFF is the new-class-declaration marker).
    fn new_of_known_class(&mut self, class_name: &'static str, schema: u16) -> i32 {
        match self.class_slot.get(class_name) {
            None => {
                self.buf.put_u16(0xFFFF);
                self.buf.put_u16(schema);
                self.buf.put_u16(class_name.len() as u16);
                self.buf.extend_from_slice(class_name.as_bytes());
                let class_slot = self.alloc();
                self.class_slot.insert(class_name, class_slot);
            }
            Some(&slot) if slot < 0x7FFF => self.buf.put_u16(0x8000 | slot as u16),
            Some(&slot) => {
                self.buf.put_u16(0x7FFF);
                self.buf.put_u32(0x8000_0000 | slot as u32);
            }
        }
        self.alloc()
    }

    /// A class-ref to a class the scaffold prefix already declares.
    fn scaffold_class_ref(&mut self, slot: i32) {
        if slot < 0x7FFF {
            self.buf.put_u16(0x8000 | slot as u16);
        } else {
            self.buf.put_u16(0x7FFF);
            self.buf.put_u32(0x8000_0000 | slot as u32);
        }
        self.alloc(); // a class-ref always allocates an object slot, even a bookkeeping-only one
    }

    fn write_null(&mut self) {
        self.buf.put_u16(0);
    }

    /// Same 0x7FFF exclusion as `new_of_known_class`, for the plain (no class bit) case.
    fn backref(&mut self, slot: i32) {
        if slot < 0x7FFF {
            self.buf.put_u16(slot as u16);
        } else {
            self.buf.put_u16(0x7FFF);
            self.buf.put_u32(slot as u32);
        }
    }

    /// A pid as a byte mask of its non-zero bytes followed by those bytes.
    fn write_pid(&mut self, pid: u64) {
        let bytes = pid.to_le_bytes();
        let mask = bytes
            .iter()
            .enumerate()
            .filter(|(_, b)| **b != 0)
            .fold(0u8, |m, (bit, _)| m | (1 << bit));
        self.buf.push(mask);
        self.buf.extend(bytes.iter().filter(|b| **b != 0));
    }

    /// The entity preamble: attribute-container pointer, then pid (a fresh one unless given).
    fn preamble(&mut self, pid: Option<u64>, real_attrs: bool) {
        if real_attrs {
            // Ground truth: CComponentDefinition and CComponentInstance reference a real (but
            // childless) CAttributeContainer here instead of the null every other entity uses.
            self.scaffold_class_ref(self.attr_container_slot);
            self.buf.put_zeros(3);
            self.buf.put_u16(0); // empty children-list terminator
        } else {
            self.write_null(); // no CAttributeContainer
        }
        let pid = pid.unwrap_or_else(|| self.alloc_pid());
        self.write_pid(pid);
    }

    /// Like `preamble(real_attrs = true)`, but the container's children list holds an optional
    /// CFaceTextureCoords followed by zero or more CAttributeNamed dictionaries.
    fn preamble_with_real_attrs(
        &mut self,
        front_matrix: Option<Matrix3x3>,
        back_matrix: Option<Matrix3x3>,
        attribute_dicts: &[OrderedAttributeDict],
        pid: Option<u64>,
    ) -> Result<(), SkpWriteError> {
        self.scaffold_class_ref(self.attr_container_slot);
        self.buf.put_zeros(3);
        for dict in attribute_dicts {
            self.write_attribute_dict(&dict.name, &dict.entries)?;
        }
        if front_matrix.is_some() || back_matrix.is_some() {
            self.write_face_texture_coords(front_matrix, back_matrix);
        }
        self.write_null(); // children-list terminator
        let pid = pid.unwrap_or_else(|| self.alloc_pid());
        self.write_pid(pid);
        Ok(())
    }

    fn write_face_texture_coords(&mut self, front: Option<Matrix3x3>, back: Option<Matrix3x3>) {
        self.new_of_known_class("CFaceTextureCoords", FTC_SCHEMA);
        self.preamble(Some(0), false);
        self.buf.put_u32(0);
        let mut ks = [0.0; 24];
        ks[..9].copy_from_slice(&front.unwrap_or(IDENTITY_UV_MATRIX));
        ks[12..21].copy_from_slice(&back.unwrap_or(IDENTITY_UV_MATRIX));
        for v in ks {
            self.buf.put_f64(v);
        }
        self.buf.put_u32(0); // front pin count - this writer always emits a solved matrix
        self.buf.put_u32(0); // back pin count
        self.buf.put_u32(u32::from(front.is_some())); // fflags bit 0: front positioned
        self.buf.put_u32(u32::from(back.is_some())); // bflags bit 0: back positioned
    }

    fn write_attribute_value(&mut self, value: &AttributeValue) -> Result<(), SkpWriteError> {
        match value {
            AttributeValue::Null => {
                self.buf.push(ATTR_TYPE_NULL);
            }
            AttributeValue::Byte(v) => {
                self.buf.push(ATTR_TYPE_BYTE);
                self.buf.push(*v);
            }
            AttributeValue::Short(v) => {
                self.buf.push(ATTR_TYPE_SHORT);
                self.buf.extend_from_slice(&v.to_le_bytes());
            }
            AttributeValue::Int32(i) => {
                self.buf.push(ATTR_TYPE_INT32);
                self.buf.extend_from_slice(&i.to_le_bytes());
            }
            AttributeValue::Float(f) => {
                self.buf.push(ATTR_TYPE_FLOAT);
                self.buf.extend_from_slice(&f.to_le_bytes());
            }
            AttributeValue::Double(d) => {
                self.buf.push(ATTR_TYPE_DOUBLE);
                self.buf.put_f64(*d);
            }
            AttributeValue::Bool(b) => {
                self.buf.push(ATTR_TYPE_BOOL);
                self.buf.push(u8::from(*b));
            }
            AttributeValue::Color(c) => {
                self.buf.push(ATTR_TYPE_COLOR);
                self.buf.extend_from_slice(c);
            }
            AttributeValue::Timestamp(t) => {
                self.buf.push(ATTR_TYPE_TIME);
                self.buf.put_u32(*t);
            }
            AttributeValue::String(s) => {
                self.buf.push(ATTR_TYPE_STRING);
                self.write_str(s)?;
            }
            AttributeValue::Length(l) => {
                self.buf.push(ATTR_TYPE_LENGTH);
                self.buf.put_f64(*l);
            }
            AttributeValue::Point3d(p) => {
                self.buf.push(ATTR_TYPE_POINT3D);
                for v in p {
                    self.buf.put_f64(*v);
                }
            }
            AttributeValue::Vector3d(p) => {
                self.buf.push(ATTR_TYPE_VECTOR3D);
                for v in p {
                    self.buf.put_f64(*v);
                }
            }
            AttributeValue::Array(items) => {
                self.buf.push(ATTR_TYPE_ARRAY);
                self.buf.put_u32(items.len() as u32);
                for item in items {
                    self.write_attribute_value(item)?;
                }
            }
        }
        Ok(())
    }

    fn write_attribute_dict(
        &mut self,
        dict_name: &str,
        entries: &[(String, AttributeValue)],
    ) -> Result<(), SkpWriteError> {
        self.scaffold_class_ref(self.attribute_named_slot);
        self.buf.put_zeros(3); // null attrs (2) + mask=0 (1), pid=0
        self.buf.put_u32(0); // ground truth: read and discarded by the reader too
        self.write_str(dict_name)?;
        for (key, value) in entries {
            self.write_str(key)?;
            self.write_attribute_value(value)?;
        }
        self.write_str("")?; // empty-key terminator
        self.buf.put_u32(0);
        Ok(())
    }

    fn drawbase(&mut self, mat: i32, layer: i32, hidden: bool, edges: EdgeFlags) {
        self.drawbase_locked(mat, layer, hidden, edges, false);
    }

    fn drawbase_locked(
        &mut self,
        mat: i32,
        layer: i32,
        hidden: bool,
        edges: EdgeFlags,
        locked: bool,
    ) {
        let mut b = [0u8; 10];
        write_u16_at(&mut b, 0, mat as u16);
        b[2] = u8::from(hidden);
        // Offsets 3-4 are unused padding per the reader, but real SketchUp silently drops any
        // entity whose drawbase has them zeroed - they must be 1, 1.
        b[3] = 1;
        b[4] = 1;
        b[5] = u8::from(edges.soft);
        b[6] = u8::from(edges.smooth);
        b[7] = u8::from(locked);
        write_u16_at(&mut b, 8, layer as u16);
        self.buf.extend_from_slice(&b);
    }

    /// A guide's preamble: a real attribute container only when there is something to put in it.
    fn guide_preamble(&mut self, dicts: &[OrderedAttributeDict]) -> Result<(), SkpWriteError> {
        if dicts.is_empty() {
            self.preamble(None, false);
            Ok(())
        } else {
            self.preamble_with_real_attrs(None, None, dicts, None)
        }
    }

    /// A guide's drawbase: default material, the guide's layer and hidden flag.
    fn guide_drawbase(&mut self, options: &GuideOptions) {
        self.drawbase(
            0,
            options.layer.unwrap_or(0),
            options.hidden,
            EdgeFlags::default(),
        );
    }

    fn write_vertex(&mut self, point: Point3) -> i32 {
        let slot = self.new_of_known_class("CVertex", 0);
        self.preamble(None, false);
        for v in point {
            self.buf.put_f64(v);
        }
        slot
    }

    /// One CArcCurve record: the shared geometric-parameter object every straight CEdge of a
    /// circle/arc back-references.
    fn write_arc_curve(&mut self, p: &ArcCurveParams) -> i32 {
        // Callers validate 3..=255 first; the format itself stores a single byte.
        debug_assert!(p.num_segments <= 0xFF);
        let slot = self.new_of_known_class("CArcCurve", ARC_CURVE_SCHEMA);
        self.preamble(None, false);
        self.buf.push(0);
        self.buf.push(p.num_segments as u8);
        self.buf.put_zeros(3);
        let vals = [
            p.center[0],
            p.center[1],
            p.center[2],
            p.normal[0],
            p.normal[1],
            p.normal[2],
            p.xaxis[0],
            p.xaxis[1],
            p.xaxis[2],
            p.start_angle,
            p.end_angle,
            p.yaxis[0],
            p.yaxis[1],
            p.yaxis[2],
        ];
        for v in vals {
            self.buf.put_f64(v);
        }
        slot
    }

    /// One CCurve record (a freeform polyline grouping): a constant 1-byte type tag, then the
    /// edge count as a u32.
    fn write_curve(&mut self, num_edges: u32) -> i32 {
        let slot = self.new_of_known_class("CCurve", CCURVE_SCHEMA);
        self.preamble(None, false);
        self.buf.push(1);
        self.buf.put_u32(num_edges);
        slot
    }

    /// An MFC CString: `FF FE FF`, the UTF-16 code-unit length as `AfxWriteStringLength` writes it
    /// (`u8` below `0xFF`, `0xFF + u16` below `0xFFFE`, `0xFF + 0xFFFF + u32` otherwise), then
    /// UTF-16LE code units.
    pub fn write_str(&mut self, s: &str) -> Result<(), SkpWriteError> {
        let n = s.encode_utf16().count();
        if n >= 0xFFFF_FFFF {
            return Err(SkpWriteError::new("string too long to encode"));
        }
        self.buf.extend_from_slice(&[0xFF, 0xFE, 0xFF]);
        if n < 0xFF {
            self.buf.push(n as u8);
        } else if n < 0xFFFE {
            self.buf.push(0xFF);
            self.buf.put_u16(n as u16);
        } else {
            self.buf.push(0xFF);
            self.buf.put_u16(0xFFFF);
            self.buf.put_u32(n as u32);
        }
        for unit in s.encode_utf16() {
            self.buf.put_u16(unit);
        }
        Ok(())
    }

    fn write_dim_font_ref(&mut self) {
        match self.dim_font_slot {
            Some(slot) => self.backref(slot),
            None => {
                self.dim_font_slot = Some(self.new_of_known_class("CSkFont", SK_FONT_SCHEMA));
                let payload = self.dim_font_payload.clone();
                self.buf.extend_from_slice(&payload);
            }
        }
    }

    pub(super) fn prepare_dimension(
        p1: Point3,
        p2: Point3,
        offset: f64,
        offset_vector: Option<Point3>,
        text: &str,
    ) -> Result<(Point3, Point3, f64), SkpWriteError> {
        if p1.iter().chain(&p2).any(|c| !c.is_finite()) {
            return Err(SkpWriteError::new(
                "add_dimension coordinates must be finite",
            ));
        }
        if p1 == p2 {
            return Err(SkpWriteError::new("add_dimension endpoints coincide"));
        }
        if text.encode_utf16().count() >= 0xFFFF_FFFF {
            return Err(SkpWriteError::new("string too long to encode"));
        }
        let mut offset = offset;
        let mut normal = [0.0, 0.0, 1.0];
        let mut xaxis = [1.0, 0.0, 0.0];
        if let Some(v) = offset_vector {
            if v.iter().any(|c| !c.is_finite()) {
                return Err(SkpWriteError::new(
                    "add_dimension coordinates must be finite",
                ));
            }
            xaxis = [p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]];
            let length = xaxis[0].hypot(xaxis[1]).hypot(xaxis[2]);
            if !length.is_finite() || length == 0.0 {
                return Err(SkpWriteError::new(
                    "add_dimension segment length must be finite and nonzero",
                ));
            }
            xaxis = [xaxis[0] / length, xaxis[1] / length, xaxis[2] / length];
            // Only the component perpendicular to the measured segment places the line.
            normal = cross3(xaxis, v);
            offset = normal[0].hypot(normal[1]).hypot(normal[2]);
            if !offset.is_finite() {
                return Err(SkpWriteError::new("add_dimension offset must be finite"));
            }
            if offset > 0.0 {
                normal = [normal[0] / offset, normal[1] / offset, normal[2] / offset];
            } else {
                // A stable plane is still needed when the dimension line has zero offset.
                let seed = if xaxis[2].abs() < 0.9 {
                    [0.0, 0.0, 1.0]
                } else {
                    [0.0, 1.0, 0.0]
                };
                normal = normalize3(cross3(xaxis, seed))?;
            }
        } else if !offset.is_finite() {
            return Err(SkpWriteError::new("dimension offset must be finite"));
        }
        Ok((normal, xaxis, offset))
    }

    /// A FREE linear dimension between two explicit points. The layout is the byte-exact one the
    /// real SDK writes for free dimensions (docs/dimension-record-notes.md): connection type 1
    /// with the point stored inline in each connection block and null object refs.
    pub fn write_dimension(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset: f64,
        offset_vector: Option<Point3>,
        options: &DimensionOptions,
    ) -> Result<(), SkpWriteError> {
        let (normal, xaxis, offset) =
            Self::prepare_dimension(p1, p2, offset, offset_vector, &options.text)?;
        self.new_of_known_class("CDimensionLinear", DIMENSION_LINEAR_SCHEMA);
        self.preamble(None, false);
        self.drawbase(
            0,
            options.layer.unwrap_or(0),
            options.hidden,
            EdgeFlags::default(),
        );
        self.write_str(&options.text)?; // empty = auto-computed measurement text
        self.write_dim_font_ref();
        // connection 1: [u8 0][u32 0][u32 type=1][u32 4][point A], null ref
        self.buf.put_zeros(5);
        self.buf.put_u32(1);
        self.buf.put_u32(4);
        for v in p1 {
            self.buf.put_f64(v);
        }
        self.buf.put_u16(0);
        // connection 2: [u16 0][f64 0][u32 type=1][u32 4][point B], null ref
        self.buf.put_zeros(10);
        self.buf.put_u32(1);
        self.buf.put_u32(4);
        for v in p2 {
            self.buf.put_f64(v);
        }
        self.buf.put_u16(0);
        // placement block: the plane normal and X axis (SDK free-dimension defaults unless an
        // offset vector placed the line), the constrained axis, and the offset
        self.buf.put_zeros(2);
        self.buf.put_f64(0.0);
        for v in normal.into_iter().chain(xaxis) {
            self.buf.put_f64(v);
        }
        // Constrain to the plane X axis: the signed side is encoded by its normal.
        self.buf.put_u32(u32::from(offset_vector.is_some()));
        self.buf.put_f64(offset);
        self.buf.put_f64(0.0);
        self.buf.put_u32(1);
        Ok(())
    }

    pub(super) fn prepare_text(
        text: &str,
        point: Point3,
        leader: Point3,
        options: &TextOptions,
    ) -> Result<Point3, SkpWriteError> {
        if point.iter().chain(&leader).any(|v| !v.is_finite()) {
            return Err(SkpWriteError::new("add_text coordinates must be finite"));
        }
        if !(0..=2).contains(&options.leader_type) || !(0..=4).contains(&options.arrow_type) {
            return Err(SkpWriteError::new("add_text invalid leader or arrow type"));
        }
        if let Some(screen) = options.screen_position {
            for value in screen {
                if !value.is_finite() || !(0.0..=1.0).contains(&value) {
                    return Err(SkpWriteError::new(
                        "add_text screen position must be between zero and one",
                    ));
                }
            }
        }
        if text.encode_utf16().count() >= 0xFFFF_FFFF {
            return Err(SkpWriteError::new("string too long to encode"));
        }
        Ok(leader)
    }

    /// A leader or screen text anchored at `point`, label at `point + leader`. Mirrors human-drawn
    /// leader texts from real files (the SDK's own create only makes SCREEN texts): screen slot
    /// zeroed unless `options.screen_position` is set, the free-connection block dimensions use,
    /// the label's world position in the placement tail, and leader type / arrow delimiter.
    pub fn write_text(
        &mut self,
        text: &str,
        point: Point3,
        leader: Point3,
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        let label = Self::prepare_text(text, point, leader, options)?;
        self.new_of_known_class("CText", TEXT_SCHEMA);
        self.preamble(None, false);
        self.drawbase(
            0,
            options.layer.unwrap_or(0),
            options.hidden,
            EdgeFlags::default(),
        );
        self.write_dim_font_ref();
        for value in options.screen_position.unwrap_or([0.0, 0.0]) {
            self.buf.put_f64(value);
        }
        self.buf.put_u32(1);
        self.buf.put_u32(4);
        for v in point {
            self.buf.put_f64(v);
        }
        self.buf.put_zeros(12);
        for v in label {
            self.buf.put_f64(v);
        }
        self.buf.put_zeros(16);
        self.buf.put_f64(1.0);
        // Native type 0 is screen text. A leaderless owner-local label must remain
        // type 2 with its independent display flag cleared, preserving both points.
        let leader_type = if options.screen_position.is_some() {
            0
        } else if options.leader_type == 0 {
            2
        } else {
            options.leader_type as u32
        };
        let keep_leader = options.screen_position.is_some() || options.leader_type != 0;
        let display_leader = options.display_leader && keep_leader;
        self.buf.put_u32(leader_type);
        self.buf.put_u32(1);
        self.buf.put_u16(1);
        self.buf.put_u32(options.arrow_type as u32);
        self.buf.push(u8::from(display_leader));
        self.write_str(text)?;
        self.buf.put_zeros(5);
        Ok(())
    }

    /// A construction line: point + unit direction + signed start/end distance parameters along
    /// it (ground truth: SketchUp 2025, SDK/Ruby cross-checked). Exactly one of `point2` (bounded
    /// segment) or `direction` (unbounded, written with the real +/-1e30 sentinel) is required.
    pub(super) fn resolve_construction_line(
        point: Point3,
        point2: Option<Point3>,
        direction: Option<Point3>,
    ) -> Result<(Point3, f64, f64), SkpWriteError> {
        match (point2, direction) {
            (Some(p2), None) => {
                let d = [p2[0] - point[0], p2[1] - point[1], p2[2] - point[2]];
                let length = d[0].hypot(d[1]).hypot(d[2]);
                if !length.is_finite() || length == 0.0 {
                    return Err(SkpWriteError::new(
                        "add_construction_line: point and point2 coincide",
                    ));
                }
                Ok(([d[0] / length, d[1] / length, d[2] / length], 0.0, length))
            }
            (None, Some(d)) => {
                let dlen = d[0].hypot(d[1]).hypot(d[2]);
                if !dlen.is_finite() || dlen == 0.0 {
                    return Err(SkpWriteError::new(
                        "add_construction_line: direction must be nonzero",
                    ));
                }
                Ok((
                    [d[0] / dlen, d[1] / dlen, d[2] / dlen],
                    -CLINE_INFINITE,
                    CLINE_INFINITE,
                ))
            }
            _ => Err(SkpWriteError::new(
                "add_construction_line: pass exactly one of point2 or direction",
            )),
        }
    }

    pub fn write_construction_line(
        &mut self,
        point: Point3,
        point2: Option<Point3>,
        direction: Option<Point3>,
        options: &GuideOptions,
        dicts: &[OrderedAttributeDict],
    ) -> Result<(), SkpWriteError> {
        let (dir, start_param, end_param) =
            Self::resolve_construction_line(point, point2, direction)?;
        self.new_of_known_class("CConstructionLine", CONSTRUCTION_LINE_SCHEMA);
        self.guide_preamble(dicts)?;
        self.guide_drawbase(options);
        for v in [
            point[0],
            point[1],
            point[2],
            dir[0],
            dir[1],
            dir[2],
            start_param,
            end_param,
        ] {
            self.buf.put_f64(v);
        }
        self.buf.put_zeros(4); // trailer
        Ok(())
    }

    /// A construction point. A second, always-zero 3-double block and a trailing zero byte follow
    /// the position - reserved, written as zero to match every real sample.
    pub fn write_construction_point(
        &mut self,
        position: Point3,
        options: &GuideOptions,
        dicts: &[OrderedAttributeDict],
    ) -> Result<(), SkpWriteError> {
        self.new_of_known_class("CConstructionPoint", CONSTRUCTION_POINT_SCHEMA);
        self.guide_preamble(dicts)?;
        self.guide_drawbase(options);
        for v in [position[0], position[1], position[2], 0.0, 0.0, 0.0] {
            self.buf.put_f64(v);
        }
        self.buf.put_zeros(1);
        Ok(())
    }

    pub(super) fn prepare_section_plane(
        point: Point3,
        normal: Point3,
    ) -> Result<[f64; 4], SkpWriteError> {
        let nlen = normal[0].hypot(normal[1]).hypot(normal[2]);
        if !nlen.is_finite() || nlen == 0.0 {
            return Err(SkpWriteError::new(
                "add_section_plane: normal must be nonzero",
            ));
        }
        let (a, b, c) = (normal[0] / nlen, normal[1] / nlen, normal[2] / nlen);
        let d = -(a * point[0] + b * point[1] + c * point[2]);
        if !d.is_finite() {
            return Err(SkpWriteError::new(
                "add_section_plane: section plane offset must be finite",
            ));
        }
        Ok([a, b, c, d])
    }

    /// A section plane: preamble + drawbase + (a, b, c, d) with a*x + b*y + c*z + d = 0 (unit
    /// normal, d = -(normal . point)), the form `SectionPlane#get_plane` returns. The v18+
    /// name/label pair is omitted: this writer only produces v17 files.
    pub fn write_section_plane(
        &mut self,
        point: Point3,
        normal: Point3,
        options: &SectionPlaneOptions,
    ) -> Result<(), SkpWriteError> {
        let plane = Self::prepare_section_plane(point, normal)?;
        self.new_of_known_class("CSectionPlane", SECTION_PLANE_SCHEMA);
        self.preamble(None, false);
        self.drawbase_locked(
            0,
            options.layer.unwrap_or(0),
            options.hidden,
            EdgeFlags::default(),
            options.locked,
        );
        for v in plane {
            self.buf.put_f64(v);
        }
        Ok(())
    }

    /// A solid-color material. The stored f64 is TRANSPARENCY (0 = opaque), gated by the u8
    /// after it - see `write_textured_material`.
    pub fn write_material(
        &mut self,
        name: &str,
        rgba: Color4,
        opacity: Option<f64>,
        dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        if let Some(op) = opacity {
            if !op.is_finite() {
                return Err(SkpWriteError::new("material opacity must be finite"));
            }
        }
        let slot = self.new_of_known_class("CMaterial", MATERIAL_SCHEMA);
        if dicts.is_empty() {
            self.preamble(None, false);
        } else {
            self.preamble_with_real_attrs(None, None, dicts, None)?;
        }
        self.write_str(name)?;
        self.buf.put_u16(0); // texflag: solid color, no texture
        self.buf.extend_from_slice(&rgba);
        self.write_str("")?; // texture path (empty - no texture)
        self.buf.put_zeros(8);
        self.buf.put_f64(opacity.map_or(1.0, |o| 1.0 - o));
        self.buf.push(u8::from(opacity.is_some())); // use_opacity gates it
        Ok(slot)
    }

    /// An image-textured material. `subtype` is CDib's format tag (see `detect_image_subtype`).
    ///
    /// The applied size (both default 1.0) is how much model space one tile covers, in inches.
    /// A face textured without positioning carries no per-face UV record, so for it this pair IS
    /// the mapping - and the reader divides a positioned face's UV by it too. (It once defaulted
    /// to a garbage sentinel pattern copied from one SDK sample, which real SketchUp renders as a
    /// vertically-smeared texture.)
    fn average_texture_rgba(image: &TextureSource<'_>) -> Color4 {
        if image.subtype != 4 {
            return [255, 255, 255, 255];
        }
        let Ok(decoded) = decode_png_rgba(image.bytes) else {
            return [255, 255, 255, 255];
        };
        let count = u64::from(decoded.width) * u64::from(decoded.height);
        if count == 0 || decoded.rgba.len() as u64 != count * 4 {
            return [255, 255, 255, 255];
        }
        let (mut sr, mut sg, mut sb, mut sa) = (0u64, 0u64, 0u64, 0u64);
        for &[r, g, b, a] in decoded.rgba.as_chunks::<4>().0 {
            sr += u64::from(r);
            sg += u64::from(g);
            sb += u64::from(b);
            sa += u64::from(a);
        }
        [
            (sr / count) as u8,
            (sg / count) as u8,
            (sb / count) as u8,
            (sa / count) as u8,
        ]
    }

    pub fn write_textured_material(
        &mut self,
        name: &str,
        image: &TextureSource<'_>,
        applied_height: Option<f64>,
        applied_width: Option<f64>,
        opacity: Option<f64>,
        dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        if let Some(op) = opacity {
            if !op.is_finite() {
                return Err(SkpWriteError::new("texture opacity must be finite"));
            }
        }
        let slot = self.new_of_known_class("CMaterial", MATERIAL_SCHEMA);
        if dicts.is_empty() {
            self.preamble(None, false);
        } else {
            self.preamble_with_real_attrs(None, None, dicts, None)?;
        }
        self.write_str(name)?;
        self.buf.put_u16(1); // texflag: textured
        self.buf.put_zeros(2);
        self.new_of_known_class("CDib", DIB_SCHEMA);
        self.buf.put_u32(image.subtype);
        self.buf.put_u32(image.bytes.len() as u32);
        self.buf.extend_from_slice(image.bytes);
        if image.subtype == 1 {
            // JPEG only: ground truth is a constant 90 whatever the source's own quality.
            self.buf.put_u32(90);
        }
        self.buf.put_f64(applied_width.unwrap_or(1.0));
        self.buf.put_f64(applied_height.unwrap_or(1.0));
        self.write_str(image.path)?;
        // Image average RGBA, 0x00 separator, then material paint RGBA (alpha 255).
        let [avg_r, avg_g, avg_b, avg_a] = Self::average_texture_rgba(image);
        self.buf
            .extend_from_slice(&[avg_r, avg_g, avg_b, avg_a, 0, avg_r, avg_g, avg_b, 255]);
        self.write_str("")?;
        self.buf.put_u32(1); // material type: plain texture (2 = colorized texture)
        self.buf.put_u32(0); // colorize mode: shift (1 = tint)
                             // Opacity and the u8 that GATES it. The stored f64 is TRANSPARENCY (0 = opaque); the
                             // reader exposes `1.0 - stored` only when the flag is set, so an `opacity` is written
                             // inverted and round-trips as itself.
        self.buf.put_f64(opacity.map_or(1.0, |o| 1.0 - o));
        self.buf.push(u8::from(opacity.is_some()));
        Ok(slot)
    }

    /// A CLayer record. Ground truth shows each top-level layer embeds a second pid after its
    /// name, so it consumes 2 pids. `with_pids = false` (only for the Layer0 copy a definition
    /// embeds) omits both.
    pub fn write_layer(
        &mut self,
        name: &str,
        with_pids: bool,
        hidden: bool,
        rgba: Option<Color4>,
        dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        let slot = self.new_of_known_class("CLayer", LAYER_SCHEMA);
        let pid = if with_pids { None } else { Some(0) };
        if dicts.is_empty() {
            self.preamble(pid, false);
        } else {
            self.preamble_with_real_attrs(None, None, dicts, pid)?;
        }
        self.write_str(name)?;
        let pid2 = if with_pids { self.alloc_pid() } else { 0 };
        self.buf.extend_from_slice(&[u8::from(hidden), 0, 0]);
        self.write_pid(pid2);
        self.write_str(&format!("Layer_{name}"))?;
        self.buf.put_u16(256); // ground truth is a constant 256 here
        self.buf.extend_from_slice(&rgba.unwrap_or([0; 4]));
        self.write_str("")?; // second name field - empty in ground truth
        self.buf.put_zeros(8);
        self.buf.put_f64(0.5); // 21-byte tail, opacity-like f64=0.5
        self.buf.put_zeros(5);
        Ok(slot)
    }

    fn write_thumbnail(&mut self) {
        self.new_of_known_class("CThumbnail", THUMBNAIL_SCHEMA);
        self.preamble(Some(0), false); // structural container: ground truth carries no pid
        self.scaffold_class_ref(self.ccamera_slot);
        let body = pack_camera_body(&CameraBodyParams {
            eye: [0.0, 0.0, 1.0],
            target: [0.0, 0.0, 0.0],
            up: [0.0, 1.0, 0.0],
            clip_near: 0.0,
            clip_far: 0.0,
            perspective: true,
            fov: 35.0,
            ortho_height: 1.0,
            ..CameraBodyParams::default()
        });
        self.buf.extend_from_slice(&body);
        self.write_null(); // no thumbnail image
    }

    pub fn write_scenes(
        &mut self,
        scenes: &[StoredScene],
        rendering: &[u8],
        shadow: &[u8],
        style_object: &[u8],
    ) -> Result<(i32, i32, i32), SkpWriteError> {
        let mut first_scene_slot = 0;
        let mut style_slot = 0;
        let mut style_class_slot = 0;
        for (i, sc) in scenes.iter().enumerate() {
            let scene_slot = self.new_of_known_class("CViewPage", VIEW_PAGE_SCHEMA);
            if i == 0 {
                first_scene_slot = scene_slot;
            }
            self.preamble(None, false);
            self.write_str(&sc.name)?;
            self.write_str("")?;
            self.buf.put_u32(PAGE_CAPTURE_ALL);
            self.scaffold_class_ref(self.ccamera_slot);
            self.buf.extend_from_slice(&sc.camera.body());
            self.write_null(); // no thumbnail CDib
            self.buf.push(0);
            self.buf.extend_from_slice(rendering);
            if i == 0 {
                self.buf.extend_from_slice(style_object);
                style_class_slot = self.alloc();
                style_slot = self.alloc();
            } else {
                self.backref(style_slot);
            }
            self.buf.put_zeros(3);
            self.buf.extend_from_slice(shadow);
            self.buf.extend_from_slice(&SCENE_AXES_HEADER);
            for v in SCENE_AXES_DOUBLES {
                self.buf.put_f64(v);
            }
            self.buf.push(0);
            self.buf.put_u32(0); // no hidden entities
            self.buf.put_u32(sc.hidden_layers.len() as u32);
            for &handle in &sc.hidden_layers {
                self.backref(handle);
            }
            self.buf.put_u32(0); // no section planes
            self.buf.push(0x01);
            self.buf.put_f64(-1.0);
            self.buf.put_f64(-1.0);
            self.buf.extend_from_slice(&SCENE_TAIL_FLAGS);
            self.buf.put_u32(SCENE_THUMBNAIL_PNG.len() as u32);
            self.buf.extend_from_slice(&SCENE_THUMBNAIL_PNG);
        }
        Ok((first_scene_slot, style_slot, style_class_slot))
    }

    /// Begin a CComponentDefinition record, up to (not including) its entity list. Returns
    /// (definition slot, offset of the u32 entity count the caller patches on close).
    pub fn write_definition_header(
        &mut self,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<(i32, usize), SkpWriteError> {
        let slot = self.new_of_known_class("CComponentDefinition", DEFINITION_SCHEMA);
        if attribute_dicts.is_empty() {
            self.preamble(None, true); // ground truth: a real pid and a real (empty) container
        } else {
            self.preamble_with_real_attrs(None, None, attribute_dicts, None)?;
        }
        self.buf.extend_from_slice(&DEFINITION_BASE_BLOCK);
        self.buf.put_u32(1); // nlayers: always 1, an embedded copy of Layer0
        let embedded_layer_slot = self.write_layer("Layer0", false, false, None, &[])?;
        self.backref(embedded_layer_slot); // this definition's own active layer
                                           // Counts CComponentDefinition classes declared inline in this header (not nested
                                           // instances, which are ordinary entities) - always 0, definitions are top-level here.
        self.buf.put_u32(0);
        let count_patch_pos = self.buf.len();
        self.buf.put_u32(0); // placeholder entity count
        Ok((slot, count_patch_pos))
    }

    /// Close a CComponentDefinition record: relationship count, GUID, name, timestamp, behavior
    /// flags and a default thumbnail. Returns the offset of the u32 group flag, so a definition
    /// first closed as a component can be flagged later when it is placed as a group.
    #[allow(clippy::too_many_arguments)]
    pub fn write_definition_tail(
        &mut self,
        name: &str,
        guid: &[u8; 16],
        no_scale_mask: u32,
        always_faces_camera: bool,
        shadows_face_sun: bool,
        is_group: bool,
        ids: &mut IdSource,
    ) -> Result<usize, SkpWriteError> {
        self.buf.put_u32(0); // nrel: CRelationship count - always 0, not supported
        self.buf.put_u16(0);
        self.buf.extend_from_slice(guid);
        self.write_str(name)?;
        self.write_str("")?; // description - empty in ground truth
        self.write_str("")?; // second name field - empty in ground truth
        self.buf.put_u32(ids.timestamp());
        // 43-byte gap; byte -9 carries the always-faces-camera/shadows-face-sun flags,
        // then the native scale-grip mask (u32). The last u32 is 1 for a group's definition
        // and 0 for a component's (SketchUp API's SUComponentType_Group).
        let group_flag_pos = self.buf.len() + 39;
        self.buf.put_zeros(34);
        let behavior_byte = u8::from(always_faces_camera) | (u8::from(shadows_face_sun) << 1);
        self.buf.push(behavior_byte);
        self.buf.put_u32(no_scale_mask);
        self.buf.put_u32(u32::from(is_group));
        self.write_thumbnail();
        Ok(group_flag_pos)
    }

    fn write_instance_like(
        &mut self,
        class_name: &'static str,
        schema: u16,
        real_attrs: bool,
        placement: &Placement<'_>,
        ids: &mut IdSource,
    ) -> Result<(), SkpWriteError> {
        self.new_of_known_class(class_name, schema);
        if real_attrs && !placement.attribute_dicts.is_empty() {
            self.preamble_with_real_attrs(None, None, placement.attribute_dicts, None)?;
        } else {
            self.preamble(None, real_attrs);
        }
        self.drawbase(
            placement.material,
            placement.layer,
            placement.hidden,
            EdgeFlags::default(),
        );
        self.backref(placement.definition_slot);
        for v in placement.matrix3x3.unwrap_or(IDENTITY_MATRIX) {
            self.buf.put_f64(v);
        }
        for v in placement.translation {
            self.buf.put_f64(v);
        }
        self.buf.put_f64(1.0);
        self.write_str(placement.name)?;
        self.buf.extend_from_slice(&ids.guid());
        Ok(())
    }

    /// A component instance - which, unlike a group, always carries a real (if empty)
    /// attribute container.
    pub fn write_instance(
        &mut self,
        placement: &Placement<'_>,
        ids: &mut IdSource,
    ) -> Result<(), SkpWriteError> {
        self.write_instance_like("CComponentInstance", INSTANCE_SCHEMA, true, placement, ids)
    }

    /// A group: structurally a component instance except for its class/schema and attribute
    /// pointer - a group only gets a real container when it actually has attributes (a real
    /// SketchUp 2020 Group with attributes carries one at this exact schema; openskp#261).
    pub fn write_group(
        &mut self,
        placement: &Placement<'_>,
        ids: &mut IdSource,
    ) -> Result<(), SkpWriteError> {
        let real_attrs = !placement.attribute_dicts.is_empty();
        self.write_instance_like("CGroup", GROUP_SCHEMA, real_attrs, placement, ids)
    }

    /// A CImage, which the reader treats as instance-shaped: field-for-field the same as
    /// `write_instance` (13 f64s, name, GUID), with an always-empty source-path string as the
    /// name (real SketchUp writes it empty too) and no material - an Image's look comes entirely
    /// from its definition's textured face.
    pub fn write_image(
        &mut self,
        definition_slot: i32,
        translation: Point3,
        matrix3x3: Option<Matrix3x3>,
        layer: i32,
        hidden: bool,
        ids: &mut IdSource,
    ) -> Result<(), SkpWriteError> {
        let placement = Placement {
            definition_slot,
            name: "",
            translation,
            matrix3x3,
            material: 0,
            layer,
            attribute_dicts: &[],
            hidden,
        };
        self.write_instance_like("CImage", IMAGE_SCHEMA, false, &placement, ids)
    }

    /// A chain of straight CEdge records connecting `points` in order (and back to the first if
    /// `closed`), sharing vertices/edges through `topo`. A shared curve object, if any, is
    /// declared inline as the FIRST newly-declared edge's own "curve" field.
    fn write_edge_chain(
        &mut self,
        points: &[Point3],
        topo: &mut Topology,
        closed: bool,
        flags: EdgeFlags,
        curve: ChainCurve<'_>,
        edge_layer: i32,
    ) -> EdgeChain {
        let n = points.len();
        let pair_count = if closed { n } else { n.saturating_sub(1) };
        #[derive(Clone, Copy)]
        enum SegCurveSpec {
            Arc(ArcCurveParams, usize),
            Polyline(u32, usize),
        }
        let mut curve_for_seg = vec![None::<SegCurveSpec>; pair_count];
        if !matches!(curve, ChainCurve::None) && pair_count >= 2 {
            let mut temp_slots = HashMap::<[u64; 3], i32>::new();
            let mut next_temp = -1i32;
            let mut added_edges: std::collections::HashSet<(i32, i32)> =
                std::collections::HashSet::new();
            let mut seg_is_new = vec![false; pair_count];
            for (i, is_new) in seg_is_new.iter_mut().enumerate() {
                let k1 = point_key(points[i]);
                let k2 = point_key(points[(i + 1) % n]);
                if k1 == k2 {
                    continue;
                }
                let s1 = topo.vertex_slots.get(&k1).copied().unwrap_or_else(|| {
                    *temp_slots.entry(k1).or_insert_with(|| {
                        let t = next_temp;
                        next_temp -= 1;
                        t
                    })
                });
                let s2 = topo.vertex_slots.get(&k2).copied().unwrap_or_else(|| {
                    *temp_slots.entry(k2).or_insert_with(|| {
                        let t = next_temp;
                        next_temp -= 1;
                        t
                    })
                });
                let ek = (s1.min(s2), s1.max(s2));
                if !topo.edges.contains_key(&ek) && added_edges.insert(ek) {
                    *is_new = true;
                }
            }
            let mut runs: Vec<Vec<usize>> = Vec::new();
            let mut cur_run: Vec<usize> = Vec::new();
            for (i, &is_new) in seg_is_new.iter().enumerate() {
                if is_new {
                    cur_run.push(i);
                } else if !cur_run.is_empty() {
                    runs.push(std::mem::take(&mut cur_run));
                }
            }
            if !cur_run.is_empty() {
                runs.push(cur_run);
            }
            if closed
                && runs.len() >= 2
                && runs.first().and_then(|r| r.first()) == Some(&0)
                && runs.last().and_then(|r| r.last()) == Some(&(pair_count - 1))
            {
                let first = runs.remove(0);
                let mut merged = runs.pop().unwrap_or_default();
                merged.extend(first);
                runs.insert(0, merged);
            }
            for (run_id, run) in runs.iter().enumerate() {
                let run_len = run.len();
                if run_len < 2 {
                    continue;
                }
                match curve {
                    ChainCurve::Arc(params) => {
                        let mut sub = *params;
                        if run_len as u32 != params.num_segments {
                            let s0 = run[0] as f64;
                            let total = f64::from(params.num_segments);
                            let sweep = params.end_angle - params.start_angle;
                            let mut a0 = params.start_angle + sweep * (s0 / total);
                            let mut a1 =
                                params.start_angle + sweep * ((s0 + run_len as f64) / total);
                            if closed && (run[0] + run_len) as u32 > params.num_segments {
                                a0 -= 2.0 * std::f64::consts::PI;
                                a1 -= 2.0 * std::f64::consts::PI;
                            }
                            sub.start_angle = a0;
                            sub.end_angle = a1;
                            sub.num_segments = run_len as u32;
                        }
                        for &seg_idx in run {
                            curve_for_seg[seg_idx] = Some(SegCurveSpec::Arc(sub, run_id));
                        }
                    }
                    ChainCurve::Polyline => {
                        for &seg_idx in run {
                            curve_for_seg[seg_idx] =
                                Some(SegCurveSpec::Polyline(run_len as u32, run_id));
                        }
                    }
                    ChainCurve::None => {}
                }
            }
        }

        let mut chain = EdgeChain::default();
        let mut run_curve_slots = HashMap::<usize, i32>::new();

        for (i, spec) in curve_for_seg.iter().enumerate() {
            let p1 = points[i];
            let p2 = points[(i + 1) % n];
            let k1 = point_key(p1);
            let k2 = point_key(p2);
            if k1 == k2 {
                continue;
            }
            if let (Some(&a), Some(&b)) = (topo.vertex_slots.get(&k1), topo.vertex_slots.get(&k2)) {
                if let Some(&(edge_slot, fwd_v1)) = topo.edges.get(&(a.min(b), a.max(b))) {
                    chain.edge_slots.push(edge_slot);
                    chain.edge_senses.push(u8::from(fwd_v1 != a));
                    continue;
                }
            }

            let edge_slot = self.new_of_known_class("CEdge", 2);
            self.preamble(None, false);
            self.drawbase(0, edge_layer, flags.hidden, flags);
            for (pt, key) in [(p1, k1), (p2, k2)] {
                match topo.vertex_slots.get(&key).copied() {
                    Some(slot) => self.backref(slot),
                    None => {
                        let slot = self.write_vertex(pt);
                        topo.vertex_slots.insert(key, slot);
                    }
                }
            }
            match spec {
                None => self.write_null(),
                Some(SegCurveSpec::Arc(sub_params, rid)) => {
                    if let Some(&slot) = run_curve_slots.get(rid) {
                        self.backref(slot);
                    } else {
                        let slot = self.write_arc_curve(sub_params);
                        run_curve_slots.insert(*rid, slot);
                    }
                }
                Some(SegCurveSpec::Polyline(num_edges, rid)) => {
                    if let Some(&slot) = run_curve_slots.get(rid) {
                        self.backref(slot);
                    } else {
                        let slot = self.write_curve(*num_edges);
                        run_curve_slots.insert(*rid, slot);
                    }
                }
            }
            chain.edge_slots.push(edge_slot);
            chain.edge_senses.push(0);
            chain.new_entities += 1;
            let a = topo.vertex_slots[&k1];
            let b = topo.vertex_slots[&k2];
            topo.edges.insert((a.min(b), a.max(b)), (edge_slot, a));
        }
        chain
    }

    /// A partial (open) arc as a chain of straight edges - no face. Returns the number of new
    /// entity-list entries.
    pub fn write_arc(
        &mut self,
        points: &[Point3],
        topo: &mut Topology,
        params: &ArcCurveParams,
        flags: EdgeFlags,
    ) -> i32 {
        self.write_edge_chain(points, topo, false, flags, ChainCurve::Arc(params), 0)
            .new_entities
    }

    /// A freeform polyline: straight edges sharing one CCurve, no face. Returns the number of new
    /// entity-list entries.
    pub fn write_polyline(
        &mut self,
        points: &[Point3],
        topo: &mut Topology,
        closed: bool,
        flags: EdgeFlags,
        layer: i32,
    ) -> i32 {
        self.write_edge_chain(points, topo, closed, flags, ChainCurve::Polyline, layer)
            .new_entities
    }

    /// One planar face. Returns the number of new entity-list entries (newly declared edges of
    /// the boundary and every hole, plus the face itself).
    pub fn write_face(
        &mut self,
        points: &[Point3],
        topo: &mut Topology,
        spec: &FaceSpec<'_>,
    ) -> Result<i32, SkpWriteError> {
        // Validate everything that CAN fail before writing a byte: write_edge_chain mutates both
        // this buffer and the shared topology as it goes, with no rollback.
        let plane = plane_from_polygon(points)?;
        let front_matrix = spec
            .front_uv
            .map(|uv| uv_matrix_for_face(uv, plane.normal()))
            .transpose()?;
        let back_matrix = spec
            .back_uv
            .map(|uv| uv_matrix_for_face(uv, plane.normal()))
            .transpose()?;
        let tol = plane_tolerance(points);
        for hole in spec.holes {
            if hole.len() < 3 {
                return Err(SkpWriteError::new("a hole needs at least 3 points"));
            }
            if hole.iter().any(|&p| plane.distance(p).abs() > tol) {
                return Err(SkpWriteError::new(
                    "a hole point is off the face's own plane - a hole must lie on the same plane as \
                     the outer boundary",
                ));
            }
        }

        let curve = spec.curve.map_or(ChainCurve::None, ChainCurve::Arc);
        let outer = self.write_edge_chain(points, topo, true, spec.edges, curve, 0);
        let mut new_entities = outer.new_entities;
        let mut hole_loops = Vec::with_capacity(spec.holes.len());
        for hole in spec.holes {
            let hole = wound_opposite(hole, plane.normal());
            let chain = self.write_edge_chain(&hole, topo, true, spec.edges, ChainCurve::None, 0);
            new_entities += chain.new_entities;
            hole_loops.push(chain);
        }

        self.new_of_known_class("CFace", 3);
        if spec.front_uv.is_some() || spec.back_uv.is_some() || !spec.attribute_dicts.is_empty() {
            self.preamble_with_real_attrs(front_matrix, back_matrix, spec.attribute_dicts, None)?;
        } else {
            self.preamble(None, false);
        }
        self.drawbase(spec.material, spec.layer, spec.hidden, EdgeFlags::default());
        // The fit uses n.p = d; SketchUp's CFace stores ax + by + cz + d = 0.
        for v in [plane.nx, plane.ny, plane.nz, -plane.d] {
            self.buf.put_f64(v);
        }
        self.buf.put_u32(1 + spec.holes.len() as u32); // nloops

        // 1 marks the boundary loop, 0 a hole loop (ground truth).
        self.write_loop(&outer, 1);
        for hole in &hole_loops {
            self.write_loop(hole, 0);
        }

        self.buf.put_u16(spec.back_material as u16);
        Ok(new_entities + 1) // + the face itself
    }

    fn write_loop(&mut self, chain: &EdgeChain, boundary_flag: u8) {
        let loop_slot = self.new_of_known_class("CLoop", 1);
        self.preamble(Some(0), false); // structural object: ground truth uses pid 0
        self.buf.push(boundary_flag);
        self.buf.push(1);
        for (&edge_slot, &sense) in chain.edge_slots.iter().zip(&chain.edge_senses) {
            self.new_of_known_class("CEdgeUse", 1);
            self.preamble(Some(0), false);
            self.backref(edge_slot);
            self.buf.push(sense);
            self.backref(loop_slot);
        }
        self.write_null(); // loop terminator
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shift_ref_keeps_the_class_bit_and_widens_past_0x7ffe() {
        let mut buf = vec![0xAA, 0x05, 0x80, 0xBB];
        assert_eq!(shift_ref(&mut buf, 1, 3), 0);
        assert_eq!(buf, [0xAA, 0x08, 0x80, 0xBB]);

        // 0x7FFE is the last short slot; 0x7FFF needs the 6-byte escape form.
        let mut buf = vec![0xFE, 0x7F];
        assert_eq!(shift_ref(&mut buf, 0, 0), 0);
        assert_eq!(shift_ref(&mut buf, 0, 1), 4);
        assert_eq!(buf, [0xFF, 0x7F, 0xFF, 0x7F, 0x00, 0x00]);

        let mut buf = vec![0x00, 0x00, 0x00, 0xFE, 0xFF, 0x01];
        assert_eq!(shift_ref(&mut buf, 3, 2), 4); // 0x8000 | 0x7FFE, shifted by 2
        assert_eq!(
            buf,
            [0x00, 0x00, 0x00, 0xFF, 0x7F, 0x00, 0x80, 0x00, 0x80, 0x01]
        );
    }

    #[test]
    fn pids_are_written_as_a_mask_of_their_nonzero_bytes() {
        let mut w = ArchiveWriter::new(0, HashMap::new(), 1);
        w.write_pid(0);
        w.write_pid(0x0102);
        w.write_pid(0x03_0000_0000);
        assert_eq!(w.buf, [0x00, 0x03, 0x02, 0x01, 0x10, 0x03]);
    }

    #[test]
    fn class_refs_and_backrefs_use_the_escape_form_from_0x7fff() {
        let mut w = ArchiveWriter::new(0x7FFE, HashMap::new(), 1);
        assert_eq!(w.new_of_known_class("CX", 2), 0x7FFF); // the class itself takes 0x7FFE
        w.buf.clear();
        w.new_of_known_class("CX", 2);
        assert_eq!(w.buf, [0xFE, 0xFF]); // 0x8000 | 0x7FFE
        w.buf.clear();
        w.class_slot.insert("CY", 0x7FFF);
        w.new_of_known_class("CY", 0);
        assert_eq!(w.buf, [0xFF, 0x7F, 0xFF, 0x7F, 0x00, 0x80]);
        w.buf.clear();
        w.backref(0x7FFE);
        w.backref(0x7FFF);
        assert_eq!(w.buf, [0xFE, 0x7F, 0xFF, 0x7F, 0xFF, 0x7F, 0x00, 0x00]);
    }

    #[test]
    fn strings_are_mfc_cstrings_in_utf16() {
        let mut w = ArchiveWriter::new(0, HashMap::new(), 1);
        w.write_str("A\u{e9}\u{1F600}").unwrap();
        assert_eq!(
            w.buf,
            [0xFF, 0xFE, 0xFF, 4, 0x41, 0, 0xE9, 0, 0x3D, 0xD8, 0x00, 0xDE]
        );
    }

    #[test]
    fn image_subtype_comes_from_magic_bytes() {
        assert_eq!(detect_image_subtype(b"\x89PNG\r\n\x1a\nrest").unwrap(), 4);
        assert_eq!(detect_image_subtype(&[0xFF, 0xD8, 0xFF, 0xE0]).unwrap(), 1);
        assert_eq!(detect_image_subtype(b"II*\x00rest").unwrap(), 3);
        assert_eq!(detect_image_subtype(b"MM\x00*rest").unwrap(), 3);
        assert!(detect_image_subtype(b"GIF89a").is_err());
        assert!(detect_image_subtype(&[0x89, b'P']).is_err());
    }

    #[test]
    fn deterministic_guids_follow_the_oracle_scheme() {
        let mut ids = IdSource::Deterministic {
            next: 0,
            timestamp: 7,
        };
        assert_eq!(
            ids.guid(),
            [0, 1, 2, 3, 4, 5, 0x46, 7, 0x88, 9, 10, 11, 12, 13, 14, 15]
        );
        assert_eq!(ids.guid()[0], 16);
        assert_eq!(ids.timestamp(), 7);
    }
}
