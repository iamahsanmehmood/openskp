//! The instanced scene graph (`instanced_scene.hpp`). Types only; the builder
//! lives in `instanced_scene_build.rs`.

use std::collections::BTreeMap;

use crate::model::{EntityId, Page, StringDictionaries};
use crate::scene::{CurveArc, GltfMaterial, SceneTexture};

/// One reusable, DEFINITION-LOCAL triangulated mesh: the instanced
/// counterpart of `GlbPrimitive`, minus the world transform (metres, glTF
/// Y-up). Normal transformation is deferred to the consumer's node transform.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LocalPrimitive {
    /// Flat `[x, y, z, ...]` positions in definition-local metres, Y-up,
    /// relative to the owning [`InstancedMeshResource::origin`] (already folded
    /// into placing nodes' matrices).
    pub positions: Vec<f32>,
    pub normals: Vec<f32>,
    pub uvs: Vec<f32>,
    pub indices: Vec<u32>,
    /// Triangle offsets for separately emitted back sides. A primitive can mix
    /// front and back triangles when they share a material; their front
    /// counterparts are still present.
    pub back_triangles: Vec<u32>,
    pub material_index: usize,
    /// True when this primitive is the back copy of a face with no paint on
    /// either side, split out so the two sides can take different style colours.
    pub unpainted_back: bool,
}

/// A definition's geometry resolved for one rendering context. One definition
/// can yield more than one resource (e.g. painted two colors) - see
/// `variant_key`.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct InstancedMeshResource {
    pub id: String,
    /// `None` for the root definition (loose, non-component geometry).
    pub definition_id: Option<EntityId>,
    pub definition_name: String,
    pub variant_key: String,
    pub primitives: Vec<LocalPrimitive>,
    /// Per-mesh origin in definition-local metres (Y-up, float64) that this
    /// resource's stored float32 positions are relative to. Zero near the origin.
    pub origin: [f64; 3],
}

/// One loose-edge run in definition-local space (Python port extension).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct LocalCurve {
    pub points_m: Vec<[f64; 3]>,
    pub closed: bool,
    /// This run's own resolved layer.
    pub layer: String,
    pub arc: Option<CurveArc>,
}

/// A definition's loose edges, ready to be referenced by any number of
/// nodes - the loose-edge counterpart of [`InstancedMeshResource`] (Python
/// port extension).
#[derive(Debug, Clone, PartialEq, Default)]
pub struct InstancedCurveResource {
    pub id: String,
    pub definition_id: Option<EntityId>,
    pub definition_name: String,
    pub curves: Vec<LocalCurve>,
    /// Metres, Y-up: the offset the points (and arc points) are relative to.
    /// Always [`InstancedMeshResource::origin`] of the same definition's mesh
    /// resource, because both are placed by one node matrix, which includes it.
    pub origin: [f64; 3],
}

/// The glTF identity matrix.
pub const IDENTITY_GLTF: [f64; 16] = [
    1.0, 0.0, 0.0, 0.0, //
    0.0, 1.0, 0.0, 0.0, //
    0.0, 0.0, 1.0, 0.0, //
    0.0, 0.0, 0.0, 1.0,
];

/// One placed node in the instanced scene graph.
#[derive(Debug, Clone, PartialEq)]
pub struct InstancedNode {
    pub name: String,
    /// True when `name` is a generated fallback rather than a real name.
    pub name_is_generated: bool,
    pub definition_name: String,
    pub layer: String,
    /// This instance's own persistent GUID (VFF), or `""`.
    pub guid: String,
    /// Transform RELATIVE TO THE PARENT, column-major glTF (metres, Y-up).
    pub matrix: [f64; 16],
    pub position_mm: [f64; 3],
    pub properties: BTreeMap<String, String>,
    /// Every attribute dictionary other than `dynamic_attributes` and
    /// `SU_InstanceSet`, stringified.
    pub attribute_dictionaries: StringDictionaries,
    /// Every attribute dictionary of the definition this node places,
    /// stringified: a dynamic component's formulas and options live there, not
    /// on the placement.
    pub definition_attribute_dictionaries: StringDictionaries,
    /// Whether this placement itself is hidden (SketchUp's "Hide" on the
    /// instance, not a tag/layer toggle), the same flag the baked path's
    /// `Instance::hidden` reports. `Some(false)` for the root. `None` on a
    /// scene read back from Fragments, whose format carries no per-instance
    /// visibility. The baked scene builders leave hidden instances out, so
    /// this is where a consumer finds them.
    pub hidden: Option<bool>,
    pub mesh_resource_id: Option<String>,
    /// Python port extension: the loose-edge resource this node places.
    pub curve_resource_id: Option<String>,
    /// Per-mesh origin (metres, Y-up, float64) that the referenced resource's
    /// stored positions are relative to. Already folded into `matrix` and
    /// undone on direct `children`.
    pub mesh_origin: [f64; 3],
    pub children: Vec<InstancedNode>,
}

impl Default for InstancedNode {
    fn default() -> Self {
        Self {
            name: String::new(),
            name_is_generated: false,
            definition_name: String::new(),
            layer: String::new(),
            guid: String::new(),
            matrix: IDENTITY_GLTF,
            position_mm: [0.0; 3],
            properties: BTreeMap::new(),
            attribute_dictionaries: BTreeMap::new(),
            definition_attribute_dictionaries: BTreeMap::new(),
            hidden: None,
            mesh_resource_id: None,
            curve_resource_id: None,
            mesh_origin: [0.0; 3],
            children: Vec::new(),
        }
    }
}

/// Axis-aligned bounds of the scene as PLACED, metres and Y-up.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
pub struct SceneBounds {
    pub min: [f64; 3],
    pub max: [f64; 3],
    pub size: [f64; 3],
    pub center: [f64; 3],
}

/// The result of `build_instanced_scene()`: the placed scene graph with
/// SketchUp's instancing PRESERVED.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct InstancedScene {
    pub bounds: Option<SceneBounds>,
    pub scene_hierarchy: InstancedNode,
    pub mesh_resources: Vec<InstancedMeshResource>,
    pub gltf_materials: Vec<GltfMaterial>,
    pub textures: Vec<SceneTexture>,
    /// The file's own per-layer visibility, by layer name.
    pub layer_hidden: BTreeMap<String, bool>,
    /// Loose-edge resources, one per (definition, effective layer) (Python
    /// port extension). Empty for a model whose geometry is all faces.
    pub curve_resources: Vec<InstancedCurveResource>,
    /// Number of top-level entities dropped when a classic (pre-2021) root
    /// entity walk stopped early (`0` for complete classic files, VFF files,
    /// and scenes read back from `.frag`).
    pub unread_root_entities: usize,
    /// Saved scenes (SketchUp's "Scenes" tabs), identical to [`crate::SkpModel::pages`].
    /// Camera `eye`/`target`/`up` and `ortho_height` stay in SketchUp's native
    /// Z-up frame and inches (unlike `mesh_resources` and node matrices, which
    /// are Y-up metres). Empty on scenes read back from `.frag`.
    pub pages: Vec<Page>,
}
