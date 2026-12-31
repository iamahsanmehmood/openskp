//! Create new legacy-format (v17) `.skp` files from scratch.
//!
//! A from-scratch binary writer for the same MFC `CArchive` object-stream format the legacy
//! reader decodes, built by inverting that reader's own proven logic (the class-ref/back-ref
//! protocol, entity preambles, drawbase records). Ported from OpenSKP's C++ `create.cpp` (itself a
//! port of the SketchUp-SDK-cross-checked Python writer) and kept byte-for-byte identical to it.
//! No SketchUp SDK is involved at any point.
//!
//! **Scope:** planar faces from vertex coordinates (vertices/edges shared automatically wherever
//! coordinates coincide exactly), faces with holes, `auto_triangulate` fan-splitting of
//! non-planar polygons; solid-color and PNG/JPEG-textured materials with optional explicit UV
//! positioning; named layers; reusable component definitions with positioned instances; groups;
//! nested definitions and nested group instances; per-instance rotation and hidden state; custom
//! attribute dictionaries; true `CArcCurve` circles/arcs and `CCurve` polylines; Image entities;
//! free linear dimensions, leader texts, construction lines/points and section planes.
//!
//! Coordinates are in **inches**, SketchUp's native internal unit. Every file opens to OpenSKP's
//! default perspective three-quarter start view (`eye = (90, -120, 80)`, `target = (0, 0, 0)`,
//! `fov = 35` degrees) and the `"OpenSKP Default"` style (plain white background, neutral
//! front/back face shading, sky and ground disabled).
//!
//! **Empty-document construction.** `blank_document::build_blank_v17` synthesizes the entire
//! classic v17 empty document field by field in Rust and returns both the serialized bytes and the
//! named offsets and MFC store-map slots where this module splices new records and renumbers
//! downstream object references. No SketchUp-written file or byte blob is bundled.
//!
//! ```no_run
//! use openskp::create::{create, FaceOptions};
//!
//! let mut builder = create();
//! let red = builder.add_material("Red", [255, 0, 0], None)?;
//! let roof = builder.add_layer("Roof", &Default::default())?;
//! let options = FaceOptions { material: Some(red), layer: Some(roof), ..Default::default() };
//! builder.add_face(&[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [100.0, 100.0, 0.0], [0.0, 100.0, 0.0]], &options)?;
//! builder.save("output.skp")?;
//! # Ok::<(), openskp::create::SkpWriteError>(())
//! ```

mod archive;
pub(crate) mod blank_document;
pub(crate) mod geometry;

use std::borrow::Cow;
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::f64::consts::PI;
use std::fmt;
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::OnceLock;

use crate::model::ShadowInfo;
use archive::{
    archive_uuid, backref_bytes, detect_image_subtype, read_u16_at, shift_ref, write_u32_at,
    ArcCurveParams, ArchiveWriter, AttributeDictList, EdgeFlags, FaceSpec, IdSource, Placement,
    PutLe, StoredScene, TextureSource, Topology,
};
#[doc(hidden)]
pub use blank_document::{
    build_blank_v17, build_blank_v17_with_defaults, extract_classic_defaults, pack_camera_body,
    BlankDocument, CameraBodyParams, ClassicAttrVal, ClassicDefaults, SCAFFOLD_SHA256,
    VERSION_MAP_V17,
};
use blank_document::{encode_utf16_str, pack_skfont_body};
use geometry::{
    arc_points, circle_basis, circle_points, is_coplanar, newell_plane, normalize3,
    plane_from_polygon, resolve_matrix3x3,
};

pub(super) fn blank_doc() -> &'static BlankDocument {
    static DOC: OnceLock<BlankDocument> = OnceLock::new();
    DOC.get_or_init(build_blank_v17)
}

/// A 3D point (x, y, z) in inches.
pub type Point3 = [f64; 3];
/// Row-major 3x3 rotation/scale matrix.
pub type Matrix3x3 = [f64; 9];
/// A rotation as (axis, angle in radians), right-hand rule; the axis need not be unit length.
pub type Rotation = (Point3, f64);
/// One (world point, (u, v)) correspondence for explicit texture positioning.
pub type UvPoint = (Point3, [f64; 2]);
/// Exactly 3 [`UvPoint`]s - the minimum that fully determines an affine UV mapping.
pub type UvCorrespondence = Vec<UvPoint>;
/// The reader's own color and typed-attribute types.
pub use crate::model::{
    AttributeValue, Color3, Color4, OrderedAttributeDict, OrderedAttributeDictList,
};

/// The C++ default for [`SkpBuilder::add_dimension`]'s `offset`, in inches.
pub const DEFAULT_DIMENSION_OFFSET: f64 = 10.0;
/// The C++ default for [`SkpBuilder::add_text`]'s `leader`, in inches.
pub const DEFAULT_TEXT_LEADER: Point3 = [15.0, 15.0, 15.0];

/// Raised when a `.skp` file cannot be constructed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SkpWriteError {
    message: String,
}

impl SkpWriteError {
    pub(crate) fn new(message: impl Into<String>) -> Self {
        SkpWriteError {
            message: message.into(),
        }
    }

    /// The human-readable reason.
    pub fn message(&self) -> &str {
        &self.message
    }
}

impl fmt::Display for SkpWriteError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for SkpWriteError {}

/// A named dictionary of custom key/value metadata - the same mechanism SketchUp's own "dynamic
/// component" attributes use. Keys are written in sorted order.
pub type AttributeDict = BTreeMap<String, AttributeValue>;

/// A material color: an opaque [`Color3`] (alpha 255) or a full [`Color4`].
pub trait MaterialColor {
    /// The color as RGBA.
    fn to_rgba(self) -> Color4;
}

impl MaterialColor for Color3 {
    fn to_rgba(self) -> Color4 {
        [self[0], self[1], self[2], 255]
    }
}

impl MaterialColor for Color4 {
    fn to_rgba(self) -> Color4 {
        self
    }
}

const DEFAULT_ATTRIBUTE_DICT_NAME: &str = "attributes";

/// Display settings supported by the legacy document scaffold, for
/// [`SkpBuilder::set_document_options`].
#[derive(Clone, Debug, PartialEq)]
pub struct DocumentOptions {
    /// Native UnitsOptions values: inches=0, feet=1, mm=2, cm=3, metres=4, yards=5.
    pub length_unit: i32,
    pub length_precision: i32,
    /// Native style item ids and scalar values (colours are packed ABGR u32 values). Only items
    /// present in the bundled legacy style are updated; newer items are ignored.
    pub style_items: BTreeMap<i32, f64>,
    /// The model's own scale-grip suppression mask (see
    /// [`DefinitionOptions::no_scale_mask`]), used when the file is placed as a component.
    pub no_scale_mask: u32,
    /// Shadow and sun settings; `None` keeps the document's own (in a new file: shadows off, no
    /// location).
    pub shadow_info: Option<ShadowInfo>,
}

impl Default for DocumentOptions {
    fn default() -> Self {
        DocumentOptions {
            length_unit: 0,
            length_precision: 3,
            style_items: BTreeMap::new(),
            no_scale_mask: 0,
            shadow_info: None,
        }
    }
}

fn read_u32_le(buf: &[u8], pos: usize) -> u32 {
    u32::from_le_bytes([buf[pos], buf[pos + 1], buf[pos + 2], buf[pos + 3]])
}

/// The scalar a style item or rendering option stores as an integer: the value truncated toward
/// zero to 64 bits, then to 32 (as the C++ writer's casts do).
fn style_u32(v: f64) -> u32 {
    v as i64 as u32
}

/// Patches the blank document's style item table at `pos` (saved or working style).
/// Patched before archive references are widened, so every offset still refers to the blank tail.
fn patch_style_items(
    tail: &mut [u8],
    mut pos: usize,
    item_count: usize,
    options: &DocumentOptions,
) {
    for _ in 0..item_count {
        let id = read_u32_le(tail, pos) as i32;
        let valid = read_u32_le(tail, pos + 4) != 0;
        pos += 8;
        if !valid {
            continue; // e.g. the empty watermark list has no variant payload
        }
        let kind = read_u32_le(tail, pos);
        pos += 4;
        let size = match kind {
            1 => 1,
            7 => 8,
            _ => 4,
        };
        if let Some(&v) = options.style_items.get(&id) {
            match kind {
                1 => tail[pos] = u8::from(v != 0.0),
                4 => write_u32_at(tail, pos, style_u32(v)),
                6 => write_u32_at(tail, pos, (v as f32).to_bits()),
                7 => tail[pos..pos + 8].copy_from_slice(&v.to_le_bytes()),
                _ => {}
            }
        }
        pos += size;
    }
}

/// Applies `options` to the blank document prefix using the offsets recorded by `build_blank_v17`.
fn patch_document_prefix(prefix: &mut [u8], doc: &BlankDocument, options: &DocumentOptions) {
    // the root CComponentBehavior's scale mask
    write_u32_at(prefix, doc.no_scale_mask_offset, options.no_scale_mask);
    let u = &doc.unit_option_offsets;
    write_u32_at(
        prefix,
        u["LengthPrecision"],
        options.length_precision as u32,
    );
    write_u32_at(prefix, u["LengthFormat"], 0); // LengthFormat: decimal
    write_u32_at(prefix, u["LengthUnit"], options.length_unit as u32);
    write_u32_at(prefix, u["AreaUnit"], options.length_unit as u32);
    write_u32_at(prefix, u["VolumeUnit"], options.length_unit as u32);
    for &(id, offset, boolean) in &doc.rendering_option_fields {
        let Some(&v) = options.style_items.get(&id) else {
            continue;
        };
        if boolean {
            prefix[offset] = u8::from(v != 0.0);
        } else {
            write_u32_at(prefix, offset, style_u32(v));
        }
    }
    if let Some(shadow) = &options.shadow_info {
        const DISPLAY_COLOR_BY_LAYER: i32 = 7011;
        let color_by_layer = doc
            .rendering_option_fields
            .iter()
            .find(|&&(id, ..)| id == DISPLAY_COLOR_BY_LAYER);
        if let Some(&(_, offset, _)) = color_by_layer {
            prefix[offset - 2] = u8::from(shadow.display_shadows); // DisplayShadows
        }
    }
}

/// Refuse shadow settings SketchUp could not have saved.
pub(crate) fn check_shadow_info(shadow: &ShadowInfo) -> Result<(), SkpWriteError> {
    if (-90.0..=90.0).contains(&shadow.latitude)
        && (-180.0..=180.0).contains(&shadow.longitude)
        && (-24.0..=24.0).contains(&shadow.tz_offset)
        && shadow.north_angle.is_finite()
        && shadow.light <= 100
        && shadow.dark <= 100
    {
        Ok(())
    } else {
        Err(SkpWriteError::new("shadow settings are out of range"))
    }
}

/// The `CShadowInfo` fields scenes and the model share, ending with "Use sun for shading".
fn pack_shadow_fields(shadow: &ShadowInfo) -> Vec<u8> {
    let mut out = Vec::new();
    out.put_u32(shadow.shadow_time);
    out.push(u8::from(shadow.daylight_savings));
    out.extend_from_slice(&encode_utf16_str(&shadow.city));
    out.extend_from_slice(&encode_utf16_str(&shadow.country));
    for v in [shadow.longitude, shadow.latitude, shadow.tz_offset] {
        out.put_f64(v);
    }
    for v in shadow.north_vector() {
        out.put_f64(v);
    }
    for v in [
        shadow.display_north,
        shadow.display_on_all_faces,
        shadow.display_on_ground_plane,
        shadow.edges_cast_shadows,
    ] {
        out.push(u8::from(v));
    }
    out.put_u32(shadow.light);
    out.put_u32(shadow.dark);
    out.push(u8::from(shadow.use_sun_for_all_shading));
    out
}

/// Options for `add_construction_line` / `add_construction_point` on [`SkpBuilder`] and
/// [`ComponentDefinitionBuilder`].
#[derive(Clone, Debug, PartialEq)]
pub struct GuideOptions {
    /// Layer handle (from `add_layer`); `None` = default (Layer0).
    pub layer: Option<i32>,
    /// Hides the guide itself (SketchUp's "Hide" on this specific guide).
    pub hidden: bool,
    /// Custom metadata, written under a dictionary named `attribute_dict_name`.
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    /// Several named dictionaries, in this order (instead of `attributes`).
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    /// Like `attribute_dicts`, but the entries of each dictionary keep their order too.
    pub ordered_attribute_dicts: OrderedAttributeDictList,
}

impl Default for GuideOptions {
    fn default() -> Self {
        GuideOptions {
            layer: None,
            hidden: false,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
        }
    }
}

/// Drawing properties for linear dimensions.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DimensionOptions {
    /// Layer handle (from `add_layer`); `None` = Layer0.
    pub layer: Option<i32>,
    pub hidden: bool,
    /// Text shown instead of the measured length (`Dimension#text`); empty = the auto-computed
    /// measurement.
    pub text: String,
}

/// Drawing properties for section planes.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct SectionPlaneOptions {
    /// Layer handle (from `add_layer`); `None` = Layer0.
    pub layer: Option<i32>,
    pub hidden: bool,
    pub locked: bool,
}

/// Camera and tag-visibility options for [`SkpBuilder::add_scene`].
#[derive(Clone, Debug, PartialEq)]
pub struct SceneOptions {
    /// Camera up vector; `None` = world +Z made orthogonal to the view direction
    /// (`+Y` when looking straight down).
    pub up: Option<Point3>,
    /// `false` for a parallel (orthographic) camera; `true` (default) for perspective.
    pub perspective: bool,
    /// Field of view in degrees for a perspective view (default `35.0`).
    pub fov: f64,
    /// Visible height in inches for a parallel view (default `200.0`).
    pub ortho_height: f64,
    /// Layer handles (from `add_layer`) hidden when this scene is active.
    pub hidden_layers: Vec<i32>,
    /// The scene's shadow and sun settings; `None` = those of the document.
    pub shadow_info: Option<ShadowInfo>,
}

impl Default for SceneOptions {
    fn default() -> Self {
        Self {
            up: None,
            perspective: true,
            fov: 35.0,
            ortho_height: 200.0,
            hidden_layers: Vec::new(),
            shadow_info: None,
        }
    }
}

/// Text placement and drawing properties; point/leader are in owner-local inches.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TextOptions {
    pub layer: Option<i32>,
    pub hidden: bool,
    /// Zero with no screen position writes model text with a hidden leader (native type 2).
    pub leader_type: i32,
    pub arrow_type: i32,
    /// Normalized screen fractions for screen text; overrides the leader type.
    pub screen_position: Option<[f64; 2]>,
    /// Hide the leader without turning owner-local text into screen text.
    pub display_leader: bool,
}

impl Default for TextOptions {
    fn default() -> Self {
        Self {
            layer: None,
            hidden: false,
            leader_type: 2,
            arrow_type: 3,
            screen_position: None,
            display_leader: true,
        }
    }
}

/// Options for `add_face`.
#[derive(Clone, Debug, PartialEq)]
pub struct FaceOptions {
    /// Front-side material handle (from `add_material`/`add_texture_material`); `None` = default.
    pub material: Option<i32>,
    /// Layer handle (from `add_layer`); `None` = Layer0.
    pub layer: Option<i32>,
    /// Back-side material handle; `None` = default.
    pub back_material: Option<i32>,
    /// Hides the face itself.
    pub hidden: bool,
    /// Edge flags, applied only to edges NEWLY declared by this call (a shared edge keeps the
    /// flags it was first declared with).
    pub soft_edges: bool,
    pub smooth_edges: bool,
    pub hidden_edges: bool,
    /// Explicit front-side texture positioning: exactly 3 (point, (u, v)) pairs, (u, v) in tiles
    /// of the image. Works on a face of any orientation.
    pub front_uv: Option<UvCorrespondence>,
    pub back_uv: Option<UvCorrespondence>,
    /// Custom metadata, written under a dictionary named `attribute_dict_name`.
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    /// Ordered sequence of `(dict_name, entries)` attribute dictionaries (mutually exclusive with
    /// `attributes`).
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    /// Ordered sequence of [`OrderedAttributeDict`]s preserving exact entry order and all 13 types.
    pub ordered_attribute_dicts: OrderedAttributeDictList,
    /// Fan-triangulate a non-coplanar polygon from `points[0]` into real triangles instead of
    /// failing. Already-planar input is still written as one face. Not compatible with
    /// `front_uv`/`back_uv`; ignored when `holes` is non-empty.
    pub auto_triangulate: bool,
    /// Closed polygons cut out of the face, on the outer boundary's plane. Pass a hole wound
    /// either way: it is saved wound opposite to the outer boundary, as SketchUp saves it.
    pub holes: Vec<Vec<Point3>>,
}

impl Default for FaceOptions {
    fn default() -> Self {
        FaceOptions {
            material: None,
            layer: None,
            back_material: None,
            hidden: false,
            soft_edges: false,
            smooth_edges: false,
            hidden_edges: false,
            front_uv: None,
            back_uv: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
            auto_triangulate: false,
            holes: Vec::new(),
        }
    }
}

/// Options for `add_circle`.
#[derive(Clone, Debug, PartialEq)]
pub struct CircleOptions {
    /// Tessellation segment count, 3-255 (SketchUp's own circle tool defaults to 24).
    pub num_segments: u32,
    pub material: Option<i32>,
    pub layer: Option<i32>,
    pub back_material: Option<i32>,
    pub hidden: bool,
    /// Explicit texture positioning, scaled by the material's applied size like `FaceOptions`.
    pub front_uv: Option<UvCorrespondence>,
    pub back_uv: Option<UvCorrespondence>,
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
}

impl Default for CircleOptions {
    fn default() -> Self {
        CircleOptions {
            num_segments: 24,
            material: None,
            layer: None,
            back_material: None,
            hidden: false,
            front_uv: None,
            back_uv: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
        }
    }
}

/// Options for `add_arc`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ArcOptions {
    /// Segment count, 3-255.
    pub num_segments: u32,
    pub hidden_edges: bool,
    pub soft_edges: bool,
    pub smooth_edges: bool,
}

impl Default for ArcOptions {
    fn default() -> Self {
        ArcOptions {
            num_segments: 24,
            hidden_edges: false,
            soft_edges: false,
            smooth_edges: false,
        }
    }
}

/// Options for `add_polyline`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct PolylineOptions {
    /// Also connects the last point back to the first.
    pub closed: bool,
    /// Layer handle (from `add_layer`) for every edge of the polyline; `None` = Layer0.
    pub layer: Option<i32>,
    pub hidden_edges: bool,
    pub soft_edges: bool,
    pub smooth_edges: bool,
}

/// Options for [`SkpBuilder::add_component_definition`].
#[derive(Clone, Debug, PartialEq)]
pub struct DefinitionOptions {
    /// Custom metadata on the definition itself, under `attribute_dict_name`.
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
    /// Canonical UUID: 32 hex digits or 8-4-4-4-12, case-insensitive. Empty creates a new identity.
    pub guid: String,
    /// SketchUp's native scale-grip suppression mask: bits 0-6 hide the X, Y, Z, XZ, YZ, XY and
    /// XYZ scale handles of the definition's instances. Unknown bits are written as given.
    pub no_scale_mask: u32,
    pub always_faces_camera: bool,
    pub shadows_face_sun: bool,
    pub is_group: bool,
}

impl Default for DefinitionOptions {
    fn default() -> Self {
        DefinitionOptions {
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
            guid: String::new(),
            no_scale_mask: 0,
            always_faces_camera: false,
            shadows_face_sun: false,
            is_group: false,
        }
    }
}

/// Options for [`SkpBuilder::add_layer`].
#[derive(Clone, Debug, Default, PartialEq)]
pub struct LayerOptions {
    /// The layer's display color; `None` writes all-zero bytes.
    pub color: Option<Color4>,
    /// The layer's own visibility (the layer panel checkbox).
    pub hidden: bool,
    /// Named attribute dictionaries written onto the layer; the writer reserves no names.
    pub extra_dictionaries: BTreeMap<String, AttributeDict>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
}

/// Options for `add_instance`.
#[derive(Clone, Debug, PartialEq)]
pub struct InstanceOptions {
    /// Defaults to the definition's name.
    pub name: Option<String>,
    /// Applied after the matrix, in inches.
    pub translation: Point3,
    /// Rotation/scale (identity if unset). At most one of `matrix3x3`/`rotation`.
    pub matrix3x3: Option<Matrix3x3>,
    pub rotation: Option<Rotation>,
    /// Applied to the instance itself, not its contents.
    pub material: Option<i32>,
    pub layer: Option<i32>,
    /// Custom metadata on this placement (not its definition), under `attribute_dict_name`.
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
    /// Hides this placement; its contents still exist in the file.
    pub hidden: bool,
}

impl Default for InstanceOptions {
    fn default() -> Self {
        InstanceOptions {
            name: None,
            translation: [0.0; 3],
            matrix3x3: None,
            rotation: None,
            material: None,
            layer: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
            hidden: false,
        }
    }
}

/// Options for [`SkpBuilder::add_group`].
#[derive(Clone, Debug, PartialEq)]
pub struct GroupOptions {
    /// Defaults to "Group".
    pub name: Option<String>,
    pub translation: Point3,
    pub matrix3x3: Option<Matrix3x3>,
    pub rotation: Option<Rotation>,
    pub material: Option<i32>,
    pub layer: Option<i32>,
    /// Custom metadata; a group only gets a real attribute container when this is non-empty
    /// (openskp#261).
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
    pub hidden: bool,
}

impl Default for GroupOptions {
    fn default() -> Self {
        GroupOptions {
            name: None,
            translation: [0.0; 3],
            matrix3x3: None,
            rotation: None,
            material: None,
            layer: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
            hidden: false,
        }
    }
}

/// Options for [`ComponentDefinitionBuilder::add_group_instance`]; same shape as
/// [`GroupOptions`], but the name defaults to the placed definition's name.
#[derive(Clone, Debug, PartialEq)]
pub struct GroupInstanceOptions {
    pub name: Option<String>,
    pub translation: Point3,
    pub matrix3x3: Option<Matrix3x3>,
    pub rotation: Option<Rotation>,
    pub material: Option<i32>,
    pub layer: Option<i32>,
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
    pub hidden: bool,
}

impl Default for GroupInstanceOptions {
    fn default() -> Self {
        GroupInstanceOptions {
            name: None,
            translation: [0.0; 3],
            matrix3x3: None,
            rotation: None,
            material: None,
            layer: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
            hidden: false,
        }
    }
}

/// Options for [`SkpBuilder::add_material_with_options`].
#[derive(Clone, Debug, PartialEq)]
pub struct MaterialOptions {
    pub opacity: Option<f64>,
    pub attributes: AttributeDict,
    pub attribute_dict_name: String,
    pub attribute_dicts: Vec<(String, AttributeDict)>,
    pub ordered_attribute_dicts: OrderedAttributeDictList,
}

impl Default for MaterialOptions {
    fn default() -> Self {
        MaterialOptions {
            opacity: None,
            attributes: AttributeDict::new(),
            attribute_dict_name: DEFAULT_ATTRIBUTE_DICT_NAME.to_owned(),
            attribute_dicts: Vec::new(),
            ordered_attribute_dicts: Vec::new(),
        }
    }
}

/// Options for [`SkpBuilder::add_texture_material_with_options`] and
/// [`SkpBuilder::add_texture_material_bytes`].
#[derive(Clone, Debug, Default, PartialEq)]
pub struct TextureMaterialOptions {
    pub applied_height: Option<f64>,
    pub applied_width: Option<f64>,
    pub opacity: Option<f64>,
    /// Stored `CTexture` path; `None` stores the file name of `image_path` without its folder (or
    /// `name` + `.png`/`.jpg`/`.tif` for `add_texture_material_bytes`).
    pub filename: Option<String>,
}

/// Options for [`SkpBuilder::add_image`].
#[derive(Clone, Debug, Default, PartialEq)]
pub struct ImageOptions {
    pub translation: Point3,
    /// Rotation/scale (identity if unset). At most one of `matrix3x3`/`rotation`.
    pub matrix3x3: Option<Matrix3x3>,
    pub rotation: Option<Rotation>,
    pub layer: Option<i32>,
    pub hidden: bool,
    /// Stored `CTexture` path; `None` stores the file name of `image_path` without its folder.
    pub filename: Option<String>,
}

/// A reference to a component/group definition of one [`SkpBuilder`], used to place it
/// (`add_instance`/`add_group_instance`) or to reopen its [`ComponentDefinitionBuilder`].
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct DefinitionHandle {
    builder: u64,
    index: usize,
}

/// Where a group places itself when its definition closes.
#[derive(Clone, Debug)]
struct GroupPlacement {
    translation: Point3,
    matrix3x3: Option<Matrix3x3>,
    material: i32,
    layer: i32,
    attribute_dicts: AttributeDictList,
    hidden: bool,
}

#[derive(Debug)]
struct DefinitionState {
    slot: i32,
    name: String,
    guid: Option<[u8; 16]>,
    no_scale_mask: u32,
    always_faces_camera: bool,
    shadows_face_sun: bool,
    is_group: bool,
    count_patch_pos: usize,
    topology: Topology,
    new_entity_count: i32,
    closed: bool,
    /// Offset of the definition's group flag in the definition buffer, set when it closes.
    group_flag_pos: Option<usize>,
    /// Set only for definitions started via `add_group`: a group places itself on close.
    group_placement: Option<GroupPlacement>,
}

/// The placement fields shared by nested instances and nested group instances.
struct NestedPlacement<'a> {
    name: Option<&'a str>,
    translation: Point3,
    matrix3x3: Option<Matrix3x3>,
    material: Option<i32>,
    layer: Option<i32>,
    attribute_dicts: &'a [OrderedAttributeDict],
    hidden: bool,
}

static NEXT_BUILDER_ID: AtomicU64 = AtomicU64::new(1);

/// Accumulates geometry and writes it into a new legacy-format (v17) `.skp` file.
///
/// Sections are spliced into the scaffold in a fixed order, so calls must follow it: materials,
/// then layers, then component definitions/groups, then root-level geometry and placements.
/// Each step's archive slot numbering depends on the final size of every earlier one.
#[derive(Debug)]
pub struct SkpBuilder {
    id: u64,
    doc: Cow<'static, BlankDocument>,
    dim_font_payload: Vec<u8>,
    materials_by_name: BTreeMap<String, i32>,
    layers_by_name: BTreeMap<String, i32>,
    ids: IdSource,

    material_writer: ArchiveWriter,
    material_count: i32,
    /// Applied size (width, height) in inches of each TEXTURED material slot; `add_face` scales
    /// its UV pins by it (see `scale_pins`).
    applied_sizes: HashMap<i32, (f64, f64)>,

    layer_writer: Option<ArchiveWriter>,
    layer_writer_start: i32,
    layer_count: i32,
    scenes: Vec<StoredScene>,

    definition_writer: Option<ArchiveWriter>,
    definition_writer_start: i32,
    definition_count: i32,
    definitions: Vec<DefinitionState>,
    open_definition: Option<usize>,
    pending_groups: Vec<(usize, GroupPlacement)>,

    geometry_writer: Option<ArchiveWriter>,
    root_topology: Topology,
    new_entity_count: i32,
    /// Root entities added so far (faces, placements, curves, annotations...) - to_bytes refuses
    /// an empty model.
    face_count: i32,
    /// Display units and style values from `set_document_options`, applied in `to_bytes`.
    document_options: Option<DocumentOptions>,
    model_guid: Option<[u8; 16]>,
}

impl Default for SkpBuilder {
    fn default() -> Self {
        Self::new()
    }
}

/// Start building a new legacy-format (v17) `.skp` file. Same as [`SkpBuilder::new`].
pub fn create() -> SkpBuilder {
    SkpBuilder::new()
}

/// Start building a new legacy-format (v17) `.skp` file carrying `ordered_attribute_dicts` on the
/// model entity itself (`SUModelGetAttributeDictionaries`).
pub fn create_with_model_attributes(
    ordered_attribute_dicts: OrderedAttributeDictList,
) -> Result<SkpBuilder, SkpWriteError> {
    validate_ordered_attribute_dicts(&ordered_attribute_dicts)?;
    if ordered_attribute_dicts.is_empty() {
        return Ok(SkpBuilder::new());
    }
    let defaults = ClassicDefaults {
        model_attribute_dicts: ordered_attribute_dicts,
        ..ClassicDefaults::default()
    };
    let doc = build_blank_v17_with_defaults(&defaults);
    Ok(SkpBuilder::with_blank_document(doc, None))
}

fn validate_attribute_value(value: &AttributeValue) -> Result<(), SkpWriteError> {
    match value {
        AttributeValue::Float(v) => {
            if !v.is_finite() {
                return Err(SkpWriteError::new(
                    "attribute Float value must be finite (got NaN or Infinity)",
                ));
            }
        }
        AttributeValue::Double(v) | AttributeValue::Length(v) => {
            if !v.is_finite() {
                return Err(SkpWriteError::new(
                    "attribute floating-point value must be finite (got NaN or Infinity)",
                ));
            }
        }
        AttributeValue::Point3d(p) | AttributeValue::Vector3d(p) => {
            if p.iter().any(|c| !c.is_finite()) {
                return Err(SkpWriteError::new(
                    "attribute Point3d/Vector3d coordinates must be finite",
                ));
            }
        }
        AttributeValue::Array(items) => {
            for item in items {
                validate_attribute_value(item)?;
            }
        }
        _ => {}
    }
    Ok(())
}

fn validate_ordered_attribute_dicts(dicts: &[OrderedAttributeDict]) -> Result<(), SkpWriteError> {
    for d in dicts {
        for (_, v) in &d.entries {
            validate_attribute_value(v)?;
        }
    }
    Ok(())
}

fn resolve_attribute_dicts(
    attributes: &AttributeDict,
    name: &str,
    attribute_dicts: &[(String, AttributeDict)],
    ordered_attribute_dicts: &[OrderedAttributeDict],
) -> Result<AttributeDictList, SkpWriteError> {
    let sources = usize::from(!attributes.is_empty())
        + usize::from(!attribute_dicts.is_empty())
        + usize::from(!ordered_attribute_dicts.is_empty());
    if sources > 1 {
        return Err(SkpWriteError::new(
            "pass either attributes or attribute_dicts (or ordered_attribute_dicts), not both",
        ));
    }
    let out = if !ordered_attribute_dicts.is_empty() {
        ordered_attribute_dicts.to_vec()
    } else if !attributes.is_empty() {
        vec![OrderedAttributeDict {
            name: name.to_owned(),
            entries: attributes
                .iter()
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect(),
        }]
    } else {
        attribute_dicts
            .iter()
            .map(|(dname, dentries)| OrderedAttributeDict {
                name: dname.clone(),
                entries: dentries
                    .iter()
                    .map(|(k, v)| (k.clone(), v.clone()))
                    .collect(),
            })
            .collect()
    };
    validate_ordered_attribute_dicts(&out)?;
    Ok(out)
}

fn check_segments(num_segments: u32) -> Result<(), SkpWriteError> {
    if (3..=255).contains(&num_segments) {
        Ok(())
    } else {
        Err(SkpWriteError::new(format!(
            "num_segments must be between 3 and 255, got {num_segments}"
        )))
    }
}

/// A caller's UV pins are in TILES of the image, but the matrix SketchUp stores is in INCHES of
/// texture space (the reader divides by the material's applied size), so pins are scaled up by
/// that size before the fit. Without this a 2 m (78.74 in) tile came out 78.74x too big.
fn scale_pins<'a>(
    pins: Option<&'a [UvPoint]>,
    sizes: &HashMap<i32, (f64, f64)>,
    slot: i32,
) -> Option<Cow<'a, [UvPoint]>> {
    let pins = pins?;
    match sizes.get(&slot) {
        Some(&(w, h)) if !(w == 1.0 && h == 1.0) => Some(Cow::Owned(
            pins.iter()
                .map(|&(p, uv)| (p, [uv[0] * w, uv[1] * h]))
                .collect(),
        )),
        _ => Some(Cow::Borrowed(pins)),
    }
}

/// Write one face - or, for a non-planar polygon with `auto_triangulate`, its fan triangles.
fn write_face_or_triangulate(
    writer: &mut ArchiveWriter,
    points: &[Point3],
    topo: &mut Topology,
    spec: &FaceSpec<'_>,
    auto_triangulate: bool,
) -> Result<i32, SkpWriteError> {
    if !spec.holes.is_empty() || !auto_triangulate || points.len() == 3 || is_coplanar(points)? {
        return writer.write_face(points, topo, spec);
    }
    if spec.front_uv.is_some() || spec.back_uv.is_some() {
        return Err(SkpWriteError::new(
            "auto_triangulate cannot be combined with front_uv/back_uv positioning",
        ));
    }
    let triangle = FaceSpec {
        front_uv: None,
        back_uv: None,
        curve: None,
        holes: &[],
        ..*spec
    };
    // Collinear fan wedges have no surface to emit. Validate all remaining wedges before
    // writing any: a later failure must not leave earlier triangles serialized without their
    // entity counts (SketchUp rejects the whole document).
    check_finite_points(points, "face")?;
    let mut triangles = Vec::new();
    for pair in points[1..].windows(2) {
        let wedge = [points[0], pair[0], pair[1]];
        if newell_plane(&wedge).is_err() {
            continue;
        }
        plane_from_polygon(&wedge)?;
        triangles.push(wedge);
    }
    if triangles.is_empty() {
        return Err(SkpWriteError::new(
            "triangulation has no non-degenerate faces",
        ));
    }
    let mut total = 0;
    for wedge in &triangles {
        total += writer.write_face(wedge, topo, &triangle)?;
    }
    Ok(total)
}

fn check_finite_point(p: Point3, what: &str) -> Result<(), SkpWriteError> {
    if !p[0].is_finite() || !p[1].is_finite() || !p[2].is_finite() {
        return Err(SkpWriteError::new(format!(
            "{what} coordinates must be finite (got NaN or Infinity)"
        )));
    }
    Ok(())
}

fn check_finite_points(points: &[Point3], what: &str) -> Result<(), SkpWriteError> {
    for &p in points {
        check_finite_point(p, what)?;
    }
    Ok(())
}

fn add_face_to(
    writer: &mut ArchiveWriter,
    topo: &mut Topology,
    applied_sizes: &HashMap<i32, (f64, f64)>,
    points: &[Point3],
    options: &FaceOptions,
) -> Result<i32, SkpWriteError> {
    check_finite_points(points, "face")?;
    for hole in options.holes.iter() {
        check_finite_points(hole, "hole")?;
    }
    let dicts = resolve_attribute_dicts(
        &options.attributes,
        &options.attribute_dict_name,
        &options.attribute_dicts,
        &options.ordered_attribute_dicts,
    )?;
    let front_uv = scale_pins(
        options.front_uv.as_deref(),
        applied_sizes,
        options.material.unwrap_or(0),
    );
    let back_uv = scale_pins(
        options.back_uv.as_deref(),
        applied_sizes,
        options.back_material.unwrap_or(0),
    );
    let spec = FaceSpec {
        material: options.material.unwrap_or(0),
        layer: options.layer.unwrap_or(0),
        back_material: options.back_material.unwrap_or(0),
        hidden: options.hidden,
        edges: EdgeFlags {
            hidden: options.hidden_edges,
            soft: options.soft_edges,
            smooth: options.smooth_edges,
        },
        front_uv: front_uv.as_deref(),
        back_uv: back_uv.as_deref(),
        attribute_dicts: &dicts,
        curve: None,
        holes: &options.holes,
    };
    write_face_or_triangulate(writer, points, topo, &spec, options.auto_triangulate)
}

fn check_positive_radius(radius: f64) -> Result<f64, SkpWriteError> {
    if radius <= 0.0 {
        return Err(SkpWriteError::new(format!(
            "a curve radius must be positive, got {radius}"
        )));
    }
    Ok(radius)
}

fn resolve_placement(
    translation: Point3,
    matrix3x3: Option<Matrix3x3>,
    rotation: Option<Rotation>,
) -> Result<Option<Matrix3x3>, SkpWriteError> {
    if let Some((axis, angle)) = rotation {
        if axis.iter().any(|c| !c.is_finite()) || !angle.is_finite() {
            return Err(SkpWriteError::new(
                "rotation axis and angle must contain only finite numbers",
            ));
        }
    }
    let resolved = resolve_matrix3x3(matrix3x3, rotation)?;
    if let Some(m) = resolved {
        if m.iter().any(|v| !v.is_finite()) {
            return Err(SkpWriteError::new(
                "matrix3x3 must contain only finite numbers",
            ));
        }
    }
    if translation.iter().any(|c| !c.is_finite()) {
        return Err(SkpWriteError::new(
            "translation must contain only finite numbers",
        ));
    }
    Ok(resolved)
}

fn check_finite_curve(
    center: Point3,
    normal: Point3,
    radius: f64,
    angles: &[f64],
) -> Result<(), SkpWriteError> {
    check_finite_point(center, "a curve centre")?;
    check_finite_point(normal, "a curve normal")?;
    check_positive_radius(radius)?;
    if !radius.is_finite() {
        return Err(SkpWriteError::new("a curve radius must be finite"));
    }
    if angles.iter().any(|a| !a.is_finite()) {
        return Err(SkpWriteError::new(
            "arc angles must contain only finite numbers",
        ));
    }
    Ok(())
}

fn add_circle_to(
    writer: &mut ArchiveWriter,
    topo: &mut Topology,
    applied_sizes: &HashMap<i32, (f64, f64)>,
    center: Point3,
    normal: Point3,
    radius: f64,
    options: &CircleOptions,
) -> Result<i32, SkpWriteError> {
    check_segments(options.num_segments)?;
    check_finite_curve(center, normal, radius, &[])?;
    let n = normalize3(normal)?;
    let (u, w) = circle_basis(n)?;
    let params = ArcCurveParams {
        center,
        normal: n,
        xaxis: [radius * u[0], radius * u[1], radius * u[2]],
        start_angle: 0.0,
        end_angle: 2.0 * PI,
        yaxis: [radius * w[0], radius * w[1], radius * w[2]],
        num_segments: options.num_segments,
    };
    let points = circle_points(center, radius, options.num_segments, u, w);
    let dicts = resolve_attribute_dicts(
        &options.attributes,
        &options.attribute_dict_name,
        &options.attribute_dicts,
        &options.ordered_attribute_dicts,
    )?;
    let front_uv = scale_pins(
        options.front_uv.as_deref(),
        applied_sizes,
        options.material.unwrap_or(0),
    );
    let back_uv = scale_pins(
        options.back_uv.as_deref(),
        applied_sizes,
        options.back_material.unwrap_or(0),
    );
    let spec = FaceSpec {
        material: options.material.unwrap_or(0),
        layer: options.layer.unwrap_or(0),
        back_material: options.back_material.unwrap_or(0),
        hidden: options.hidden,
        edges: EdgeFlags::default(),
        front_uv: front_uv.as_deref(),
        back_uv: back_uv.as_deref(),
        attribute_dicts: &dicts,
        curve: Some(&params),
        holes: &[],
    };
    writer.write_face(&points, topo, &spec)
}

#[allow(clippy::too_many_arguments)] // the C++ signature: geometry plus the shared state
fn add_arc_to(
    writer: &mut ArchiveWriter,
    topo: &mut Topology,
    center: Point3,
    normal: Point3,
    radius: f64,
    start_angle: f64,
    end_angle: f64,
    options: &ArcOptions,
) -> Result<i32, SkpWriteError> {
    check_segments(options.num_segments)?;
    if end_angle == start_angle {
        return Err(SkpWriteError::new(
            "start_angle and end_angle must differ - use add_circle for a full circle",
        ));
    }
    check_finite_curve(center, normal, radius, &[start_angle, end_angle])?;
    let n = normalize3(normal)?;
    let basis = circle_basis(n)?;
    let (u, w) = basis;
    let params = ArcCurveParams {
        center,
        normal: n,
        xaxis: [radius * u[0], radius * u[1], radius * u[2]],
        start_angle,
        end_angle,
        yaxis: [radius * w[0], radius * w[1], radius * w[2]],
        num_segments: options.num_segments,
    };
    let points = arc_points(
        center,
        radius,
        options.num_segments,
        basis,
        start_angle,
        end_angle,
    );
    let flags = EdgeFlags {
        hidden: options.hidden_edges,
        soft: options.soft_edges,
        smooth: options.smooth_edges,
    };
    Ok(writer.write_arc(&points, topo, &params, flags))
}

fn add_polyline_to(
    writer: &mut ArchiveWriter,
    topo: &mut Topology,
    points: &[Point3],
    options: &PolylineOptions,
) -> Result<i32, SkpWriteError> {
    check_finite_points(points, "polyline")?;
    if points.len() < 2 {
        return Err(SkpWriteError::new("a polyline needs at least 2 points"));
    }
    let flags = EdgeFlags {
        hidden: options.hidden_edges,
        soft: options.soft_edges,
        smooth: options.smooth_edges,
    };
    Ok(writer.write_polyline(
        points,
        topo,
        options.closed,
        flags,
        options.layer.unwrap_or(0),
    ))
}

impl SkpBuilder {
    /// An empty builder. See also [`create`].
    pub fn new() -> Self {
        Self::from_cow_doc(Cow::Borrowed(blank_doc()), None)
    }

    pub(crate) fn with_blank_document(doc: BlankDocument, model_guid: Option<[u8; 16]>) -> Self {
        Self::from_cow_doc(Cow::Owned(doc), model_guid)
    }

    fn from_cow_doc(doc: Cow<'static, BlankDocument>, model_guid: Option<[u8; 16]>) -> Self {
        let mut ids = IdSource::Random;
        let resolved_guid =
            model_guid.or_else(|| Some(archive_uuid("", &mut ids).expect("empty guid is valid")));
        let dim_font_payload = pack_skfont_body(
            &doc.dim_font_name,
            doc.dim_font_point_size,
            doc.dim_font_flags,
            doc.dim_font_use_world_size,
            doc.dim_font_world_size,
        );
        let material_writer = ArchiveWriter::with_doc(
            doc.material_base_slot,
            HashMap::new(),
            doc.next_pid,
            &doc,
            dim_font_payload.clone(),
        );
        SkpBuilder {
            id: NEXT_BUILDER_ID.fetch_add(1, Ordering::Relaxed),
            doc,
            dim_font_payload,
            materials_by_name: BTreeMap::new(),
            layers_by_name: BTreeMap::new(),
            ids,
            material_writer,
            material_count: 0,
            applied_sizes: HashMap::new(),
            layer_writer: None,
            layer_writer_start: 0,
            layer_count: 0,
            scenes: Vec::new(),
            definition_writer: None,
            definition_writer_start: 0,
            definition_count: 0,
            definitions: Vec::new(),
            open_definition: None,
            pending_groups: Vec::new(),
            geometry_writer: None,
            root_topology: Topology::default(),
            new_entity_count: 0,
            face_count: 0,
            document_options: None,
            model_guid: resolved_guid,
        }
    }

    /// Every material registered so far, by name, with its handle.
    pub fn materials_by_name(&self) -> &BTreeMap<String, i32> {
        &self.materials_by_name
    }

    /// Every layer registered so far, by name, with its handle.
    pub fn layers_by_name(&self) -> &BTreeMap<String, i32> {
        &self.layers_by_name
    }

    /// Replace random GUIDs and the current time with a fixed, reproducible sequence (GUID `n`
    /// is bytes `n*16 + i` with the v4 bits applied; every timestamp is `timestamp`). Only for
    /// byte-exact tests: real files need unique GUIDs.
    #[doc(hidden)]
    pub fn use_deterministic_ids(&mut self, timestamp: u32) {
        self.ids = IdSource::Deterministic { next: 0, timestamp };
        self.model_guid = Some(archive_uuid("", &mut self.ids).expect("empty guid is valid"));
    }

    /// Set the file/model UUID (also its identity when imported as a component). Accepts 32 hex
    /// digits or 8-4-4-4-12, case-insensitive; empty generates a new UUID.
    pub fn set_guid(&mut self, guid: &str) -> Result<(), SkpWriteError> {
        self.model_guid = Some(archive_uuid(guid, &mut self.ids)?);
        Ok(())
    }

    /// Set decimal display units and basic working/saved style values, without scaling geometry.
    pub fn set_document_options(&mut self, options: &DocumentOptions) -> Result<(), SkpWriteError> {
        if !(0..=5).contains(&options.length_unit) || !(0..=6).contains(&options.length_precision) {
            return Err(SkpWriteError::new(
                "invalid decimal display units or precision",
            ));
        }
        if options
            .style_items
            .values()
            .any(|&v| !v.is_finite() || !(-2_147_483_648.0..=4_294_967_295.0).contains(&v))
        {
            return Err(SkpWriteError::new("style scalar is out of range"));
        }
        if let Some(shadow) = &options.shadow_info {
            check_shadow_info(shadow)?;
        }
        self.document_options = Some(options.clone());
        Ok(())
    }

    /// The root geometry writer's next archive slot, once root geometry exists (test hook).
    #[doc(hidden)]
    pub fn debug_geometry_next_slot(&self) -> Option<i32> {
        self.geometry_writer.as_ref().map(|w| w.next_slot)
    }

    fn check_material_handle(&self, value: Option<i32>, param: &str) -> Result<(), SkpWriteError> {
        // Without this a stray value (most commonly a layer handle passed to the wrong option)
        // is written as a dangling material reference that real SketchUp rejects on open, with
        // no hint of which call caused it.
        match value {
            None | Some(0) => Ok(()),
            Some(v) if self.materials_by_name.values().any(|&slot| slot == v) => Ok(()),
            Some(v) => Err(SkpWriteError::new(format!(
                "{param}={v} is not a handle this builder's add_material()/add_texture_material() returned - \
                 passing an unrelated value (e.g. a layer handle by mistake) would silently write an \
                 invalid material reference that real SketchUp rejects on open"
            ))),
        }
    }

    fn check_layer_handle(&self, value: Option<i32>) -> Result<(), SkpWriteError> {
        match value {
            None | Some(0) => Ok(()),
            Some(v) if self.layers_by_name.values().any(|&slot| slot == v) => Ok(()),
            Some(v) => Err(SkpWriteError::new(format!(
                "layer={v} is not a handle this builder's add_layer() returned - passing an unrelated \
                 value (e.g. a material handle by mistake) would silently write an invalid layer \
                 reference that real SketchUp rejects on open"
            ))),
        }
    }

    /// The definition index behind `handle`, if it belongs to this builder.
    fn resolve(&self, handle: DefinitionHandle) -> Result<usize, SkpWriteError> {
        if handle.builder == self.id {
            Ok(handle.index)
        } else {
            Err(SkpWriteError::new(
                "component definition belongs to a different builder (a different create() call) - \
                 its slot number is meaningless here",
            ))
        }
    }

    fn handle(&self, index: usize) -> DefinitionHandle {
        DefinitionHandle {
            builder: self.id,
            index,
        }
    }

    fn material_shift(&self) -> i32 {
        self.material_writer.next_slot - self.doc.material_base_slot
    }

    fn material_shifted_class_slot(&self) -> HashMap<&'static str, i32> {
        let shift = self.material_shift();
        self.doc
            .scaffold_class_slot
            .iter()
            .map(|(&cls, &slot)| (cls, slot + shift))
            .collect()
    }

    fn layer_shift(&self) -> i32 {
        self.layer_writer
            .as_ref()
            .map_or(0, |w| w.next_slot - self.layer_writer_start)
    }

    fn post_layer_class_slot(&self) -> HashMap<&'static str, i32> {
        match &self.layer_writer {
            Some(w) => w.class_slot.clone(),
            None => self.material_shifted_class_slot(),
        }
    }

    fn definition_shift(&self) -> i32 {
        self.definition_writer
            .as_ref()
            .map_or(0, |w| w.next_slot - self.definition_writer_start)
    }

    fn post_definition_class_slot(&self) -> HashMap<&'static str, i32> {
        match &self.definition_writer {
            Some(w) => w.class_slot.clone(),
            None => self.post_layer_class_slot(),
        }
    }

    fn check_material_order(&self, method: &str) -> Result<(), SkpWriteError> {
        if self.geometry_writer.is_some() {
            Err(SkpWriteError::new(format!(
                "{method} must be called before any add_face calls"
            )))
        } else if self.layer_writer.is_some() {
            Err(SkpWriteError::new(format!(
                "{method} must be called before any add_layer calls"
            )))
        } else if self.definition_writer.is_some() {
            Err(SkpWriteError::new(format!(
                "{method} must be called before any add_component_definition calls"
            )))
        } else {
            Ok(())
        }
    }

    /// Create the root geometry writer on first use. Its starting slot locks in every earlier
    /// section's size, so no definition may still be open.
    fn ensure_geometry_writer(&mut self) -> Result<(), SkpWriteError> {
        if self.geometry_writer.is_some() {
            return Ok(());
        }
        if let Some(open) = self.open_definition {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' is still open - call close() on it before adding root-level geometry",
                self.definitions[open].name
            )));
        }
        let start = self.doc.scaffold_next_slot
            + self.material_shift()
            + self.layer_shift()
            + self.definition_shift();
        let class_slot = self.post_definition_class_slot();
        // Persistent ids continue from the last section written before root geometry.
        let next_pid = self
            .definition_writer
            .as_ref()
            .or(self.layer_writer.as_ref())
            .map_or(self.material_writer.next_pid, |w| w.next_pid);
        let writer = self.geometry_writer.insert(ArchiveWriter::with_doc(
            start,
            class_slot,
            next_pid,
            &self.doc,
            self.dim_font_payload.clone(),
        ));
        if let Some(dw) = &self.definition_writer {
            writer.dim_font_slot = dw.dim_font_slot;
        }
        // Flush groups that closed earlier, in creation order - deferred until now so closing one
        // group doesn't lock in root slot numbering before a later add_group/
        // add_component_definition call has run.
        for (index, gp) in &self.pending_groups {
            let def = &self.definitions[*index];
            let placement = Placement {
                definition_slot: def.slot,
                name: &def.name,
                translation: gp.translation,
                matrix3x3: gp.matrix3x3,
                material: gp.material,
                layer: gp.layer,
                attribute_dicts: &gp.attribute_dicts,
                hidden: gp.hidden,
            };
            writer.write_group(&placement, &mut self.ids)?;
            self.new_entity_count += 1;
            self.face_count += 1;
        }
        self.pending_groups.clear();
        Ok(())
    }

    /// Register a solid-color material and return its handle for `material` options. `color` is
    /// a [`Color3`] (opaque) or [`Color4`]. Registering an existing name returns its handle.
    ///
    /// Materials must all come before any layer, definition or geometry.
    pub fn add_material(
        &mut self,
        name: &str,
        color: impl MaterialColor,
        opacity: Option<f64>,
    ) -> Result<i32, SkpWriteError> {
        self.add_material_with_options(
            name,
            color,
            &MaterialOptions {
                opacity,
                ..Default::default()
            },
        )
    }

    /// Register a solid-color material with [`MaterialOptions`] (including optional custom
    /// attribute dictionaries).
    pub fn add_material_with_options(
        &mut self,
        name: &str,
        color: impl MaterialColor,
        options: &MaterialOptions,
    ) -> Result<i32, SkpWriteError> {
        self.check_material_order("add_material")?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        if let Some(&slot) = self.materials_by_name.get(name) {
            return Ok(slot);
        }
        let mut rgba = color.to_rgba();
        let mut opacity = options.opacity;
        if rgba[3] < 255 {
            if opacity.is_none() {
                opacity = Some(f64::from(rgba[3]) / 255.0);
            }
            rgba[3] = 255;
        }
        let slot = self
            .material_writer
            .write_material(name, rgba, opacity, &dicts)?;
        self.materials_by_name.insert(name.to_owned(), slot);
        self.material_count += 1;
        Ok(slot)
    }

    /// Register an image-textured material from a PNG, JPEG, or TIFF file (detected from its
    /// magic bytes) and return its handle. Same ordering rules as
    /// [`add_material`](Self::add_material).
    ///
    /// `applied_height`/`applied_width` (default 1.0) are the inches of model space one tile of
    /// the image covers. A face textured without positioning carries no UV record, so this pair
    /// IS its mapping. The path string itself is embedded in the file.
    pub fn add_texture_material(
        &mut self,
        name: &str,
        image_path: impl AsRef<Path>,
        applied_height: Option<f64>,
        applied_width: Option<f64>,
        opacity: Option<f64>,
    ) -> Result<i32, SkpWriteError> {
        self.add_texture_material_with_options(
            name,
            image_path,
            &TextureMaterialOptions {
                applied_height,
                applied_width,
                opacity,
                filename: None,
            },
        )
    }

    /// Register an image-textured material with full [`TextureMaterialOptions`] (including an
    /// optional stored `filename` overriding `image_path`).
    pub fn add_texture_material_with_options(
        &mut self,
        name: &str,
        image_path: impl AsRef<Path>,
        options: &TextureMaterialOptions,
    ) -> Result<i32, SkpWriteError> {
        self.add_texture_material_with_attributes_opt(name, image_path, options, None)
    }

    /// Register an image-textured material with [`TextureMaterialOptions`] and [`MaterialOptions`]
    /// attribute dictionaries.
    pub fn add_texture_material_with_attributes(
        &mut self,
        name: &str,
        image_path: impl AsRef<Path>,
        options: &TextureMaterialOptions,
        attributes: &MaterialOptions,
    ) -> Result<i32, SkpWriteError> {
        self.add_texture_material_with_attributes_opt(name, image_path, options, Some(attributes))
    }

    fn add_texture_material_with_attributes_opt(
        &mut self,
        name: &str,
        image_path: impl AsRef<Path>,
        options: &TextureMaterialOptions,
        attributes: Option<&MaterialOptions>,
    ) -> Result<i32, SkpWriteError> {
        self.check_material_order("add_texture_material")?;
        if let Some(&slot) = self.materials_by_name.get(name) {
            return Ok(slot);
        }
        let path = image_path.as_ref();
        let path_str = path.to_string_lossy();
        let bytes = fs::read(path).map_err(|e| {
            SkpWriteError::new(format!("cannot open texture image file: {path_str}: {e}"))
        })?;
        let mut resolved = options.clone();
        if resolved.filename.is_none() {
            // Never the folder: it would put the author's own folders into every shared file.
            resolved.filename = path
                .file_name()
                .map(|name| name.to_string_lossy().into_owned());
        }
        self.add_texture_material_bytes_opt(
            name,
            &bytes,
            &resolved,
            attributes,
            "add_texture_material",
        )
    }

    /// Register an image-textured material directly from raw PNG, JPEG, or TIFF `image_bytes`.
    /// When `options.filename` is `None`, stores `name` plus `.png`, `.jpg`, or `.tif` from the
    /// image's own magic bytes.
    pub fn add_texture_material_bytes(
        &mut self,
        name: &str,
        image_bytes: &[u8],
        options: &TextureMaterialOptions,
    ) -> Result<i32, SkpWriteError> {
        self.add_texture_material_bytes_opt(
            name,
            image_bytes,
            options,
            None,
            "add_texture_material_bytes",
        )
    }

    /// Register an image-textured material from raw PNG, JPEG, or TIFF `image_bytes` with
    /// [`MaterialOptions`] attribute dictionaries.
    pub fn add_texture_material_bytes_with_attributes(
        &mut self,
        name: &str,
        image_bytes: &[u8],
        options: &TextureMaterialOptions,
        attributes: &MaterialOptions,
    ) -> Result<i32, SkpWriteError> {
        self.add_texture_material_bytes_opt(
            name,
            image_bytes,
            options,
            Some(attributes),
            "add_texture_material_bytes",
        )
    }

    fn add_texture_material_bytes_opt(
        &mut self,
        name: &str,
        image_bytes: &[u8],
        options: &TextureMaterialOptions,
        attributes: Option<&MaterialOptions>,
        caller: &str,
    ) -> Result<i32, SkpWriteError> {
        self.check_material_order(caller)?;
        let dicts = match attributes {
            Some(a) => resolve_attribute_dicts(
                &a.attributes,
                &a.attribute_dict_name,
                &a.attribute_dicts,
                &a.ordered_attribute_dicts,
            )?,
            None => Vec::new(),
        };
        if let Some(&slot) = self.materials_by_name.get(name) {
            return Ok(slot);
        }
        if image_bytes.is_empty() {
            return Err(SkpWriteError::new(format!(
                "empty texture image bytes for material: {name}"
            )));
        }
        let subtype = detect_image_subtype(image_bytes)?;
        let default_path;
        let stored_path = match &options.filename {
            Some(f) => f.as_str(),
            None => {
                let ext = match subtype {
                    1 => ".jpg",
                    3 => ".tif",
                    _ => ".png",
                };
                default_path = format!("{name}{ext}");
                &default_path
            }
        };
        let image = TextureSource {
            bytes: image_bytes,
            path: stored_path,
            subtype,
        };
        let slot = self.material_writer.write_textured_material(
            name,
            &image,
            options.applied_height,
            options.applied_width,
            options.opacity,
            &dicts,
        )?;
        self.materials_by_name.insert(name.to_owned(), slot);
        self.applied_sizes.insert(
            slot,
            (
                options.applied_width.unwrap_or(1.0),
                options.applied_height.unwrap_or(1.0),
            ),
        );
        self.material_count += 1;
        Ok(slot)
    }

    /// Bind the built-in `Layer0` slot from the blank document (shifted by `material_shift`) into
    /// `layers_by_name` without writing a second `Layer0` record. Must be called after materials.
    pub fn register_builtin_layer0(&mut self) -> Result<i32, SkpWriteError> {
        if self.geometry_writer.is_some() {
            return Err(SkpWriteError::new(
                "register_builtin_layer0 must be called before any add_face calls",
            ));
        }
        if self.definition_writer.is_some() {
            return Err(SkpWriteError::new(
                "register_builtin_layer0 must be called before any add_component_definition calls",
            ));
        }
        if let Some(&slot) = self.layers_by_name.get("Layer0") {
            return Ok(slot);
        }
        let pos = self.doc.active_layer_ref_pos;
        let data = &self.doc.data;
        let raw = archive::read_u16_at(data, pos);
        let base_slot = if raw == 0x7FFF && pos + 6 <= data.len() {
            (read_u32_le(data, pos + 2) & 0x7FFF_FFFF) as i32
        } else {
            i32::from(raw & 0x7FFF)
        };
        let slot = base_slot + self.material_shift();
        self.layers_by_name.insert("Layer0".to_owned(), slot);
        Ok(slot)
    }

    /// Register a layer and return its handle for `layer` options. Registering an existing name
    /// returns its handle (and ignores `options`). Must come before any definition or geometry.
    pub fn add_layer(&mut self, name: &str, options: &LayerOptions) -> Result<i32, SkpWriteError> {
        if self.geometry_writer.is_some() {
            return Err(SkpWriteError::new(
                "add_layer must be called before any add_face calls",
            ));
        }
        if self.definition_writer.is_some() {
            return Err(SkpWriteError::new(
                "add_layer must be called before any add_component_definition calls",
            ));
        }
        if !options.extra_dictionaries.is_empty() && !options.ordered_attribute_dicts.is_empty() {
            return Err(SkpWriteError::new(
                "pass either extra_dictionaries or ordered_attribute_dicts on LayerOptions, not both",
            ));
        }
        let dicts: AttributeDictList = if !options.ordered_attribute_dicts.is_empty() {
            options.ordered_attribute_dicts.clone()
        } else {
            options
                .extra_dictionaries
                .iter()
                .map(|(k, v)| OrderedAttributeDict {
                    name: k.clone(),
                    entries: v.iter().map(|(ek, ev)| (ek.clone(), ev.clone())).collect(),
                })
                .collect()
        };
        validate_ordered_attribute_dicts(&dicts)?;
        if let Some(&slot) = self.layers_by_name.get(name) {
            return Ok(slot);
        }
        if self.layer_writer.is_none() {
            self.layer_writer_start = self.doc.layer_writer_base_slot + self.material_shift();
            self.layer_writer = Some(ArchiveWriter::with_doc(
                self.layer_writer_start,
                self.material_shifted_class_slot(),
                self.material_writer.next_pid,
                &self.doc,
                self.dim_font_payload.clone(),
            ));
        }
        let writer = self.layer_writer.as_mut().expect("created above");
        let slot = writer.write_layer(name, true, options.hidden, options.color, &dicts)?;
        self.layers_by_name.insert(name.to_owned(), slot);
        self.layer_count += 1;
        Ok(slot)
    }

    fn begin_definition_header(
        &mut self,
        caller: &str,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<(i32, usize), SkpWriteError> {
        if self.geometry_writer.is_some() {
            return Err(SkpWriteError::new(format!(
                "{caller} must be called before any add_face/add_instance calls"
            )));
        }
        if let Some(open) = self.open_definition {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' is still open - call close() on it before starting another",
                self.definitions[open].name
            )));
        }
        if self.definition_writer.is_none() {
            self.definition_writer_start =
                self.doc.scaffold_next_slot + self.material_shift() + self.layer_shift();
            let next_pid = self
                .layer_writer
                .as_ref()
                .map_or(self.material_writer.next_pid, |w| w.next_pid);
            self.definition_writer = Some(ArchiveWriter::with_doc(
                self.definition_writer_start,
                self.post_layer_class_slot(),
                next_pid,
                &self.doc,
                self.dim_font_payload.clone(),
            ));
        }
        let writer = self.definition_writer.as_mut().expect("created above");
        let header = writer.write_definition_header(attribute_dicts)?;
        self.definition_count += 1;
        Ok(header)
    }

    #[allow(clippy::too_many_arguments)]
    fn push_definition(
        &mut self,
        (slot, count_patch_pos): (i32, usize),
        name: String,
        guid: Option<[u8; 16]>,
        no_scale_mask: u32,
        always_faces_camera: bool,
        shadows_face_sun: bool,
        is_group: bool,
        group_placement: Option<GroupPlacement>,
    ) -> ComponentDefinitionBuilder<'_> {
        self.definitions.push(DefinitionState {
            slot,
            name,
            guid,
            no_scale_mask,
            always_faces_camera,
            shadows_face_sun,
            is_group,
            count_patch_pos,
            topology: Topology::default(),
            new_entity_count: 0,
            closed: false,
            group_flag_pos: None,
            group_placement,
        });
        let index = self.definitions.len() - 1;
        self.open_definition = Some(index);
        ComponentDefinitionBuilder { skp: self, index }
    }

    /// Start a reusable component definition: add its geometry through the returned builder,
    /// `close()` it, then place it with [`add_instance`](Self::add_instance). Must come before
    /// any root-level geometry, and only one definition may be open at a time.
    pub fn add_component_definition(
        &mut self,
        name: &str,
        options: &DefinitionOptions,
    ) -> Result<ComponentDefinitionBuilder<'_>, SkpWriteError> {
        let parsed = archive_uuid(&options.guid, &mut self.ids)?;
        let guid = (!options.guid.is_empty()).then_some(parsed);
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let header = self.begin_definition_header("add_component_definition", &dicts)?;
        Ok(self.push_definition(
            header,
            name.to_owned(),
            guid,
            options.no_scale_mask,
            options.always_faces_camera,
            options.shadows_face_sun,
            options.is_group,
            None,
        ))
    }

    /// Start a group: add its geometry through the returned builder; `close()` places it at
    /// `options.translation`/`matrix3x3` automatically. Same ordering rule as
    /// [`add_component_definition`](Self::add_component_definition).
    pub fn add_group(
        &mut self,
        options: &GroupOptions,
    ) -> Result<ComponentDefinitionBuilder<'_>, SkpWriteError> {
        self.check_material_handle(options.material, "material")?;
        self.check_layer_handle(options.layer)?;
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let attribute_dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let header = self.begin_definition_header("add_group", &[])?;
        let placement = GroupPlacement {
            translation: options.translation,
            matrix3x3,
            material: options.material.unwrap_or(0),
            layer: options.layer.unwrap_or(0),
            attribute_dicts,
            hidden: options.hidden,
        };
        let name = options.name.clone().unwrap_or_else(|| "Group".to_owned());
        Ok(self.push_definition(header, name, None, 0, false, false, true, Some(placement)))
    }

    /// Reopen the builder of one of this builder's definitions (e.g. to `close()` it later).
    pub fn definition(
        &mut self,
        handle: DefinitionHandle,
    ) -> Result<ComponentDefinitionBuilder<'_>, SkpWriteError> {
        let index = self.resolve(handle)?;
        Ok(ComponentDefinitionBuilder { skp: self, index })
    }

    /// Place one instance of a closed definition in the model.
    pub fn add_instance(
        &mut self,
        definition: DefinitionHandle,
        options: &InstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_material_handle(options.material, "material")?;
        self.check_layer_handle(options.layer)?;
        let index = self.resolve(definition)?;
        if !self.definitions[index].closed {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' is still open - call close() on it before calling add_instance",
                self.definitions[index].name
            )));
        }
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.ensure_geometry_writer()?;
        let def = &self.definitions[index];
        let placement = Placement {
            definition_slot: def.slot,
            name: options.name.as_deref().unwrap_or(&def.name),
            translation: options.translation,
            matrix3x3,
            material: options.material.unwrap_or(0),
            layer: options.layer.unwrap_or(0),
            attribute_dicts: &dicts,
            hidden: options.hidden,
        };
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_instance(&placement, &mut self.ids)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Place a closed definition at the root level as a *group* (`CGroup`), flagging its
    /// definition as a group definition.
    pub fn add_group_instance(
        &mut self,
        definition: DefinitionHandle,
        options: &GroupInstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_material_handle(options.material, "material")?;
        self.check_layer_handle(options.layer)?;
        let index = self.resolve(definition)?;
        if !self.definitions[index].closed {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' is still open - call close() on it before calling add_group_instance",
                self.definitions[index].name
            )));
        }
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.ensure_geometry_writer()?;
        if let (Some(pos), Some(def_writer)) = (
            self.definitions[index].group_flag_pos,
            self.definition_writer.as_mut(),
        ) {
            write_u32_at(&mut def_writer.buf, pos, 1);
        }
        let def = &self.definitions[index];
        let placement = Placement {
            definition_slot: def.slot,
            name: options.name.as_deref().unwrap_or(&def.name),
            translation: options.translation,
            matrix3x3,
            material: options.material.unwrap_or(0),
            layer: options.layer.unwrap_or(0),
            attribute_dicts: &dicts,
            hidden: options.hidden,
        };
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_group(&placement, &mut self.ids)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Place a SketchUp Image entity (File > Import > Image): a picture as its own object, with
    /// its own Outliner classification and explode behavior, unlike a textured face.
    ///
    /// `width`/`height` size its quad in inches (in the XY plane before placement); the image
    /// covers it edge to edge regardless of the file's own pixel aspect ratio. It registers a
    /// texture material internally, so it must come before any layer, definition or geometry.
    ///
    /// The quad's UVs are pinned explicitly with the default 1.0 applied size, which makes the
    /// reader's divide-by-applied-height a no-op. CImage's schema version is an unverified guess
    /// (no real SketchUp-authored Image sample was available).
    pub fn add_image(
        &mut self,
        image_path: impl AsRef<Path>,
        width: f64,
        height: f64,
        options: &ImageOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_layer_handle(options.layer)?;
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let material_name = format!("__openskp_image_{}", self.material_count);
        let mat = self.add_texture_material_with_options(
            &material_name,
            image_path,
            &TextureMaterialOptions {
                filename: options.filename.clone(),
                ..Default::default()
            },
        )?;
        let definition_name = format!("Image{}", self.definition_count);
        let image_def = {
            let mut def =
                self.add_component_definition(&definition_name, &DefinitionOptions::default())?;
            // Standard (0,0)-at-bottom-left, V increasing upward. Unlike every other UV fact here
            // this sense is NOT calibrated against real SketchUp (no ground truth available).
            let face_options = FaceOptions {
                material: Some(mat),
                front_uv: Some(vec![
                    ([0.0, 0.0, 0.0], [0.0, 0.0]),
                    ([width, 0.0, 0.0], [1.0, 0.0]),
                    ([0.0, height, 0.0], [0.0, 1.0]),
                ]),
                ..FaceOptions::default()
            };
            def.add_face(
                &[
                    [0.0, 0.0, 0.0],
                    [width, 0.0, 0.0],
                    [width, height, 0.0],
                    [0.0, height, 0.0],
                ],
                &face_options,
            )?;
            def.close()?
        };
        self.ensure_geometry_writer()?;
        let slot = self.definitions[image_def.index].slot;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_image(
            slot,
            options.translation,
            matrix3x3,
            options.layer.unwrap_or(0),
            options.hidden,
            &mut self.ids,
        )?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add one planar face: 3+ coplanar points (inches) in order, without repeating the first.
    /// Vertices/edges are shared with earlier faces wherever coordinates match exactly.
    pub fn add_face(
        &mut self,
        points: &[Point3],
        options: &FaceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_material_handle(options.material, "material")?;
        self.check_material_handle(options.back_material, "back_material")?;
        self.check_layer_handle(options.layer)?;
        check_finite_points(points, "face")?;
        if points.len() < 3 {
            return Err(SkpWriteError::new("a face needs at least 3 points"));
        }
        for hole in &options.holes {
            check_finite_points(hole, "hole")?;
        }
        resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        self.new_entity_count += add_face_to(
            writer,
            &mut self.root_topology,
            &self.applied_sizes,
            points,
            options,
        )?;
        self.face_count += 1;
        Ok(())
    }

    /// Add one circular face - a true SketchUp circle (editable by radius, one "Curve" entity),
    /// not loose edges tracing it. `normal` need not be unit length.
    pub fn add_circle(
        &mut self,
        center: Point3,
        normal: Point3,
        radius: f64,
        options: &CircleOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_material_handle(options.material, "material")?;
        self.check_material_handle(options.back_material, "back_material")?;
        self.check_layer_handle(options.layer)?;
        resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        check_segments(options.num_segments)?;
        check_finite_curve(center, normal, radius, &[])?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        self.new_entity_count += add_circle_to(
            writer,
            &mut self.root_topology,
            &self.applied_sizes,
            center,
            normal,
            radius,
            options,
        )?;
        self.face_count += 1;
        Ok(())
    }

    /// Add one partial (open) arc - a genuine arc entity, edges only, no face. Angles (radians)
    /// sweep from a fixed 0-angle reference direction in the arc's plane chosen from `normal`;
    /// either direction and sweeps beyond a full turn are valid.
    pub fn add_arc(
        &mut self,
        center: Point3,
        normal: Point3,
        radius: f64,
        start_angle: f64,
        end_angle: f64,
        options: &ArcOptions,
    ) -> Result<(), SkpWriteError> {
        check_segments(options.num_segments)?;
        if end_angle == start_angle {
            return Err(SkpWriteError::new(
                "start_angle and end_angle must differ - use add_circle for a full circle",
            ));
        }
        check_finite_curve(center, normal, radius, &[start_angle, end_angle])?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        self.new_entity_count += add_arc_to(
            writer,
            &mut self.root_topology,
            center,
            normal,
            radius,
            start_angle,
            end_angle,
            options,
        )?;
        self.face_count += 1;
        Ok(())
    }

    /// Add one freeform polyline (at least 2 points) - a chain of edges grouped into one genuine
    /// "Curve" entity. No face.
    pub fn add_polyline(
        &mut self,
        points: &[Point3],
        options: &PolylineOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_layer_handle(options.layer)?;
        check_finite_points(points, "polyline")?;
        if points.len() < 2 {
            return Err(SkpWriteError::new("a polyline needs at least 2 points"));
        }
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        self.new_entity_count += add_polyline_to(writer, &mut self.root_topology, points, options)?;
        self.face_count += 1;
        Ok(())
    }

    /// Add a FREE linear dimension between two world-space points. `offset` is the dimension
    /// line's signed offset from the measured segment, in inches (C++ default:
    /// [`DEFAULT_DIMENSION_OFFSET`]).
    pub fn add_dimension(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset: f64,
    ) -> Result<(), SkpWriteError> {
        ArchiveWriter::prepare_dimension(p1, p2, offset, None, "")?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_dimension(p1, p2, offset, None, &DimensionOptions::default())?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a linear dimension placed by an offset vector (inches, in the same space as the
    /// endpoints): its component perpendicular to `p1`->`p2` sets the plane and side of the
    /// dimension line. Coordinates must be finite and the endpoints distinct; a zero offset is
    /// supported. (C++: the `add_dimension` overload taking a `Point3` offset.)
    pub fn add_dimension_with_offset_vector(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset_vector: Point3,
    ) -> Result<(), SkpWriteError> {
        self.add_dimension_with_options(p1, p2, offset_vector, &DimensionOptions::default())
    }

    /// Add a linear dimension placed by an offset vector, with optional tag, hidden state, and
    /// custom label text.
    pub fn add_dimension_with_options(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset_vector: Point3,
        options: &DimensionOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_layer_handle(options.layer)?;
        ArchiveWriter::prepare_dimension(p1, p2, 0.0, Some(offset_vector), &options.text)?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_dimension(p1, p2, 0.0, Some(offset_vector), options)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a leader text anchored at `point`, its label at `point + leader` (C++ default:
    /// [`DEFAULT_TEXT_LEADER`]).
    pub fn add_text(
        &mut self,
        text: &str,
        point: Point3,
        leader: Point3,
    ) -> Result<(), SkpWriteError> {
        self.add_text_with_options(text, point, leader, &TextOptions::default())
    }

    /// Add leader or screen text with explicit placement and drawing options.
    pub fn add_text_with_options(
        &mut self,
        text: &str,
        point: Point3,
        leader: Point3,
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_layer_handle(options.layer)?;
        ArchiveWriter::prepare_text(text, point, leader, options)?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_text(text, point, leader, options)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a construction (guide) line through `point`: pass exactly one of `point2` (a bounded
    /// segment, like `Entities#add_cline(p1, p2)`) or `direction` (unbounded, like
    /// `Entities#add_cline(point, vector)`). `options` places the guide on a layer, hides
    /// it and attaches attribute dictionaries.
    pub fn add_construction_line(
        &mut self,
        point: Point3,
        point2: Option<Point3>,
        direction: Option<Point3>,
        options: &GuideOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(point, "construction line point")?;
        if let Some(p2) = point2 {
            check_finite_point(p2, "construction line point2")?;
        }
        if let Some(d) = direction {
            check_finite_point(d, "construction line direction")?;
        }
        self.check_layer_handle(options.layer)?;
        ArchiveWriter::resolve_construction_line(point, point2, direction)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_construction_line(point, point2, direction, options, &dicts)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a construction (guide) point. `options` places the guide on a layer, hides it
    /// and attaches attribute dictionaries.
    pub fn add_construction_point(
        &mut self,
        position: Point3,
        options: &GuideOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(position, "construction point")?;
        self.check_layer_handle(options.layer)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_construction_point(position, options, &dicts)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a section plane through `point` with `normal` (any length), like
    /// `Entities#add_section_plane([point, normal])`.
    pub fn add_section_plane(
        &mut self,
        point: Point3,
        normal: Point3,
    ) -> Result<(), SkpWriteError> {
        self.add_section_plane_with_options(point, normal, &SectionPlaneOptions::default())
    }

    /// Add a section plane through `point` with `normal` (any length) and optional tag, hidden,
    /// and locked flags.
    pub fn add_section_plane_with_options(
        &mut self,
        point: Point3,
        normal: Point3,
        options: &SectionPlaneOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(point, "section plane point")?;
        check_finite_point(normal, "section plane normal")?;
        self.check_layer_handle(options.layer)?;
        ArchiveWriter::prepare_section_plane(point, normal)?;
        self.ensure_geometry_writer()?;
        let writer = self.geometry_writer.as_mut().expect("ensured above");
        writer.write_section_plane(point, normal, options)?;
        self.new_entity_count += 1;
        self.face_count += 1;
        Ok(())
    }

    /// Add a scene (SketchUp's Scenes tabs; a "page" in the SDK): a named camera plus the layers
    /// (tags) it hides. Captures everything (flags `0x7F`), keeps insertion order, and selects the
    /// first scene without changing the model start camera.
    pub fn add_scene(
        &mut self,
        name: &str,
        eye: Point3,
        target: Point3,
        options: &SceneOptions,
    ) -> Result<(), SkpWriteError> {
        if name.is_empty() {
            return Err(SkpWriteError::new("a scene needs a name"));
        }
        if name.encode_utf16().count() >= 0xFF {
            return Err(SkpWriteError::new(
                "scene name too long to encode (255 char limit)",
            ));
        }
        if self.scenes.iter().any(|s| s.name == name) {
            return Err(SkpWriteError::new(format!(
                "a scene named {name:?} already exists"
            )));
        }
        let known: BTreeSet<i32> = self.layers_by_name.values().copied().collect();
        let mut hidden = Vec::new();
        for &h in &options.hidden_layers {
            if !known.contains(&h) {
                return Err(SkpWriteError::new(format!(
                    "hidden_layers has handles add_layer never returned: [{h}]"
                )));
            }
            if !hidden.contains(&h) {
                hidden.push(h);
            }
        }
        let finite_up = options.up.is_none_or(|u| u.iter().all(|v| v.is_finite()));
        if !eye.iter().all(|v| v.is_finite())
            || !target.iter().all(|v| v.is_finite())
            || !options.fov.is_finite()
            || !options.ortho_height.is_finite()
            || !finite_up
        {
            return Err(SkpWriteError::new(
                "scene camera values must be finite numbers",
            ));
        }
        let dx = target[0] - eye[0];
        let dy = target[1] - eye[1];
        let dz = target[2] - eye[2];
        let dlen = (dx * dx + dy * dy + dz * dz).sqrt();
        if !dlen.is_finite() || dlen <= 0.0 {
            return Err(SkpWriteError::new("scene camera eye and target coincide"));
        }
        let up = match options.up {
            Some(u) => u,
            None => {
                let (nx, ny, nz) = (dx / dlen, dy / dlen, dz / dlen);
                let (ux, uy, uz) = (-nz * nx, -nz * ny, 1.0 - nz * nz);
                let ulen = (ux * ux + uy * uy + uz * uz).sqrt();
                if ulen < 1e-9 {
                    [0.0, 1.0, 0.0]
                } else {
                    [ux / ulen, uy / ulen, uz / ulen]
                }
            }
        };
        let ulen = (up[0] * up[0] + up[1] * up[1] + up[2] * up[2]).sqrt();
        let cx = dy * up[2] - dz * up[1];
        let cy = dz * up[0] - dx * up[2];
        let cz = dx * up[1] - dy * up[0];
        let clen = (cx * cx + cy * cy + cz * cz).sqrt();
        if clen <= 1e-9 * dlen * ulen.max(1e-300) {
            return Err(SkpWriteError::new(
                "scene up vector is zero or parallel to the view direction",
            ));
        }
        if !(options.fov > 0.0 && options.fov < 180.0) {
            return Err(SkpWriteError::new(
                "scene field of view must be between 0 and 180 degrees",
            ));
        }
        if options.ortho_height <= 0.0 {
            return Err(SkpWriteError::new("scene ortho_height must be positive"));
        }
        if let Some(shadow) = &options.shadow_info {
            check_shadow_info(shadow)?;
        }
        self.scenes.push(StoredScene {
            name: name.to_owned(),
            eye,
            target,
            up,
            perspective: options.perspective,
            fov: options.fov,
            ortho_height: options.ortho_height,
            hidden_layers: hidden,
            shadow_info: options.shadow_info.clone(),
        });
        Ok(())
    }

    /// The finished file's bytes. Fails if nothing was added at the root level (a closed group
    /// counts) or a definition is still open while groups wait to be placed.
    pub fn to_bytes(&mut self) -> Result<Vec<u8>, SkpWriteError> {
        if !self.pending_groups.is_empty() {
            // A file with only groups would otherwise never flush them.
            self.ensure_geometry_writer()?;
        }
        if self.face_count == 0 {
            return Err(SkpWriteError::new(
                "no geometry added - call add_face at least once before saving",
            ));
        }
        let geometry = self.geometry_writer.as_ref().expect("root geometry exists");

        let doc: &BlankDocument = &self.doc;
        let mshift = self.material_shift();
        let lshift = self.layer_shift();
        let dshift = self.definition_shift();
        let geometry_shift =
            geometry.next_slot - (doc.scaffold_next_slot + mshift + lshift + dshift);
        let total_tail_shift = mshift + lshift + dshift + geometry_shift;
        let data: &[u8] = &doc.data;

        let mut prefix = data[..doc.material_count_pos].to_vec();
        if let Some(guid) = &self.model_guid {
            prefix[doc.model_guid_offset..doc.model_guid_offset + 16].copy_from_slice(guid);
        }
        if let Some(options) = &self.document_options {
            patch_document_prefix(&mut prefix, doc, options);
        }

        let mut tail = data[doc.tail_pos..].to_vec();
        if let Some(options) = &self.document_options {
            patch_style_items(
                &mut tail,
                doc.saved_style_items_tail_rel,
                doc.style_item_count,
                options,
            );
            patch_style_items(
                &mut tail,
                doc.working_style_items_tail_rel,
                doc.style_item_count,
                options,
            );
        }

        struct SceneBlock {
            data: Vec<u8>,
            slots_used: i32,
            first_scene_slot: i32,
            style_slot: i32,
            style_class_slot: i32,
            next_pid: u64,
        }

        let scene_block = if !self.scenes.is_empty() {
            const STYLE_DECL_PREFIX: &[u8] = b"\xFF\xFF\x02\x00\x09\x00CSkpStyle";
            let ro_off = doc.rendering_options_offset;
            let ro_len = doc.rendering_options_len;
            let sh_off = doc.shadow_info_tail_rel;
            let sh_len = doc.shadow_info_len;
            let st_start = doc.style_object_tail_rel;
            let st_end = doc.style_tail_refs[0];
            if ro_off + ro_len > prefix.len()
                || sh_off + sh_len > tail.len()
                || st_end < st_start
                || !tail[st_start..st_end].starts_with(STYLE_DECL_PREFIX)
            {
                return Err(SkpWriteError::new(
                    "scaffold layout not as expected for scenes",
                ));
            }
            // A scene's own shadows, the document options' or the document's: the shared fields,
            // then "Display shadows".
            let document_shadow = self
                .document_options
                .as_ref()
                .and_then(|options| options.shadow_info.as_ref());
            let shadows: Vec<Vec<u8>> = self
                .scenes
                .iter()
                .map(
                    |scene| match scene.shadow_info.as_ref().or(document_shadow) {
                        Some(shadow) => {
                            let mut fields = pack_shadow_fields(shadow);
                            fields.push(u8::from(shadow.display_shadows));
                            fields
                        }
                        // use sun for shading, no shadows
                        None => [&tail[sh_off..sh_off + sh_len], &[1, 0]].concat(),
                    },
                )
                .collect();
            let first_slot = doc.scaffold_next_slot + total_tail_shift;
            let mut sw = ArchiveWriter::with_doc(
                first_slot,
                HashMap::new(),
                geometry.next_pid,
                doc,
                self.dim_font_payload.clone(),
            );
            let (first_scene_slot, style_slot, style_class_slot) = sw.write_scenes(
                &self.scenes,
                &prefix[ro_off..ro_off + ro_len],
                &shadows,
                &tail[st_start..st_end],
            )?;
            Some(SceneBlock {
                slots_used: sw.next_slot - first_slot,
                data: sw.buf,
                first_scene_slot,
                style_slot,
                style_class_slot,
                next_pid: sw.next_pid,
            })
        } else {
            None
        };

        let pid_at = doc.pid_counter_offset;
        let final_next_pid = scene_block
            .as_ref()
            .map_or(geometry.next_pid, |sb| sb.next_pid);
        prefix[pid_at..pid_at + 8].copy_from_slice(&final_next_pid.to_le_bytes());

        let mut out =
            Vec::with_capacity(data.len() + self.material_writer.buf.len() + geometry.buf.len());
        out.extend_from_slice(&prefix);
        out.put_u32(self.material_count as u32);
        out.extend_from_slice(&self.material_writer.buf);

        // material_insert_pos..layer_insert_pos: Layer0 plus the layer-count field; only the
        // count changes.
        let layer_count_pos = out.len() + (doc.layer_count_pos - doc.material_insert_pos);
        out.extend_from_slice(&data[doc.material_insert_pos..doc.layer_insert_pos]);
        write_u32_at(
            &mut out,
            layer_count_pos,
            (doc.orig_layer_count as i32 + self.layer_count) as u32,
        );
        if let Some(w) = &self.layer_writer {
            out.extend_from_slice(&w.buf);
        }

        // layer_insert_pos..def_count_pos: just the active-layer anchor, shifted by the material
        // shift only - Layer0 never moves because more layers are appended after it.
        let mut anchor = data[doc.layer_insert_pos..doc.def_count_pos].to_vec();
        if mshift != 0 {
            let anchor_rel = doc.active_layer_ref_pos - doc.layer_insert_pos;
            shift_ref(&mut anchor, anchor_rel, mshift);
        }
        out.extend_from_slice(&anchor);

        out.put_u32((doc.orig_def_count as i32 + self.definition_count) as u32);
        if let Some(w) = &self.definition_writer {
            out.extend_from_slice(&w.buf);
        }
        out.extend_from_slice(&data[doc.def_count_pos + 4..doc.root_count_pos]);
        out.put_u32((doc.orig_root_count as i32 + self.new_entity_count) as u32);
        out.extend_from_slice(&data[doc.root_count_pos + 4..doc.tail_pos]);
        out.extend_from_slice(&geometry.buf);

        // A shift that widens to the 6-byte escape form grows the tail buffer, pushing every
        // later position forward, so all are applied in ascending original offset while tracking
        // that growth.
        let mut actions: Vec<usize> = doc.tail_ref_positions.clone();
        actions.sort_unstable();
        let mut shifts: HashMap<usize, i32> =
            actions.iter().map(|&pos| (pos, total_tail_shift)).collect();
        if let Some(sb) = &scene_block {
            for &pos in &doc.font_tail_refs {
                *shifts.entry(pos).or_insert(total_tail_shift) += sb.slots_used;
            }
            let s0 = doc.style_tail_refs[0];
            let s1 = doc.style_tail_refs[1];
            let scaffold_style = i32::from(read_u16_at(data, doc.tail_pos + s0));
            let scaffold_class = i32::from(read_u16_at(data, doc.tail_pos + s1) & 0x7FFF);
            shifts.insert(s0, sb.style_slot - scaffold_style);
            shifts.insert(s1, sb.style_class_slot - scaffold_class);
        }
        let tail_start = out.len();
        let mut growth = 0;
        let mut style_start = doc.style_object_tail_rel;
        let mut style_end = 0;
        for pos in actions {
            let here = pos + growth;
            if pos == doc.style_tail_refs[0] {
                style_end = here;
            }
            growth += shift_ref(&mut tail, here, shifts[&pos]);
            if pos < doc.style_object_tail_rel {
                style_start = doc.style_object_tail_rel + growth;
            }
        }
        if let Some(sb) = scene_block {
            let count_pos = doc.page_list_tail_rel + 4;
            if !(count_pos + 6 <= style_start
                && style_start < style_end
                && tail[style_start] == 0xFF
                && tail[style_start + 1] == 0xFF)
            {
                return Err(SkpWriteError::new(
                    "scaffold style object not where expected",
                ));
            }
            if tail[count_pos..count_pos + 6] != [0u8; 6] {
                return Err(SkpWriteError::new(
                    "scaffold scene list is not empty where expected",
                ));
            }
            out.extend_from_slice(&tail[..count_pos]);
            out.put_u32(self.scenes.len() as u32);
            out.extend_from_slice(&sb.data);
            out.extend_from_slice(&backref_bytes(sb.first_scene_slot));
            out.extend_from_slice(&tail[count_pos + 6..style_start]);
            out.extend_from_slice(&backref_bytes(sb.style_slot));
            out.extend_from_slice(&tail[style_end..]);
        } else {
            out.extend_from_slice(&tail);
        }
        // Last, as the strings change its length; nothing patched above comes before it.
        if let Some(shadow) = self
            .document_options
            .as_ref()
            .and_then(|options| options.shadow_info.as_ref())
        {
            let at = tail_start + doc.shadow_info_tail_rel;
            let end = at + doc.shadow_info_len + 1; // + "Use sun for shading"
            out.splice(at..end, pack_shadow_fields(shadow));
        }
        Ok(out)
    }

    /// Write the finished file to `path`.
    pub fn save(&mut self, path: impl AsRef<Path>) -> Result<(), SkpWriteError> {
        let bytes = self.to_bytes()?;
        let path = path.as_ref();
        let mut file = File::create(path).map_err(|e| {
            SkpWriteError::new(format!(
                "cannot open output file for writing: {}: {e}",
                path.display()
            ))
        })?;
        file.write_all(&bytes).map_err(|e| {
            SkpWriteError::new(format!(
                "failed writing output file: {}: {e}",
                path.display()
            ))
        })
    }
}

/// Accumulates one component/group definition's geometry. Obtained from
/// [`SkpBuilder::add_component_definition`], [`SkpBuilder::add_group`] or
/// [`SkpBuilder::definition`]; it borrows the builder, so finish the definition (`close()`)
/// before going back to the builder - only one definition can be open at a time anyway.
///
/// ```no_run
/// # use openskp::create::*;
/// let mut builder = create();
/// let mut chair = builder.add_component_definition("Chair", &DefinitionOptions::default())?;
/// chair.add_face(&[[0.0, 0.0, 0.0], [20.0, 0.0, 0.0], [20.0, 20.0, 0.0], [0.0, 20.0, 0.0]], &FaceOptions::default())?;
/// let chair = chair.close()?;
/// builder.add_instance(chair, &InstanceOptions { translation: [100.0, 0.0, 0.0], ..Default::default() })?;
/// # Ok::<(), SkpWriteError>(())
/// ```
#[derive(Debug)]
pub struct ComponentDefinitionBuilder<'a> {
    skp: &'a mut SkpBuilder,
    index: usize,
}

impl ComponentDefinitionBuilder<'_> {
    fn state(&self) -> &DefinitionState {
        &self.skp.definitions[self.index]
    }

    /// This definition's name.
    pub fn name(&self) -> &str {
        &self.state().name
    }

    /// True once `close()` has succeeded; no more geometry may be added.
    pub fn closed(&self) -> bool {
        self.state().closed
    }

    /// This definition's archive slot number.
    pub fn slot(&self) -> i32 {
        self.state().slot
    }

    /// A handle for placing this definition (valid even before it closes).
    pub fn handle(&self) -> DefinitionHandle {
        self.skp.handle(self.index)
    }

    fn check_writable(&self, action: &str) -> Result<(), SkpWriteError> {
        if self.closed() {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' has already closed (close() was already called) - cannot add more {action} to it",
                self.name()
            )));
        }
        Ok(())
    }

    /// The shared definition writer and this definition's state.
    fn parts(&mut self) -> (&mut ArchiveWriter, &mut DefinitionState) {
        let skp = &mut *self.skp;
        let writer = skp
            .definition_writer
            .as_mut()
            .expect("a definition always has a writer");
        (writer, &mut skp.definitions[self.index])
    }

    /// Add one planar face - like [`SkpBuilder::add_face`], but vertices/edges are shared only
    /// within this definition.
    pub fn add_face(
        &mut self,
        points: &[Point3],
        options: &FaceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("faces")?;
        self.skp
            .check_material_handle(options.material, "material")?;
        self.skp
            .check_material_handle(options.back_material, "back_material")?;
        self.skp.check_layer_handle(options.layer)?;
        if points.len() < 3 {
            return Err(SkpWriteError::new("a face needs at least 3 points"));
        }
        let skp = &mut *self.skp;
        let writer = skp
            .definition_writer
            .as_mut()
            .expect("a definition always has a writer");
        let def = &mut skp.definitions[self.index];
        def.new_entity_count += add_face_to(
            writer,
            &mut def.topology,
            &skp.applied_sizes,
            points,
            options,
        )?;
        Ok(())
    }

    /// Add one circular face - like [`SkpBuilder::add_circle`].
    pub fn add_circle(
        &mut self,
        center: Point3,
        normal: Point3,
        radius: f64,
        options: &CircleOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("faces")?;
        self.skp
            .check_material_handle(options.material, "material")?;
        self.skp
            .check_material_handle(options.back_material, "back_material")?;
        self.skp.check_layer_handle(options.layer)?;
        let skp = &mut *self.skp;
        let writer = skp
            .definition_writer
            .as_mut()
            .expect("a definition always has a writer");
        let def = &mut skp.definitions[self.index];
        def.new_entity_count += add_circle_to(
            writer,
            &mut def.topology,
            &skp.applied_sizes,
            center,
            normal,
            radius,
            options,
        )?;
        Ok(())
    }

    /// Add one partial (open) arc - like [`SkpBuilder::add_arc`].
    pub fn add_arc(
        &mut self,
        center: Point3,
        normal: Point3,
        radius: f64,
        start_angle: f64,
        end_angle: f64,
        options: &ArcOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("arcs")?;
        let (writer, def) = self.parts();
        def.new_entity_count += add_arc_to(
            writer,
            &mut def.topology,
            center,
            normal,
            radius,
            start_angle,
            end_angle,
            options,
        )?;
        Ok(())
    }

    /// Add one freeform polyline - like [`SkpBuilder::add_polyline`].
    pub fn add_polyline(
        &mut self,
        points: &[Point3],
        options: &PolylineOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("polylines")?;
        self.skp.check_layer_handle(options.layer)?;
        let (writer, def) = self.parts();
        def.new_entity_count += add_polyline_to(writer, &mut def.topology, points, options)?;
        Ok(())
    }

    /// Add a free linear dimension - like [`SkpBuilder::add_dimension`], in definition-local
    /// inches.
    pub fn add_dimension(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset: f64,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(p1, "dimension point")?;
        check_finite_point(p2, "dimension point")?;
        if !offset.is_finite() {
            return Err(SkpWriteError::new("dimension offset must be finite"));
        }
        self.check_writable("dimensions")?;
        let (writer, def) = self.parts();
        writer.write_dimension(p1, p2, offset, None, &DimensionOptions::default())?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// Add a linear dimension placed by an offset vector - like
    /// [`SkpBuilder::add_dimension_with_offset_vector`], in definition-local inches.
    pub fn add_dimension_with_offset_vector(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset_vector: Point3,
    ) -> Result<(), SkpWriteError> {
        self.add_dimension_with_options(p1, p2, offset_vector, &DimensionOptions::default())
    }

    /// Add a linear dimension placed by an offset vector, with optional tag and hidden state.
    pub fn add_dimension_with_options(
        &mut self,
        p1: Point3,
        p2: Point3,
        offset_vector: Point3,
        options: &DimensionOptions,
    ) -> Result<(), SkpWriteError> {
        self.skp.check_layer_handle(options.layer)?;
        self.check_writable("dimensions")?;
        let (writer, def) = self.parts();
        writer.write_dimension(p1, p2, 0.0, Some(offset_vector), options)?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// Add owner-local leader or screen text, with optional tag and hidden state.
    pub fn add_text(
        &mut self,
        text: &str,
        point: Point3,
        leader: Point3,
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("text")?;
        self.skp.check_layer_handle(options.layer)?;
        let (writer, def) = self.parts();
        writer.write_text(text, point, leader, options)?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// Add a construction line - like [`SkpBuilder::add_construction_line`], in
    /// definition-local inches.
    pub fn add_construction_line(
        &mut self,
        point: Point3,
        point2: Option<Point3>,
        direction: Option<Point3>,
        options: &GuideOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(point, "construction line point")?;
        if let Some(p2) = point2 {
            check_finite_point(p2, "construction line point2")?;
        }
        if let Some(d) = direction {
            check_finite_point(d, "construction line direction")?;
        }
        self.check_writable("construction lines")?;
        self.skp.check_layer_handle(options.layer)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let (writer, def) = self.parts();
        writer.write_construction_line(point, point2, direction, options, &dicts)?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// Add a construction point - like [`SkpBuilder::add_construction_point`], in
    /// definition-local inches.
    pub fn add_construction_point(
        &mut self,
        position: Point3,
        options: &GuideOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(position, "construction point")?;
        self.check_writable("construction points")?;
        self.skp.check_layer_handle(options.layer)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let (writer, def) = self.parts();
        writer.write_construction_point(position, options, &dicts)?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// Add a section plane inside this component definition.
    pub fn add_section_plane(
        &mut self,
        point: Point3,
        normal: Point3,
    ) -> Result<(), SkpWriteError> {
        self.add_section_plane_with_options(point, normal, &SectionPlaneOptions::default())
    }

    /// Add a section plane inside this component definition with optional tag, hidden, and locked
    /// flags.
    pub fn add_section_plane_with_options(
        &mut self,
        point: Point3,
        normal: Point3,
        options: &SectionPlaneOptions,
    ) -> Result<(), SkpWriteError> {
        check_finite_point(point, "section plane point")?;
        check_finite_point(normal, "section plane normal")?;
        self.check_writable("section planes")?;
        self.skp.check_layer_handle(options.layer)?;
        ArchiveWriter::prepare_section_plane(point, normal)?;
        let (writer, def) = self.parts();
        writer.write_section_plane(point, normal, options)?;
        def.new_entity_count += 1;
        Ok(())
    }

    /// The index of `definition` for nesting inside this one: same builder, not this one.
    /// (Definitions are strictly ordered, and only one is open at a time, so any other
    /// definition of this builder is already closed - which also rules out cycles.)
    fn nested_target(
        &self,
        definition: DefinitionHandle,
        what: &str,
    ) -> Result<usize, SkpWriteError> {
        let target = self.skp.resolve(definition)?;
        if target == self.index {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' cannot nest {what} of itself",
                self.name()
            )));
        }
        Ok(target)
    }

    fn write_nested(
        &mut self,
        target: usize,
        as_group: bool,
        nested: NestedPlacement<'_>,
    ) -> Result<(), SkpWriteError> {
        let skp = &mut *self.skp;
        let writer = skp
            .definition_writer
            .as_mut()
            .expect("a definition always has a writer");
        let placed = &skp.definitions[target];
        let placement = Placement {
            definition_slot: placed.slot,
            name: nested.name.unwrap_or(&placed.name),
            translation: nested.translation,
            matrix3x3: nested.matrix3x3,
            material: nested.material.unwrap_or(0),
            layer: nested.layer.unwrap_or(0),
            attribute_dicts: nested.attribute_dicts,
            hidden: nested.hidden,
        };
        if as_group {
            writer.write_group(&placement, &mut skp.ids)?;
            // A definition placed as a group is a group's definition to SketchUp: flag it (it
            // closed earlier in this same buffer). One placed both ways reads as a group.
            if let Some(pos) = placed.group_flag_pos {
                write_u32_at(&mut writer.buf, pos, 1);
            }
        } else {
            writer.write_instance(&placement, &mut skp.ids)?;
        }
        skp.definitions[self.index].new_entity_count += 1;
        Ok(())
    }

    /// Place an instance of another (closed) definition of the same builder inside this one.
    pub fn add_instance(
        &mut self,
        definition: DefinitionHandle,
        options: &InstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("instances")?;
        self.skp
            .check_material_handle(options.material, "material")?;
        self.skp.check_layer_handle(options.layer)?;
        let target = self.nested_target(definition, "an instance")?;
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let nested = NestedPlacement {
            name: options.name.as_deref(),
            translation: options.translation,
            matrix3x3,
            material: options.material,
            layer: options.layer,
            attribute_dicts: &dicts,
            hidden: options.hidden,
        };
        self.write_nested(target, false, nested)
    }

    /// Place another definition inside this one as a *group* (`CGroup`) rather than a component
    /// instance. A nested group can't be declared inline (this format can't embed one
    /// definition's declaration inside another's): build it with `add_component_definition`
    /// first, then place it here.
    pub fn add_group_instance(
        &mut self,
        definition: DefinitionHandle,
        options: &GroupInstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.check_writable("groups")?;
        self.skp
            .check_material_handle(options.material, "material")?;
        self.skp.check_layer_handle(options.layer)?;
        let target = self.nested_target(definition, "a group instance")?;
        let matrix3x3 =
            resolve_placement(options.translation, options.matrix3x3, options.rotation)?;
        let dicts = resolve_attribute_dicts(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let nested = NestedPlacement {
            name: options.name.as_deref(),
            translation: options.translation,
            matrix3x3,
            material: options.material,
            layer: options.layer,
            attribute_dicts: &dicts,
            hidden: options.hidden,
        };
        self.write_nested(target, true, nested)
    }

    /// Finalize this definition: patch its entity count, write its tail (GUID/name/thumbnail)
    /// and, for a group, queue its placement. Fails if it has no geometry or is already closed.
    /// Returns the definition's handle.
    pub fn close(&mut self) -> Result<DefinitionHandle, SkpWriteError> {
        let handle = self.handle();
        let skp = &mut *self.skp;
        let def = &mut skp.definitions[self.index];
        if def.closed {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' has already closed",
                def.name
            )));
        }
        if def.new_entity_count == 0 {
            return Err(SkpWriteError::new(format!(
                "component definition '{}' has no geometry - add at least one face",
                def.name
            )));
        }
        let writer = skp
            .definition_writer
            .as_mut()
            .expect("a definition always has a writer");
        write_u32_at(
            &mut writer.buf,
            def.count_patch_pos,
            def.new_entity_count as u32,
        );
        let guid = match def.guid {
            Some(g) => g,
            None => archive_uuid("", &mut skp.ids)?,
        };
        let is_group = def.is_group || def.group_placement.is_some();
        let flag_pos = writer.write_definition_tail(
            &def.name,
            &guid,
            def.no_scale_mask,
            def.always_faces_camera,
            def.shadows_face_sun,
            is_group,
            &mut skp.ids,
        )?;
        def.group_flag_pos = Some(flag_pos);
        def.closed = true;
        skp.open_definition = None;
        if let Some(placement) = &def.group_placement {
            skp.pending_groups.push((self.index, placement.clone()));
        }
        Ok(handle)
    }
}
