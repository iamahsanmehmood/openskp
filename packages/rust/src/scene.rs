//! The baked, world-space scene (`scene.hpp`). Types only; the builder lives
//! in `scene_build.rs`.

use std::collections::BTreeMap;

use crate::model::{ByteBuffer, Page, StringDictionaries};

/// One node of the baked instance tree.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct InstanceNode {
    pub name: String,
    /// True when `name` is a fallback this project generated rather than a
    /// real name from the file (Python port extension; see
    /// `InstancedNode::name_is_generated`).
    pub name_is_generated: bool,
    pub definition_name: String,
    pub layer: String,
    pub position_mm: [f64; 3],
    pub properties: BTreeMap<String, String>,
    pub children: Vec<InstanceNode>,
    /// Every attribute dictionary other than SketchUp's own
    /// `dynamic_attributes` (already on `properties`) and `SU_InstanceSet`
    /// (always-present Owner/Status boilerplate). Values are stringified.
    pub attribute_dictionaries: StringDictionaries,
    /// The attribute dictionaries of the DEFINITION this instance places,
    /// every one by name (`dynamic_attributes` included), values stringified
    /// like `properties`. SketchUp's Dynamic Components keep a component's
    /// attributes, formulas and options on the definition and only the
    /// current values on each instance, so a reader needs both. The same for
    /// every placement of one definition.
    pub definition_attribute_dictionaries: StringDictionaries,
    /// The full-path string this node's meshes carry as `MeshMetadata::path`
    /// (Python port extension), or `""`.
    pub path: String,
}

/// Metadata for one baked mesh, keyed like its primitive's `geom_name`.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct MeshMetadata {
    pub name: String,
    pub definition_name: String,
    pub layer: String,
    pub position_mm: [f64; 3],
    pub properties: BTreeMap<String, String>,
    pub path: String,
    /// Same as [`InstanceNode::attribute_dictionaries`], backfilled from the
    /// instance that placed this mesh's definition.
    pub attribute_dictionaries: StringDictionaries,
    /// Per-mesh origin in world-space metres (Y-up, float64) that the
    /// corresponding [`GlbPrimitive::positions`] are stored relative to;
    /// `[0.0; 3]` for meshes within [`MESH_ORIGIN_THRESHOLD_M`] of the origin.
    pub origin: [f64; 3],
}

/// One triangulated, world-space mesh (metres, glTF Y-up).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct GlbPrimitive {
    /// Flat `[x, y, z, ...]` vertex positions in metres, Y-up, relative to
    /// `origin`. Add `origin` (or call [`world_positions`]) for world space.
    pub positions: Vec<f32>,
    pub normals: Vec<f32>,
    /// Flat `[u, v, ...]` texture coordinates matching positions 1:1.
    pub uvs: Vec<f32>,
    pub indices: Vec<u32>,
    /// Triangle offsets for separately emitted back sides. A primitive can mix
    /// front and back triangles when they share a material; their front
    /// counterparts are still present.
    pub back_triangles: Vec<u32>,
    pub material_index: usize,
    pub geom_name: String,
    /// True when this primitive is the back copy of a face with no paint on
    /// either side, split out so the two sides can take different style colours.
    pub unpainted_back: bool,
    /// Per-mesh origin in world-space metres (Y-up, float64) that `positions`
    /// are stored relative to; `[0.0; 3]` for meshes near the origin.
    pub origin: [f64; 3],
}

/// Distance (metres along any axis) past which a mesh's float32 positions are
/// stored relative to a float64 per-mesh origin so far-from-origin coordinates
/// keep millimetre precision.
pub const MESH_ORIGIN_THRESHOLD_M: f64 = 100.0;

pub(crate) fn is_non_zero_origin(origin: [f64; 3]) -> bool {
    origin[0] != 0.0 || origin[1] != 0.0 || origin[2] != 0.0
}

pub(crate) fn compute_mesh_origin_from_bounds(min: [f64; 3], max: [f64; 3]) -> [f64; 3] {
    if !min[0].is_finite() {
        return [0.0; 3];
    }
    let cx = (min[0] + max[0]) * 0.5;
    let cy = (min[1] + max[1]) * 0.5;
    let cz = (min[2] + max[2]) * 0.5;
    let m = cx.abs().max(cy.abs().max(cz.abs()));
    if m <= MESH_ORIGIN_THRESHOLD_M {
        return [0.0; 3];
    }
    let round_norm = |v: f64| {
        let r = v.round_ties_even();
        if r == 0.0 {
            0.0
        } else {
            r
        }
    };
    [round_norm(cx), round_norm(cy), round_norm(cz)]
}

/// Returns `prim`'s vertex positions in float64 world metres (Y-up), adding
/// `prim.origin` back to `prim.positions`.
pub fn world_positions(prim: &GlbPrimitive) -> Vec<f64> {
    let [ox, oy, oz] = prim.origin;
    if ox == 0.0 && oy == 0.0 && oz == 0.0 {
        return prim.positions.iter().map(|&v| f64::from(v)).collect();
    }
    let mut out = Vec::with_capacity(prim.positions.len());
    for chunk in prim.positions.as_chunks::<3>().0 {
        out.push(f64::from(chunk[0]) + ox);
        out.push(f64::from(chunk[1]) + oy);
        out.push(f64::from(chunk[2]) + oz);
    }
    out
}

/// glTF `pbrMetallicRoughness`.
#[derive(Debug, Clone, PartialEq)]
pub struct PbrMetallicRoughness {
    /// The SketchUp colour divided by 255: sRGB, 0 to 1, not glTF's linear
    /// values, although the field has glTF's name. Convert red, green and
    /// blue to linear before handing them to a renderer that expects linear
    /// colours; alpha stays as it is. The GLB exporters do that conversion
    /// themselves, so the files they write hold linear colours.
    pub base_color_factor: [f64; 4],
    pub metallic_factor: f64,
    pub roughness_factor: f64,
    /// Index into `Scene::textures`, or `None` for an untextured material.
    /// `base_color_factor` stays the resolved color even with a texture set:
    /// glTF multiplies the two, and colorized materials rely on that tint.
    pub base_color_texture: Option<usize>,
}

impl Default for PbrMetallicRoughness {
    fn default() -> Self {
        Self {
            base_color_factor: [1.0, 1.0, 1.0, 1.0],
            metallic_factor: 0.0,
            roughness_factor: 0.8,
            base_color_texture: None,
        }
    }
}

/// One glTF material.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct GltfMaterial {
    pub name: String,
    pub texture_path: String,
    pub pbr_metallic_roughness: PbrMetallicRoughness,
    pub double_sided: bool,
    pub colorized: bool,
    pub colorize_type: i32,
    pub texture_avg_color: Option<[u8; 3]>,
}

/// One texture image referenced by the scene's glTF materials.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct SceneTexture {
    /// The image file's raw bytes, exactly as stored in the .skp.
    pub data: ByteBuffer,
    /// Sniffed from the bytes, not from `filename`.
    pub mime_type: String,
    pub filename: String,
}

/// An analytic arc recovered for a loose-edge run (Python port extension):
/// points in the run's own frame plus 0-based `(start, mid, end)` index
/// triples into them, ready to become IFC4 `IfcArcIndex` entries.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct CurveArc {
    pub points: Vec<[f64; 3]>,
    pub segments: Vec<[usize; 3]>,
}

/// Metadata for one run of *loose* edges - edges no face uses (Python port
/// extension; the C++ port does not emit these). Points are world-space
/// metres in glTF's Y-up frame, like `GlbPrimitive::positions`.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct CurveSetMetadata {
    pub name: String,
    pub definition_name: String,
    pub layer: String,
    pub path: String,
    /// `name` was synthesised rather than read from the file.
    pub name_is_generated: bool,
    pub points_m: Vec<[f64; 3]>,
    /// The run returns to its own first point.
    pub closed: bool,
    /// Set only when the run provably is one whole circular arc.
    pub arc: Option<CurveArc>,
    pub attribute_dictionaries: StringDictionaries,
}

/// The result of `build_scene()`: the placed instances baked into a flat,
/// world-space scene.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Scene {
    pub scene_hierarchy: InstanceNode,
    pub mesh_index: BTreeMap<String, MeshMetadata>,
    pub glb_primitives: Vec<GlbPrimitive>,
    pub gltf_materials: Vec<GltfMaterial>,
    /// Distinct texture images the placed materials use, deduplicated by
    /// source bytes.
    pub textures: Vec<SceneTexture>,
    /// Each layer's own hidden/visible state, by layer name.
    pub layer_hidden: BTreeMap<String, bool>,
    /// Loose-edge runs, one per chained polyline (Python port extension; the
    /// meshes above are unaffected by them). Empty for a model whose geometry
    /// is all faces.
    pub curve_sets: Vec<CurveSetMetadata>,
    /// Number of top-level entities dropped when a classic (pre-2021) root
    /// entity walk stopped early (`0` for complete classic files and VFF files).
    pub unread_root_entities: usize,
    /// Saved scenes (SketchUp's "Scenes" tabs), identical to [`crate::SkpModel::pages`].
    /// Camera `eye`/`target`/`up` and `ortho_height` stay in SketchUp's native
    /// Z-up frame and inches (unlike `glb_primitives`, which are Y-up metres).
    pub pages: Vec<Page>,
}

impl Scene {
    /// Primitives without the back copies of unpainted faces.
    pub fn surface_primitives(&self) -> Vec<&GlbPrimitive> {
        self.glb_primitives
            .iter()
            .filter(|p| !p.unpainted_back)
            .collect()
    }
}
