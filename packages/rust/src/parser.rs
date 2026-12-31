//! Public entry points (`parser.hpp` / `parser.cpp`).
//!
//! What: exposes whole-model parsing, scene baking, instanced baking and the
//! streaming definition-visitor API.
//!
//! Why: callers can choose between a convenient DOM (`parse_skp`) and bounded
//! memory streaming (`parse_skp_streaming`) while sharing one parse pipeline.

use std::io;
use std::path::{Path, PathBuf};

use crate::errors::SkpParseError;
use crate::instanced_scene::InstancedScene;
use crate::instanced_scene_build::build_instanced_scene_raw;
use crate::internal::{build_model, full_parse};
use crate::model::{
    ByteBuffer, Color3, Definition, Dimension, EntityId, Layer, Material, OrderedAttributeDictList,
    Page, ParsedAttrDictionaries, ShadowInfo, SkpModel, Style, ViewCamera,
};
use crate::observability::ParseOptions;
use crate::scene::Scene;
use crate::scene_build::build_scene_raw;

/// Parses an SKP buffer into its definitions, geometry, materials, layers,
/// and styles. Callbacks in `options` run synchronously on this thread.
pub fn parse_skp(buffer: &[u8], options: &ParseOptions) -> Result<SkpModel, SkpParseError> {
    Ok(build_model(full_parse(buffer, options)?, options))
}

/// The non-definition metadata delivered to [`SkpVisitor::on_header`] once
/// before any definition or root geometry is visited.
///
/// It holds the same model-level fields as [`SkpModel`] except
/// `definitions` and the root [`Definition`], which are streamed separately.
///
/// Why: hosts need layers, materials, styles, pages and camera before geometry
/// arrives, without retaining the full `SkpModel` definition map in memory.
#[derive(Debug, Clone, PartialEq)]
pub struct ModelHeader {
    /// The model's name (Model Info > File), or `""`.
    pub name: String,
    /// The model's description (Model Info > File), or `""`.
    pub description: String,
    /// SketchUp version string (e.g. "{25.0.575}").
    pub version: String,
    /// Unit-system string from meta/meta.dat (VFF only).
    pub units: Option<String>,
    /// Layers in file order.
    pub layers: Vec<Layer>,
    /// Saved scenes.
    pub pages: Vec<Page>,
    /// The view the model was saved with (VFF `FA01` > `34BC`; in a classic
    /// pre-2021 file, the document prefix's `CCamera`).
    pub camera: Option<ViewCamera>,
    /// The model's shadow and sun settings ([`SkpModel::shadow_info`]).
    pub shadow_info: Option<ShadowInfo>,
    /// How many top-level entities of a classic (pre-2021) file the reader
    /// couldn't read; always 0 for VFF files.
    pub unread_root_entities: usize,
    /// All VFF linear dimensions with world-space endpoints.
    pub dimensions: Vec<Dimension>,
    /// In the order the file stores them.
    pub materials: Vec<Material>,
    /// The model's styles.
    pub styles: Vec<Style>,
    /// The colour SketchUp shows on the front side of an unpainted face,
    /// `[r, g, b]` 0-255; `None` when the file does not give it (SketchUp 3).
    pub face_front_color: Option<Color3>,
    /// The same for the back side of a face.
    pub face_back_color: Option<Color3>,
    /// Whether SketchUp's "Color by Tag" (`DisplayColorByLayer`) style setting
    /// is enabled in the model's active rendering options.
    pub color_by_tag: bool,
    /// Dictionaries attached to the model itself (VFF and classic), values typed.
    pub attribute_dictionaries: ParsedAttrDictionaries,
    /// Ordered typed attribute dictionaries on the model preserving all 13 classic value types.
    pub typed_attribute_dictionaries: OrderedAttributeDictList,
}

impl ModelHeader {
    pub(crate) fn from_model(model: &SkpModel) -> Self {
        Self {
            name: model.name.clone(),
            description: model.description.clone(),
            version: model.version.clone(),
            units: model.units.clone(),
            layers: model.layers.clone(),
            pages: model.pages.clone(),
            camera: model.camera,
            shadow_info: model.shadow_info.clone(),
            unread_root_entities: model.unread_root_entities,
            dimensions: model.dimensions.clone(),
            materials: model.materials.clone(),
            styles: model.styles.clone(),
            face_front_color: model.face_front_color,
            face_back_color: model.face_back_color,
            color_by_tag: model.color_by_tag,
            attribute_dictionaries: model.attribute_dictionaries.clone(),
            typed_attribute_dictionaries: model.typed_attribute_dictionaries.clone(),
        }
    }
}

/// Callback sink for [`parse_skp_streaming`]. Each definition is handed to
/// [`SkpVisitor::on_definition`] as soon as it has been parsed and is dropped
/// before the next record is read, so peak memory tracks the largest single
/// definition rather than every definition in the file.
///
/// Why: a host such as a wasm scene importer can translate one definition into
/// its own IR and release it immediately instead of holding every definition
/// in an [`SkpModel`] at once.
///
/// Returning `Err` from any callback stops the parse immediately and
/// [`parse_skp_streaming`] returns that error; no further callbacks run.
pub trait SkpVisitor {
    /// Receives model metadata once before definitions are streamed.
    fn on_header(&mut self, header: ModelHeader) -> Result<(), SkpParseError>;
    /// Receives one definition; the value is dropped after this call returns.
    /// The relative order of calls is unspecified (streaming files follow
    /// file record order, buffered files ascending entity id).
    fn on_definition(&mut self, id: EntityId, definition: Definition) -> Result<(), SkpParseError>;
    /// Receives the root definition after all component definitions.
    fn on_root(&mut self, root: Definition) -> Result<(), SkpParseError>;
}

/// Parses an SKP buffer and streams each component definition and the root
/// definition through `visitor` instead of accumulating them in an [`SkpModel`].
///
/// VFF files without dimension/text annotations take the zero-copy `7C15`
/// span path: one definition is materialised at a time and dropped right
/// after its callback.
///
/// Files that still use the buffered path (a full [`SkpModel`] is built in
/// memory and then delivered to `visitor` in the same order, with identical
/// callback values):
///
/// - Classic MFC files (SketchUp 3–2020, pre-2021 `.skp`).
/// - 2021+ VFF files containing a `5BCC` dimension or a `55F0` text
///   annotation record, whose assignment needs the full definitions graph
///   and global vertex index.
///
/// Why: peak memory scales with the largest single definition (plus the
/// model.dat buffer) instead of the sum of every definition in the file.
///
/// Callbacks run synchronously on the calling thread: [`SkpVisitor::on_header`]
/// once, then [`SkpVisitor::on_definition`] for each component definition,
/// then [`SkpVisitor::on_root`] once. Returning `Err` from a callback aborts
/// the parse and returns that error unchanged.
pub fn parse_skp_streaming<V: SkpVisitor + ?Sized>(
    buffer: &[u8],
    options: &ParseOptions,
    visitor: &mut V,
) -> Result<(), SkpParseError> {
    crate::internal::stream_parse(buffer, options, visitor)
}

/// Parses an SKP buffer and bakes it into world-space, GLB-ready scene data.
pub fn build_scene(buffer: &[u8], options: &ParseOptions) -> Result<Scene, SkpParseError> {
    build_scene_raw(full_parse(buffer, options)?, options)
}

/// Parses an SKP buffer and builds the placed scene graph with SketchUp's
/// component/group instancing PRESERVED instead of baked into world-space
/// vertex data: output grows with unique geometry + instance transforms
/// rather than definition geometry x placement count.
pub fn build_instanced_scene(
    buffer: &[u8],
    options: &ParseOptions,
) -> Result<InstancedScene, SkpParseError> {
    build_instanced_scene_raw(full_parse(buffer, options)?, options)
}

/// In-memory handle for repeatedly parsing or baking one SKP source. Each call
/// starts from the original bytes and performs an independent parse.
#[derive(Debug, Clone)]
pub struct SkpFile {
    data: ByteBuffer,
    path: Option<PathBuf>,
}

impl PartialEq for SkpFile {
    fn eq(&self, other: &Self) -> bool {
        self.data == other.data
    }
}

impl Eq for SkpFile {}

impl SkpFile {
    /// Reads an SKP file into memory, checking the (case-insensitive) `.skp`
    /// extension; format validation is deferred to `parse()`.
    ///
    /// Errors: `NotFound` when the path does not exist, `InvalidInput` for
    /// another extension, and the underlying error when reading fails.
    pub fn open(path: impl AsRef<Path>) -> io::Result<SkpFile> {
        let orig = path.as_ref().to_path_buf();
        let full = std::path::absolute(&orig)?;
        if !full.exists() {
            return Err(io::Error::new(
                io::ErrorKind::NotFound,
                format!("File not found: {}", full.display()),
            ));
        }
        let ext = full
            .extension()
            .map(|e| format!(".{}", e.to_string_lossy().to_lowercase()))
            .unwrap_or_default();
        if ext != ".skp" {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                format!("Expected a .skp file, got: {ext}"),
            ));
        }
        let data = std::fs::read(&full).map_err(|e| {
            io::Error::new(e.kind(), format!("Cannot open: {}: {e}", full.display()))
        })?;
        Ok(SkpFile {
            data,
            path: Some(orig),
        })
    }

    /// A handle owning bytes already in memory.
    pub fn from_buffer(buffer: ByteBuffer) -> SkpFile {
        SkpFile {
            data: buffer,
            path: None,
        }
    }

    /// Source file path when opened via [`SkpFile::open`], or `None` for [`SkpFile::from_buffer`].
    pub fn path(&self) -> Option<&Path> {
        self.path.as_deref()
    }

    /// The source bytes.
    pub fn data(&self) -> &[u8] {
        &self.data
    }

    /// Parses the stored source into a new model.
    pub fn parse(&self, options: &ParseOptions) -> Result<SkpModel, SkpParseError> {
        parse_skp(&self.data, options)
    }

    /// Parses the stored source and bakes a new world-space scene.
    pub fn build_scene(&self, options: &ParseOptions) -> Result<Scene, SkpParseError> {
        build_scene(&self.data, options)
    }

    /// Parses the stored source and builds a new instanced scene.
    pub fn build_instanced_scene(
        &self,
        options: &ParseOptions,
    ) -> Result<InstancedScene, SkpParseError> {
        build_instanced_scene(&self.data, options)
    }
}
