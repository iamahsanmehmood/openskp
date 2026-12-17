//! OpenUSD ASCII (`.usda`) export, matching the Python package's
//! `export/usd.py`: standard `#usda 1.0` text, no USD library needed.
//!
//! * Geometry: triangulated `Mesh` prims in metres, Y-up, with normals,
//!   `primvars:st` UVs, `doubleSided` and a tight `extent`.
//! * Materials: `UsdPreviewSurface` shaders (linear `diffuseColor`), with a
//!   `UsdUVTexture` network for textured ones.
//! * Instances: an [`InstancedScene`]'s mesh resources are declared once under
//!   `class "_Prototypes"` and placed with internal references
//!   (`instanceable = true`).
//!
//! ```no_run
//! use openskp::{export_usd_instanced, ParseOptions, SkpFile, UsdOptions};
//!
//! let scene = SkpFile::open("model.skp")?.build_instanced_scene(&ParseOptions::default())?;
//! // Also writes out/textures/* when the model is textured.
//! export_usd_instanced(&scene, "out/model.usda", &UsdOptions::default())?;
//! # Ok::<(), Box<dyn std::error::Error>>(())
//! ```

use std::borrow::Cow;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fmt::{self, Write as _};
use std::io;
use std::path::Path;

use crate::instanced_scene::{InstancedMeshResource, InstancedNode, InstancedScene};
use crate::scene::{is_non_zero_origin, GltfMaterial, Scene, SceneTexture};

/// Options of [`to_usda`] and [`to_usda_instanced`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UsdOptions {
    /// Emit `UsdUVTexture` networks and collect the images in
    /// [`UsdDocument::textures`]. On by default.
    pub textures: bool,
    /// Relative folder of the texture images, `"textures"` by default.
    pub texture_dir: String,
    /// Include hidden nodes (`InstancedNode::hidden == Some(true)`) and
    /// everything under them when exporting an [`InstancedScene`]. Off by
    /// default: hidden placements and any prototypes, materials, or sidecar
    /// textures used only by them are left out.
    pub include_hidden: bool,
}

impl Default for UsdOptions {
    fn default() -> Self {
        Self {
            textures: true,
            texture_dir: "textures".to_string(),
            include_hidden: false,
        }
    }
}

/// A `.usda` document and the texture images it references.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct UsdDocument {
    /// The complete `#usda 1.0` text.
    pub usda: String,
    /// Relative path (e.g. `"textures/tex_0.png"`) to raw image bytes.
    pub textures: BTreeMap<String, Vec<u8>>,
}

/// Why a scene cannot be written as USD.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UsdError {
    /// [`UsdOptions::texture_dir`] holds a character a USD asset path cannot.
    InvalidTextureDir(String),
}

impl fmt::Display for UsdError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            UsdError::InvalidTextureDir(dir) => {
                write!(f, "unsupported characters in texture_dir: {dir:?}")
            }
        }
    }
}

impl std::error::Error for UsdError {}

// ---------------------------------------------------------------------------
// Formatting
// ---------------------------------------------------------------------------

fn trim_decimals(mut s: String) -> String {
    if s.contains('.') {
        s.truncate(s.trim_end_matches('0').trim_end_matches('.').len());
    }
    if s == "-0" {
        s.remove(0);
    }
    s
}

/// Six decimals without trailing zeros; NaN and infinities become 0.
fn fmt_f(v: f64) -> String {
    if !v.is_finite() {
        return "0".to_string();
    }
    trim_decimals(format!("{v:.6}"))
}

/// C's `%.12g`: keeps sub-millimetre precision in a transform at kilometre
/// offsets.
fn fmt_d(v: f64) -> String {
    if !v.is_finite() || v.abs() < 1e-12 {
        return "0".to_string();
    }
    let sci = format!("{v:.11e}");
    let (mantissa, exp) = sci.split_once('e').expect("{:e} always has an exponent");
    let exp: i32 = exp.parse().expect("{:e} writes an integer exponent");
    if (-4..12).contains(&exp) {
        trim_decimals(format!("{v:.*}", (11 - exp) as usize))
    } else {
        let sign = if exp < 0 { '-' } else { '+' };
        format!(
            "{}e{sign}{:02}",
            trim_decimals(mantissa.to_string()),
            exp.abs()
        )
    }
}

struct Vec3Text([f64; 3]);

impl fmt::Display for Vec3Text {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let [x, y, z] = self.0;
        write!(f, "({}, {}, {})", fmt_f(x), fmt_f(y), fmt_f(z))
    }
}

fn join<T: fmt::Display>(items: impl Iterator<Item = T>) -> String {
    let mut out = String::new();
    for item in items {
        if !out.is_empty() {
            out.push_str(", ");
        }
        let _ = write!(out, "{item}");
    }
    out
}

fn srgb_to_linear(c: f64) -> f64 {
    let c = c.clamp(0.0, 1.0);
    if c <= 0.04045 {
        c / 12.92
    } else {
        ((c + 0.055) / 1.055).powf(2.4)
    }
}

/// `name` as a USD prim identifier, or `fallback` when nothing is left of it.
fn usd_ident(name: &str, fallback: &str) -> String {
    let cleaned: String = name
        .trim()
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    match cleaned.chars().next() {
        None => fallback.to_string(),
        Some(c) if c.is_ascii_digit() => format!("_{cleaned}"),
        Some(_) => cleaned,
    }
}

/// The prim names taken under one parent.
#[derive(Default)]
struct Names {
    used: HashSet<String>,
    /// The last suffix given to a base name, so that a thousand siblings of
    /// one name do not each search from 1.
    last: HashMap<String, usize>,
}

impl Names {
    fn unique(&mut self, desired: &str, fallback: &str) -> String {
        let base = usd_ident(desired, fallback);
        if self.used.insert(base.clone()) {
            return base;
        }
        let n = self.last.entry(base.clone()).or_insert(0);
        loop {
            *n += 1;
            let candidate = format!("{base}_{n}");
            if self.used.insert(candidate.clone()) {
                return candidate;
            }
        }
    }
}

fn is_identity(m: &[f64; 16]) -> bool {
    m.iter().enumerate().all(|(i, &v)| {
        let expected = if i % 5 == 0 { 1.0 } else { 0.0 };
        (v - expected).abs() <= 1e-9
    })
}

/// A column-major matrix as a USD row-vector `matrix4d` (the same 16 numbers).
fn matrix4d(m: &[f64; 16]) -> String {
    let rows = m.as_chunks::<4>().0.iter();
    format!(
        "( {} )",
        join(rows.map(|r| format!("({})", join(r.iter().map(|&v| fmt_d(v))))))
    )
}

// ---------------------------------------------------------------------------
// Emitters
// ---------------------------------------------------------------------------

macro_rules! line {
    ($out:expr, $($arg:tt)*) => {{
        let _ = writeln!($out, $($arg)*);
    }};
}

const HEADER: &str = "#usda 1.0
(
    defaultPrim = \"World\"
    metersPerUnit = 1
    upAxis = \"Y\"
)

def Xform \"World\"
{
";

type TextureFiles = (Vec<Option<String>>, BTreeMap<String, Vec<u8>>);

/// A relative path for each PNG or JPEG texture (`None` for another format).
fn texture_files(
    textures: &[SceneTexture],
    options: &UsdOptions,
) -> Result<TextureFiles, UsdError> {
    let mut paths = Vec::new();
    let mut files = BTreeMap::new();
    if !options.textures {
        return Ok((paths, files));
    }
    let dir = options.texture_dir.replace('\\', "/");
    if dir.contains(['@', '\n', '\r', '"']) {
        return Err(UsdError::InvalidTextureDir(options.texture_dir.clone()));
    }
    let prefix = dir.trim_matches('/');
    for (i, tex) in textures.iter().enumerate() {
        let ext = match tex.mime_type.as_str() {
            "image/png" => "png",
            "image/jpeg" => "jpg",
            _ => "",
        };
        if ext.is_empty() || tex.data.is_empty() {
            paths.push(None);
            continue;
        }
        let rel = if prefix.is_empty() {
            format!("tex_{i}.{ext}")
        } else {
            format!("{prefix}/tex_{i}.{ext}")
        };
        files.insert(rel.clone(), tex.data.clone());
        paths.push(Some(rel));
    }
    Ok((paths, files))
}

/// Writes the `Materials` scope and returns each material's prim path.
fn emit_materials(
    out: &mut String,
    materials: &[GltfMaterial],
    tex_paths: &[Option<String>],
) -> Vec<String> {
    let mut paths = Vec::with_capacity(materials.len());
    let mut names = Names::default();
    line!(out, "    def Scope \"Materials\"\n    {{");
    for (i, mat) in materials.iter().enumerate() {
        let name = names.unique(&mat.name, &format!("Material_{i}"));
        let path = format!("/World/Materials/{name}");
        let pbr = &mat.pbr_metallic_roughness;
        let [r, g, b, alpha] = pbr.base_color_factor;
        let texture = pbr
            .base_color_texture
            .and_then(|t| tex_paths.get(t))
            .and_then(Option::as_ref);

        line!(out, "        def Material \"{name}\"\n        {{");
        line!(
            out,
            "            token outputs:surface.connect = <{path}/PreviewSurface.outputs:surface>"
        );
        line!(
            out,
            "            def Shader \"PreviewSurface\"\n            {{"
        );
        line!(
            out,
            "                uniform token info:id = \"UsdPreviewSurface\""
        );
        match texture {
            Some(_) => line!(
                out,
                "                color3f inputs:diffuseColor.connect = <{path}/DiffuseTexture.outputs:rgb>"
            ),
            None => line!(
                out,
                "                color3f inputs:diffuseColor = {}",
                Vec3Text([r, g, b].map(srgb_to_linear))
            ),
        }
        line!(
            out,
            "                float inputs:metallic = {}",
            fmt_f(pbr.metallic_factor.clamp(0.0, 1.0))
        );
        line!(
            out,
            "                float inputs:roughness = {}",
            fmt_f(pbr.roughness_factor.clamp(0.0, 1.0))
        );
        let alpha = alpha.clamp(0.0, 1.0);
        if alpha < 1.0 - 1e-6 {
            line!(
                out,
                "                float inputs:opacity = {}",
                fmt_f(alpha)
            );
        }
        line!(out, "                token outputs:surface\n            }}");
        if let Some(rel) = texture {
            out.push_str(
                "            def Shader \"PrimvarReader\"
            {
                uniform token info:id = \"UsdPrimvarReader_float2\"
                string inputs:varname = \"st\"
                float2 outputs:result
            }
            def Shader \"DiffuseTexture\"
            {
                uniform token info:id = \"UsdUVTexture\"
",
            );
            line!(out, "                asset inputs:file = @./{rel}@");
            out.push_str(
                "                token inputs:sourceColorSpace = \"sRGB\"
                token inputs:wrapS = \"repeat\"
                token inputs:wrapT = \"repeat\"
",
            );
            line!(
                out,
                "                float2 inputs:st.connect = <{path}/PrimvarReader.outputs:result>"
            );
            line!(out, "                float3 outputs:rgb\n            }}");
        }
        line!(out, "        }}");
        paths.push(path);
    }
    line!(out, "    }}");
    paths
}

/// The buffers of one primitive of either scene type.
struct Mesh<'a> {
    positions: &'a [f32],
    normals: &'a [f32],
    uvs: &'a [f32],
    indices: &'a [u32],
    material_index: usize,
    origin: [f64; 3],
}

/// What every mesh of one document shares.
struct Materials<'a> {
    gltf: &'a [GltfMaterial],
    paths: Vec<String>,
}

impl Materials<'_> {
    /// Whether a primitive is double-sided once the `unpainted_back` copies
    /// are left out: an unpainted face whose back copy was dropped has to stay
    /// visible from behind, while a distinct front/back pair stays
    /// single-sided so that the two do not fight for depth.
    fn double_sided(&self, index: usize, dropped_unpainted_back: bool) -> bool {
        self.gltf
            .get(index)
            .is_none_or(|mat| mat.double_sided || (dropped_unpainted_back && mat.name.is_empty()))
    }

    fn emit_mesh(
        &self,
        out: &mut String,
        indent: &str,
        name: &str,
        mesh: &Mesh<'_>,
        dropped_unpainted_back: bool,
    ) {
        let tri_count = mesh.indices.len() / 3;
        if tri_count == 0 || mesh.positions.len() < 9 {
            return;
        }
        let points = || {
            let triples = mesh.positions.as_chunks::<3>().0.iter();
            triples.map(|p| p.map(f64::from))
        };
        let (mut min, mut max) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
        for p in points() {
            for axis in 0..3 {
                min[axis] = min[axis].min(p[axis]);
                max[axis] = max[axis].max(p[axis]);
            }
        }

        let material = self.paths.get(mesh.material_index);
        if material.is_some() {
            line!(out, "{indent}def Mesh \"{name}\" (");
            line!(
                out,
                "{indent}    prepend apiSchemas = [\"MaterialBindingAPI\"]"
            );
            line!(out, "{indent})");
        } else {
            line!(out, "{indent}def Mesh \"{name}\"");
        }
        line!(out, "{indent}{{");
        line!(
            out,
            "{indent}    bool doubleSided = {}",
            u8::from(self.double_sided(mesh.material_index, dropped_unpainted_back))
        );
        if is_non_zero_origin(mesh.origin) {
            let [x, y, z] = mesh.origin.map(fmt_d);
            line!(
                out,
                "{indent}    double3 xformOp:translate = ({x}, {y}, {z})"
            );
            line!(
                out,
                "{indent}    uniform token[] xformOpOrder = [\"xformOp:translate\"]"
            );
        }
        line!(
            out,
            "{indent}    float3[] extent = [{}, {}]",
            Vec3Text(min),
            Vec3Text(max)
        );
        line!(
            out,
            "{indent}    int[] faceVertexCounts = [{}]",
            join(std::iter::repeat_n(3, tri_count))
        );
        line!(
            out,
            "{indent}    int[] faceVertexIndices = [{}]",
            join(mesh.indices[..tri_count * 3].iter())
        );
        if let Some(path) = material {
            line!(out, "{indent}    rel material:binding = <{path}>");
        }
        line!(
            out,
            "{indent}    point3f[] points = [{}]",
            join(points().map(Vec3Text))
        );
        if mesh.normals.len() == mesh.positions.len() {
            let normals = mesh.normals.as_chunks::<3>().0.iter();
            line!(
                out,
                "{indent}    normal3f[] normals = [{}] (",
                join(normals.map(|n| Vec3Text(n.map(f64::from))))
            );
            line!(out, "{indent}        interpolation = \"vertex\"");
            line!(out, "{indent}    )");
        }
        if mesh.uvs.len() == mesh.positions.len() / 3 * 2 {
            // glTF's V runs down from the top of the image, USD's up.
            let uvs =
                mesh.uvs.as_chunks::<2>().0.iter().map(|&[u, v]| {
                    format!("({}, {})", fmt_f(f64::from(u)), fmt_f(1.0 - f64::from(v)))
                });
            line!(
                out,
                "{indent}    texCoord2f[] primvars:st = [{}] (",
                join(uvs)
            );
            line!(out, "{indent}        interpolation = \"vertex\"");
            line!(out, "{indent}    )");
        }
        line!(
            out,
            "{indent}    uniform token subdivisionScheme = \"none\""
        );
        line!(out, "{indent}}}");
    }
}

/// Opens an `Xform` prim that instances a prototype, up to its `{`.
fn open_reference(out: &mut String, indent: &str, name: &str, prototype: &str) {
    line!(out, "{indent}def Xform \"{name}\" (");
    line!(out, "{indent}    instanceable = true");
    line!(out, "{indent}    prepend references = <{prototype}>");
    line!(out, "{indent})");
    line!(out, "{indent}{{");
}

fn emit_transform(out: &mut String, indent: &str, m: &[f64; 16]) {
    if !is_identity(m) {
        line!(
            out,
            "{indent}    matrix4d xformOp:transform = {}",
            matrix4d(m)
        );
        line!(
            out,
            "{indent}    uniform token[] xformOpOrder = [\"xformOp:transform\"]"
        );
    }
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

fn has_emittable(node: &InstancedNode, prototypes: &HashMap<&str, String>) -> bool {
    if is_hidden(node) {
        return false;
    }
    if node
        .mesh_resource_id
        .as_deref()
        .is_some_and(|id| prototypes.contains_key(id))
    {
        return true;
    }
    node.children.iter().any(|c| has_emittable(c, prototypes))
}

fn emit_node(
    out: &mut String,
    prototypes: &HashMap<&str, String>,
    node: &InstancedNode,
    indent: &str,
    siblings: &mut Names,
    filter_hidden: bool,
) {
    if filter_hidden && is_hidden(node) {
        return;
    }
    let prototype = node
        .mesh_resource_id
        .as_deref()
        .and_then(|id| prototypes.get(id));
    let has_children = if filter_hidden {
        node.children.iter().any(|c| has_emittable(c, prototypes))
    } else {
        !node.children.is_empty()
    };
    if prototype.is_none() && !has_children {
        return;
    }
    let name = siblings.unique(
        if node.name.is_empty() {
            &node.definition_name
        } else {
            &node.name
        },
        "Node",
    );
    if let (Some(prototype), false) = (prototype, has_children) {
        open_reference(out, indent, &name, prototype);
        emit_transform(out, indent, &node.matrix);
        line!(out, "{indent}}}");
        return;
    }
    line!(out, "{indent}def Xform \"{name}\"\n{indent}{{");
    emit_transform(out, indent, &node.matrix);
    let inner = format!("{indent}    ");
    let mut names = Names::default();
    // USD forbids children inside an instanceable prim, so a node that has
    // both gets its own mesh on a child of its own.
    if let Some(prototype) = prototype {
        let geometry = names.unique("Geometry", "Geometry");
        open_reference(out, &inner, &geometry, prototype);
        line!(out, "{inner}}}");
    }
    for child in &node.children {
        if filter_hidden && !has_emittable(child, prototypes) {
            continue;
        }
        emit_node(out, prototypes, child, &inner, &mut names, filter_hidden);
    }
    line!(out, "{indent}}}");
}

// ---------------------------------------------------------------------------
// Entry points
// ---------------------------------------------------------------------------

struct FilteredUsdScene<'a> {
    resources: Vec<&'a InstancedMeshResource>,
    materials: Cow<'a, [GltfMaterial]>,
    textures: Cow<'a, [SceneTexture]>,
    mat_remap: Vec<Option<usize>>,
}

fn filter_visible_usd_scene(scene: &InstancedScene, filter_hidden: bool) -> FilteredUsdScene<'_> {
    if !filter_hidden {
        return FilteredUsdScene {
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
            if !p.unpainted_back && p.indices.len() >= 3 && p.material_index < used_mats.len() {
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

    FilteredUsdScene {
        resources,
        materials: Cow::Owned(materials),
        textures: Cow::Owned(textures),
        mat_remap,
    }
}

/// Serializes an [`InstancedScene`]: each mesh resource is written once and
/// placed by reference. Hidden placements (and any prototypes, materials, or
/// sidecar textures used only by them) are left out unless
/// [`UsdOptions::include_hidden`] is `true`.
///
/// # Errors
///
/// [`UsdError`] when `options.texture_dir` cannot be part of an asset path.
pub fn to_usda_instanced(
    scene: &InstancedScene,
    options: &UsdOptions,
) -> Result<UsdDocument, UsdError> {
    let filter_hidden = !options.include_hidden && has_hidden_node(&scene.scene_hierarchy);
    let FilteredUsdScene {
        resources: kept_resources,
        materials: kept_materials,
        textures: kept_textures,
        mat_remap,
    } = filter_visible_usd_scene(scene, filter_hidden);

    let (tex_paths, textures) = texture_files(&kept_textures, options)?;
    let mut out = HEADER.to_string();
    let materials = Materials {
        gltf: &kept_materials,
        paths: emit_materials(&mut out, &kept_materials, &tex_paths),
    };

    let mut prototypes: HashMap<&str, String> = HashMap::new();
    if !kept_resources.is_empty() {
        line!(out, "    class \"_Prototypes\"\n    {{");
        let mut names = Names::default();
        for (i, res) in kept_resources.iter().enumerate() {
            let dropped = res.primitives.iter().any(|p| p.unpainted_back);
            let prims: Vec<_> = res
                .primitives
                .iter()
                .filter(|p| !p.unpainted_back && p.indices.len() >= 3)
                .collect();
            if prims.is_empty() {
                continue;
            }
            let desired = if res.definition_name.is_empty() {
                &res.id
            } else {
                &res.definition_name
            };
            let name = names.unique(desired, &format!("Mesh_{i}"));
            line!(out, "        def Xform \"{name}\"\n        {{");
            for (j, p) in prims.iter().enumerate() {
                let material_index = if filter_hidden {
                    mat_remap
                        .get(p.material_index)
                        .copied()
                        .flatten()
                        .unwrap_or(usize::MAX)
                } else {
                    p.material_index
                };
                let mesh = Mesh {
                    positions: &p.positions,
                    normals: &p.normals,
                    uvs: &p.uvs,
                    indices: &p.indices,
                    material_index,
                    // Already part of the placing nodes' matrices.
                    origin: [0.0; 3],
                };
                materials.emit_mesh(
                    &mut out,
                    "            ",
                    &format!("Prim_{j}"),
                    &mesh,
                    dropped,
                );
            }
            line!(out, "        }}");
            prototypes.insert(&res.id, format!("/World/_Prototypes/{name}"));
        }
        line!(out, "    }}");
    }

    let root = &scene.scene_hierarchy;
    line!(out, "    def Xform \"Scene\"\n    {{");
    emit_transform(&mut out, "    ", &root.matrix);
    let mut names = Names::default();
    if !filter_hidden || !is_hidden(root) {
        let root_prototype = root
            .mesh_resource_id
            .as_deref()
            .and_then(|id| prototypes.get(id));
        if let Some(prototype) = root_prototype {
            let name = names.unique("RootGeometry", "RootGeometry");
            open_reference(&mut out, "        ", &name, prototype);
            line!(out, "        }}");
        }
        for child in &root.children {
            emit_node(
                &mut out,
                &prototypes,
                child,
                "        ",
                &mut names,
                filter_hidden,
            );
        }
    }
    line!(out, "    }}\n}}");
    Ok(UsdDocument {
        usda: out,
        textures,
    })
}

/// Serializes a baked [`Scene`]: each primitive is one `Mesh` prim.
///
/// # Errors
///
/// [`UsdError`] when `options.texture_dir` cannot be part of an asset path.
pub fn to_usda(scene: &Scene, options: &UsdOptions) -> Result<UsdDocument, UsdError> {
    let (tex_paths, textures) = texture_files(&scene.textures, options)?;
    let mut out = HEADER.to_string();
    let materials = Materials {
        gltf: &scene.gltf_materials,
        paths: emit_materials(&mut out, &scene.gltf_materials, &tex_paths),
    };
    line!(out, "    def Xform \"Scene\"\n    {{");
    let dropped = scene.glb_primitives.iter().any(|p| p.unpainted_back);
    let mut names = Names::default();
    for (i, p) in scene.glb_primitives.iter().enumerate() {
        if p.unpainted_back || p.indices.len() < 3 {
            continue;
        }
        let name = names.unique(&p.geom_name, &format!("Mesh_{i}"));
        let mesh = Mesh {
            positions: &p.positions,
            normals: &p.normals,
            uvs: &p.uvs,
            indices: &p.indices,
            material_index: p.material_index,
            origin: p.origin,
        };
        materials.emit_mesh(&mut out, "        ", &name, &mesh, dropped);
    }
    line!(out, "    }}\n}}");
    Ok(UsdDocument {
        usda: out,
        textures,
    })
}

fn write_document(doc: Result<UsdDocument, UsdError>, path: &Path) -> io::Result<()> {
    let doc = doc.map_err(|e| io::Error::new(io::ErrorKind::InvalidInput, e))?;
    let dir = path.parent().unwrap_or(Path::new(""));
    if !dir.as_os_str().is_empty() {
        std::fs::create_dir_all(dir)?;
    }
    std::fs::write(path, doc.usda)?;
    for (rel, data) in &doc.textures {
        let file = dir.join(rel);
        if let Some(parent) = file.parent().filter(|p| !p.as_os_str().is_empty()) {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::write(file, data)?;
    }
    Ok(())
}

/// Writes [`to_usda`]'s document to `path` and its textures next to it,
/// creating the directories they need. A [`UsdError`] comes back as
/// [`io::ErrorKind::InvalidInput`], before anything is written.
pub fn export_usd(scene: &Scene, path: impl AsRef<Path>, options: &UsdOptions) -> io::Result<()> {
    write_document(to_usda(scene, options), path.as_ref())
}

/// Writes [`to_usda_instanced`]'s document to `path` and its textures next to
/// it; see [`export_usd`].
pub fn export_usd_instanced(
    scene: &InstancedScene,
    path: impl AsRef<Path>,
    options: &UsdOptions,
) -> io::Result<()> {
    write_document(to_usda_instanced(scene, options), path.as_ref())
}
