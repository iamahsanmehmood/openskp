//! Instancing-preserving GLB export (`instanced_glb.hpp` /
//! `instanced_glb.cpp`).

use std::borrow::Cow;
use std::collections::{HashMap, HashSet};
use std::fmt;
use std::path::Path;
use std::sync::Arc;

use crate::glb::{
    check_finite, document, material_json, validate_primitive, write_glb, GlbError, GlbResult,
    GltfBuilder, ImageCodec,
};
use crate::glb_textures::resolve_gltf_textures;
use crate::instanced_scene::{InstancedMeshResource, InstancedNode, InstancedScene, IDENTITY_GLTF};
use crate::json_export::JsonValue;
use crate::observability::{LogFn, LogLevel};
use crate::scene::{GltfMaterial, SceneTexture};

/// Options for [`to_instanced_glb`] / [`export_instanced_glb`].
#[derive(Clone, Default)]
pub struct InstancedGlbOptions {
    /// Embed the scene's texture images (see `GlbOptions::textures`).
    pub textures: bool,
    /// Optional log callback receiving warnings (for example, when a
    /// non-PNG/JPEG texture kept via [`crate::ParseOptions::original_textures`]
    /// is omitted from the GLB).
    pub log: Option<Arc<LogFn>>,
    /// Optional synchronous codec used to decode and re-encode colorized JPEG
    /// textures at quality 95 when [`Self::textures`] is `true` (colorized PNG
    /// textures are baked natively in-tree).
    pub image_codec: Option<Arc<dyn ImageCodec>>,
    /// Include hidden nodes (`InstancedNode::hidden == Some(true)`) and
    /// everything under them. `false` by default, matching `build_scene()` /
    /// `to_glb()`: hidden nodes and any meshes, materials, or textures used
    /// only by them are left out.
    pub include_hidden: bool,
}

impl InstancedGlbOptions {
    /// Default options (`textures: false`, `include_hidden: false`, no log
    /// callback or image codec).
    pub fn new() -> Self {
        Self::default()
    }

    /// Sets whether texture images are embedded in the GLB.
    pub fn with_textures(mut self, embed: bool) -> Self {
        self.textures = embed;
        self
    }

    /// Sets the log callback.
    pub fn with_log(mut self, f: impl Fn(LogLevel, &str) + Send + Sync + 'static) -> Self {
        self.log = Some(Arc::new(f));
        self
    }

    /// Sets the synchronous image codec used to bake colorized JPEG textures.
    pub fn with_image_codec(mut self, codec: impl ImageCodec + 'static) -> Self {
        self.image_codec = Some(Arc::new(codec));
        self
    }

    /// Sets whether hidden nodes and their subtrees are included in the GLB.
    pub fn with_include_hidden(mut self, include: bool) -> Self {
        self.include_hidden = include;
        self
    }
}

impl fmt::Debug for InstancedGlbOptions {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("InstancedGlbOptions")
            .field("textures", &self.textures)
            .field("log", &self.log.is_some())
            .field("image_codec", &self.image_codec.is_some())
            .field("include_hidden", &self.include_hidden)
            .finish()
    }
}

fn validate_scene(scene: &InstancedScene) -> GlbResult<()> {
    if scene.gltf_materials.len() > i32::MAX as usize {
        return Err(GlbError::Length(
            "scene has too many GLB model entries".into(),
        ));
    }
    for (mi, mat) in scene.gltf_materials.iter().enumerate() {
        let pbr = &mat.pbr_metallic_roughness;
        for &v in &pbr.base_color_factor {
            check_finite(v, &format!("material {mi} base_color_factor"))?;
            if !(0.0..=1.0).contains(&v) {
                return Err(GlbError::InvalidArgument(format!(
                    "material {mi} base_color_factor must be between 0 and 1"
                )));
            }
        }
        check_finite(
            pbr.metallic_factor,
            &format!("material {mi} metallic_factor"),
        )?;
        check_finite(
            pbr.roughness_factor,
            &format!("material {mi} roughness_factor"),
        )?;
    }
    for (ri, resource) in scene.mesh_resources.iter().enumerate() {
        for (pi, p) in resource.primitives.iter().enumerate() {
            validate_primitive(
                &format!("resource {ri} primitive {pi} "),
                &p.positions,
                &p.normals,
                &p.uvs,
                &p.indices,
                p.material_index,
                scene.gltf_materials.len(),
            )?;
        }
    }
    Ok(())
}

fn is_identity(m: &[f64; 16]) -> bool {
    m.iter()
        .zip(IDENTITY_GLTF.iter())
        .all(|(a, b)| (a - b).abs() <= 1e-12)
}

fn is_hidden(node: &InstancedNode) -> bool {
    node.hidden == Some(true)
}

fn has_hidden_node(node: &InstancedNode) -> bool {
    is_hidden(node) || node.children.iter().any(has_hidden_node)
}

fn collect_visible_resource_ids<'a>(node: &'a InstancedNode, out: &mut HashSet<&'a str>) {
    if is_hidden(node) {
        return;
    }
    if let Some(id) = node.mesh_resource_id.as_deref() {
        out.insert(id);
    }
    for child in &node.children {
        collect_visible_resource_ids(child, out);
    }
}

/// Appends `node` and its subtree in pre-order; returns `node`'s index.
fn emit_node(
    nodes: &mut Vec<JsonValue>,
    node: &InstancedNode,
    mesh_index_by_id: &HashMap<&str, usize>,
    filter_hidden: bool,
) -> usize {
    let mut gltf_node = JsonValue::object();
    if !node.name.is_empty() {
        gltf_node.set("name", &node.name);
    } else if !node.definition_name.is_empty() {
        gltf_node.set("name", &node.definition_name);
    }
    // glTF treats an omitted matrix as the identity.
    if !is_identity(&node.matrix) {
        gltf_node.set(
            "matrix",
            JsonValue::Array(node.matrix.iter().map(|&v| v.into()).collect()),
        );
    }
    if filter_hidden && is_hidden(node) {
        let idx = nodes.len();
        nodes.push(gltf_node);
        return idx;
    }
    if let Some(&mesh) = node
        .mesh_resource_id
        .as_deref()
        .and_then(|id| mesh_index_by_id.get(id))
    {
        gltf_node.set("mesh", mesh);
    }
    let idx = nodes.len();
    nodes.push(gltf_node);
    let mut children = Vec::new();
    for c in &node.children {
        if filter_hidden && is_hidden(c) {
            continue;
        }
        children.push(JsonValue::from(emit_node(
            nodes,
            c,
            mesh_index_by_id,
            filter_hidden,
        )));
    }
    if !children.is_empty() {
        nodes[idx].set("children", children);
    }
    idx
}

struct FilteredScene<'a> {
    resources: Vec<&'a InstancedMeshResource>,
    materials: Cow<'a, [GltfMaterial]>,
    textures: Cow<'a, [SceneTexture]>,
    mat_remap: Vec<Option<usize>>,
}

fn filter_visible_scene(scene: &InstancedScene, filter_hidden: bool) -> FilteredScene<'_> {
    if !filter_hidden {
        return FilteredScene {
            resources: scene.mesh_resources.iter().collect(),
            materials: Cow::Borrowed(&scene.gltf_materials),
            textures: Cow::Borrowed(&scene.textures),
            mat_remap: Vec::new(),
        };
    }

    let mut visible_ids = HashSet::new();
    collect_visible_resource_ids(&scene.scene_hierarchy, &mut visible_ids);
    let resources: Vec<&InstancedMeshResource> = scene
        .mesh_resources
        .iter()
        .filter(|r| visible_ids.contains(r.id.as_str()))
        .collect();

    let mut used_mats = vec![false; scene.gltf_materials.len()];
    for r in &resources {
        for p in &r.primitives {
            if p.material_index < used_mats.len() {
                used_mats[p.material_index] = true;
            }
        }
    }

    let mut mat_remap = vec![None; scene.gltf_materials.len()];
    let mut used_texs = vec![false; scene.textures.len()];
    let mut next_mat = 0usize;
    for (i, mat) in scene.gltf_materials.iter().enumerate() {
        if !used_mats[i] {
            continue;
        }
        mat_remap[i] = Some(next_mat);
        next_mat += 1;
        if let Some(t_idx) = mat.pbr_metallic_roughness.base_color_texture {
            if t_idx < used_texs.len() {
                used_texs[t_idx] = true;
            }
        }
    }

    let mut tex_remap = vec![None; scene.textures.len()];
    let mut textures = Vec::new();
    for (i, tex) in scene.textures.iter().enumerate() {
        if !used_texs[i] {
            continue;
        }
        tex_remap[i] = Some(textures.len());
        textures.push(tex.clone());
    }

    let mut materials = Vec::with_capacity(next_mat);
    for (i, mat) in scene.gltf_materials.iter().enumerate() {
        if !used_mats[i] {
            continue;
        }
        let mut cloned = mat.clone();
        if let Some(t_idx) = cloned.pbr_metallic_roughness.base_color_texture {
            cloned.pbr_metallic_roughness.base_color_texture =
                tex_remap.get(t_idx).copied().flatten();
        }
        materials.push(cloned);
    }

    FilteredScene {
        resources,
        materials: Cow::Owned(materials),
        textures: Cow::Owned(textures),
        mat_remap,
    }
}

/// Serializes an [`InstancedScene`] as a binary glTF 2.0 (GLB) asset,
/// PRESERVING instancing: each mesh resource is written to the binary
/// buffer exactly once, and every placement is a glTF node whose `mesh`
/// points at it. A component placed 1,000 times contributes one copy of its
/// vertex/index buffers plus 1,000 node transforms.
///
/// Hidden nodes (`InstancedNode::hidden == Some(true)`) and their subtrees —
/// along with any meshes, materials, or textures used only by them — are left
/// out unless [`InstancedGlbOptions::include_hidden`] is `true`.
pub fn to_instanced_glb(
    scene: &InstancedScene,
    options: &InstancedGlbOptions,
) -> GlbResult<Vec<u8>> {
    validate_scene(scene)?;
    let filter_hidden = !options.include_hidden && has_hidden_node(&scene.scene_hierarchy);
    let FilteredScene {
        resources: kept_resources,
        materials: kept_materials,
        textures: kept_textures,
        mat_remap,
    } = filter_visible_scene(scene, filter_hidden);

    let resolved = resolve_gltf_textures(
        &kept_textures,
        &kept_materials,
        options.textures,
        options.log.as_ref(),
        options.image_codec.as_ref(),
        None,
    );
    let materials: Vec<JsonValue> = kept_materials
        .iter()
        .enumerate()
        .map(|(i, m)| material_json(m, options.textures, resolved.by_material[i]))
        .collect();

    let mut builder = GltfBuilder::new();
    // Reserve the final size once so appends stay amortized O(1)
    // (openskp#305).
    let total: usize = kept_resources
        .iter()
        .flat_map(|r| &r.primitives)
        .map(|p| (p.positions.len() + p.normals.len() + p.uvs.len() + p.indices.len()) * 4)
        .sum();
    builder.binary.reserve(total);

    let mut meshes = Vec::new();
    let mut mesh_index_by_id: HashMap<&str, usize> = HashMap::new();
    for resource in &kept_resources {
        let mut primitives = Vec::with_capacity(resource.primitives.len());
        for p in &resource.primitives {
            let material_index = if filter_hidden {
                mat_remap
                    .get(p.material_index)
                    .copied()
                    .flatten()
                    .unwrap_or(p.material_index)
            } else {
                p.material_index
            };
            primitives.push(builder.add_primitive(
                &p.positions,
                &p.normals,
                &p.uvs,
                &p.indices,
                material_index,
            )?);
        }
        if primitives.is_empty() {
            continue;
        }
        let mut mesh = JsonValue::object();
        mesh.set(
            "name",
            if resource.definition_name.is_empty() {
                &resource.id
            } else {
                &resource.definition_name
            },
        );
        mesh.set("primitives", primitives);
        mesh_index_by_id.insert(&resource.id, meshes.len());
        meshes.push(mesh);
    }

    let textures = if !resolved.images.is_empty() {
        Some(builder.add_textures(&resolved.images)?)
    } else {
        None
    };

    let mut nodes = Vec::new();
    let root = emit_node(
        &mut nodes,
        &scene.scene_hierarchy,
        &mesh_index_by_id,
        filter_hidden,
    );
    let mut gltf_scene = JsonValue::object();
    gltf_scene.set("name", "OpenSKP Instanced Scene");
    gltf_scene.set("nodes", vec![JsonValue::from(root)]);

    let len = builder.binary.len();
    let (doc, binary) = document(
        "OpenSKP Instanced Exporter",
        builder,
        Some(len),
        materials,
        meshes,
        nodes,
        gltf_scene,
        textures,
    );
    write_glb(&doc, &binary)
}

/// Serializes an [`InstancedScene`] and writes the GLB bytes to
/// `output_path`. The parent directory is not created.
pub fn export_instanced_glb(
    scene: &InstancedScene,
    output_path: impl AsRef<Path>,
    options: &InstancedGlbOptions,
) -> GlbResult<()> {
    let bytes = to_instanced_glb(scene, options)?;
    std::fs::write(output_path, bytes)?;
    Ok(())
}
