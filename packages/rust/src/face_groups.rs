//! Local-space face grouping shared by the baked (`scene_build.rs`) and
//! instanced (`instanced_scene_build.rs`) scene builders (`face_groups.hpp` /
//! `face_groups.cpp`).
//!
//! A definition's faces are grouped by resolved (color, double_sided, texture)
//! identity in DEFINITION-LOCAL space (inches, SketchUp Z-up): exactly what
//! the baked builder assembles just before applying an instance's world
//! matrix, and exactly what the instanced builder keeps local and puts on the
//! node instead. One implementation keeps the two paths agreeing on
//! triangulation, UV seams, normals and front/back handling.
//!
//! An unpainted face side inherits `fallback_material` (texture image, tile
//! size and opacity included) from an enclosing painted component or group;
//! when nothing up the instance path is painted, its color falls back to
//! `fallback_color` / `fallback_back_color`. Opacity is kept at full `f64`
//! precision alongside the 3-component RGB key, matching Python's
//! `_face_groups.py`.

use std::collections::{BTreeMap, HashMap};

use crate::errors::SkpParseError;
use crate::internal::{Error, GeometryBuilder, RawMaterial, RawParsed};
use crate::model::{ByteBuffer, CoEdge, EntityId, Vec3};
use crate::observability::ParseStage;
use crate::scene::SceneTexture;
use crate::triangulator::triangulate_with;

/// Color key: (r, g, b).
pub type FaceColorKey = [i32; 3];

/// Canonical `f64` bit pattern for an opacity in `[0.0, 1.0]` with `-0.0`
/// normalized to `+0.0`.
pub fn transparency_bits(v: f64) -> u64 {
    if v == 0.0 {
        0.0f64.to_bits()
    } else {
        v.to_bits()
    }
}

/// A face group's identity. Ordered like the C++ `std::tie(color,
/// transparency, double_sided, texture_index, unpainted_back, colorized,
/// colorize_type, material_name, avg_rgb)` (an absent texture sorts first).
#[derive(Debug, Clone, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct GroupKey {
    pub color: FaceColorKey,
    pub transparency_bits: u64,
    pub double_sided: bool,
    /// The texture is part of the identity, not just the color: two different
    /// images can average to the same RGB.
    pub texture_index: Option<usize>,
    /// True for the reverse-wound back primitive of a face with no paint on
    /// either side when front and back fallback colours differ.
    pub unpainted_back: bool,
    pub colorized: bool,
    pub colorize_type: i32,
    pub material_name: String,
    pub avg_rgb: Option<[u8; 3]>,
}

impl Default for GroupKey {
    fn default() -> Self {
        Self {
            color: [0; 3],
            transparency_bits: 1.0f64.to_bits(),
            double_sided: false,
            texture_index: None,
            unpainted_back: false,
            colorized: false,
            colorize_type: 0,
            material_name: String::new(),
            avg_rgb: None,
        }
    }
}

impl GroupKey {
    /// The group's full-precision opacity in `[0.0, 1.0]`.
    pub fn transparency(&self) -> f64 {
        f64::from_bits(self.transparency_bits)
    }
}

/// A vertex is keyed by (source vertex id, u, v, quantized normal): UVs and
/// hard-edge normals are per-face, so a position shared by two faces that
/// disagree on texture mapping or face normal becomes two output vertices
/// instead of averaging normals across a hard edge (#850). The UV doubles are
/// stored as bits with `-0.0` folded into `0.0`, matching the C++ `std::map`'s
/// `<` equivalence.
pub type FaceVKey = (EntityId, u64, u64, i64, i64, i64);

fn quantize_normal(c: f64) -> i64 {
    if c.is_finite() && c.abs() <= 1e12 {
        (c * 1_000_000.0).round_ties_even() as i64
    } else {
        0
    }
}

fn vkey(id: EntityId, u: f64, v: f64, normal_key: (i64, i64, i64)) -> FaceVKey {
    let bits = |x: f64| if x == 0.0 { 0u64 } else { x.to_bits() };
    (
        id,
        bits(u),
        bits(v),
        normal_key.0,
        normal_key.1,
        normal_key.2,
    )
}

/// One group's local-space mesh. `verts`, `uvs` and `normals` (accumulated,
/// unnormalised) are aligned by output vertex index.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct Group {
    pub verts: Vec<Vec3>,
    pub uvs: Vec<[f32; 2]>,
    pub tris: Vec<[usize; 3]>,
    pub back_triangles: Vec<u32>,
    pub normals: Vec<Vec3>,
}

/// Build-time companion of [`Group`] carrying the per-vertex dedupe map.
/// Converting to `Group` drops the map before the scene builder allocates
/// primitives, so the map is never alive alongside the baked output.
#[derive(Default)]
struct GroupBuilder {
    verts: Vec<Vec3>,
    uvs: Vec<[f32; 2]>,
    tris: Vec<[usize; 3]>,
    back_triangles: Vec<u32>,
    normals: Vec<Vec3>,
    dedupe: HashMap<FaceVKey, usize>,
}

impl GroupBuilder {
    fn finish(self) -> Group {
        let Self {
            mut verts,
            mut uvs,
            mut tris,
            mut back_triangles,
            mut normals,
            dedupe,
        } = self;
        drop(dedupe);
        // Shrink after the incremental reserve()s, which otherwise leave
        // power-of-two spare capacity (e.g. 131,072 slots for 67,966
        // vertices) alive through the whole scene bake.
        verts.shrink_to_fit();
        uvs.shrink_to_fit();
        tris.shrink_to_fit();
        back_triangles.shrink_to_fit();
        normals.shrink_to_fit();
        Group {
            verts,
            uvs,
            tris,
            back_triangles,
            normals,
        }
    }
}

/// The material a face (or instance) material id names: by name first, then
/// by material folder.
pub fn find_material(parsed: &RawParsed, id: Option<EntityId>) -> Option<&RawMaterial> {
    let name = parsed.material_id_to_name.get(&id?)?;
    parsed
        .materials
        .get(name)
        .or_else(|| parsed.materials_by_folder.get(name))
        .map(|m| &**m)
}

/// A material's RGB color key.
pub fn material_color(material: Option<&RawMaterial>) -> Option<FaceColorKey> {
    let material = material?;
    Some([material.r, material.g, material.b])
}

/// A material's full-precision opacity in `[0.0, 1.0]`. Combines the RGBA
/// color record's alpha byte and the XML material's transparency; the
/// untouched one defaults to fully opaque.
pub fn material_transparency(material: Option<&RawMaterial>) -> f64 {
    let Some(material) = material else {
        return 1.0;
    };
    let color_alpha = f64::from(material.a.clamp(0, 255)) / 255.0;
    let mat_trans = if material.transparency.is_finite() {
        material.transparency.clamp(0.0, 1.0)
    } else {
        1.0
    };
    let combined = color_alpha * mat_trans;
    if combined == 0.0 {
        0.0
    } else {
        combined
    }
}

/// The layer's color (or SketchUp's default grey).
pub fn default_color(parsed: &RawParsed, layer: &str) -> FaceColorKey {
    let color = parsed
        .layer_colors
        .get(layer)
        .copied()
        .unwrap_or([136, 136, 136]);
    [
        i32::from(color[0]),
        i32::from(color[1]),
        i32::from(color[2]),
    ]
}

/// Front and back face colours from the model's rendering options (`"style"`),
/// or `None` when `"tag"` is requested or the file carries no face colours.
pub fn unpainted_style_colors(
    parsed: &RawParsed,
    unpainted_faces: &str,
) -> Result<Option<(FaceColorKey, FaceColorKey)>, SkpParseError> {
    match unpainted_faces {
        "tag" => Ok(None),
        "style" => {
            let Some((f, b)) = parsed.face_colors else {
                return Ok(None);
            };
            Ok(Some((
                [i32::from(f[0]), i32::from(f[1]), i32::from(f[2])],
                [i32::from(b[0]), i32::from(b[1]), i32::from(b[2])],
            )))
        }
        other => Err(SkpParseError::at_stage(
            format!("unpainted_faces must be 'style' or 'tag', got {other:?}"),
            ParseStage::BuildScene,
        )),
    }
}

/// An image's MIME type from its magic bytes; `None` for anything glTF cannot
/// carry (glTF only allows PNG and JPEG).
pub fn sniff_image_mime(data: &[u8]) -> Option<&'static str> {
    if data.len() >= 3 && data[0] == 0xff && data[1] == 0xd8 && data[2] == 0xff {
        return Some("image/jpeg");
    }
    if data.len() >= 8 && data[..8] == [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] {
        return Some("image/png");
    }
    None
}

pub(crate) fn describe_image_format(data: &[u8], filename: &str) -> String {
    if data.starts_with(b"II*\x00") || data.starts_with(b"MM\x00*") {
        return "TIFF".to_owned();
    }
    if data.starts_with(b"BM") {
        return "BMP".to_owned();
    }
    if data.starts_with(b"GIF87a") || data.starts_with(b"GIF89a") {
        return "GIF".to_owned();
    }
    if data.len() >= 12 && &data[..4] == b"RIFF" && &data[8..12] == b"WEBP" {
        return "WebP".to_owned();
    }
    if data.starts_with(b"8BPS") {
        return "PSD".to_owned();
    }
    if data.starts_with(b"DDS ") {
        return "DDS".to_owned();
    }
    if data.starts_with(b"\x00\x00\x00\x0cjP  ") {
        return "JPEG 2000".to_owned();
    }
    let tail = &data[data.len().saturating_sub(26)..];
    if tail.windows(16).any(|w| w == b"TRUEVISION-XFILE") {
        return "TGA".to_owned();
    }
    let base = filename.rsplit(['/', '\\']).next().unwrap_or("");
    if let Some((_, ext)) = base.rsplit_once('.') {
        if !ext.is_empty() && ext.len() <= 5 {
            return ext.to_ascii_uppercase();
        }
    }
    "an unrecognized format".to_owned()
}

/// Real MIME type of a known non-PNG/JPEG texture format from its byte
/// signature (or TGA footer), or `None` when unrecognized.
pub(crate) fn original_image_mime(data: &[u8]) -> Option<&'static str> {
    match describe_image_format(data, "").as_str() {
        "TIFF" => Some("image/tiff"),
        "GIF" => Some("image/gif"),
        "BMP" => Some("image/bmp"),
        "TGA" => Some("image/x-tga"),
        "WebP" => Some("image/webp"),
        "PSD" => Some("image/vnd.adobe.photoshop"),
        "DDS" => Some("image/vnd.ms-dds"),
        "JPEG 2000" => Some("image/jp2"),
        _ => None,
    }
}

/// The scene's texture table, deduplicated by full byte content (the builders'
/// `texture_index_for`): the same image routinely backs several materials,
/// while equal-size PNGs/TIFFs share their 16-byte header and must stay
/// distinct. Checks `(ptr, len)` identity first so repeated face lookups stay
/// O(1).
#[derive(Debug, Clone, Default)]
pub struct TextureRegistry {
    pub textures: Vec<SceneTexture>,
    index_by_ptr: HashMap<(usize, usize), usize>,
    buckets: HashMap<u64, Vec<usize>>,
    options: crate::observability::ParseOptions,
    warned: HashMap<(String, String), ()>,
}

impl TextureRegistry {
    /// Creates a registry configured with the scene build's [`ParseOptions`].
    pub fn from_options(options: &crate::observability::ParseOptions) -> Self {
        Self {
            options: options.clone(),
            ..Self::default()
        }
    }

    fn warn_skipped(&mut self, material: &RawMaterial, data: &[u8]) {
        let Some(texture) = material.texture.as_ref() else {
            return;
        };
        let fmt = describe_image_format(data, &texture.filename);
        let warn_key = (material.name.clone(), fmt.clone());
        if self.warned.insert(warn_key, ()).is_some() {
            return;
        }
        let base = texture.filename.rsplit(['/', '\\']).next().unwrap_or("");
        let keepable = original_image_mime(data).is_some();
        let label = if material.name.is_empty() {
            "(unnamed)"
        } else {
            &material.name
        };
        let suffix = if base.is_empty() {
            String::new()
        } else {
            format!(" ({base})")
        };
        let hint = if keepable {
            " (pass original_textures: true to keep it in its own format)"
        } else {
            ""
        };
        crate::observability::emit_log(
            &self.options,
            crate::observability::LogLevel::Warning,
            &format!(
                "Texture of material '{label}'{suffix} is {fmt}, which a scene cannot carry \
                 (only PNG and JPEG): the material is built without its texture{hint}"
            ),
        );
    }

    /// The texture index for a material's image, registering it on first use;
    /// `None` when the material has no image the scene can carry.
    pub fn index_for(&mut self, material: Option<&RawMaterial>) -> Option<usize> {
        let material = material?;
        let texture = material.texture.as_ref()?;
        let data: &ByteBuffer = texture.data.as_ref()?;
        if data.is_empty() {
            return None;
        }
        let ptr_key = (data.as_ptr() as usize, data.len());
        if let Some(&found) = self.index_by_ptr.get(&ptr_key) {
            return Some(found);
        }
        let mut mime_type = sniff_image_mime(data);
        if mime_type.is_none() && self.options.original_textures {
            mime_type = original_image_mime(data);
        }
        let Some(mime_type) = mime_type else {
            self.warn_skipped(material, data);
            return None;
        };
        let mut hash = 14_695_981_039_346_656_037u64;
        for &b in data {
            hash ^= u64::from(b);
            hash = hash.wrapping_mul(1_099_511_628_211);
        }
        if let Some(bucket) = self.buckets.get(&hash) {
            for &cand in bucket {
                if self.textures[cand].data == *data {
                    self.index_by_ptr.insert(ptr_key, cand);
                    return Some(cand);
                }
            }
        }
        let idx = self.textures.len();
        self.textures.push(SceneTexture {
            data: data.clone(),
            mime_type: mime_type.to_owned(),
            filename: texture.filename.clone(),
        });
        self.buckets.entry(hash).or_default().push(idx);
        self.index_by_ptr.insert(ptr_key, idx);
        Some(idx)
    }
}

/// What [`build_local_face_groups`] needs from its caller besides the builder.
pub struct FaceGroupContext<'a> {
    pub texture_index_for: &'a mut dyn FnMut(Option<&RawMaterial>) -> Option<usize>,
    /// Color an unpainted face front falls back to (the instance's inherited
    /// paint color, the model's front face color, or the effective layer's color).
    pub fallback_color: FaceColorKey,
    /// Color an unpainted face back falls back to (`fallback_color` when `None`).
    pub fallback_back_color: Option<FaceColorKey>,
    /// Material painted on the enclosing group/component, inherited whole
    /// (texture, tile size, transparency) by any unpainted face side.
    pub fallback_material: Option<&'a RawMaterial>,
    /// When `true`, an unpainted face side resolves its own tag's colour before
    /// falling back to `fallback_color` / `fallback_back_color` (#697).
    pub use_face_tag_colors: bool,
    /// Whether faces carrying SketchUp's own "Hide" flag are emitted.
    pub include_hidden: bool,
    /// Emit each face once, double-sided, with its front side's paint.
    pub single_surface: bool,
}

const IDENTITY_UV_TRANSFORM: [f64; 9] = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];

fn uv_transforms_equal(a: Option<&[f64; 9]>, b: Option<&[f64; 9]>) -> bool {
    if a.is_none() && b.is_none() {
        return true;
    }
    a.unwrap_or(&IDENTITY_UV_TRANSFORM) == b.unwrap_or(&IDENTITY_UV_TRANSFORM)
}

fn tile_size(material: Option<&RawMaterial>) -> (f64, f64) {
    let (mut w, mut h) = (1.0, 1.0);
    if let Some(texture) = material.and_then(|m| m.texture.as_ref()) {
        if texture.x_scale > 1e-9 {
            w = texture.x_scale;
        }
        if texture.y_scale > 1e-9 {
            h = texture.y_scale;
        }
    }
    (w, h)
}

/// Inverse of a row-major 3x3 matrix (cofactor / adjugate); the identity when
/// singular.
pub fn invert_3x3(m: &[f64; 9]) -> [f64; 9] {
    let (a, b, c) = (m[0], m[1], m[2]);
    let (d, e, f) = (m[3], m[4], m[5]);
    let (g, h, i) = (m[6], m[7], m[8]);
    let det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    if det.abs() < 1e-12 {
        return [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
    }
    let inv_det = 1.0 / det;
    [
        (e * i - f * h) * inv_det,
        (c * h - b * i) * inv_det,
        (b * f - c * e) * inv_det,
        (f * g - d * i) * inv_det,
        (a * i - c * g) * inv_det,
        (c * d - a * f) * inv_det,
        (d * h - e * g) * inv_det,
        (b * g - a * h) * inv_det,
        (a * e - b * d) * inv_det,
    ]
}

/// Tilt sine below which a face counts as horizontal and its UV basis snaps
/// to the world axes (SDK-measured).
pub const UV_VERTICAL_TOLERANCE: f64 = 1e-3;

/// Face-plane basis (xr, yr) for UV projection from a unit face normal:
/// U = normalize(Z x n), V = n x U; horizontal faces use (X, Y), downward
/// ones (-X, +Y).
pub fn face_uv_basis(n: &Vec3) -> (Vec3, Vec3) {
    let cx = -n[1];
    let cy = n[0];
    let clen = (cx * cx + cy * cy).sqrt();
    if clen < UV_VERTICAL_TOLERANCE {
        let xr = if n[2] >= 0.0 {
            [1.0, 0.0, 0.0]
        } else {
            [-1.0, 0.0, 0.0]
        };
        return (xr, [0.0, 1.0, 0.0]);
    }
    let xr = [cx / clen, cy / clen, 0.0];
    let yr = [
        n[1] * xr[2] - n[2] * xr[1],
        n[2] * xr[0] - n[0] * xr[2],
        n[0] * xr[1] - n[1] * xr[0],
    ];
    (xr, yr)
}

/// UV basis of one side of a face with unit `normal`. The UVs of a projected
/// texture run in the plane it is projected from (`projection`, any length
/// but zero), not in the face's own plane (#954).
fn side_uv_basis(normal: &Vec3, projection: Option<&Vec3>) -> (Vec3, Vec3) {
    let Some(p) = projection else {
        return face_uv_basis(normal);
    };
    let length = (p[0] * p[0] + p[1] * p[1] + p[2] * p[2]).sqrt();
    face_uv_basis(&p.map(|v| v / length))
}

/// UV of local-space point `p` (inches) on a face with plane basis
/// (`xr`, `yr`), the inverted per-face uv_transform (or `None` for the
/// default projection) and the material's tile size.
pub fn compute_face_uv(
    p: &Vec3,
    xr: &Vec3,
    yr: &Vec3,
    inv: Option<&[f64; 9]>,
    tile_w: f64,
    tile_h: f64,
) -> (f64, f64) {
    let px = p[0] * xr[0] + p[1] * xr[1] + p[2] * xr[2];
    let py = p[0] * yr[0] + p[1] * yr[1] + p[2] * yr[2];
    let Some(inv) = inv else {
        return (px / tile_w, py / tile_h);
    };
    let u = px * inv[0] + py * inv[3] + inv[6];
    let v = px * inv[1] + py * inv[4] + inv[7];
    let mut q = px * inv[2] + py * inv[5] + inv[8];
    if q.abs() < 1e-12 {
        q = 1.0;
    }
    ((u / q) / tile_w, (v / q) / tile_h)
}

fn loop_vertices(lp: &[CoEdge], b: &GeometryBuilder) -> Vec<EntityId> {
    // At most one vertex per co-edge.
    let mut v: Vec<EntityId> = Vec::with_capacity(lp.len());
    for c in lp {
        let Some(edge) = b.edges.get(&c.edge_id) else {
            continue;
        };
        let id = if c.orientation == 1 { edge.0 } else { edge.1 };
        if let Some(id) = id {
            if v.last() != Some(&id) {
                v.push(id);
            }
        }
    }
    if v.len() > 1 && v.first() == v.last() {
        v.pop();
    }
    v
}

/// Groups a definition's faces by resolved material identity, in local space,
/// preserving first-encounter (face-order) group ordering to match Python's
/// insertion-ordered dict.
///
/// A face whose front and back resolve to the same material, or are both
/// unpainted with the same color, is emitted once with `double_sided` set;
/// a face whose sides differ is emitted as two single-sided triangle sets
/// (one normal-wound front, one reverse-wound back) so each side keeps its
/// own material and color.
///
/// Fails (`OutOfRange`, the C++ `map::at`) when a triangle references a
/// vertex the builder does not have.
pub fn build_local_face_groups(
    parsed: &RawParsed,
    b: &GeometryBuilder,
    ctx: &mut FaceGroupContext<'_>,
) -> Result<Vec<(GroupKey, Group)>, Error> {
    let mut groups: Vec<(GroupKey, GroupBuilder)> = Vec::new();
    let mut group_index: BTreeMap<GroupKey, usize> = BTreeMap::new();
    let fallback_back = ctx.fallback_back_color.unwrap_or(ctx.fallback_color);

    let fallback_ids: Vec<EntityId>;
    let face_ids: &[EntityId] = if !b.face_order.is_empty() {
        &b.face_order
    } else {
        fallback_ids = b.faces.keys().copied().collect();
        &fallback_ids
    };

    for fid in face_ids {
        let Some(f) = b.faces.get(fid) else {
            continue;
        };
        if !ctx.include_hidden && f.hidden {
            continue;
        }
        let front_mat = find_material(parsed, f.material_id).or(ctx.fallback_material);
        let back_mat = if ctx.single_surface {
            front_mat
        } else {
            find_material(parsed, f.back_material_id).or(ctx.fallback_material)
        };
        let face_fallback =
            if ctx.use_face_tag_colors && (front_mat.is_none() || back_mat.is_none()) {
                f.layer_id
                    .filter(|&id| id != 0)
                    .and_then(|id| parsed.layer_id_to_name.get(&id))
                    .filter(|name| !name.is_empty() && name.as_str() != "Layer0")
                    .map(|name| default_color(parsed, name))
            } else {
                None
            };
        let front = material_color(front_mat)
            .or(face_fallback)
            .unwrap_or(ctx.fallback_color);
        let back = material_color(back_mat)
            .or(face_fallback)
            .unwrap_or(fallback_back);

        let mut loops: Vec<Vec<EntityId>> = Vec::with_capacity(f.loops.len());
        for l in f.loops.iter() {
            let vertices = loop_vertices(l, b);
            if !vertices.is_empty() {
                loops.push(vertices);
            }
        }
        if loops.is_empty() {
            continue;
        }

        let triangles = triangulate_with(|id| b.vertices.get(&id).copied(), &loops, f.normal);

        let mut add_side = |key: GroupKey,
                            reverse: bool,
                            uv_transform: Option<&[f64; 9]>,
                            (xr, yr): (Vec3, Vec3),
                            tile_w: f64,
                            tile_h: f64|
         -> Result<(), Error> {
            let inv = uv_transform.map(invert_3x3);
            let group_idx = match group_index.get(&key) {
                Some(&idx) => idx,
                None => {
                    let idx = groups.len();
                    groups.push((key.clone(), GroupBuilder::default()));
                    group_index.insert(key, idx);
                    idx
                }
            };
            let group = &mut groups[group_idx].1;
            // Pre-size from this face: the triangle counts are exact and a
            // triangle typically contributes one new vertex, so
            // `triangles.len()` covers it while the vectors' own doubling
            // still handles a face whose triangles share no vertex.
            group.tris.reserve(triangles.len());
            group.verts.reserve(triangles.len());
            group.uvs.reserve(triangles.len());
            group.normals.reserve(triangles.len());
            group.dedupe.reserve(triangles.len());
            if reverse {
                group.back_triangles.reserve(triangles.len());
            }
            let side_normal = if reverse {
                [-f.normal[0], -f.normal[1], -f.normal[2]]
            } else {
                f.normal
            };
            let normal_key = (
                quantize_normal(side_normal[0]),
                quantize_normal(side_normal[1]),
                quantize_normal(side_normal[2]),
            );
            for &triangle in &triangles {
                let mut triangle = triangle;
                if reverse {
                    triangle.swap(1, 2);
                }
                let mut indices = [0usize; 3];
                for (slot, &id) in indices.iter_mut().zip(&triangle) {
                    let pos = *b.vertices.get(&id).ok_or_else(|| {
                        Error::out_of_range(format!("map::at: vertex {id} not found"))
                    })?;
                    let (u, v) = compute_face_uv(&pos, &xr, &yr, inv.as_ref(), tile_w, tile_h);
                    let index = *group
                        .dedupe
                        .entry(vkey(id, u, v, normal_key))
                        .or_insert_with(|| {
                            group.verts.push(pos);
                            group.uvs.push([u as f32, v as f32]);
                            group.normals.push([0.0; 3]);
                            group.verts.len() - 1
                        });
                    *slot = index;
                    for (sum, &axis) in group.normals[index].iter_mut().zip(&side_normal) {
                        *sum += axis;
                    }
                }
                if reverse {
                    let tri_idx = u32::try_from(group.tris.len()).map_err(|_| {
                        Error::out_of_range("face group exceeds u32 triangle index limit")
                    })?;
                    group.back_triangles.push(tri_idx);
                }
                group.tris.push(indices);
            }
            Ok(())
        };
        let front_raw_col = front_mat.is_some_and(|m| m.colorized);
        let front_raw_ctype = if front_raw_col {
            front_mat.map_or(0, |m| m.colorize_type)
        } else {
            0
        };
        let face_uv = f.uv.as_deref();
        let front_uv = face_uv.and_then(|u| u.transform.as_ref());
        let back_uv = face_uv.and_then(|u| u.transform_back.as_ref());
        let front_basis = side_uv_basis(&f.normal, face_uv.and_then(|u| u.projection.as_ref()));
        let back_basis = side_uv_basis(&f.normal, face_uv.and_then(|u| u.projection_back.as_ref()));
        let mut same_side = match (front_mat, back_mat) {
            (None, None) => front == back,
            (Some(fm), Some(bm)) => std::ptr::eq(fm, bm),
            _ => false,
        };
        if same_side
            && front_mat.is_some_and(|m| m.texture.is_some())
            && !(uv_transforms_equal(front_uv, back_uv) && front_basis == back_basis)
        {
            same_side = false;
        }
        same_side |= ctx.single_surface;
        let avg_rgb_for = |m: Option<&RawMaterial>, is_col: bool| -> Option<[u8; 3]> {
            if !is_col {
                return None;
            }
            let ac = m?.texture.as_ref()?.avg_color?;
            Some([ac[0], ac[1], ac[2]])
        };
        if same_side {
            let (tw, th) = tile_size(front_mat);
            let tex = (ctx.texture_index_for)(front_mat);
            let col = tex.is_some() && front_raw_col;
            let key = GroupKey {
                color: front,
                transparency_bits: transparency_bits(material_transparency(front_mat)),
                double_sided: true,
                texture_index: tex,
                unpainted_back: false,
                colorized: col,
                colorize_type: if col { front_raw_ctype } else { 0 },
                material_name: front_mat.map(|m| m.name.clone()).unwrap_or_default(),
                avg_rgb: avg_rgb_for(front_mat, col),
            };
            add_side(key, false, front_uv, front_basis, tw, th)?;
        } else {
            let (ftw, fth) = tile_size(front_mat);
            let ftex = (ctx.texture_index_for)(front_mat);
            let fcol = ftex.is_some() && front_raw_col;
            let key = GroupKey {
                color: front,
                transparency_bits: transparency_bits(material_transparency(front_mat)),
                double_sided: false,
                texture_index: ftex,
                unpainted_back: false,
                colorized: fcol,
                colorize_type: if fcol { front_raw_ctype } else { 0 },
                material_name: front_mat.map(|m| m.name.clone()).unwrap_or_default(),
                avg_rgb: avg_rgb_for(front_mat, fcol),
            };
            add_side(key, false, front_uv, front_basis, ftw, fth)?;
            let back_raw_col = back_mat.is_some_and(|m| m.colorized);
            let back_raw_ctype = if back_raw_col {
                back_mat.map_or(0, |m| m.colorize_type)
            } else {
                0
            };
            let (btw, bth) = tile_size(back_mat);
            let btex = (ctx.texture_index_for)(back_mat);
            let bcol = btex.is_some() && back_raw_col;
            let key = GroupKey {
                color: back,
                transparency_bits: transparency_bits(material_transparency(back_mat)),
                double_sided: false,
                texture_index: btex,
                unpainted_back: front_mat.is_none() && back_mat.is_none(),
                colorized: bcol,
                colorize_type: if bcol { back_raw_ctype } else { 0 },
                material_name: back_mat.map(|m| m.name.clone()).unwrap_or_default(),
                avg_rgb: avg_rgb_for(back_mat, bcol),
            };
            add_side(key, true, back_uv, back_basis, btw, bth)?;
        }
    }

    Ok(groups
        .into_iter()
        .map(|(key, group)| (key, group.finish()))
        .collect())
}

#[cfg(test)]
mod tests {
    use super::original_image_mime;

    #[test]
    fn sniffs_known_signatures_and_rejects_unknown_bytes() {
        let mut tga = vec![0u8; 60];
        tga[2] = 2;
        tga[42..60].copy_from_slice(b"TRUEVISION-XFILE.\x00");
        assert_eq!(original_image_mime(b"II*\x00"), Some("image/tiff"));
        assert_eq!(original_image_mime(b"MM\x00*"), Some("image/tiff"));
        assert_eq!(original_image_mime(b"GIF89a"), Some("image/gif"));
        assert_eq!(original_image_mime(b"BM\x00\x00"), Some("image/bmp"));
        assert_eq!(
            original_image_mime(b"RIFF\x00\x00\x00\x00WEBP"),
            Some("image/webp")
        );
        assert_eq!(
            original_image_mime(b"8BPS\x00\x00\x00\x00"),
            Some("image/vnd.adobe.photoshop")
        );
        assert_eq!(
            original_image_mime(b"DDS \x00\x00\x00\x00"),
            Some("image/vnd.ms-dds")
        );
        assert_eq!(
            original_image_mime(b"\x00\x00\x00\x0cjP  "),
            Some("image/jp2")
        );
        assert_eq!(original_image_mime(&tga), Some("image/x-tga"));
        assert_eq!(original_image_mime(b"zzzzzzzzzzzzzzzz"), None);
        assert_eq!(original_image_mime(b""), None);
    }
}
