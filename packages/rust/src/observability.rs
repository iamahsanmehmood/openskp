//! Parse progress and log callbacks (`observability.hpp`).

use std::fmt;
use std::sync::Arc;

use crate::glb_textures::ImageCodec;

/// Severity of a log message emitted through [`ParseOptions::log`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum LogLevel {
    Debug,
    Information,
    Warning,
}

/// The stage of the parse pipeline a progress report or error refers to.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ParseStage {
    Header,
    ZipExtract,
    TlvWalk,
    LegacyWalk,
    LegacyDefs,
    BuildScene,
}

impl ParseStage {
    /// The stage's snake_case name, as it appears in error messages.
    pub const fn name(self) -> &'static str {
        stage_name(self)
    }
}

/// The stage's snake_case name (`"header"`, `"zip_extract"`, ...).
pub const fn stage_name(s: ParseStage) -> &'static str {
    match s {
        ParseStage::Header => "header",
        ParseStage::ZipExtract => "zip_extract",
        ParseStage::TlvWalk => "tlv_walk",
        ParseStage::LegacyWalk => "legacy_walk",
        ParseStage::LegacyDefs => "legacy_defs",
        ParseStage::BuildScene => "build_scene",
    }
}

impl fmt::Display for ParseStage {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(stage_name(*self))
    }
}

/// One progress report: `current` of `total` units done in `stage`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ParseProgress {
    pub stage: ParseStage,
    pub current: u64,
    pub total: u64,
}

/// Progress callback type.
pub type ProgressFn = dyn Fn(&ParseProgress) + Send + Sync;
/// Log callback type.
pub type LogFn = dyn Fn(LogLevel, &str) + Send + Sync;

/// Optional progress and logging callbacks, plus scene-building options.
/// Callbacks are invoked synchronously on the calling thread.
#[derive(Clone)]
pub struct ParseOptions {
    pub progress: Option<Arc<ProgressFn>>,
    pub log: Option<Arc<LogFn>>,
    /// `"style"` (default) gives unpainted faces the model's front and back
    /// face colours; `"tag"` gives them their tag's colour.
    pub unpainted_faces: String,
    /// Keeps a texture that is not PNG or JPEG in `Scene::textures` and
    /// `InstancedScene::textures` in its own format (`image/tiff`, `image/gif`,
    /// `image/bmp`, `image/x-tga`, `image/webp`, `image/vnd.adobe.photoshop`,
    /// `image/vnd.ms-dds`, `image/jp2`) instead of leaving it out with a
    /// warning. Off by default because glTF carries only PNG and JPEG.
    pub original_textures: bool,
    /// Bake loose edges (edges no face uses) into `Scene::curve_sets` and
    /// `InstancedScene::curve_resources`. Defaults to `true`.
    pub include_curve_sets: bool,
    /// Also emit faces, loose edges, and (in `build_scene`) group/component
    /// placements carrying SketchUp's own "Hide" flag. Off by default:
    /// SketchUp does not draw them. In `build_instanced_scene`, hidden
    /// placements always remain in `InstancedScene::scene_hierarchy` with
    /// `InstancedNode::hidden` set to `Some(true)`, while hidden faces inside
    /// mesh resources and hidden loose edges inside curve resources are
    /// omitted unless `include_hidden` is `true`. Tag (layer) visibility is
    /// separate and unchanged (`Scene::layer_hidden`).
    pub include_hidden: bool,
    /// Emit each face once, double-sided, with its front side's paint and
    /// texture placement, instead of a separate back copy wherever the sides
    /// differ. The overlapping copies render black in path tracers such as
    /// Blender Cycles. What is painted only on the back is lost. Off by
    /// default.
    pub single_surface: bool,
    /// Optional synchronous codec used to decode and re-encode colorized JPEG
    /// textures during scene building (colorized PNG textures are baked
    /// natively in-tree without external crates).
    pub image_codec: Option<Arc<dyn ImageCodec>>,
}

impl Default for ParseOptions {
    fn default() -> Self {
        Self {
            progress: None,
            log: None,
            unpainted_faces: "style".to_owned(),
            original_textures: false,
            include_curve_sets: true,
            include_hidden: false,
            single_surface: false,
            image_codec: None,
        }
    }
}

impl ParseOptions {
    /// Options with no callbacks.
    pub fn new() -> Self {
        Self::default()
    }

    /// Sets the progress callback.
    pub fn with_progress(mut self, f: impl Fn(&ParseProgress) + Send + Sync + 'static) -> Self {
        self.progress = Some(Arc::new(f));
        self
    }

    /// Sets the log callback.
    pub fn with_log(mut self, f: impl Fn(LogLevel, &str) + Send + Sync + 'static) -> Self {
        self.log = Some(Arc::new(f));
        self
    }

    /// Sets how unpainted faces are coloured (`"style"` or `"tag"`).
    pub fn with_unpainted_faces(mut self, mode: impl Into<String>) -> Self {
        self.unpainted_faces = mode.into();
        self
    }

    /// Sets whether non-PNG/JPEG textures are kept in their own format.
    pub fn with_original_textures(mut self, keep: bool) -> Self {
        self.original_textures = keep;
        self
    }

    /// Sets whether loose edges are baked into `Scene::curve_sets` and
    /// `InstancedScene::curve_resources`.
    pub fn with_include_curve_sets(mut self, include: bool) -> Self {
        self.include_curve_sets = include;
        self
    }

    /// Sets whether hidden faces (and hidden placements in `build_scene`) are
    /// included.
    pub fn with_include_hidden(mut self, include: bool) -> Self {
        self.include_hidden = include;
        self
    }

    /// Sets whether each face is emitted once, double-sided, with its front
    /// side's paint.
    pub fn with_single_surface(mut self, single: bool) -> Self {
        self.single_surface = single;
        self
    }

    /// Sets the synchronous codec used to decode and re-encode colorized JPEG
    /// textures during scene building.
    pub fn with_image_codec<C: ImageCodec + 'static>(mut self, codec: C) -> Self {
        self.image_codec = Some(Arc::new(codec));
        self
    }
}

impl fmt::Debug for ParseOptions {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("ParseOptions")
            .field("progress", &self.progress.is_some())
            .field("log", &self.log.is_some())
            .field("unpainted_faces", &self.unpainted_faces)
            .field("original_textures", &self.original_textures)
            .field("include_curve_sets", &self.include_curve_sets)
            .field("include_hidden", &self.include_hidden)
            .field("image_codec", &self.image_codec.is_some())
            .finish()
    }
}

/// Progress is reported every this many records (and on the last one).
pub const PROGRESS_INTERVAL: u64 = 500;

/// Invokes the log callback, if any (`emit_log`).
pub fn emit_log(o: &ParseOptions, level: LogLevel, message: &str) {
    if let Some(log) = &o.log {
        log(level, message);
    }
}

/// Invokes the progress callback, if any (`emit_progress`).
pub fn emit_progress(o: &ParseOptions, stage: ParseStage, current: u64, total: u64) {
    if let Some(progress) = &o.progress {
        progress(&ParseProgress {
            stage,
            current,
            total,
        });
    }
}
