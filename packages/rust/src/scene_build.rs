//! The baked scene builder (`scene.cpp`'s `build_scene_raw`), plus the Python
//! port's loose-edge curve sets (`scene.py`'s `curve_sets`).

use std::collections::{BTreeMap, BTreeSet, HashMap};

use crate::curves::{
    prepare_def_curves, round6, solve_run_arc_indexed, PreparedDefCurves, INCHES_TO_M,
};
use crate::errors::SkpParseError;
use crate::face_groups::{
    build_local_face_groups, default_color, find_material, material_color, unpainted_style_colors,
    FaceColorKey, FaceGroupContext, Group, GroupKey, TextureRegistry,
};
use crate::internal::strconv::c_stoll;
use crate::internal::{
    build_pages, emit_log, emit_progress, multiply_matrices, transform_determinant,
    transform_normal, transform_point, Error, GeometryBuilder, RawInstance, RawMaterial, RawParsed,
};
use crate::model::{
    stringify_attr_dict, stringify_attr_dictionaries, EntityId, StringDictionaries,
};
use crate::observability::{LogLevel, ParseOptions, ParseStage, PROGRESS_INTERVAL};
use crate::scene::{
    CurveSetMetadata, GlbPrimitive, GltfMaterial, InstanceNode, MeshMetadata, Scene,
};

const INCHES_TO_MM: f64 = 25.4;

/// The 13-value identity matrix.
pub(crate) const IDENTITY: [f64; 13] = [
    1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0,
];

/// SketchUp's own auto-generated placeholder definition names
/// (`^(?:Group|Component)\d*#\d+$`: "Group#1", "Component#12", "Group86#2"),
/// which carry no more meaning than the internal index.
pub(crate) fn is_generic_definition_name(name: &str) -> bool {
    let Some(rest) = name
        .strip_prefix("Group")
        .or_else(|| name.strip_prefix("Component"))
    else {
        return false;
    };
    let rest = rest.trim_start_matches(|c: char| c.is_ascii_digit());
    let Some(index) = rest.strip_prefix('#') else {
        return false;
    };
    !index.is_empty() && index.bytes().all(|b| b.is_ascii_digit())
}

/// Scene nodes omit SketchUp's own dictionaries: `dynamic_attributes` is
/// already on `properties`, `SU_InstanceSet` is Owner/Status boilerplate.
pub(crate) fn omitted_from_scene(dict_name: &str) -> bool {
    dict_name == "dynamic_attributes" || dict_name == "SU_InstanceSet"
}

/// The attribute-dictionary display-name override: "name", "label" or "code"
/// on any dictionary except the omitted ones; first dictionary and first key
/// with a non-empty value wins.
pub(crate) fn name_override(i: &RawInstance) -> Option<String> {
    for (dict_name, entries) in &i.attribute_dicts {
        if omitted_from_scene(dict_name) {
            continue;
        }
        for key in ["name", "label", "code"] {
            if let Some(value) = entries.get(key) {
                let s = value.to_string();
                if !s.is_empty() {
                    return Some(s);
                }
            }
        }
    }
    None
}

/// The instance's dictionaries minus the omitted ones, stringified.
pub(crate) fn scene_dictionaries(i: &RawInstance) -> StringDictionaries {
    i.attribute_dicts
        .iter()
        .filter(|(name, _)| !omitted_from_scene(name))
        .map(|(name, entries)| (name.clone(), stringify_attr_dict(entries)))
        .collect()
}

/// Each definition's own dictionaries, stringified once and shared by every
/// node that places it (`definition_attribute_dictionaries` of both scenes'
/// nodes).
#[derive(Default)]
pub(crate) struct DefinitionDictionaries(HashMap<EntityId, StringDictionaries>);

impl DefinitionDictionaries {
    /// The stringified dictionaries of definition `r`, empty when the
    /// reference names no definition.
    pub(crate) fn of(&mut self, p: &RawParsed, r: Option<EntityId>) -> StringDictionaries {
        let Some(r) = r else {
            return StringDictionaries::new();
        };
        self.0
            .entry(r)
            .or_insert_with(|| {
                p.definitions
                    .get(&r)
                    .map(|d| stringify_attr_dictionaries(&d.parsed_dictionaries))
                    .unwrap_or_default()
            })
            .clone()
    }
}

/// An instance's layer: its own id resolved to a name, the parent's layer
/// when the id names no layer, or the raw text when it is not a number.
pub(crate) fn instance_layer(
    p: &RawParsed,
    o: &ParseOptions,
    i: &RawInstance,
    parent_layer: &str,
) -> String {
    if i.layer.is_empty() {
        return parent_layer.to_owned();
    }
    match c_stoll(&i.layer) {
        Some(id) => p
            .layer_id_to_name
            .get(&id)
            .cloned()
            .unwrap_or_else(|| parent_layer.to_owned()),
        None => {
            emit_log(
                o,
                LogLevel::Debug,
                &format!("Failed to resolve layer id '{}' to a name", i.layer),
            );
            i.layer.clone()
        }
    }
}

/// The definition's name, or `""` when the instance names none / an unknown
/// one.
pub(crate) fn definition_name(p: &RawParsed, i: &RawInstance) -> String {
    i.ref_idx
        .and_then(|r| p.definitions.get(&r))
        .map(|d| d.name.clone())
        .unwrap_or_default()
}

/// Per-definition face-tag summary: `uniform_layer` is `Some` only when every
/// face of the definition has the same tag (other than `Layer0`);
/// `has_untagged_face` is `true` when at least one face has no non-`Layer0` tag.
#[derive(Clone, Debug, Default)]
pub(crate) struct FaceLayerSummary {
    pub uniform_layer: Option<String>,
    pub has_untagged_face: bool,
}

pub(crate) fn summarize_face_layers(p: &RawParsed, b: &GeometryBuilder) -> FaceLayerSummary {
    if b.faces.is_empty() {
        return FaceLayerSummary::default();
    }
    let mut all_same = true;
    let mut has_untagged_face = false;
    let mut common_name: Option<String> = None;
    for f in b.faces.values() {
        let resolved = f
            .layer_id
            .filter(|&id| id != 0)
            .and_then(|id| p.layer_id_to_name.get(&id))
            .filter(|name| !name.is_empty() && name.as_str() != "Layer0");
        if let Some(name) = resolved {
            match &common_name {
                None => common_name = Some(name.clone()),
                Some(prev) if prev != name => all_same = false,
                Some(_) => {}
            }
        } else {
            all_same = false;
            has_untagged_face = true;
        }
    }
    FaceLayerSummary {
        uniform_layer: if all_same { common_name } else { None },
        has_untagged_face,
    }
}

/// A missing vertex (the C++ `std::out_of_range` from `map::at`).
pub(crate) fn build_error(e: Error) -> SkpParseError {
    SkpParseError::at_stage(e.message.to_string(), ParseStage::BuildScene).with_cause(e)
}

/// Maximum component nesting depth before rejecting the hierarchy.
pub(crate) const MAX_COMPONENT_DEPTH: usize = 256;

/// Maximum total expanded component instances in a scene build (guards against
/// exponential DAG expansion / "billion laughs" component graphs).
pub(crate) const MAX_EXPANDED_INSTANCES: u64 = 50_000_000;

/// Validates component hierarchy depth, cycles, and expanded instance bounds
/// before initiating expensive scene allocation. Uses memoization so DAGs with
/// exponential expansions are detected in linear time O(V + E) without allocating.
pub(crate) fn validate_hierarchy(p: &RawParsed, include_hidden: bool) -> Result<(), SkpParseError> {
    fn check_def(
        builder: &crate::internal::GeometryBuilder,
        p: &RawParsed,
        include_hidden: bool,
        active: &mut Vec<EntityId>,
        memo: &mut HashMap<EntityId, u64>,
    ) -> Result<u64, SkpParseError> {
        let mut total = 0u64;
        for i in &builder.instances {
            if !include_hidden && i.hidden {
                continue;
            }
            let Some(child_r) = i.ref_idx else { continue };
            if child_r != 0 {
                if active.contains(&child_r) {
                    return Err(recursive_definition(child_r));
                }
                if active.len() >= MAX_COMPONENT_DEPTH {
                    return Err(max_depth_exceeded(child_r));
                }
                let child_count = if let Some(&cached) = memo.get(&child_r) {
                    cached
                } else if let Some(d) = p.definitions.get(&child_r) {
                    active.push(child_r);
                    let res = check_def(&d.builder, p, include_hidden, active, memo);
                    active.pop();
                    let count = res?;
                    memo.insert(child_r, count);
                    count
                } else {
                    0
                };
                total = total
                    .checked_add(1)
                    .and_then(|t| t.checked_add(child_count))
                    .ok_or_else(|| max_instances_exceeded(child_r))?;
                if total > MAX_EXPANDED_INSTANCES {
                    return Err(max_instances_exceeded(child_r));
                }
            } else {
                total = total
                    .checked_add(1)
                    .ok_or_else(|| max_instances_exceeded(0))?;
                if total > MAX_EXPANDED_INSTANCES {
                    return Err(max_instances_exceeded(0));
                }
            }
        }
        Ok(total)
    }

    let mut active = Vec::new();
    let mut memo = HashMap::new();
    check_def(&p.root.builder, p, include_hidden, &mut active, &mut memo)?;
    Ok(())
}

pub(crate) fn recursive_definition(id: EntityId) -> SkpParseError {
    SkpParseError::at_stage("Recursive component definition", ParseStage::BuildScene)
        .with_definition_id(id)
}

pub(crate) fn max_depth_exceeded(id: EntityId) -> SkpParseError {
    SkpParseError::at_stage(
        "Component nesting depth exceeds maximum allowed limit",
        ParseStage::BuildScene,
    )
    .with_definition_id(id)
}

pub(crate) fn max_instances_exceeded(id: EntityId) -> SkpParseError {
    SkpParseError::at_stage(
        "Expanded component instance count exceeds maximum allowed limit",
        ParseStage::BuildScene,
    )
    .with_definition_id(id)
}

fn position_mm(m: &[f64]) -> [f64; 3] {
    [
        if m.len() > 9 {
            m[9] * INCHES_TO_MM
        } else {
            0.0
        },
        if m.len() > 10 {
            m[10] * INCHES_TO_MM
        } else {
            0.0
        },
        if m.len() > 11 {
            m[11] * INCHES_TO_MM
        } else {
            0.0
        },
    ]
}

/// The mesh-name form of a path: " / " -> "__", spaces -> "_", at most 80
/// bytes (a multi-byte character the cut splits becomes U+FFFD).
fn safe(s: &str) -> String {
    let s = s.replace(" / ", "__").replace(' ', "_");
    if s.len() > 80 {
        String::from_utf8_lossy(&s.as_bytes()[..80]).into_owned()
    } else {
        s
    }
}

fn last_path_segment(path: &str) -> &str {
    match path.rfind(" / ") {
        Some(k) => &path[k + 3..],
        None => path,
    }
}

type PathUpdate = (BTreeMap<String, String>, String, StringDictionaries);

struct Baker<'a> {
    p: &'a RawParsed,
    o: &'a ParseOptions,
    style_colors: Option<(FaceColorKey, FaceColorKey)>,
    scene: Scene,
    textures: TextureRegistry,
    materials: BTreeMap<GroupKey, usize>,
    mesh_counter: usize,
    instance_counter: u64,
    active: BTreeSet<EntityId>,
    /// Deferred mesh backfill: each mesh's path is recorded verbatim by the
    /// exact instance that placed its definition, so one lookup per mesh after
    /// the walk gives it its real per-instance name / properties /
    /// dictionaries.
    path_updates: HashMap<String, PathUpdate>,
    /// Per-layer sequence numbers for generated root curve-set names.
    curve_seq: HashMap<String, usize>,
    definition_dicts: DefinitionDictionaries,
    face_layers: HashMap<Option<EntityId>, FaceLayerSummary>,
    prepared_curves: HashMap<Option<EntityId>, PreparedDefCurves>,
}

impl<'a> Baker<'a> {
    fn face_layer_summary(
        &mut self,
        defid: Option<EntityId>,
        b: &GeometryBuilder,
    ) -> &FaceLayerSummary {
        let p = self.p;
        self.face_layers
            .entry(defid)
            .or_insert_with(|| summarize_face_layers(p, b))
    }

    #[allow(clippy::too_many_arguments)]
    fn bake(
        &mut self,
        b: &'a GeometryBuilder,
        defname: &str,
        defid: Option<EntityId>,
        matrix: &[f64],
        layer: &str,
        path: &str,
        inherited_material: Option<&'a RawMaterial>,
    ) -> Result<Vec<InstanceNode>, SkpParseError> {
        let summary = self.face_layer_summary(defid, b).clone();
        let mesh_layer = if layer == "Layer0" {
            summary.uniform_layer.as_deref().unwrap_or(layer)
        } else {
            layer
        };
        let p = self.p;
        let mut use_face_tag_colors = false;
        let (fallback, fallback_back) = match material_color(inherited_material) {
            Some(c) => (c, c),
            None => match self.style_colors {
                Some((front, back)) => (front, back),
                None => {
                    use_face_tag_colors = inherited_material.is_none();
                    let c = default_color(p, layer);
                    (c, c)
                }
            },
        };
        let groups = {
            let textures = &mut self.textures;
            let mut texture_index_for = |m: Option<&_>| textures.index_for(m);
            let mut ctx = FaceGroupContext {
                texture_index_for: &mut texture_index_for,
                fallback_color: fallback,
                fallback_back_color: Some(fallback_back),
                fallback_material: inherited_material,
                use_face_tag_colors,
                include_hidden: self.o.include_hidden,
                single_surface: self.o.single_surface,
            };
            build_local_face_groups(p, b, &mut ctx).map_err(build_error)?
        };
        let group_count = groups.len();
        self.scene.glb_primitives.reserve(group_count);
        for (key, g) in groups {
            let Group {
                verts,
                uvs,
                tris,
                back_triangles,
                normals,
            } = g;
            if tris.is_empty() {
                continue;
            }
            let mut geom = format!("mesh_{}_{}_{}", self.mesh_counter, safe(path), mesh_layer);
            self.mesh_counter += 1;
            if group_count > 1 {
                geom += &format!(
                    "_{}_{}_{}{}",
                    key.color[0],
                    key.color[1],
                    key.color[2],
                    if key.double_sided { "_ds" } else { "_ss" }
                );
            }
            let count = verts.len();
            let mut min = [f64::INFINITY; 3];
            let mut max = [f64::NEG_INFINITY; 3];
            for v in &verts {
                let pt = transform_point(matrix, *v);
                let w = [pt[0] * 0.0254, pt[2] * 0.0254, -pt[1] * 0.0254];
                for k in 0..3 {
                    if w[k] < min[k] {
                        min[k] = w[k];
                    }
                    if w[k] > max[k] {
                        max[k] = w[k];
                    }
                }
            }
            let origin = crate::scene::compute_mesh_origin_from_bounds(min, max);

            let meta = MeshMetadata {
                name: if path == "ROOT" {
                    "ROOT".to_owned()
                } else {
                    last_path_segment(path).to_owned()
                },
                definition_name: defname.to_owned(),
                layer: mesh_layer.to_owned(),
                path: path.to_owned(),
                position_mm: position_mm(matrix),
                origin,
                ..Default::default()
            };
            self.scene.mesh_index.insert(geom.clone(), meta);

            let mut prim = GlbPrimitive {
                geom_name: geom,
                back_triangles,
                unpainted_back: key.unpainted_back,
                origin,
                ..Default::default()
            };
            let mirrored = transform_determinant(matrix) < 0.0;
            prim.indices.reserve(tris.len() * 3);
            for t in &tris {
                prim.indices.push(t[0] as u32);
                prim.indices.push(t[if mirrored { 2 } else { 1 }] as u32);
                prim.indices.push(t[if mirrored { 1 } else { 2 }] as u32);
            }
            prim.positions = vec![0.0; count * 3];
            prim.normals = vec![0.0; count * 3];
            prim.uvs = vec![0.0; count * 2];
            for (i, v) in verts.iter().enumerate() {
                let pt = transform_point(matrix, *v);
                let w = [pt[0] * 0.0254, pt[2] * 0.0254, -pt[1] * 0.0254];
                prim.positions[i * 3] = (w[0] - origin[0]) as f32;
                prim.positions[i * 3 + 1] = (w[1] - origin[1]) as f32;
                prim.positions[i * 3 + 2] = (w[2] - origin[2]) as f32;
                prim.uvs[i * 2] = uvs[i][0];
                prim.uvs[i * 2 + 1] = uvs[i][1];
                let mut n = normals[i];
                let mut l = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt();
                if !l.is_finite() || l < 1e-6 {
                    n = [0.0, 0.0, 1.0];
                } else {
                    for x in &mut n {
                        *x /= l;
                    }
                }
                let mut w = transform_normal(matrix, n);
                l = (w[0] * w[0] + w[1] * w[1] + w[2] * w[2]).sqrt();
                if !l.is_finite() || l < 1e-6 {
                    w = n;
                    l = 1.0;
                }
                prim.normals[i * 3] = (w[0] / l) as f32;
                prim.normals[i * 3 + 1] = (w[2] / l) as f32;
                prim.normals[i * 3 + 2] = (-w[1] / l) as f32;
            }
            drop(verts);
            drop(uvs);
            drop(normals);
            drop(tris);
            let mut mat_key = key;
            mat_key.unpainted_back = false;
            prim.material_index = match self.materials.get(&mat_key) {
                Some(&idx) => idx,
                None => {
                    let idx = self.scene.gltf_materials.len();
                    let mut gm = GltfMaterial {
                        name: mat_key.material_name.clone(),
                        ..GltfMaterial::default()
                    };
                    gm.pbr_metallic_roughness.base_color_factor = [
                        f64::from(mat_key.color[0]) / 255.0,
                        f64::from(mat_key.color[1]) / 255.0,
                        f64::from(mat_key.color[2]) / 255.0,
                        mat_key.transparency(),
                    ];
                    gm.pbr_metallic_roughness.base_color_texture = mat_key.texture_index;
                    gm.double_sided = mat_key.double_sided;
                    gm.colorized = mat_key.colorized && mat_key.texture_index.is_some();
                    gm.colorize_type = if gm.colorized {
                        mat_key.colorize_type
                    } else {
                        0
                    };
                    gm.texture_avg_color = if gm.colorized { mat_key.avg_rgb } else { None };
                    self.scene.gltf_materials.push(gm);
                    self.materials.insert(mat_key, idx);
                    idx
                }
            };
            self.scene.glb_primitives.push(prim);
        }

        if self.o.include_curve_sets {
            self.bake_curves(b, defname, defid, matrix, mesh_layer, path);
        }

        let mut children = Vec::with_capacity(b.instances.len());
        for i in &b.instances {
            if !self.o.include_hidden && i.hidden {
                continue;
            }
            let child_layer = instance_layer(p, self.o, i, layer);
            let child_material = find_material(p, i.material_id).or(inherited_material);

            let def_name = definition_name(p, i);
            let def_name_is_real = !def_name.is_empty() && !is_generic_definition_name(&def_name);
            let name_override = name_override(i);
            let inst_name = if !i.name.is_empty() {
                i.name.clone()
            } else if def_name_is_real {
                def_name.clone()
            } else {
                format!(
                    "Component_{}",
                    i.ref_idx.map(|r| r.to_string()).unwrap_or_default()
                )
            };
            let name_is_generated =
                !(name_override.is_some() || !i.name.is_empty() || def_name_is_real);
            let display_name = name_override.unwrap_or_else(|| inst_name.clone());

            let child_path = format!("{path} / {inst_name}");
            let mat = multiply_matrices(matrix, &i.matrix);
            let mut nested = Vec::new();
            if let Some(r) = i.ref_idx {
                if self.active.contains(&r) {
                    return Err(recursive_definition(r));
                }
                if self.active.len() >= MAX_COMPONENT_DEPTH {
                    return Err(max_depth_exceeded(r));
                }
                if self.instance_counter >= MAX_EXPANDED_INSTANCES {
                    return Err(max_instances_exceeded(r));
                }
                if let Some(d) = p.definitions.get(&r) {
                    self.active.insert(r);
                    nested = self.bake(
                        &d.builder,
                        &d.name,
                        Some(r),
                        &mat,
                        &child_layer,
                        &child_path,
                        child_material,
                    )?;
                    self.active.remove(&r);
                }
            }
            let mut node_layer = child_layer;
            if node_layer == "Layer0" && nested.is_empty() {
                if let Some(r) = i.ref_idx {
                    if let Some(d) = p.definitions.get(&r) {
                        let summary = self.face_layer_summary(Some(r), &d.builder);
                        if let Some(uniform) = &summary.uniform_layer {
                            node_layer = uniform.clone();
                        }
                    }
                }
            }
            let dicts = scene_dictionaries(i);
            let definition_attribute_dictionaries = self.definition_dicts.of(p, i.ref_idx);
            let node = InstanceNode {
                name: display_name.clone(),
                name_is_generated,
                definition_name: def_name,
                layer: node_layer,
                position_mm: position_mm(&mat),
                properties: i.properties.clone(),
                children: nested,
                attribute_dictionaries: dicts.clone(),
                definition_attribute_dictionaries,
                path: child_path.clone(),
            };
            self.path_updates
                .insert(child_path, (i.properties.clone(), display_name, dicts));
            children.push(node);
            self.instance_counter += 1;
            if self.instance_counter.is_multiple_of(PROGRESS_INTERVAL) {
                emit_progress(
                    self.o,
                    ParseStage::BuildScene,
                    self.instance_counter,
                    self.instance_counter,
                );
            }
        }
        Ok(children)
    }

    /// Loose edges -> world-space polyline runs (Python port's `curve_sets`).
    fn bake_curves(
        &mut self,
        b: &GeometryBuilder,
        defname: &str,
        defid: Option<EntityId>,
        matrix: &[f64],
        layer: &str,
        path: &str,
    ) {
        let p = self.p;
        let include_hidden = self.o.include_hidden;
        let prepared = self
            .prepared_curves
            .entry(defid)
            .or_insert_with(|| prepare_def_curves(p, b, include_hidden));
        if prepared.runs.is_empty() {
            return;
        }
        self.scene.curve_sets.reserve(prepared.runs.len());
        let comp_name = if path == "ROOT" {
            ""
        } else {
            last_path_segment(path)
        };
        for run in &prepared.runs {
            let mut pts = Vec::with_capacity(run.local_verts.len());
            for &v in &run.local_verts {
                let pt = transform_point(matrix, v);
                pts.push([
                    round6(pt[0] * INCHES_TO_M),
                    round6(pt[2] * INCHES_TO_M),
                    round6(-pt[1] * INCHES_TO_M),
                ]);
            }
            let run_layer_str = run
                .explicit_layer
                .clone()
                .unwrap_or_else(|| layer.to_owned());
            // Root-level loose geometry has no name in the file: label it with
            // its layer and a sequence number, flagged as generated.
            let (name, name_is_generated) = if path == "ROOT" {
                let seq = self.curve_seq.entry(run_layer_str.clone()).or_insert(0);
                *seq += 1;
                (format!("{run_layer_str}_{seq}"), true)
            } else {
                (comp_name.to_owned(), false)
            };
            let arc = solve_run_arc_indexed(
                b,
                &run.edge_ids,
                Some(matrix),
                &pts,
                run.closed,
                Some(&prepared.curve_edge_counts),
            );
            self.scene.curve_sets.push(CurveSetMetadata {
                name,
                definition_name: defname.to_owned(),
                layer: run_layer_str,
                path: path.to_owned(),
                name_is_generated,
                points_m: pts,
                closed: run.closed,
                arc,
                attribute_dictionaries: StringDictionaries::new(),
            });
        }
    }
}

/// Bakes a reader's raw output into a world-space [`Scene`].
pub fn build_scene_raw(mut p: RawParsed, o: &ParseOptions) -> Result<Scene, SkpParseError> {
    let style_colors = unpainted_style_colors(&p, &o.unpainted_faces)?;
    let layer_hidden = std::mem::take(&mut p.layer_hidden);
    let pages = build_pages(&p.pages, &p.layer_id_to_name);
    emit_log(
        o,
        LogLevel::Information,
        &format!(
            "Building scene: {} definitions available",
            p.definitions.len()
        ),
    );
    validate_hierarchy(&p, o.include_hidden)?;
    let mut baker = Baker {
        p: &p,
        o,
        style_colors,
        scene: Scene {
            scene_hierarchy: InstanceNode {
                name: "ROOT".into(),
                definition_name: "ROOT_MODEL".into(),
                layer: "Layer0".into(),
                path: "ROOT".into(),
                ..Default::default()
            },
            layer_hidden,
            unread_root_entities: p.unread_root_entities,
            pages,
            ..Default::default()
        },
        textures: TextureRegistry::from_options(o),
        materials: BTreeMap::new(),
        mesh_counter: 0,
        instance_counter: 0,
        active: BTreeSet::new(),
        path_updates: HashMap::new(),
        curve_seq: HashMap::new(),
        definition_dicts: DefinitionDictionaries::default(),
        face_layers: HashMap::new(),
        prepared_curves: HashMap::new(),
    };
    let children = baker.bake(
        &p.root.builder,
        "ROOT_MODEL",
        None,
        &IDENTITY,
        "Layer0",
        "ROOT",
        None,
    )?;
    let Baker {
        mut scene,
        textures,
        path_updates,
        instance_counter,
        ..
    } = baker;
    // The baked scene no longer borrows the raw parse: release the source
    // geometry before texture baking and backfill allocate more.
    drop(p);
    scene.scene_hierarchy.children = children;
    scene.textures = textures.textures;
    crate::glb_textures::bake_scene_textures(
        &mut scene.textures,
        &mut scene.gltf_materials,
        o.log.as_ref(),
        o.image_codec.as_ref(),
        None,
    );

    // Apply the deferred backfill now that every instance has been walked.
    for meta in scene.mesh_index.values_mut() {
        if let Some((properties, name, dicts)) = path_updates.get(&meta.path) {
            meta.properties = properties.clone();
            meta.name = name.clone();
            meta.attribute_dictionaries = dicts.clone();
        }
    }

    emit_log(
        o,
        LogLevel::Information,
        &format!(
            "Scene build complete: {} instances, {} meshes, {} primitives",
            instance_counter,
            scene.mesh_index.len(),
            scene.glb_primitives.len()
        ),
    );
    Ok(scene)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generic_definition_names() {
        for name in ["Group#1", "Component#12", "Group86#2", "Component0#0"] {
            assert!(is_generic_definition_name(name), "{name}");
        }
        for name in [
            "Group",
            "Group#",
            "Group#1a",
            "group#1",
            "Wall#1",
            "Group 1#2",
            "",
            "#1",
        ] {
            assert!(!is_generic_definition_name(name), "{name}");
        }
    }

    #[test]
    fn safe_paths() {
        assert_eq!(safe("ROOT / a b / c"), "ROOT__a_b__c");
        assert_eq!(safe(&"x".repeat(100)).len(), 80);
    }
}
