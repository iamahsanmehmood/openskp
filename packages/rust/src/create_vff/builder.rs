//! The VFF (SketchUp 2021+) writer builder.
//!
//! The public entry point is [`create_vff`], which builds an empty document in
//! code and edits that record tree in memory. Extending an existing document
//! from a template, plus the integrity helpers, ships in the follow-up PR.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use super::blank::build_blank_vff;
use super::template::{Camera, EntityEditor, Scene, Template, TemplateOptions};
use super::tlv::Record;
use crate::create::geometry::{
    arc_points, circle_basis, circle_points, is_coplanar, plane_from_polygon, polygon_span,
    resolve_matrix3x3,
};
use crate::create::{
    ArcOptions, AttributeDict, CircleOptions, DefinitionOptions, DimensionOptions, FaceOptions,
    GroupInstanceOptions, GroupOptions, InstanceOptions, PolylineOptions, SectionPlaneOptions,
    SkpWriteError, TextOptions,
};
use crate::model::OrderedAttributeDict;

/// Options for a new VFF document. The three seed fields exist so the writer
/// output is reproducible for byte-parity tests; unseeded output uses fresh
/// UUIDv4 values and the current wall-clock time.
#[derive(Clone, Debug, Default)]
pub struct VffCreateOptions {
    pub guid_seed: Option<u32>,
    pub save_time: Option<u32>,
    pub definition_time: Option<u32>,
    /// A model UUID in Windows-order bytes (see [`VffBuilder::set_guid`]).
    pub model_guid: Option<Vec<u8>>,
}

impl VffCreateOptions {
    fn into_template_options(self) -> TemplateOptions {
        TemplateOptions {
            guid_seed: self.guid_seed,
            model_guid: self.model_guid,
            save_time: self.save_time,
            definition_time: self.definition_time,
        }
    }
}

/// A source VFF document to extend instead of the code-built blank document.
#[derive(Clone, Debug)]
pub enum VffTemplate {
    /// Read the document from a `.skp` file.
    Path(PathBuf),
    /// Use these bytes as the document.
    Bytes(Vec<u8>),
}

impl From<PathBuf> for VffTemplate {
    fn from(path: PathBuf) -> Self {
        VffTemplate::Path(path)
    }
}

impl From<&Path> for VffTemplate {
    fn from(path: &Path) -> Self {
        VffTemplate::Path(path.to_owned())
    }
}

impl From<&PathBuf> for VffTemplate {
    fn from(path: &PathBuf) -> Self {
        VffTemplate::Path(path.clone())
    }
}

impl From<&str> for VffTemplate {
    fn from(path: &str) -> Self {
        VffTemplate::Path(PathBuf::from(path))
    }
}

impl From<String> for VffTemplate {
    fn from(path: String) -> Self {
        VffTemplate::Path(PathBuf::from(path))
    }
}

impl From<Vec<u8>> for VffTemplate {
    fn from(bytes: Vec<u8>) -> Self {
        VffTemplate::Bytes(bytes)
    }
}

impl From<&[u8]> for VffTemplate {
    fn from(bytes: &[u8]) -> Self {
        VffTemplate::Bytes(bytes.to_vec())
    }
}

/// Options for [`VffBuilder::add_texture_material`] and
/// [`VffBuilder::add_texture_material_bytes`].
#[derive(Clone, Debug, Default)]
pub struct VffTextureOptions {
    /// Texture width in model units; `None` uses SketchUp's default.
    pub applied_width: Option<f64>,
    pub applied_height: Option<f64>,
    /// Material opacity in `0.0..=1.0`; `None` = opaque.
    pub opacity: Option<f64>,
    /// Path stored in the material XML; `None` = the source file name without its folder.
    pub filename: Option<String>,
    /// Archive image name; `None` = the source file name.
    pub image_name: Option<String>,
    /// Explicit average RGB, skipping the image decode.
    pub average_color: Option<[u8; 3]>,
    /// Ordered attribute dictionaries written on the material.
    pub attribute_dicts: Vec<OrderedAttributeDict>,
}

/// Options for [`VffBuilder::add_circle`] and the definition/group equivalents:
/// the circle's drawing properties plus its holes.
#[derive(Clone, Debug, Default)]
pub struct VffCircleOptions {
    pub circle: CircleOptions,
    /// Closed polygons cut out of the circular face.
    pub holes: Vec<Vec<[f64; 3]>>,
}

/// Options for [`VffBuilder::add_arc`] and the definition/group equivalents.
#[derive(Clone, Debug)]
pub struct VffArcOptions {
    pub start_angle: f64,
    pub end_angle: f64,
    pub arc: ArcOptions,
}

impl Default for VffArcOptions {
    fn default() -> Self {
        VffArcOptions {
            start_angle: 0.0,
            end_angle: std::f64::consts::FRAC_PI_2,
            arc: ArcOptions::default(),
        }
    }
}

/// Options for [`VffBuilder::add_dimension`] and the definition/group equivalents.
#[derive(Clone, Debug)]
pub struct VffDimensionOptions {
    /// Offset from the measured segment, or `offset_vector` when that is set.
    pub offset: f64,
    pub offset_vector: Option<[f64; 3]>,
    pub dimension: DimensionOptions,
}

impl Default for VffDimensionOptions {
    fn default() -> Self {
        VffDimensionOptions {
            offset: 10.0,
            offset_vector: None,
            dimension: DimensionOptions::default(),
        }
    }
}

/// Options for [`VffBuilder::add_section_plane`] and the definition/group equivalents.
#[derive(Clone, Debug, Default)]
pub struct VffSectionPlaneOptions {
    pub name: String,
    pub symbol: String,
    pub section: SectionPlaneOptions,
}

/// Options for [`VffBuilder::add_circle_curve`].
#[derive(Clone, Debug)]
pub struct VffCurveOptions {
    /// Tessellation segment count, 3-255.
    pub num_segments: u32,
    pub hidden_edges: bool,
    pub soft_edges: bool,
    pub smooth_edges: bool,
}

impl Default for VffCurveOptions {
    fn default() -> Self {
        VffCurveOptions {
            num_segments: 24,
            hidden_edges: false,
            soft_edges: false,
            smooth_edges: false,
        }
    }
}

/// Camera placement for [`VffBuilder::set_camera`] and [`VffBuilder::add_scene`].
#[derive(Clone, Debug)]
pub struct VffCameraOptions {
    /// Up vector; `None` = SketchUp's +Z.
    pub up: Option<[f64; 3]>,
    pub perspective: bool,
    /// Field of view in degrees, used when `perspective`.
    pub fov: f64,
    pub ortho_height: f64,
}

impl Default for VffCameraOptions {
    fn default() -> Self {
        VffCameraOptions {
            up: None,
            perspective: true,
            fov: 35.0,
            ortho_height: 200.0,
        }
    }
}

/// Options for [`VffBuilder::add_scene`].
#[derive(Clone, Debug, Default)]
pub struct VffSceneOptions {
    /// The camera the scene restores.
    pub camera: VffCameraOptions,
    /// Layer handles hidden in the scene.
    pub hidden_layers: Vec<i32>,
    /// The plane that cuts the model in this scene, a handle from
    /// [`VffBuilder::add_section_plane`]. As soon as one scene has one, the scenes without one
    /// save "no cut", so that switching to them shows the whole model again.
    pub section_plane: Option<u32>,
}

/// A closed component definition, ready to be placed.
#[derive(Clone, Debug)]
pub struct DefinitionHandle {
    id: u32,
    name: String,
    bounds: Option<[f64; 6]>,
}

impl DefinitionHandle {
    /// The definition container's persistent id.
    pub fn id(&self) -> u32 {
        self.id
    }

    /// The definition name (already made unique).
    pub fn name(&self) -> &str {
        &self.name
    }

    /// The definition's model-space bounds, when it has geometry.
    pub fn bounds(&self) -> Option<[f64; 6]> {
        self.bounds
    }
}

/// A circle written by [`VffBuilder::add_circle_curve`].
#[derive(Clone, Debug)]
pub struct CurveHandle {
    pub points: Vec<[f64; 3]>,
    pub curve_id: u32,
    pub edge_ids: Vec<u32>,
}

#[derive(Clone, Debug, Default)]
struct Placement {
    translation: [f64; 3],
    matrix3x3: Option<[f64; 9]>,
    rotation: Option<([f64; 3], f64)>,
    material: Option<i32>,
    layer: Option<i32>,
    hidden: bool,
    attributes: Vec<OrderedAttributeDict>,
    name: String,
}

/// The VFF writer. Use [`create_vff`] to construct one.
pub struct VffBuilder {
    template: Template,
    root: EntityEditor,
    materials_by_name: BTreeMap<String, i32>,
    layers_by_name: BTreeMap<String, i32>,
    section_planes: BTreeSet<u32>,
    open_definitions: BTreeSet<String>,
    definition_names: BTreeSet<String>,
}

/// Start a new VFF model from an empty document built in code.
pub fn create_vff(options: VffCreateOptions) -> Result<VffBuilder, SkpWriteError> {
    let template_options = options.into_template_options();
    let source = Template::from_blank(build_blank_vff()?, template_options)?;
    into_builder(source)
}

/// Start a new VFF model by extending an existing VFF document.
pub fn create_vff_with_template(
    template: impl Into<VffTemplate>,
    options: VffCreateOptions,
) -> Result<VffBuilder, SkpWriteError> {
    let bytes = match template.into() {
        VffTemplate::Bytes(bytes) => bytes,
        VffTemplate::Path(path) => std::fs::read(&path).map_err(|error| {
            SkpWriteError::new(format!("cannot read VFF template {path:?}: {error}"))
        })?,
    };
    let source = Template::from_bytes(&bytes, options.into_template_options())?;
    into_builder(source)
}

fn into_builder(source: Template) -> Result<VffBuilder, SkpWriteError> {
    let root_container = source.root_container_clone()?;
    let root = EntityEditor::new(&source, Some(root_container), None, &[])?;
    let materials_by_name = source
        .materials
        .iter()
        .map(|(name, id)| (name.clone(), *id as i32))
        .collect();
    let layers_by_name = source
        .layers
        .iter()
        .map(|(name, id)| (name.clone(), *id as i32))
        .collect();
    let definition_names = source
        .definitions
        .iter()
        .map(|definition| definition.name.to_lowercase())
        .filter(|name| !name.is_empty())
        .collect();
    Ok(VffBuilder {
        template: source,
        root,
        materials_by_name,
        layers_by_name,
        section_planes: BTreeSet::new(),
        open_definitions: BTreeSet::new(),
        definition_names,
    })
}

fn validate_rgba(rgba: &[u8]) -> Result<Rgba, SkpWriteError> {
    let alpha = if rgba.len() == 3 {
        255
    } else if rgba.len() == 4 {
        rgba[3]
    } else {
        return Err(SkpWriteError::new("rgba must be 3 or 4 integers in 0-255"));
    };
    if rgba.len() < 3 {
        return Err(SkpWriteError::new("rgba must be 3 or 4 integers in 0-255"));
    }
    Ok((rgba[0], rgba[1], rgba[2], alpha))
}

type Rgba = (u8, u8, u8, u8);
type PreparedText = ([f64; 3], [f64; 3], Option<[f64; 2]>, i32, i32, bool);
type PreparedDimension = ([f64; 3], [f64; 3], [f64; 3], [f64; 3], f64, u32);
type ValidatedCamera = ([f64; 3], [f64; 3], [f64; 3], bool, f64, f64);

fn resolve_attributes(
    attributes: &AttributeDict,
    attribute_dict_name: &str,
    attribute_dicts: &[(String, AttributeDict)],
    ordered_attribute_dicts: &[OrderedAttributeDict],
) -> Result<Vec<OrderedAttributeDict>, SkpWriteError> {
    if !ordered_attribute_dicts.is_empty() {
        return Ok(ordered_attribute_dicts.to_vec());
    }
    if !attributes.is_empty() && !attribute_dicts.is_empty() {
        return Err(SkpWriteError::new(
            "pass either attributes/attribute_dict_name or attribute_dicts, not both",
        ));
    }
    if !attributes.is_empty() {
        return Ok(vec![OrderedAttributeDict {
            name: attribute_dict_name.to_owned(),
            entries: attributes
                .iter()
                .map(|(key, value)| (key.clone(), value.clone()))
                .collect(),
        }]);
    }
    Ok(attribute_dicts
        .iter()
        .map(|(name, entries)| OrderedAttributeDict {
            name: name.clone(),
            entries: entries
                .iter()
                .map(|(key, value)| (key.clone(), value.clone()))
                .collect(),
        })
        .collect())
}

fn image_extension(image: &[u8]) -> Result<&'static str, SkpWriteError> {
    if image.starts_with(b"\x89PNG\r\n\x1a\n") {
        Ok("png")
    } else if image.starts_with(b"\xff\xd8\xff") {
        Ok("jpg")
    } else {
        Err(SkpWriteError::new(
            "unrecognized image format - only PNG and JPEG textures are supported \
             (detected from the file's own magic bytes, not any extension)",
        ))
    }
}

fn texture_entry_name(name: &str) -> Result<String, SkpWriteError> {
    let name = name.replace(['/', '\\', '"'], "_");
    if name == "." || name == ".." {
        return Err(SkpWriteError::new(
            "a texture image name cannot be '.' or '..'",
        ));
    }
    if name
        .chars()
        .any(|ch| (ch as u32) < 0x20 || (0xD800..=0xDFFF).contains(&(ch as u32)))
    {
        return Err(SkpWriteError::new(
            "texture file name contains a character a ZIP entry cannot hold",
        ));
    }
    Ok(if name.is_empty() {
        "texture".to_owned()
    } else {
        name
    })
}

fn average_color(image: &[u8]) -> [u8; 3] {
    super::jpeg::average_texture_rgb(image)
}
fn normalized(vector: [f64; 3]) -> Result<[f64; 3], SkpWriteError> {
    let length = (vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]).sqrt();
    if !length.is_finite() || length < 1e-12 {
        return Err(SkpWriteError::new(
            "a curve normal must not be the zero vector",
        ));
    }
    Ok([vector[0] / length, vector[1] / length, vector[2] / length])
}

struct CurveData {
    centre: [f64; 3],
    normal: [f64; 3],
    u: [f64; 3],
    w: [f64; 3],
    points: Vec<[f64; 3]>,
}

fn curve_points(
    centre: [f64; 3],
    normal: [f64; 3],
    radius: f64,
    num_segments: u32,
    start_angle: Option<f64>,
    end_angle: Option<f64>,
) -> Result<CurveData, SkpWriteError> {
    if !(3..=255).contains(&num_segments) {
        return Err(SkpWriteError::new(format!(
            "num_segments must be between 3 and 255, got {num_segments}"
        )));
    }
    if !centre.iter().all(|value| value.is_finite()) {
        return Err(SkpWriteError::new(
            "a curve centre must contain only finite numbers",
        ));
    }
    if !radius.is_finite() {
        return Err(SkpWriteError::new("a curve radius must be finite"));
    }
    if radius <= 0.0 {
        return Err(SkpWriteError::new(format!(
            "a curve radius must be positive, got {radius}"
        )));
    }
    let normal = normalized(normal)?;
    let (u, w) = circle_basis(normal)?;
    let points = match (start_angle, end_angle) {
        (Some(start), Some(end)) => {
            if !start.is_finite() || !end.is_finite() {
                return Err(SkpWriteError::new(
                    "arc angles must contain only finite numbers",
                ));
            }
            arc_points(centre, radius, num_segments, (u, w), start, end)
        }
        _ => circle_points(centre, radius, num_segments, u, w),
    };
    if points
        .iter()
        .any(|point| point.iter().any(|value| !value.is_finite()))
    {
        return Err(SkpWriteError::new(
            "curve points overflowed to a non-finite coordinate; use a smaller centre, radius or angle",
        ));
    }
    Ok(CurveData {
        centre,
        normal,
        u,
        w,
        points,
    })
}

fn arc_frame(curve: &CurveData, radius: f64, start_angle: f64, end_angle: f64) -> [f64; 16] {
    let offset = -(curve.normal[0] * curve.centre[0]
        + curve.normal[1] * curve.centre[1]
        + curve.normal[2] * curve.centre[2]);
    [
        curve.centre[0],
        curve.centre[1],
        curve.centre[2],
        curve.normal[0],
        curve.normal[1],
        curve.normal[2],
        offset,
        radius * curve.u[0],
        radius * curve.u[1],
        radius * curve.u[2],
        radius * curve.w[0],
        radius * curve.w[1],
        radius * curve.w[2],
        radius,
        start_angle,
        end_angle,
    ]
}

fn edge_flags(hidden: bool, soft: bool, smooth: bool) -> u8 {
    0x06 | u8::from(hidden) | if soft { 0x08 } else { 0 } | if smooth { 0x10 } else { 0 }
}

fn matrix13(
    translation: [f64; 3],
    matrix3x3: Option<[f64; 9]>,
    rotation: Option<([f64; 3], f64)>,
) -> Result<[f64; 13], SkpWriteError> {
    if let Some((axis, angle)) = rotation {
        if !axis.iter().all(|value| value.is_finite()) || !angle.is_finite() {
            return Err(SkpWriteError::new(
                "rotation axis and angle must contain only finite numbers",
            ));
        }
    }
    let matrix = resolve_matrix3x3(matrix3x3, rotation)?
        .unwrap_or([1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]);
    if !matrix.iter().all(|value| value.is_finite()) {
        return Err(SkpWriteError::new(
            "matrix3x3 must contain only finite numbers",
        ));
    }
    if !translation.iter().all(|value| value.is_finite()) {
        return Err(SkpWriteError::new(
            "translation must contain only finite numbers",
        ));
    }
    let mut result = [0.0; 13];
    result[..9].copy_from_slice(&matrix);
    result[9..12].copy_from_slice(&translation);
    result[12] = 1.0;
    Ok(result)
}

fn finite_points(points: &[[f64; 3]], label: &str) -> Result<Vec<[f64; 3]>, SkpWriteError> {
    let mut out = Vec::with_capacity(points.len());
    for point in points {
        if !point.iter().all(|value| value.is_finite()) {
            return Err(SkpWriteError::new(format!(
                "{label} point coordinate must be finite, got {point:?}"
            )));
        }
        out.push(*point);
    }
    Ok(out)
}

fn finite_point3(value: [f64; 3], caller: &str) -> Result<[f64; 3], SkpWriteError> {
    if !value.iter().all(|coordinate| coordinate.is_finite()) {
        return Err(SkpWriteError::new(format!(
            "{caller}: coordinates must be finite"
        )));
    }
    Ok(value)
}

const CLINE_INFINITE: f64 = 1e30;

fn resolve_construction_line_params(
    point: [f64; 3],
    point2: Option<[f64; 3]>,
    direction: Option<[f64; 3]>,
) -> Result<([f64; 3], [f64; 3], f64, f64), SkpWriteError> {
    let p = finite_point3(point, "add_construction_line")?;
    if point2.is_none() == direction.is_none() {
        return Err(SkpWriteError::new(
            "add_construction_line: pass exactly one of point2 or direction",
        ));
    }
    if let Some(point2) = point2 {
        let p2 = finite_point3(point2, "add_construction_line")?;
        let delta = [p2[0] - p[0], p2[1] - p[1], p2[2] - p[2]];
        let length = (delta[0] * delta[0] + delta[1] * delta[1] + delta[2] * delta[2]).sqrt();
        if !length.is_finite() || length == 0.0 {
            return Err(SkpWriteError::new(
                "add_construction_line: point and point2 coincide",
            ));
        }
        return Ok((
            p,
            [delta[0] / length, delta[1] / length, delta[2] / length],
            0.0,
            length,
        ));
    }
    let Some(direction) = direction else {
        return Err(SkpWriteError::new(
            "add_construction_line: pass exactly one of point2 or direction",
        ));
    };
    let direction = finite_point3(direction, "add_construction_line")?;
    let length =
        (direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2])
            .sqrt();
    if !length.is_finite() || length == 0.0 {
        return Err(SkpWriteError::new(
            "add_construction_line: direction must be finite and nonzero",
        ));
    }
    Ok((
        p,
        [
            direction[0] / length,
            direction[1] / length,
            direction[2] / length,
        ],
        -CLINE_INFINITE,
        CLINE_INFINITE,
    ))
}

fn prepare_text(
    text: &str,
    point: [f64; 3],
    leader: [f64; 3],
    leader_type: i32,
    arrow_type: i32,
    screen_position: Option<[f64; 2]>,
    display_leader: bool,
) -> Result<PreparedText, SkpWriteError> {
    if text.encode_utf16().count() >= u32::MAX as usize {
        return Err(SkpWriteError::new("string too long to encode"));
    }
    let point = finite_point3(point, "add_text")?;
    let leader = finite_point3(leader, "add_text")?;
    if !(0..=2).contains(&leader_type) || !(0..=4).contains(&arrow_type) {
        return Err(SkpWriteError::new("add_text invalid leader or arrow type"));
    }
    if let Some([sx, sy]) = screen_position {
        if !(sx.is_finite()
            && sy.is_finite()
            && (0.0..=1.0).contains(&sx)
            && (0.0..=1.0).contains(&sy))
        {
            return Err(SkpWriteError::new(
                "add_text screen position must be between zero and one",
            ));
        }
    }
    let effective_leader_type = if screen_position.is_some() {
        0
    } else if leader_type == 0 {
        2
    } else {
        leader_type
    };
    let effective_display = display_leader && (screen_position.is_some() || leader_type != 0);
    Ok((
        point,
        leader,
        screen_position,
        effective_leader_type,
        arrow_type,
        effective_display,
    ))
}

fn prepare_dimension(
    p1: [f64; 3],
    p2: [f64; 3],
    offset: f64,
    offset_vector: Option<[f64; 3]>,
) -> Result<PreparedDimension, SkpWriteError> {
    let k1 = finite_point3(p1, "add_dimension")?;
    let k2 = finite_point3(p2, "add_dimension")?;
    if k1 == k2 {
        return Err(SkpWriteError::new("add_dimension endpoints coincide"));
    }
    if let Some(offset_vector) = offset_vector {
        let ov = finite_point3(offset_vector, "add_dimension")?;
        let delta = [k2[0] - k1[0], k2[1] - k1[1], k2[2] - k1[2]];
        let length = (delta[0] * delta[0] + delta[1] * delta[1] + delta[2] * delta[2]).sqrt();
        if !length.is_finite() || length == 0.0 {
            return Err(SkpWriteError::new(
                "add_dimension segment length must be finite and nonzero",
            ));
        }
        let xaxis = [delta[0] / length, delta[1] / length, delta[2] / length];
        let n = [
            xaxis[1] * ov[2] - xaxis[2] * ov[1],
            xaxis[2] * ov[0] - xaxis[0] * ov[2],
            xaxis[0] * ov[1] - xaxis[1] * ov[0],
        ];
        let mut scalar = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt();
        if !scalar.is_finite() {
            return Err(SkpWriteError::new("add_dimension offset must be finite"));
        }
        let normal = if scalar > 0.0 {
            [n[0] / scalar, n[1] / scalar, n[2] / scalar]
        } else {
            let seed = if xaxis[2].abs() < 0.9 {
                [0.0, 0.0, 1.0]
            } else {
                [0.0, 1.0, 0.0]
            };
            let cross = [
                xaxis[1] * seed[2] - xaxis[2] * seed[1],
                xaxis[2] * seed[0] - xaxis[0] * seed[2],
                xaxis[0] * seed[1] - xaxis[1] * seed[0],
            ];
            let length = (cross[0] * cross[0] + cross[1] * cross[1] + cross[2] * cross[2]).sqrt();
            [cross[0] / length, cross[1] / length, cross[2] / length]
        };
        scalar = scalar.abs();
        Ok((k1, k2, normal, xaxis, scalar, 1))
    } else {
        if !offset.is_finite() {
            return Err(SkpWriteError::new(
                "add_dimension coordinates must be finite",
            ));
        }
        Ok((k1, k2, [0.0, 0.0, 1.0], [1.0, 0.0, 0.0], offset, 0))
    }
}

fn validate_dimension_text(text: &str) -> Result<String, SkpWriteError> {
    if text.encode_utf16().count() >= u32::MAX as usize {
        return Err(SkpWriteError::new("string too long to encode"));
    }
    Ok(text.to_owned())
}

fn validate_section_names(name: &str, symbol: &str) -> Result<(), SkpWriteError> {
    if name.encode_utf16().count() >= u32::MAX as usize
        || symbol.encode_utf16().count() >= u32::MAX as usize
    {
        return Err(SkpWriteError::new(
            "add_section_plane: string too long to encode",
        ));
    }
    Ok(())
}

fn validate_material(template: &Template, material: Option<i32>) -> Result<(), SkpWriteError> {
    if let Some(material) = material.filter(|value| *value != 0) {
        if !template.material_ids.contains_key(&(material as u32)) {
            return Err(SkpWriteError::new(format!(
                "unknown material handle: {material:?}"
            )));
        }
    }
    Ok(())
}

fn validate_layer(template: &Template, layer: Option<i32>) -> Result<(), SkpWriteError> {
    if let Some(layer) = layer.filter(|value| *value != 0) {
        if !template.layer_ids.contains_key(&(layer as u32)) {
            return Err(SkpWriteError::new(format!(
                "unknown layer handle: {layer:?}"
            )));
        }
    }
    Ok(())
}

impl VffBuilder {
    fn unique_definition_name(&mut self, name: &str) -> String {
        if !self.definition_names.contains(&name.to_lowercase()) {
            self.definition_names.insert(name.to_lowercase());
            return name.to_owned();
        }
        let mut counter = 1;
        while self
            .definition_names
            .contains(&format!("{name}#{counter}").to_lowercase())
        {
            counter += 1;
        }
        let unique = format!("{name}#{counter}");
        self.definition_names.insert(unique.to_lowercase());
        unique
    }

    fn validate_material(&self, material: Option<i32>) -> Result<(), SkpWriteError> {
        validate_material(&self.template, material)
    }

    fn validate_layer(&self, layer: Option<i32>) -> Result<(), SkpWriteError> {
        validate_layer(&self.template, layer)
    }

    /// Register a solid-colour material and return a handle for `add_face`.
    pub fn add_material(
        &mut self,
        name: &str,
        rgba: &[u8],
        opacity: Option<f64>,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        if let Some(id) = self.materials_by_name.get(name) {
            return Ok(*id);
        }
        let (red, green, blue, alpha) = validate_rgba(rgba)?;
        let opacity = if opacity.is_none() && alpha < 255 {
            Some(f64::from(alpha) / 255.0)
        } else {
            opacity
        };
        let id = self.template.add_material(
            name,
            (red, green, blue),
            opacity.unwrap_or(1.0),
            attribute_dicts,
        )? as i32;
        self.materials_by_name.insert(name.to_owned(), id);
        Ok(id)
    }

    /// Register a PNG/JPEG-textured material from a file path.
    pub fn add_texture_material(
        &mut self,
        name: &str,
        image_path: &str,
        options: &VffTextureOptions,
    ) -> Result<i32, SkpWriteError> {
        if let Some(id) = self.materials_by_name.get(name) {
            return Ok(*id);
        }
        let image = std::fs::read(image_path).map_err(|error| {
            SkpWriteError::new(format!("cannot read texture {image_path:?}: {error}"))
        })?;
        let extension = image_extension(&image)?;
        let base_name = Path::new(image_path)
            .file_name()
            .and_then(|name| name.to_str())
            .map(str::to_owned)
            .unwrap_or_else(|| format!("texture.{extension}"));
        let source_name = options
            .image_name
            .clone()
            .unwrap_or_else(|| base_name.clone());
        // Never the folder: it would put the author's own folders into every shared file.
        let stored_filename = options.filename.clone().unwrap_or(base_name);
        self.add_texture_material_impl(
            name,
            &image,
            &source_name,
            options.applied_width,
            options.applied_height,
            options.opacity,
            &stored_filename,
            options.average_color,
            &options.attribute_dicts,
        )
    }

    /// Register a PNG/JPEG-textured material from bytes in memory.
    pub fn add_texture_material_bytes(
        &mut self,
        name: &str,
        image: &[u8],
        options: &VffTextureOptions,
    ) -> Result<i32, SkpWriteError> {
        if image.is_empty() {
            return Err(SkpWriteError::new(format!(
                "empty texture image bytes for material: {name}"
            )));
        }
        self.add_texture_material_impl(
            name,
            image,
            options.image_name.as_deref().unwrap_or(name),
            options.applied_width,
            options.applied_height,
            options.opacity,
            options.filename.as_deref().unwrap_or(""),
            options.average_color,
            &options.attribute_dicts,
        )
    }

    #[allow(clippy::too_many_arguments)]
    fn add_texture_material_impl(
        &mut self,
        name: &str,
        image: &[u8],
        source_name: &str,
        applied_width: Option<f64>,
        applied_height: Option<f64>,
        opacity: Option<f64>,
        stored_filename: &str,
        average_color_value: Option<[u8; 3]>,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        if let Some(id) = self.materials_by_name.get(name) {
            return Ok(*id);
        }
        let extension = image_extension(image)?;
        let default_name = format!("{name}.{extension}");
        let source_name = if source_name.is_empty() {
            default_name.clone()
        } else {
            source_name.to_owned()
        };
        let stored_filename = if stored_filename.is_empty() {
            default_name
        } else {
            stored_filename.to_owned()
        };
        let entry_name = texture_entry_name(&source_name)?;
        let width = applied_width.unwrap_or(1.0);
        let height = applied_height.unwrap_or(1.0);
        if !width.is_finite() || !height.is_finite() {
            return Err(SkpWriteError::new(
                "a texture's applied size must be finite",
            ));
        }
        if width <= 0.0 || height <= 0.0 {
            return Err(SkpWriteError::new(
                "a texture's applied size must be positive",
            ));
        }
        let alpha = opacity.unwrap_or(1.0);
        if !alpha.is_finite() {
            return Err(SkpWriteError::new("texture opacity must be finite"));
        }
        let average = average_color_value.unwrap_or_else(|| average_color(image));
        let id = self.template.add_texture_material(
            name,
            image,
            &entry_name,
            width,
            height,
            alpha,
            (average[0], average[1], average[2]),
            &stored_filename,
            attribute_dicts,
        )? as i32;
        self.materials_by_name.insert(name.to_owned(), id);
        Ok(id)
    }

    /// Register a tag and return a handle for faces and placements.
    pub fn add_layer(
        &mut self,
        name: &str,
        color: Option<&[u8]>,
        hidden: bool,
        attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<i32, SkpWriteError> {
        if let Some(id) = self.layers_by_name.get(name) {
            return Ok(*id);
        }
        let rgb = match color {
            Some(color) => {
                let (red, green, blue, _) = validate_rgba(color)?;
                Some((red, green, blue))
            }
            None => None,
        };
        let id = self
            .template
            .add_layer(name, rgb, hidden, attribute_dicts)? as i32;
        self.layers_by_name.insert(name.to_owned(), id);
        Ok(id)
    }
}

#[allow(clippy::too_many_arguments)]
fn add_face_to(
    template: &mut Template,
    editor: &mut EntityEditor,
    points: &[[f64; 3]],
    material: Option<i32>,
    layer: Option<i32>,
    back_material: Option<i32>,
    hidden: bool,
    soft_edges: bool,
    smooth_edges: bool,
    hidden_edges: bool,
    front_uv: Option<&[([f64; 3], [f64; 2])]>,
    back_uv: Option<&[([f64; 3], [f64; 2])]>,
    attributes: &[OrderedAttributeDict],
    auto_triangulate: bool,
    holes: &[Vec<[f64; 3]>],
) -> Result<(), SkpWriteError> {
    validate_material(template, material)?;
    validate_material(template, back_material)?;
    validate_layer(template, layer)?;
    let outer = finite_points(points, "face")?;
    if outer.len() < 3 {
        return Err(SkpWriteError::new("a face needs at least 3 points"));
    }
    let rings: Vec<Vec<[f64; 3]>> = holes
        .iter()
        .map(|hole| finite_points(hole, "hole"))
        .collect::<Result<_, _>>()?;
    for ring in &rings {
        if ring.len() < 3 {
            return Err(SkpWriteError::new("a hole needs at least 3 points"));
        }
    }
    let flags = edge_flags(hidden_edges, soft_edges, smooth_edges);
    if auto_triangulate && (front_uv.is_some() || back_uv.is_some()) {
        return Err(SkpWriteError::new(
            "auto_triangulate cannot be combined with front_uv/back_uv positioning",
        ));
    }
    if !rings.is_empty() || !auto_triangulate {
        let plane = plane_from_polygon(&outer)?;
        let span = polygon_span(&outer);
        let tolerance = span.max(1.0) * 1e-6;
        for ring in &rings {
            for point in ring {
                let distance =
                    plane.nx * point[0] + plane.ny * point[1] + plane.nz * point[2] - plane.d;
                if distance.abs() > tolerance {
                    return Err(SkpWriteError::new(format!(
                            "hole point {point:?} is {:?} units off the face's own plane - a hole must lie on the same plane as the outer boundary",
                            distance.abs()
                        )));
                }
            }
        }
    }
    let coplanar = is_coplanar(&outer)?;
    if !rings.is_empty() || !auto_triangulate || outer.len() == 3 || coplanar {
        return editor
            .add_face(
                template,
                &outer,
                material,
                layer,
                back_material,
                hidden,
                &rings,
                flags,
                front_uv,
                back_uv,
                attributes,
            )
            .map(|_| ());
    }
    for index in 1..outer.len() - 1 {
        let triangle = [outer[0], outer[index], outer[index + 1]];
        editor.add_face(
            template,
            &triangle,
            material,
            layer,
            back_material,
            hidden,
            &[],
            flags,
            front_uv,
            back_uv,
            attributes,
        )?;
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn add_circle_to(
    template: &mut Template,
    editor: &mut EntityEditor,
    center: [f64; 3],
    normal: [f64; 3],
    radius: f64,
    num_segments: u32,
    material: Option<i32>,
    layer: Option<i32>,
    back_material: Option<i32>,
    hidden: bool,
    front_uv: Option<&[([f64; 3], [f64; 2])]>,
    back_uv: Option<&[([f64; 3], [f64; 2])]>,
    attributes: &[OrderedAttributeDict],
    holes: &[Vec<[f64; 3]>],
) -> Result<(), SkpWriteError> {
    validate_material(template, material)?;
    validate_material(template, back_material)?;
    validate_layer(template, layer)?;
    let curve = curve_points(center, normal, radius, num_segments, None, None)?;
    let rings: Vec<Vec<[f64; 3]>> = holes
        .iter()
        .map(|hole| finite_points(hole, "hole"))
        .collect::<Result<_, _>>()?;
    for ring in &rings {
        if ring.len() < 3 {
            return Err(SkpWriteError::new("a hole needs at least 3 points"));
        }
    }
    let plane = plane_from_polygon(&curve.points)?;
    let span = polygon_span(&curve.points);
    let tolerance = span.max(1.0) * 1e-6;
    for ring in &rings {
        for point in ring {
            let distance =
                plane.nx * point[0] + plane.ny * point[1] + plane.nz * point[2] - plane.d;
            if distance.abs() > tolerance {
                return Err(SkpWriteError::new(format!(
                        "hole point {point:?} is {:?} units off the face's own plane - a hole must lie on the same plane as the outer boundary",
                        distance.abs()
                    )));
            }
        }
    }
    let _ = write_circle_curve(template, editor, center, normal, radius, num_segments, 0x06)?;
    add_face_to(
        template,
        editor,
        &curve.points,
        material,
        layer,
        back_material,
        hidden,
        false,
        false,
        false,
        front_uv,
        back_uv,
        attributes,
        false,
        holes,
    )
}

fn write_circle_curve(
    template: &mut Template,
    editor: &mut EntityEditor,
    center: [f64; 3],
    normal: [f64; 3],
    radius: f64,
    num_segments: u32,
    flags: u8,
) -> Result<CurveHandle, SkpWriteError> {
    let curve = curve_points(center, normal, radius, num_segments, None, None)?;
    let frame = arc_frame(&curve, radius, 0.0, 2.0 * std::f64::consts::PI);
    let (curve_id, edge_ids) =
        editor.add_curve_edges(template, &curve.points, true, Some(&frame), None, flags)?;
    Ok(CurveHandle {
        points: curve.points,
        curve_id,
        edge_ids,
    })
}

#[allow(clippy::too_many_arguments)]
fn add_arc_to(
    template: &mut Template,
    editor: &mut EntityEditor,
    center: [f64; 3],
    normal: [f64; 3],
    radius: f64,
    start_angle: f64,
    end_angle: f64,
    num_segments: u32,
    hidden_edges: bool,
    soft_edges: bool,
    smooth_edges: bool,
) -> Result<(), SkpWriteError> {
    if start_angle == end_angle {
        return Err(SkpWriteError::new(
            "start_angle and end_angle must differ - use add_circle for a full circle",
        ));
    }
    let curve = curve_points(
        center,
        normal,
        radius,
        num_segments,
        Some(start_angle),
        Some(end_angle),
    )?;
    let frame = arc_frame(&curve, radius, start_angle, end_angle);
    editor.add_curve_edges(
        template,
        &curve.points,
        false,
        Some(&frame),
        None,
        edge_flags(hidden_edges, soft_edges, smooth_edges),
    )?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn add_polyline_to(
    template: &mut Template,
    editor: &mut EntityEditor,
    points: &[[f64; 3]],
    closed: bool,
    hidden_edges: bool,
    soft_edges: bool,
    smooth_edges: bool,
    layer: Option<i32>,
) -> Result<(), SkpWriteError> {
    validate_layer(template, layer)?;
    let vertices = finite_points(points, "polyline")?;
    if vertices.len() < 2 {
        return Err(SkpWriteError::new("a polyline needs at least 2 points"));
    }
    editor.add_curve_edges(
        template,
        &vertices,
        closed,
        None,
        layer,
        edge_flags(hidden_edges, soft_edges, smooth_edges),
    )?;
    Ok(())
}

impl VffBuilder {
    /// Add one planar face to the model root.
    pub fn add_face(
        &mut self,
        points: &[[f64; 3]],
        options: &FaceOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_layer(options.layer)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        add_face_to(
            &mut self.template,
            &mut self.root,
            points,
            options.material,
            options.layer,
            options.back_material,
            options.hidden,
            options.soft_edges,
            options.smooth_edges,
            options.hidden_edges,
            options.front_uv.as_deref(),
            options.back_uv.as_deref(),
            &attributes,
            options.auto_triangulate,
            &options.holes,
        )
    }

    /// Add only a circle's curve and edges.
    pub fn add_circle_curve(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffCurveOptions,
    ) -> Result<CurveHandle, SkpWriteError> {
        write_circle_curve(
            &mut self.template,
            &mut self.root,
            center,
            normal,
            radius,
            options.num_segments,
            edge_flags(
                options.hidden_edges,
                options.soft_edges,
                options.smooth_edges,
            ),
        )
    }

    /// Add one circular face to the model root.
    pub fn add_circle(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffCircleOptions,
    ) -> Result<(), SkpWriteError> {
        let circle = &options.circle;
        let attributes = resolve_attributes(
            &circle.attributes,
            &circle.attribute_dict_name,
            &circle.attribute_dicts,
            &circle.ordered_attribute_dicts,
        )?;
        add_circle_to(
            &mut self.template,
            &mut self.root,
            center,
            normal,
            radius,
            circle.num_segments,
            circle.material,
            circle.layer,
            circle.back_material,
            circle.hidden,
            circle.front_uv.as_deref(),
            circle.back_uv.as_deref(),
            &attributes,
            &options.holes,
        )
    }

    /// Add one open arc to the model root.
    pub fn add_arc(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffArcOptions,
    ) -> Result<(), SkpWriteError> {
        add_arc_to(
            &mut self.template,
            &mut self.root,
            center,
            normal,
            radius,
            options.start_angle,
            options.end_angle,
            options.arc.num_segments,
            options.arc.hidden_edges,
            options.arc.soft_edges,
            options.arc.smooth_edges,
        )
    }

    /// Add one freeform polyline curve to the model root.
    pub fn add_polyline(
        &mut self,
        points: &[[f64; 3]],
        options: &PolylineOptions,
    ) -> Result<(), SkpWriteError> {
        add_polyline_to(
            &mut self.template,
            &mut self.root,
            points,
            options.closed,
            options.hidden_edges,
            options.soft_edges,
            options.smooth_edges,
            options.layer,
        )
    }

    /// Start a component definition; add geometry, then call `close`.
    pub fn add_component_definition(
        &mut self,
        name: &str,
        options: &DefinitionOptions,
    ) -> Result<ComponentDefinitionBuilder<'_>, SkpWriteError> {
        let name = self.unique_definition_name(name);
        let container_id = self.template.alloc_id();
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let editor = EntityEditor::new(&self.template, None, Some(container_id), &attributes)?;
        self.open_definitions.insert(name.clone());
        let guid = if options.guid.is_empty() {
            None
        } else {
            Some(super::blank::uuid_bytes_le(&options.guid).map_err(SkpWriteError::new)?)
        };
        Ok(ComponentDefinitionBuilder {
            builder: self,
            name,
            kind: u32::from(options.is_group),
            editor,
            container_id,
            closed: false,
            always_faces_camera: options.always_faces_camera,
            shadows_face_sun: options.shadows_face_sun,
            guid,
            placement: None,
        })
    }

    /// Start a root-level group (definition kind 1, placed when closed).
    pub fn add_group(
        &mut self,
        options: &GroupOptions,
    ) -> Result<ComponentDefinitionBuilder<'_>, SkpWriteError> {
        self.validate_material(options.material)?;
        self.validate_layer(options.layer)?;
        let _ = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let requested = options.name.clone().unwrap_or_else(|| "Group".to_owned());
        let name = self.unique_definition_name(&requested);
        let container_id = self.template.alloc_id();
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let editor = EntityEditor::new(&self.template, None, Some(container_id), &[])?;
        self.open_definitions.insert(name.clone());
        Ok(ComponentDefinitionBuilder {
            builder: self,
            name: name.clone(),
            kind: 1,
            editor,
            container_id,
            closed: false,
            always_faces_camera: false,
            shadows_face_sun: false,
            guid: None,
            placement: Some(Placement {
                translation: options.translation,
                matrix3x3: options.matrix3x3,
                rotation: options.rotation,
                material: options.material,
                layer: options.layer,
                hidden: options.hidden,
                attributes,
                name,
            }),
        })
    }

    /// Place one instance of a closed definition in the model root.
    pub fn add_instance(
        &mut self,
        definition: &DefinitionHandle,
        options: &InstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_material(options.material)?;
        self.validate_layer(options.layer)?;
        let matrix = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let name = options
            .name
            .clone()
            .unwrap_or_else(|| definition.name.clone());
        self.root.add_instance(
            &mut self.template,
            definition.id,
            &matrix,
            definition.bounds,
            &name,
            options.material,
            options.layer,
            options.hidden,
            &attributes,
            false,
        )?;
        Ok(())
    }

    /// Place one group instance (the file's group wrapper) in the model root.
    pub fn add_group_instance(
        &mut self,
        definition: &DefinitionHandle,
        options: &GroupInstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_material(options.material)?;
        self.validate_layer(options.layer)?;
        let matrix = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let name = options
            .name
            .clone()
            .unwrap_or_else(|| definition.name.clone());
        self.root.add_instance(
            &mut self.template,
            definition.id,
            &matrix,
            definition.bounds,
            &name,
            options.material,
            options.layer,
            options.hidden,
            &attributes,
            true,
        )?;
        Ok(())
    }

    /// Add a leader or screen text to the model root.
    pub fn add_text(
        &mut self,
        text: &str,
        point: [f64; 3],
        leader: [f64; 3],
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_layer(options.layer)?;
        let (point, leader, screen, leader_type, arrow_type, display) = prepare_text(
            text,
            point,
            leader,
            options.leader_type,
            options.arrow_type,
            options.screen_position,
            options.display_leader,
        )?;
        self.root.add_text(
            &mut self.template,
            text,
            point,
            leader,
            leader_type,
            arrow_type,
            if options.screen_position.is_some() {
                screen
            } else {
                None
            },
            display,
            options.layer,
            options.hidden,
        )?;
        Ok(())
    }

    /// Add a free linear dimension to the model root.
    pub fn add_dimension(
        &mut self,
        p1: [f64; 3],
        p2: [f64; 3],
        options: &VffDimensionOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_layer(options.dimension.layer)?;
        let text = validate_dimension_text(&options.dimension.text)?;
        let (p1, p2, normal, xaxis, scalar, axis) =
            prepare_dimension(p1, p2, options.offset, options.offset_vector)?;
        self.root.add_dimension(
            &mut self.template,
            p1,
            p2,
            normal,
            xaxis,
            scalar,
            axis,
            options.dimension.layer,
            options.dimension.hidden,
            &text,
        )?;
        Ok(())
    }

    /// Add a bounded or unbounded construction line to the model root.
    pub fn add_construction_line(
        &mut self,
        point: [f64; 3],
        point2: Option<[f64; 3]>,
        direction: Option<[f64; 3]>,
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_layer(options.layer)?;
        let (p, dir, start, end) = resolve_construction_line_params(point, point2, direction)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.root.add_guide_line(
            &mut self.template,
            p,
            dir,
            start,
            end,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a construction point to the model root.
    pub fn add_construction_point(
        &mut self,
        position: [f64; 3],
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        self.validate_layer(options.layer)?;
        let point = finite_point3(position, "add_construction_point")?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.root.add_guide_point(
            &mut self.template,
            point,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a section plane to the model root. The side `normal` points to stays visible:
    /// `[0.0, 0.0, -1.0]` cuts a floor plan. `active` makes it the cut the model opens with.
    /// Returns a handle for [`VffSceneOptions::section_plane`].
    pub fn add_section_plane(
        &mut self,
        point: [f64; 3],
        normal: [f64; 3],
        active: bool,
        options: &VffSectionPlaneOptions,
    ) -> Result<u32, SkpWriteError> {
        self.validate_layer(options.section.layer)?;
        let point = finite_point3(point, "add_section_plane")?;
        let normal = finite_point3(normal, "add_section_plane")?;
        if normal == [0.0, 0.0, 0.0] {
            return Err(SkpWriteError::new(
                "add_section_plane: normal must be nonzero",
            ));
        }
        validate_section_names(&options.name, &options.symbol)?;
        let handle = self.root.add_section_plane(
            &mut self.template,
            point,
            normal,
            &options.name,
            &options.symbol,
            active,
            options.section.layer,
            options.section.hidden,
            options.section.locked,
        )?;
        self.section_planes.insert(handle);
        Ok(handle)
    }
}

fn create_default_up(eye: [f64; 3], target: [f64; 3]) -> Result<[f64; 3], SkpWriteError> {
    let direction = [target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]];
    let length =
        (direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2])
            .sqrt();
    if length == 0.0 {
        return Err(SkpWriteError::new("scene camera eye and target coincide"));
    }
    let d = [
        direction[0] / length,
        direction[1] / length,
        direction[2] / length,
    ];
    let up = [-d[2] * d[0], -d[2] * d[1], 1.0 - d[2] * d[2]];
    let up_length = (up[0] * up[0] + up[1] * up[1] + up[2] * up[2]).sqrt();
    if up_length < 1e-9 {
        return Ok([0.0, 1.0, 0.0]);
    }
    Ok([up[0] / up_length, up[1] / up_length, up[2] / up_length])
}

impl VffBuilder {
    fn validate_camera(
        &self,
        eye: [f64; 3],
        target: [f64; 3],
        up: Option<[f64; 3]>,
        perspective: bool,
        fov: f64,
        ortho_height: f64,
    ) -> Result<ValidatedCamera, SkpWriteError> {
        let eye = finite_point3(eye, "scene camera")?;
        let target = finite_point3(target, "scene camera")?;
        if !fov.is_finite() || !ortho_height.is_finite() {
            return Err(SkpWriteError::new(
                "scene camera values must be finite numbers",
            ));
        }
        let direction = [target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]];
        if !direction.iter().any(|value| *value != 0.0) {
            return Err(SkpWriteError::new("scene camera eye and target coincide"));
        }
        let corrected = match up {
            Some(up) => finite_point3(up, "scene camera")?,
            None => create_default_up(eye, target)?,
        };
        let cross = [
            direction[1] * corrected[2] - direction[2] * corrected[1],
            direction[2] * corrected[0] - direction[0] * corrected[2],
            direction[0] * corrected[1] - direction[1] * corrected[0],
        ];
        let cross_len = (cross[0] * cross[0] + cross[1] * cross[1] + cross[2] * cross[2]).sqrt();
        let d_len = (direction[0] * direction[0]
            + direction[1] * direction[1]
            + direction[2] * direction[2])
            .sqrt();
        let u_len = (corrected[0] * corrected[0]
            + corrected[1] * corrected[1]
            + corrected[2] * corrected[2])
            .sqrt();
        if cross_len <= 1e-9 * d_len * u_len.max(1e-300) {
            return Err(SkpWriteError::new(
                "scene up vector is zero or parallel to the view direction",
            ));
        }
        if !(0.0..180.0).contains(&fov) {
            return Err(SkpWriteError::new(
                "scene field of view must be between 0 and 180 degrees",
            ));
        }
        if ortho_height <= 0.0 {
            return Err(SkpWriteError::new("scene ortho_height must be positive"));
        }
        Ok((eye, target, corrected, perspective, fov, ortho_height))
    }

    /// Add a scene (camera plus hidden tags) without changing the model camera.
    pub fn add_scene(
        &mut self,
        name: &str,
        eye: [f64; 3],
        target: [f64; 3],
        options: &VffSceneOptions,
    ) -> Result<(), SkpWriteError> {
        if name.is_empty() {
            return Err(SkpWriteError::new("a scene needs a name"));
        }
        if name.encode_utf16().count() >= 0xFF {
            return Err(SkpWriteError::new(
                "scene name too long to encode (255 char limit)",
            ));
        }
        if self.template.scenes.iter().any(|scene| scene.name == name) {
            return Err(SkpWriteError::new(format!(
                "a scene named {name:?} already exists"
            )));
        }
        let known: BTreeSet<i32> = self.layers_by_name.values().copied().collect();
        let mut hidden = Vec::new();
        for layer in &options.hidden_layers {
            if !known.contains(layer) {
                return Err(SkpWriteError::new(format!(
                    "hidden_layers has handles add_layer never returned: {layer:?}"
                )));
            }
            if !hidden.contains(&(*layer as u32)) {
                hidden.push(*layer as u32);
            }
        }
        if let Some(plane) = options.section_plane {
            if !self.section_planes.contains(&plane) {
                return Err(SkpWriteError::new(format!(
                    "section_plane is not a handle add_section_plane of this model returned: {plane}"
                )));
            }
        }
        let camera = &options.camera;
        let (eye, target, up, perspective, fov, ortho_height) = self.validate_camera(
            eye,
            target,
            camera.up,
            camera.perspective,
            camera.fov,
            camera.ortho_height,
        )?;
        self.template.add_scene(Scene {
            name: name.to_owned(),
            eye,
            target,
            up,
            perspective,
            fov,
            ortho_height,
            hidden_layers: hidden,
            section_plane: options.section_plane,
        })
    }

    /// Set the model's start camera.
    pub fn set_camera(
        &mut self,
        eye: [f64; 3],
        target: [f64; 3],
        options: &VffCameraOptions,
    ) -> Result<(), SkpWriteError> {
        let (eye, target, up, perspective, fov, ortho_height) = self.validate_camera(
            eye,
            target,
            options.up,
            options.perspective,
            options.fov,
            options.ortho_height,
        )?;
        self.template.set_camera(Camera {
            eye,
            target,
            up,
            perspective,
            fov,
            ortho_height,
        })?;
        Ok(())
    }

    /// Set the file/model UUID (canonical 32 hex digits or 8-4-4-4-12).
    pub fn set_guid(&mut self, guid: &str) -> Result<(), SkpWriteError> {
        let bytes = super::blank::uuid_bytes_le(guid).map_err(SkpWriteError::new)?;
        self.template.options.model_guid = Some(bytes.to_vec());
        Ok(())
    }

    /// Accept the default document settings; other values are not encoded yet.
    pub fn set_document_options(
        &mut self,
        options: Option<&crate::create::DocumentOptions>,
        length_unit: i32,
        length_precision: i32,
        style_items: &BTreeMap<i32, f64>,
    ) -> Result<(), SkpWriteError> {
        let (length_unit, length_precision, has_style) = match options {
            Some(options) => (
                options.length_unit,
                options.length_precision,
                !options.style_items.is_empty(),
            ),
            None => (length_unit, length_precision, !style_items.is_empty()),
        };
        if length_unit != 0 || length_precision != 3 || has_style {
            return Err(SkpWriteError::new(
                "VFF document options are not supported by the VFF writer yet",
            ));
        }
        Ok(())
    }

    /// Attach custom dictionaries to the model itself.
    pub fn set_model_attributes(
        &mut self,
        ordered_attribute_dicts: &[OrderedAttributeDict],
    ) -> Result<(), SkpWriteError> {
        self.root.add_model_attributes(ordered_attribute_dicts)
    }

    /// Finish the model and return the complete `.skp` bytes.
    pub fn to_bytes(mut self) -> Result<Vec<u8>, SkpWriteError> {
        if let Some(name) = self.open_definitions.iter().next() {
            return Err(SkpWriteError::new(format!(
                "component definition {name:?} is still open - close it before saving the file"
            )));
        }
        let container = self.root.finalize();
        let index = self
            .template
            .document
            .children()
            .and_then(|children| {
                children
                    .iter()
                    .position(|child| child.tag == super::template::T_ENTITIES)
            })
            .ok_or_else(|| SkpWriteError::new("template model has no root entity container"))?;
        let entities = self
            .template
            .document
            .children_mut()
            .and_then(|children| children.get_mut(index))
            .ok_or_else(|| SkpWriteError::new("template model has no root entity container"))?;
        entities.data = super::tlv::RecordData::Container(vec![container]);
        self.template.build()
    }

    /// Write the finished file to `path`.
    pub fn save(self, path: &str) -> Result<(), SkpWriteError> {
        let bytes = self.to_bytes()?;
        std::fs::write(path, bytes)
            .map_err(|error| SkpWriteError::new(format!("cannot write {path:?}: {error}")))
    }
}

/// A component definition under construction.
pub struct ComponentDefinitionBuilder<'a> {
    builder: &'a mut VffBuilder,
    name: String,
    kind: u32,
    editor: EntityEditor,
    container_id: u32,
    closed: bool,
    always_faces_camera: bool,
    shadows_face_sun: bool,
    guid: Option<[u8; 16]>,
    placement: Option<Placement>,
}

impl<'a> ComponentDefinitionBuilder<'a> {
    /// The definition name (already made unique).
    pub fn name(&self) -> &str {
        &self.name
    }

    /// The definition container's persistent id.
    pub fn id(&self) -> Result<u32, SkpWriteError> {
        if !self.closed {
            return Err(SkpWriteError::new("definition is still open"));
        }
        Ok(self.container_id)
    }

    /// The definition's current bounds.
    pub fn bounds(&self) -> Option<[f64; 6]> {
        self.editor.bounds
    }

    fn ensure_open(&self) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        Ok(())
    }

    /// Add one planar face inside this definition.
    pub fn add_face(
        &mut self,
        points: &[[f64; 3]],
        options: &FaceOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        add_face_to(
            &mut self.builder.template,
            &mut self.editor,
            points,
            options.material,
            options.layer,
            options.back_material,
            options.hidden,
            options.soft_edges,
            options.smooth_edges,
            options.hidden_edges,
            options.front_uv.as_deref(),
            options.back_uv.as_deref(),
            &attributes,
            options.auto_triangulate,
            &options.holes,
        )
    }

    /// Add only a circle's curve and edges inside this definition.
    pub fn add_circle_curve(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffCurveOptions,
    ) -> Result<CurveHandle, SkpWriteError> {
        self.ensure_open()?;
        write_circle_curve(
            &mut self.builder.template,
            &mut self.editor,
            center,
            normal,
            radius,
            options.num_segments,
            edge_flags(
                options.hidden_edges,
                options.soft_edges,
                options.smooth_edges,
            ),
        )
    }

    /// Add one circular face inside this definition.
    pub fn add_circle(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffCircleOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        let circle = &options.circle;
        let attributes = resolve_attributes(
            &circle.attributes,
            &circle.attribute_dict_name,
            &circle.attribute_dicts,
            &circle.ordered_attribute_dicts,
        )?;
        add_circle_to(
            &mut self.builder.template,
            &mut self.editor,
            center,
            normal,
            radius,
            circle.num_segments,
            circle.material,
            circle.layer,
            circle.back_material,
            circle.hidden,
            circle.front_uv.as_deref(),
            circle.back_uv.as_deref(),
            &attributes,
            &options.holes,
        )
    }

    /// Add one open arc inside this definition.
    pub fn add_arc(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffArcOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        add_arc_to(
            &mut self.builder.template,
            &mut self.editor,
            center,
            normal,
            radius,
            options.start_angle,
            options.end_angle,
            options.arc.num_segments,
            options.arc.hidden_edges,
            options.arc.soft_edges,
            options.arc.smooth_edges,
        )
    }

    /// Add one freeform polyline curve inside this definition.
    pub fn add_polyline(
        &mut self,
        points: &[[f64; 3]],
        options: &PolylineOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        add_polyline_to(
            &mut self.builder.template,
            &mut self.editor,
            points,
            options.closed,
            options.hidden_edges,
            options.soft_edges,
            options.smooth_edges,
            options.layer,
        )
    }

    /// Add a text entity inside this definition.
    pub fn add_text(
        &mut self,
        text: &str,
        point: [f64; 3],
        leader: [f64; 3],
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_layer(options.layer)?;
        let (point, leader, screen, leader_type, arrow_type, display) = prepare_text(
            text,
            point,
            leader,
            options.leader_type,
            options.arrow_type,
            options.screen_position,
            options.display_leader,
        )?;
        self.editor.add_text(
            &mut self.builder.template,
            text,
            point,
            leader,
            leader_type,
            arrow_type,
            if options.screen_position.is_some() {
                screen
            } else {
                None
            },
            display,
            options.layer,
            options.hidden,
        )?;
        Ok(())
    }

    /// Add a free linear dimension inside this definition.
    pub fn add_dimension(
        &mut self,
        p1: [f64; 3],
        p2: [f64; 3],
        options: &VffDimensionOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_layer(options.dimension.layer)?;
        let text = validate_dimension_text(&options.dimension.text)?;
        let (p1, p2, normal, xaxis, scalar, axis) =
            prepare_dimension(p1, p2, options.offset, options.offset_vector)?;
        self.editor.add_dimension(
            &mut self.builder.template,
            p1,
            p2,
            normal,
            xaxis,
            scalar,
            axis,
            options.dimension.layer,
            options.dimension.hidden,
            &text,
        )?;
        Ok(())
    }

    /// Add a construction line inside this definition.
    pub fn add_construction_line(
        &mut self,
        point: [f64; 3],
        point2: Option<[f64; 3]>,
        direction: Option<[f64; 3]>,
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_layer(options.layer)?;
        let (p, dir, start, end) = resolve_construction_line_params(point, point2, direction)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.editor.add_guide_line(
            &mut self.builder.template,
            p,
            dir,
            start,
            end,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a construction point inside this definition.
    pub fn add_construction_point(
        &mut self,
        position: [f64; 3],
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_layer(options.layer)?;
        let point = finite_point3(position, "add_construction_point")?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.editor.add_guide_point(
            &mut self.builder.template,
            point,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a section plane inside this definition.
    pub fn add_section_plane(
        &mut self,
        point: [f64; 3],
        normal: [f64; 3],
        options: &VffSectionPlaneOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_layer(options.section.layer)?;
        let point = finite_point3(point, "add_section_plane")?;
        let normal = finite_point3(normal, "add_section_plane")?;
        if normal == [0.0, 0.0, 0.0] {
            return Err(SkpWriteError::new(
                "add_section_plane: normal must be nonzero",
            ));
        }
        validate_section_names(&options.name, &options.symbol)?;
        self.editor.add_section_plane(
            &mut self.builder.template,
            point,
            normal,
            &options.name,
            &options.symbol,
            false,
            options.section.layer,
            options.section.hidden,
            options.section.locked,
        )?;
        Ok(())
    }

    /// Place one instance of a closed definition inside this definition.
    pub fn add_instance(
        &mut self,
        definition: &DefinitionHandle,
        options: &InstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_material(options.material)?;
        self.builder.validate_layer(options.layer)?;
        let matrix = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let name = options
            .name
            .clone()
            .unwrap_or_else(|| definition.name.clone());
        self.editor.add_instance(
            &mut self.builder.template,
            definition.id,
            &matrix,
            definition.bounds,
            &name,
            options.material,
            options.layer,
            options.hidden,
            &attributes,
            false,
        )?;
        Ok(())
    }

    /// Place one group instance (the file's group wrapper) inside this definition.
    pub fn add_group_instance(
        &mut self,
        definition: &DefinitionHandle,
        options: &GroupInstanceOptions,
    ) -> Result<(), SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_material(options.material)?;
        self.builder.validate_layer(options.layer)?;
        let matrix = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let name = options
            .name
            .clone()
            .unwrap_or_else(|| definition.name.clone());
        self.editor.add_instance(
            &mut self.builder.template,
            definition.id,
            &matrix,
            definition.bounds,
            &name,
            options.material,
            options.layer,
            options.hidden,
            &attributes,
            true,
        )?;
        Ok(())
    }

    /// Start a group placed inside this definition.
    pub fn add_group(
        &mut self,
        options: &GroupOptions,
    ) -> Result<NestedGroupBuilder<'_, 'a>, SkpWriteError> {
        self.ensure_open()?;
        self.builder.validate_material(options.material)?;
        self.builder.validate_layer(options.layer)?;
        let _ = matrix13(options.translation, options.matrix3x3, options.rotation)?;
        let requested = options.name.clone().unwrap_or_else(|| "Group".to_owned());
        let name = self.builder.unique_definition_name(&requested);
        let container_id = self.builder.template.alloc_id();
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        let editor = EntityEditor::new(&self.builder.template, None, Some(container_id), &[])?;
        self.builder.open_definitions.insert(name.clone());
        Ok(NestedGroupBuilder {
            parent: self,
            name: name.clone(),
            editor,
            container_id,
            closed: false,
            placement: Placement {
                translation: options.translation,
                matrix3x3: options.matrix3x3,
                rotation: options.rotation,
                material: options.material,
                layer: options.layer,
                hidden: options.hidden,
                attributes,
                name,
            },
        })
    }

    /// Close this definition and return a placement handle.
    pub fn close(mut self) -> Result<DefinitionHandle, SkpWriteError> {
        if self.closed {
            return Ok(DefinitionHandle {
                id: self.container_id,
                name: self.name,
                bounds: self.editor.bounds,
            });
        }
        self.ensure_open()?;
        let bounds = self.editor.bounds;
        let container = std::mem::replace(
            &mut self.editor,
            EntityEditor::new(
                &self.builder.template,
                Some(Record::container(0x1388, Vec::new())),
                None,
                &[],
            )?,
        )
        .finalize();
        self.builder.template.add_definition(
            container,
            &self.name,
            self.container_id,
            self.kind,
            self.guid,
            self.always_faces_camera,
            self.shadows_face_sun,
        )?;
        self.closed = true;
        self.builder.open_definitions.remove(&self.name);
        if let Some(placement) = self.placement.clone() {
            let matrix = matrix13(
                placement.translation,
                placement.matrix3x3,
                placement.rotation,
            )?;
            let name = if placement.name.is_empty() {
                self.name.clone()
            } else {
                placement.name.clone()
            };
            self.builder.root.add_instance(
                &mut self.builder.template,
                self.container_id,
                &matrix,
                bounds,
                &name,
                placement.material,
                placement.layer,
                placement.hidden,
                &placement.attributes,
                true,
            )?;
        }
        Ok(DefinitionHandle {
            id: self.container_id,
            name: self.name,
            bounds,
        })
    }
}

/// A group being built inside a component definition.
pub struct NestedGroupBuilder<'p, 'a> {
    parent: &'p mut ComponentDefinitionBuilder<'a>,
    name: String,
    editor: EntityEditor,
    container_id: u32,
    closed: bool,
    placement: Placement,
}

impl<'p, 'a> NestedGroupBuilder<'p, 'a> {
    /// Add one planar face inside this group.
    pub fn add_face(
        &mut self,
        points: &[[f64; 3]],
        options: &FaceOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        add_face_to(
            &mut self.parent.builder.template,
            &mut self.editor,
            points,
            options.material,
            options.layer,
            options.back_material,
            options.hidden,
            options.soft_edges,
            options.smooth_edges,
            options.hidden_edges,
            options.front_uv.as_deref(),
            options.back_uv.as_deref(),
            &attributes,
            options.auto_triangulate,
            &options.holes,
        )
    }

    /// Add only a circle's curve and edges inside this group.
    pub fn add_circle_curve(
        &mut self,
        center: [f64; 3],
        normal: [f64; 3],
        radius: f64,
        options: &VffCurveOptions,
    ) -> Result<CurveHandle, SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        write_circle_curve(
            &mut self.parent.builder.template,
            &mut self.editor,
            center,
            normal,
            radius,
            options.num_segments,
            edge_flags(
                options.hidden_edges,
                options.soft_edges,
                options.smooth_edges,
            ),
        )
    }

    /// Add a text entity inside this group.
    pub fn add_text(
        &mut self,
        text: &str,
        point: [f64; 3],
        leader: [f64; 3],
        options: &TextOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        self.parent.builder.validate_layer(options.layer)?;
        let (point, leader, screen, leader_type, arrow_type, display) = prepare_text(
            text,
            point,
            leader,
            options.leader_type,
            options.arrow_type,
            options.screen_position,
            options.display_leader,
        )?;
        self.editor.add_text(
            &mut self.parent.builder.template,
            text,
            point,
            leader,
            leader_type,
            arrow_type,
            if options.screen_position.is_some() {
                screen
            } else {
                None
            },
            display,
            options.layer,
            options.hidden,
        )?;
        Ok(())
    }

    /// Add a free linear dimension inside this group.
    pub fn add_dimension(
        &mut self,
        p1: [f64; 3],
        p2: [f64; 3],
        options: &VffDimensionOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        self.parent
            .builder
            .validate_layer(options.dimension.layer)?;
        let text = validate_dimension_text(&options.dimension.text)?;
        let (p1, p2, normal, xaxis, scalar, axis) =
            prepare_dimension(p1, p2, options.offset, options.offset_vector)?;
        self.editor.add_dimension(
            &mut self.parent.builder.template,
            p1,
            p2,
            normal,
            xaxis,
            scalar,
            axis,
            options.dimension.layer,
            options.dimension.hidden,
            &text,
        )?;
        Ok(())
    }

    /// Add a construction line inside this group.
    pub fn add_construction_line(
        &mut self,
        point: [f64; 3],
        point2: Option<[f64; 3]>,
        direction: Option<[f64; 3]>,
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        self.parent.builder.validate_layer(options.layer)?;
        let (p, dir, start, end) = resolve_construction_line_params(point, point2, direction)?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.editor.add_guide_line(
            &mut self.parent.builder.template,
            p,
            dir,
            start,
            end,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a construction point inside this group.
    pub fn add_construction_point(
        &mut self,
        position: [f64; 3],
        options: &crate::create::GuideOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        self.parent.builder.validate_layer(options.layer)?;
        let point = finite_point3(position, "add_construction_point")?;
        let attributes = resolve_attributes(
            &options.attributes,
            &options.attribute_dict_name,
            &options.attribute_dicts,
            &options.ordered_attribute_dicts,
        )?;
        self.editor.add_guide_point(
            &mut self.parent.builder.template,
            point,
            options.layer,
            options.hidden,
            &attributes,
        )?;
        Ok(())
    }

    /// Add a section plane inside this group.
    pub fn add_section_plane(
        &mut self,
        point: [f64; 3],
        normal: [f64; 3],
        options: &VffSectionPlaneOptions,
    ) -> Result<(), SkpWriteError> {
        if self.closed {
            return Err(SkpWriteError::new("this definition is already closed"));
        }
        self.parent.builder.validate_layer(options.section.layer)?;
        let point = finite_point3(point, "add_section_plane")?;
        let normal = finite_point3(normal, "add_section_plane")?;
        if normal == [0.0, 0.0, 0.0] {
            return Err(SkpWriteError::new(
                "add_section_plane: normal must be nonzero",
            ));
        }
        validate_section_names(&options.name, &options.symbol)?;
        self.editor.add_section_plane(
            &mut self.parent.builder.template,
            point,
            normal,
            &options.name,
            &options.symbol,
            false,
            options.section.layer,
            options.section.hidden,
            options.section.locked,
        )?;
        Ok(())
    }

    /// Close this group and place it in the parent definition.
    pub fn close(mut self) -> Result<DefinitionHandle, SkpWriteError> {
        if self.closed {
            return Ok(DefinitionHandle {
                id: self.container_id,
                name: self.name,
                bounds: self.editor.bounds,
            });
        }
        let bounds = self.editor.bounds;
        let container = std::mem::replace(
            &mut self.editor,
            EntityEditor::new(
                &self.parent.builder.template,
                Some(Record::container(0x1388, Vec::new())),
                None,
                &[],
            )?,
        )
        .finalize();
        self.parent.builder.template.add_definition(
            container,
            &self.name,
            self.container_id,
            1,
            None,
            false,
            false,
        )?;
        let matrix = matrix13(
            self.placement.translation,
            self.placement.matrix3x3,
            self.placement.rotation,
        )?;
        self.parent.editor.add_instance(
            &mut self.parent.builder.template,
            self.container_id,
            &matrix,
            bounds,
            &self.name,
            self.placement.material,
            self.placement.layer,
            self.placement.hidden,
            &self.placement.attributes,
            true,
        )?;
        self.closed = true;
        self.parent.builder.open_definitions.remove(&self.name);
        Ok(DefinitionHandle {
            id: self.container_id,
            name: self.name,
            bounds,
        })
    }
}

/// Alias matching the Python/TypeScript/.NET name.
pub type VffComponentDefinitionBuilder<'a> = ComponentDefinitionBuilder<'a>;
