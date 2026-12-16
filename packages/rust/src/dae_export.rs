//! COLLADA 1.4.1 (`.dae`) export (`dae_export.hpp` / `dae_export.cpp`).

use std::collections::BTreeMap;
use std::io;
use std::path::Path;

use crate::curves::round6;
use crate::model::ByteBuffer;
use crate::scene::{GlbPrimitive, GltfMaterial, MeshMetadata, Scene};

/// Filter deciding whether a baked primitive is written.
pub type PrimitiveFilter<'a> = &'a dyn Fn(&GlbPrimitive, Option<&MeshMetadata>) -> bool;

/// Owned filter deciding whether a baked primitive is written.
pub type BoxedPrimitiveFilter = Box<dyn Fn(&GlbPrimitive, Option<&MeshMetadata>) -> bool>;

/// A COLLADA 1.4.1 document and the companion texture files it references.
#[derive(Debug, Clone, PartialEq)]
pub struct DaeDocument {
    /// The COLLADA 1.4.1 XML document text (UTF-8 when written).
    pub xml: String,
    /// Relative path (as referenced from the document) -> raw image bytes.
    pub textures: BTreeMap<String, ByteBuffer>,
    /// Total number of triangles written.
    pub triangle_count: usize,
    /// `([min_x, min_y, min_z], [max_x, max_y, max_z])` in Z-up metres, or `None` when empty.
    pub bounds: Option<([f64; 3], [f64; 3])>,
}

/// Options for [`to_dae`] and [`export_dae`].
pub struct DaeOptions<'a> {
    /// Directory relative to the document where textures are referenced (`""` for next to it).
    pub texture_dir: String,
    /// Optional filter deciding which baked primitives are written.
    pub include: Option<PrimitiveFilter<'a>>,
    /// Name of the document's visual scene.
    pub name: String,
}

impl Default for DaeOptions<'_> {
    fn default() -> Self {
        Self {
            texture_dir: "textures".to_string(),
            include: None,
            name: "SketchUp model".to_string(),
        }
    }
}

const FIXED_TIMESTAMP: &str = "1970-01-01T00:00:00Z";

const NCNAME_START: [(u32, u32); 14] = [
    (0x41, 0x5A),
    (0x5F, 0x5F),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0xFF),
    (0x0401, 0x040C),
    (0x040E, 0x044F),
    (0x0451, 0x045C),
    (0x045E, 0x045F),
    (0x3041, 0x3094),
    (0x30A1, 0x30FA),
    (0x4E00, 0x9FA5),
    (0xAC00, 0xD7A3),
];

const NCNAME_CONT_EXTRA: [(u32, u32); 4] =
    [(0x2D, 0x2E), (0x30, 0x39), (0xB7, 0xB7), (0x30FC, 0x30FE)];

fn in_ranges(cp: u32, ranges: &[(u32, u32)]) -> bool {
    ranges.iter().any(|&(lo, hi)| (lo..=hi).contains(&cp))
}

fn strip_invalid_xml(input: &str) -> String {
    input
        .chars()
        .filter(|&ch| {
            let cp = u32::from(ch);
            !(cp <= 0x1F && cp != 0x09 && cp != 0x0A && cp != 0x0D)
        })
        .collect()
}

/// Escapes element text for XML 1.0, stripping forbidden C0 control characters.
pub fn dae_xml_text(value: &str) -> String {
    let cleaned = strip_invalid_xml(value);
    let mut out = String::with_capacity(cleaned.len());
    for ch in cleaned.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            _ => out.push(ch),
        }
    }
    out
}

/// Escapes an attribute value for XML 1.0, stripping forbidden C0 control characters.
pub fn dae_xml_attr(value: &str) -> String {
    let text = dae_xml_text(value);
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("&quot;"),
            '\n' => out.push_str("&#10;"),
            '\r' => out.push_str("&#13;"),
            '\t' => out.push_str("&#9;"),
            _ => out.push(ch),
        }
    }
    out
}

/// Sanitizes a COLLADA `name` attribute to a valid XML Schema 1.0 `xs:NCName`.
pub fn dae_ncname(value: &str, fallback: &str) -> String {
    let text = strip_invalid_xml(value);
    if text.is_empty() {
        return fallback.to_string();
    }
    let mut chars: Vec<char> = text
        .chars()
        .map(|ch| {
            let cp = u32::from(ch);
            if in_ranges(cp, &NCNAME_START) || in_ranges(cp, &NCNAME_CONT_EXTRA) {
                ch
            } else {
                '_'
            }
        })
        .collect();
    if !in_ranges(u32::from(chars[0]), &NCNAME_START) {
        chars.insert(0, '_');
    }
    chars.into_iter().collect()
}

fn fmt_float(v: f64) -> String {
    if v == 0.0 {
        return "0".to_string();
    }
    let r = round6(v);
    if r == 0.0 {
        return "0".to_string();
    }
    let mut s = format!("{r:.6}");
    while s.ends_with('0') {
        s.pop();
    }
    if s.ends_with('.') {
        s.pop();
    }
    if s.is_empty() || s == "-0" {
        "0".to_string()
    } else {
        s
    }
}

fn fmt_floats(values: &[f64]) -> String {
    let mut out = String::with_capacity(values.len() * 8);
    for (i, &v) in values.iter().enumerate() {
        if i > 0 {
            out.push(' ');
        }
        out.push_str(&fmt_float(v));
    }
    out
}

fn effect_xml(mid: &str, mat: Option<&GltfMaterial>, image_id: Option<&str>) -> String {
    let [r, g, b, a] = mat
        .map(|m| m.pbr_metallic_roughness.base_color_factor)
        .unwrap_or([0.8, 0.8, 0.8, 1.0]);

    let (params, diffuse) = if let Some(img) = image_id {
        (
            format!(
                "<newparam sid=\"{img}-surface\"><surface type=\"2D\"><init_from>{img}</init_from></surface></newparam><newparam sid=\"{img}-sampler\"><sampler2D><source>{img}-surface</source></sampler2D></newparam>"
            ),
            format!("<texture texture=\"{img}-sampler\" texcoord=\"UVSET0\"/>"),
        )
    } else {
        (
            String::new(),
            format!("<color>{} 1</color>", fmt_floats(&[r, g, b])),
        )
    };

    let transparent = if a < 0.999 {
        format!(
            "<transparent opaque=\"A_ONE\"><color>1 1 1 {}</color></transparent><transparency><float>1</float></transparency>",
            fmt_float(a)
        )
    } else {
        String::new()
    };

    let double_sided = if mat.is_some_and(|m| m.double_sided) {
        "<extra><technique profile=\"GOOGLEEARTH\"><double_sided>1</double_sided></technique></extra>"
    } else {
        ""
    };

    format!(
        "<effect id=\"{mid}-fx\"><profile_COMMON>{params}<technique sid=\"COMMON\"><lambert><diffuse>{diffuse}</diffuse>{transparent}</lambert></technique></profile_COMMON>{double_sided}</effect>"
    )
}

#[derive(Default)]
struct MaterialGroup {
    pos: Vec<f64>,
    nor: Vec<f64>,
    uv: Vec<f64>,
    idx: Vec<u64>,
}

/// Builds a COLLADA 1.4.1 document for a baked [`Scene`]: one `<geometry>` per
/// material, Z-up, in metres, with per-vertex normals and texture coordinates.
pub fn to_dae(scene: &Scene, options: &DaeOptions<'_>) -> DaeDocument {
    let mut groups: BTreeMap<usize, MaterialGroup> = BTreeMap::new();
    for prim in &scene.glb_primitives {
        if let Some(filter) = options.include {
            if !filter(prim, scene.mesh_index.get(&prim.geom_name)) {
                continue;
            }
        }
        let count = prim.positions.len() / 3;
        if prim.indices.is_empty() || count == 0 {
            continue;
        }
        let group = groups.entry(prim.material_index).or_default();
        let base = (group.pos.len() / 3) as u64;
        let has_nor = prim.normals.len() == prim.positions.len();
        let has_uv = prim.uvs.len() == 2 * count;

        let positions = crate::scene::world_positions(prim);
        for i in 0..count {
            let x = positions[3 * i];
            let y = positions[3 * i + 1];
            let z = positions[3 * i + 2];
            group.pos.extend_from_slice(&[x, -z, y]);

            if has_nor {
                let nx = f64::from(prim.normals[3 * i]);
                let ny = f64::from(prim.normals[3 * i + 1]);
                let nz = f64::from(prim.normals[3 * i + 2]);
                group.nor.extend_from_slice(&[nx, -nz, ny]);
            } else {
                group.nor.extend_from_slice(&[0.0, 0.0, 1.0]);
            }

            if has_uv {
                group.uv.extend_from_slice(&[
                    f64::from(prim.uvs[2 * i]),
                    f64::from(prim.uvs[2 * i + 1]),
                ]);
            } else {
                group.uv.extend_from_slice(&[0.0, 0.0]);
            }
        }

        group
            .idx
            .extend(prim.indices.iter().map(|&idx| base + u64::from(idx)));
    }

    let stripped = options.texture_dir.trim_matches('/');
    let prefix = if stripped.is_empty() {
        String::new()
    } else {
        format!("{stripped}/")
    };

    let mut images: BTreeMap<usize, String> = BTreeMap::new();
    let mut textures: BTreeMap<String, ByteBuffer> = BTreeMap::new();
    let mut effects = Vec::new();
    let mut materials = Vec::new();
    let mut geometries = Vec::new();
    let mut nodes = Vec::new();
    let mut triangles = 0usize;
    let mut lo = [f64::INFINITY; 3];
    let mut hi = [f64::NEG_INFINITY; 3];

    for (mi, group) in groups {
        let mat = scene.gltf_materials.get(mi);
        let mid = format!("material{mi}");
        let raw_name = mat
            .map(|m| m.name.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or(&mid);
        let label = dae_ncname(raw_name, &mid);

        let mut image_id: Option<String> = None;
        if let Some(ti) = mat.and_then(|m| m.pbr_metallic_roughness.base_color_texture) {
            if let Some(texture) = scene.textures.get(ti) {
                let ext = match texture.mime_type.as_str() {
                    "image/png" => "png",
                    "image/jpeg" => "jpg",
                    other => other.rsplit('/').next().unwrap_or(other),
                };
                let id_str = format!("image{ti}");
                images.entry(ti).or_insert_with(|| {
                    let rel_path = format!("{prefix}texture{ti}.{ext}");
                    textures.insert(rel_path.clone(), texture.data.clone());
                    format!(
                        "<image id=\"{id_str}\"><init_from>{}</init_from></image>",
                        dae_xml_text(&rel_path)
                    )
                });
                image_id = Some(id_str);
            }
        }

        effects.push(effect_xml(&mid, mat, image_id.as_deref()));
        materials.push(format!(
            "<material id=\"{mid}\" name=\"{label}\"><instance_effect url=\"#{mid}-fx\"/></material>"
        ));

        for v in group.pos.as_chunks::<3>().0 {
            for axis in 0..3 {
                lo[axis] = lo[axis].min(v[axis]);
                hi[axis] = hi[axis].max(v[axis]);
            }
        }

        let n_vert = group.pos.len() / 3;
        let n_tri = group.idx.len() / 3;
        triangles += n_tri;
        let gid = format!("geometry{mi}");
        let xyz =
            "<param name=\"X\" type=\"float\"/><param name=\"Y\" type=\"float\"/><param name=\"Z\" type=\"float\"/>";
        let (uv_source, uv_input) = if image_id.is_some() {
            (
                format!(
                    "<source id=\"{gid}-uv\"><float_array id=\"{gid}-uv-array\" count=\"{}\">{}</float_array><technique_common><accessor source=\"#{gid}-uv-array\" count=\"{n_vert}\" stride=\"2\"><param name=\"S\" type=\"float\"/><param name=\"T\" type=\"float\"/></accessor></technique_common></source>",
                    group.uv.len(),
                    fmt_floats(&group.uv)
                ),
                format!("<input semantic=\"TEXCOORD\" source=\"#{gid}-uv\" offset=\"0\" set=\"0\"/>"),
            )
        } else {
            (String::new(), String::new())
        };

        let mut idx_str = String::with_capacity(group.idx.len() * 4);
        for (i, &val) in group.idx.iter().enumerate() {
            if i > 0 {
                idx_str.push(' ');
            }
            idx_str.push_str(&val.to_string());
        }

        geometries.push(format!(
            "<geometry id=\"{gid}\" name=\"{label}\"><mesh><source id=\"{gid}-position\"><float_array id=\"{gid}-position-array\" count=\"{}\">{}</float_array><technique_common><accessor source=\"#{gid}-position-array\" count=\"{n_vert}\" stride=\"3\">{xyz}</accessor></technique_common></source><source id=\"{gid}-normal\"><float_array id=\"{gid}-normal-array\" count=\"{}\">{}</float_array><technique_common><accessor source=\"#{gid}-normal-array\" count=\"{n_vert}\" stride=\"3\">{xyz}</accessor></technique_common></source>{uv_source}<vertices id=\"{gid}-vertices\"><input semantic=\"POSITION\" source=\"#{gid}-position\"/></vertices><triangles material=\"{mid}\" count=\"{n_tri}\"><input semantic=\"VERTEX\" source=\"#{gid}-vertices\" offset=\"0\"/><input semantic=\"NORMAL\" source=\"#{gid}-normal\" offset=\"0\"/>{uv_input}<p>{idx_str}</p></triangles></mesh></geometry>",
            group.pos.len(),
            fmt_floats(&group.pos),
            group.nor.len(),
            fmt_floats(&group.nor)
        ));

        let bind_uv = if image_id.is_some() {
            "<bind_vertex_input semantic=\"UVSET0\" input_semantic=\"TEXCOORD\" input_set=\"0\"/>"
        } else {
            ""
        };
        nodes.push(format!(
            "<node id=\"node{mi}\" name=\"{label}\"><instance_geometry url=\"#{gid}\"><bind_material><technique_common><instance_material symbol=\"{mid}\" target=\"#{mid}\">{bind_uv}</instance_material></technique_common></bind_material></instance_geometry></node>"
        ));
    }

    let images_xml = if images.is_empty() {
        String::new()
    } else {
        let mut s = String::from("<library_images>");
        for img in images.values() {
            s.push_str(img);
        }
        s.push_str("</library_images>");
        s
    };

    let scene_body = if nodes.is_empty() {
        String::new()
    } else {
        format!(
            "<library_effects>{}</library_effects><library_materials>{}</library_materials><library_geometries>{}</library_geometries><library_visual_scenes><visual_scene id=\"scene\" name=\"{}\">{}</visual_scene></library_visual_scenes><scene><instance_visual_scene url=\"#scene\"/></scene>",
            effects.concat(),
            materials.concat(),
            geometries.concat(),
            dae_ncname(&options.name, "_"),
            nodes.concat()
        )
    };

    let xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<COLLADA xmlns=\"http://www.collada.org/2005/11/COLLADASchema\" version=\"1.4.1\"><asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor><created>{FIXED_TIMESTAMP}</created><modified>{FIXED_TIMESTAMP}</modified><unit name=\"meter\" meter=\"1\"/><up_axis>Z_UP</up_axis></asset>{images_xml}{scene_body}</COLLADA>\n"
    );

    let bounds = if triangles > 0 { Some((lo, hi)) } else { None };
    DaeDocument {
        xml,
        textures,
        triangle_count: triangles,
        bounds,
    }
}

/// Writes a baked [`Scene`] to a COLLADA `.dae` file and its companion textures.
pub fn export_dae(
    scene: &Scene,
    output_path: impl AsRef<Path>,
    options: &DaeOptions<'_>,
) -> io::Result<DaeDocument> {
    let out = output_path.as_ref();
    let stem = out
        .file_stem()
        .and_then(|s| s.to_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("model")
        .to_string();
    let effective = DaeOptions {
        texture_dir: options.texture_dir.clone(),
        include: options.include,
        name: stem,
    };
    let doc = to_dae(scene, &effective);
    if let Some(parent) = out.parent().filter(|p| !p.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)?;
    }
    std::fs::write(out, doc.xml.as_bytes())?;
    let base_dir = out
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    for (rel, data) in &doc.textures {
        let target = base_dir.join(rel);
        if let Some(target_parent) = target.parent().filter(|p| !p.as_os_str().is_empty()) {
            std::fs::create_dir_all(target_parent)?;
        }
        std::fs::write(target, data)?;
    }
    Ok(doc)
}
