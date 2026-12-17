//! WebAssembly entry points for the viewer. No wasm-bindgen: the page calls
//! these raw exports and reads the result straight out of linear memory.
//!
//! Protocol:
//! 1. JS calls `alloc(len)`, copies the .skp bytes in, calls `load(ptr, len)`.
//! 2. `load` returns 0 on success, 1 on failure. Either way `json_ptr/json_len`
//!    then describe a UTF-8 JSON document (the scene header, or `{"error":..}`)
//!    and `bin_ptr/bin_len` a binary blob the header's offsets point into.
//! 3. JS frees the input with `dealloc(ptr, len)`. The result lives until the
//!    next `load`.

use std::cell::RefCell;
use std::fmt::Write as _;

use openskp::{build_scene, parse_skp, Color3, ParseOptions, Scene, SkpModel, Vec3, ViewCamera};

#[derive(Default)]
struct Output {
    json: String,
    bin: Vec<u8>,
}

thread_local! {
    static OUTPUT: RefCell<Output> = RefCell::new(Output::default());
}

#[no_mangle]
pub extern "C" fn alloc(len: usize) -> *mut u8 {
    let mut buf = Vec::<u8>::with_capacity(len);
    let ptr = buf.as_mut_ptr();
    std::mem::forget(buf);
    ptr
}

/// # Safety
/// `ptr`/`len` must come from a previous `alloc(len)`.
#[no_mangle]
pub unsafe extern "C" fn dealloc(ptr: *mut u8, len: usize) {
    drop(Vec::from_raw_parts(ptr, 0, len));
}

/// # Safety
/// `ptr` must point to `len` initialised bytes obtained from `alloc`.
#[no_mangle]
pub unsafe extern "C" fn load(ptr: *const u8, len: usize) -> u32 {
    let data = std::slice::from_raw_parts(ptr, len);
    // Release the previous result before parsing so two large files loaded in
    // sequence do not both sit in the unshrinkable wasm linear memory.
    OUTPUT.with(|o| *o.borrow_mut() = Output::default());
    let (out, status) = match convert(data) {
        Ok(out) => (out, 0),
        Err(msg) => {
            let mut json = String::from("{\"error\":");
            push_str(&mut json, &msg);
            json.push('}');
            (
                Output {
                    json,
                    bin: Vec::new(),
                },
                1,
            )
        }
    };
    OUTPUT.with(|o| *o.borrow_mut() = out);
    status
}

#[no_mangle]
pub extern "C" fn json_ptr() -> *const u8 {
    OUTPUT.with(|o| o.borrow().json.as_ptr())
}

#[no_mangle]
pub extern "C" fn json_len() -> usize {
    OUTPUT.with(|o| o.borrow().json.len())
}

#[no_mangle]
pub extern "C" fn bin_ptr() -> *const u8 {
    OUTPUT.with(|o| o.borrow().bin.as_ptr())
}

#[no_mangle]
pub extern "C" fn bin_len() -> usize {
    OUTPUT.with(|o| o.borrow().bin.len())
}

/// The small part of the parsed document the viewer header needs.
///
/// Keeping this instead of `&SkpModel` lets `convert` drop the full DOM before
/// `build_scene` allocates its triangle buffers, which matters on wasm32 where
/// linear memory cannot shrink.
struct ViewerMetadata {
    version: String,
    units: Option<String>,
    definitions: usize,
    faces: usize,
    edges: usize,
    instances: usize,
    materials: usize,
    layers: Vec<ViewerLayer>,
    camera: Option<ViewCamera>,
    pages: Vec<ViewerPage>,
}

struct ViewerLayer {
    name: String,
    hidden: bool,
    color: Color3,
}

struct ViewerPage {
    name: String,
    eye: Option<Vec3>,
    target: Option<Vec3>,
    up: Option<Vec3>,
    fov: f64,
}

fn extract_metadata(model: &SkpModel) -> ViewerMetadata {
    let (mut faces, mut edges, mut instances) = (0usize, 0usize, 0usize);
    for definition in model.definitions.values() {
        faces += definition.faces.len();
        edges += definition.edges.len();
        instances += definition.instances.len();
    }
    let root = model.root();
    faces += root.faces.len();
    edges += root.edges.len();
    instances += root.instances.len();
    ViewerMetadata {
        version: model.version.clone(),
        units: model.units.clone(),
        definitions: model.definitions.len(),
        faces,
        edges,
        instances,
        materials: model.materials.len(),
        layers: model
            .layers
            .iter()
            .map(|layer| ViewerLayer {
                name: layer.name.clone(),
                hidden: layer.hidden,
                color: layer.color,
            })
            .collect(),
        camera: model.camera,
        pages: model
            .pages
            .iter()
            .map(|page| ViewerPage {
                name: page.name.clone(),
                eye: page.eye,
                target: page.target,
                up: page.up,
                fov: page.fov,
            })
            .collect(),
    }
}

fn convert(data: &[u8]) -> Result<Output, String> {
    let opts = ParseOptions::default();
    let meta = {
        let model = parse_skp(data, &opts).map_err(|e| e.to_string())?;
        extract_metadata(&model)
    };
    let scene = build_scene(data, &opts).map_err(|e| e.to_string())?;
    Ok(pack(&meta, scene))
}

fn align4(len: usize) -> usize {
    len.saturating_add(3) & !3
}

/// Number of f32 values written for all loose-edge line segments.
fn curve_line_float_count(scene: &Scene) -> usize {
    let mut total = 0usize;
    for curve in &scene.curve_sets {
        let points = curve.points_m.len();
        let segments = if curve.closed {
            points
        } else {
            points.saturating_sub(1)
        };
        total = total.saturating_add(segments.saturating_mul(6));
    }
    total
}

fn estimate_bin_size(scene: &Scene) -> usize {
    let mut total = 0usize;
    for texture in &scene.textures {
        total = total.saturating_add(align4(texture.data.len()));
    }
    for primitive in &scene.glb_primitives {
        total = total.saturating_add(primitive.positions.len().saturating_mul(4));
        total = total.saturating_add(primitive.normals.len().saturating_mul(4));
        total = total.saturating_add(primitive.indices.len().saturating_mul(4));
        if primitive.uvs.len() * 3 == primitive.positions.len() * 2 && !primitive.uvs.is_empty() {
            total = total.saturating_add(primitive.uvs.len().saturating_mul(4));
        }
    }
    total.saturating_add(curve_line_float_count(scene).saturating_mul(4))
}

fn estimate_json_capacity(meta: &ViewerMetadata, scene: &Scene) -> usize {
    let mut total = 4096usize;
    total = total.saturating_add(meta.version.len());
    if let Some(units) = &meta.units {
        total = total.saturating_add(units.len());
    }
    for layer in &meta.layers {
        total = total.saturating_add(layer.name.len()).saturating_add(96);
    }
    for texture in &scene.textures {
        total = total
            .saturating_add(texture.mime_type.len())
            .saturating_add(96);
    }
    for material in &scene.gltf_materials {
        total = total
            .saturating_add(material.name.len())
            .saturating_add(160);
    }
    for primitive in &scene.glb_primitives {
        total = total
            .saturating_add(primitive.geom_name.len())
            .saturating_add(256);
    }
    for curve in &scene.curve_sets {
        total = total.saturating_add(curve.layer.len()).saturating_add(96);
    }
    if meta.camera.is_some() {
        total = total.saturating_add(192);
    }
    for page in &meta.pages {
        total = total.saturating_add(page.name.len()).saturating_add(192);
    }
    total
}

/// Appends a 4-byte-aligned slice to the blob and returns its byte offset.
fn push_f32(bin: &mut Vec<u8>, values: &[f32]) -> usize {
    let off = bin.len();
    for v in values {
        bin.extend_from_slice(&v.to_le_bytes());
    }
    off
}

fn push_u32(bin: &mut Vec<u8>, values: &[u32]) -> usize {
    let off = bin.len();
    for v in values {
        bin.extend_from_slice(&v.to_le_bytes());
    }
    off
}

fn push_bytes(bin: &mut Vec<u8>, bytes: &[u8]) -> usize {
    let off = bin.len();
    bin.extend_from_slice(bytes);
    bin.resize(bin.len().next_multiple_of(4), 0);
    off
}

fn pack(meta: &ViewerMetadata, mut scene: Scene) -> Output {
    let mut bin = Vec::with_capacity(estimate_bin_size(&scene));
    let mut j = String::with_capacity(estimate_json_capacity(meta, &scene));
    j.push('{');

    j.push_str("\"version\":");
    push_str(&mut j, &meta.version);
    j.push_str(",\"units\":");
    match &meta.units {
        Some(u) => push_str(&mut j, u),
        None => j.push_str("null"),
    }

    let triangles: usize = scene
        .glb_primitives
        .iter()
        .filter(|p| !p.unpainted_back)
        .map(|p| p.indices.len() / 3)
        .sum();
    let _ = write!(
        j,
        ",\"stats\":{{\"definitions\":{},\"faces\":{},\"edges\":{},\"instances\":{},\"triangles\":{triangles},\"materials\":{}}}",
        meta.definitions, meta.faces, meta.edges, meta.instances, meta.materials
    );

    j.push_str(",\"layers\":[");
    for (i, l) in meta.layers.iter().enumerate() {
        if i > 0 {
            j.push(',');
        }
        j.push_str("{\"name\":");
        push_str(&mut j, &l.name);
        let hidden = scene.layer_hidden.get(&l.name).copied().unwrap_or(l.hidden);
        let _ = write!(
            j,
            ",\"hidden\":{hidden},\"color\":[{},{},{}]}}",
            l.color[0], l.color[1], l.color[2]
        );
    }
    j.push(']');

    j.push_str(",\"textures\":[");
    for (i, t) in std::mem::take(&mut scene.textures).into_iter().enumerate() {
        if i > 0 {
            j.push(',');
        }
        let off = push_bytes(&mut bin, &t.data);
        j.push_str("{\"mime\":");
        push_str(&mut j, &t.mime_type);
        let _ = write!(j, ",\"offset\":{off},\"length\":{}}}", t.data.len());
    }
    j.push(']');

    j.push_str(",\"materials\":[");
    for (i, m) in std::mem::take(&mut scene.gltf_materials)
        .into_iter()
        .enumerate()
    {
        if i > 0 {
            j.push(',');
        }
        let pbr = &m.pbr_metallic_roughness;
        let c = if pbr.base_color_texture.is_some() && !m.colorized {
            [1.0, 1.0, 1.0, pbr.base_color_factor[3]]
        } else {
            pbr.base_color_factor
        };
        j.push_str("{\"name\":");
        push_str(&mut j, &m.name);
        let _ = write!(
            j,
            ",\"color\":[{},{},{},{}],\"texture\":",
            c[0], c[1], c[2], c[3]
        );
        match pbr.base_color_texture {
            Some(t) => {
                let _ = write!(j, "{t}");
            }
            None => j.push_str("null"),
        }
        let _ = write!(j, ",\"doubleSided\":{}}}", m.double_sided);
    }
    j.push(']');

    j.push_str(",\"primitives\":[");
    for (i, p) in std::mem::take(&mut scene.glb_primitives)
        .into_iter()
        .enumerate()
    {
        if i > 0 {
            j.push(',');
        }
        let layer = scene
            .mesh_index
            .get(&p.geom_name)
            .map(|m| m.layer.as_str())
            .unwrap_or("");
        let pos = push_f32(&mut bin, &p.positions);
        let nrm = push_f32(&mut bin, &p.normals);
        let idx = push_u32(&mut bin, &p.indices);
        j.push_str("{\"name\":");
        push_str(&mut j, &p.geom_name);
        j.push_str(",\"layer\":");
        push_str(&mut j, layer);
        let _ = write!(
            j,
            ",\"material\":{},\"vertexCount\":{},\"positions\":{pos},\"normals\":{nrm},\"indices\":{idx},\"indexCount\":{},\"origin\":[{},{},{}]",
            p.material_index,
            p.positions.len() / 3,
            p.indices.len(),
            p.origin[0],
            p.origin[1],
            p.origin[2]
        );
        if p.uvs.len() * 3 == p.positions.len() * 2 && !p.uvs.is_empty() {
            let uv = push_f32(&mut bin, &p.uvs);
            let _ = write!(j, ",\"uvs\":{uv}");
        }
        j.push('}');
    }
    j.push(']');

    // Loose edges as one line list: [x0,y0,z0, x1,y1,z1, ...] segment pairs.
    // Write straight into `bin` instead of building an intermediate Vec<f32>.
    let lines_off = bin.len();
    let curve_set_count = scene.curve_sets.len();
    let mut line_layers =
        String::with_capacity(curve_set_count.saturating_mul(64).saturating_add(2));
    line_layers.push('[');
    for (i, c) in std::mem::take(&mut scene.curve_sets)
        .into_iter()
        .enumerate()
    {
        let start = (bin.len() - lines_off) / 12;
        let n = c.points_m.len();
        let segs = if c.closed { n } else { n.saturating_sub(1) };
        for s in 0..segs {
            for p in [c.points_m[s], c.points_m[(s + 1) % n]] {
                for v in p {
                    bin.extend_from_slice(&(v as f32).to_le_bytes());
                }
            }
        }
        if i > 0 {
            line_layers.push(',');
        }
        line_layers.push_str("{\"layer\":");
        push_str(&mut line_layers, &c.layer);
        let _ = write!(line_layers, ",\"first\":{start},\"count\":{}}}", segs * 2);
    }
    line_layers.push(']');
    let line_vertices = (bin.len() - lines_off) / 12;
    let _ = write!(
        j,
        ",\"lines\":{{\"positions\":{lines_off},\"vertexCount\":{line_vertices},\"runs\":{line_layers}}}"
    );

    // Saved scenes (pages) and the model camera, converted to the viewer's
    // frame: SketchUp inches Z-up -> metres Y-up, same as the meshes.
    j.push_str(",\"camera\":");
    match &meta.camera {
        Some(c) => push_camera(&mut j, "Model camera", c.eye, c.target, c.up, c.fov),
        None => j.push_str("null"),
    }
    j.push_str(",\"pages\":[");
    let mut first = true;
    for p in &meta.pages {
        if let (Some(eye), Some(target)) = (p.eye, p.target) {
            if !first {
                j.push(',');
            }
            first = false;
            push_camera(
                &mut j,
                &p.name,
                eye,
                target,
                p.up.unwrap_or([0.0, 0.0, 1.0]),
                p.fov,
            );
        }
    }
    j.push(']');

    j.push('}');
    Output { json: j, bin }
}

fn to_view(v: Vec3) -> [f64; 3] {
    const M: f64 = 0.0254;
    [v[0] * M, v[2] * M, -v[1] * M]
}

fn push_camera(j: &mut String, name: &str, eye: Vec3, target: Vec3, up: Vec3, fov: f64) {
    let (e, t) = (to_view(eye), to_view(target));
    // Direction vectors only rotate.
    let u = [up[0], up[2], -up[1]];
    j.push_str("{\"name\":");
    push_str(j, name);
    let fov = if fov.is_finite() && fov > 1.0 {
        fov
    } else {
        35.0
    };
    let _ = write!(
        j,
        ",\"eye\":[{},{},{}],\"target\":[{},{},{}],\"up\":[{},{},{}],\"fov\":{fov}}}",
        num(e[0]),
        num(e[1]),
        num(e[2]),
        num(t[0]),
        num(t[1]),
        num(t[2]),
        num(u[0]),
        num(u[1]),
        num(u[2])
    );
}

/// JSON has no NaN/Infinity.
fn num(v: f64) -> f64 {
    if v.is_finite() {
        v
    } else {
        0.0
    }
}

fn push_str(out: &mut String, s: &str) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

#[cfg(test)]
mod tests {
    use super::convert;

    fn fnv64(bytes: &[u8]) -> u64 {
        let mut hash = 0xcbf4_9d1c_9d5d_c4f7u64;
        for &byte in bytes {
            hash ^= u64::from(byte);
            hash = hash.wrapping_mul(0x0000_0100_0000_01b3);
        }
        hash
    }

    /// Why: dropping the parsed SkpModel before build_scene must not alter the
    /// viewer's JSON header or binary geometry/texture blob. These fixtures
    /// cover layers, scenes, a textured component instance and colorized
    /// textures; the golden hashes and lengths pin the exact old output while
    /// the metadata/pre-allocation refactor changes the allocation lifecycle.
    #[test]
    fn viewer_output_stable() {
        let cases = [
            (
                "annotation_layers_vff.skp",
                0x9d77_ba3a_cafe_b5cdu64,
                0x5097_bbfe_f4bb_c9a4u64,
                1195usize,
                304usize,
            ),
            (
                "classic_scenes_2018.skp",
                0x9048_0767_be5c_953cu64,
                0xd613_1b83_56b4_9323u64,
                1380,
                1824,
            ),
            (
                "instance_textured_paint_2021.skp",
                0x890b_6897_b56f_f15au64,
                0xe1c9_d1c5_1538_8bc6u64,
                3054,
                1788,
            ),
            (
                "sdk_colorized_textures_2021.skp",
                0x3aa0_352f_808e_8a8eu64,
                0xdb23_4ee1_9d32_ef68u64,
                2378,
                1888,
            ),
        ];
        for (name, json_hash, bin_hash, json_len, bin_len) in cases {
            let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../tests/fixtures")
                .join(name);
            let data = std::fs::read(&path).unwrap();
            let out = convert(&data).unwrap();
            assert_eq!(out.json.len(), json_len, "{name}: JSON length changed");
            assert_eq!(out.bin.len(), bin_len, "{name}: binary length changed");
            assert_eq!(
                fnv64(out.json.as_bytes()),
                json_hash,
                "{name}: JSON content changed"
            );
            assert_eq!(fnv64(&out.bin), bin_hash, "{name}: binary content changed");
        }
    }

    /// Why: The capacity estimates are an optimization only; they must never
    /// under-allocate the binary blob or shrink the JSON buffer below what pack
    /// actually writes.
    #[test]
    fn estimates_match_packed_sizes() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../tests/fixtures/instance_textured_paint_2021.skp");
        let data = std::fs::read(path).unwrap();
        let opts = openskp::ParseOptions::default();
        let meta = {
            let model = openskp::parse_skp(&data, &opts).unwrap();
            super::extract_metadata(&model)
        };
        let scene = openskp::build_scene(&data, &opts).unwrap();
        let bin_estimate = super::estimate_bin_size(&scene);
        let json_estimate = super::estimate_json_capacity(&meta, &scene);
        let out = super::pack(&meta, scene);
        assert_eq!(bin_estimate, out.bin.len());
        assert!(json_estimate >= out.json.len());
    }

    /// Why: the viewer must replace its previous JSON/binary output on every
    /// load rather than accumulating stale buffers in wasm linear memory. Two
    /// consecutive loads of the largest fixture must both publish exactly the
    /// bytes convert() produces and never reuse the earlier output.
    #[test]
    fn loading_twice_replaces_previous_output() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../tests/fixtures/coedge_orientation_regression.skp");
        let data = match std::fs::read(path) {
            Ok(data) => data,
            Err(e) => panic!("fixture must be readable: {e}"),
        };
        let expected = match convert(&data) {
            Ok(output) => output,
            Err(e) => panic!("fixture must convert: {e}"),
        };
        let expected_json_hash = fnv64(expected.json.as_bytes());
        let expected_bin_hash = fnv64(&expected.bin);
        for attempt in 0..2 {
            let status = unsafe { super::load(data.as_ptr(), data.len()) };
            assert_eq!(status, 0, "attempt {attempt}");
            let (json_ptr, json_len) = (super::json_ptr(), super::json_len());
            let (bin_ptr, bin_len) = (super::bin_ptr(), super::bin_len());
            assert_eq!(json_len, expected.json.len(), "attempt {attempt}");
            assert_eq!(bin_len, expected.bin.len(), "attempt {attempt}");
            let json = unsafe { std::slice::from_raw_parts(json_ptr, json_len) };
            let bin = unsafe { std::slice::from_raw_parts(bin_ptr, bin_len) };
            assert_eq!(fnv64(json), expected_json_hash, "attempt {attempt}");
            assert_eq!(fnv64(bin), expected_bin_hash, "attempt {attempt}");
        }
    }
}
