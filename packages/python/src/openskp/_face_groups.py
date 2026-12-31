"""Local-space face grouping, shared by the baked (:mod:`openskp.scene`) and
instanced (:mod:`openskp.instanced_scene`) scene builders.

Extracted from :mod:`openskp.scene` unchanged (openskp#200, mirroring
TypeScript's ``face-groups.ts``): a definition's faces are grouped by
resolved (color, double_sided, texture) identity in DEFINITION-LOCAL space
(inches, SketchUp Z-up) - exactly what the baked builder assembles just
before applying an instance's world matrix, and exactly what the instanced
builder keeps local and puts on the node instead. Keeping one implementation
is what makes the two paths agree on triangulation, UV seams, normals and
front/back handling by construction rather than by parallel maintenance.

An unpainted face side inherits the material painted on its enclosing
group/component (``FaceGroupContext.fallback_material``) as a whole -
colour, texture, transparency and name - the way SketchUp renders it, not
just that material's colour. Only when nothing up the instance path is
painted does it fall back to a plain colour: what SketchUp shows on an
unpainted face, the model's front face colour on one side
(``fallback_color``) and its back face colour on the other
(``fallback_back_color``, openskp#533). Without the first rule, a group
painted with a textured or translucent material (a wood floor, a glass pane)
imports as a flat, opaque average colour.

Faces are grouped by (color, double_sided, texture, transparency, material
name): two differently named materials that happen to share a colour stay
separate groups, so a consumer can keep the SketchUp material names. The
back copies of faces with no paint on either side form groups of their own
(``unpainted_back``), so an output that shows one colour per face can leave
them out.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import _core
from .errors import SkpParseError


_IDENTITY_UV_TRANSFORM: Tuple[float, ...] = (
    1.0, 0.0, 0.0,
    0.0, 1.0, 0.0,
    0.0, 0.0, 1.0,
)


def _uv_transforms_equal(
    a: Optional[Tuple[float, ...]],
    b: Optional[Tuple[float, ...]],
) -> bool:
    if a is None and b is None:
        return True
    va = a if a is not None else _IDENTITY_UV_TRANSFORM
    vb = b if b is not None else _IDENTITY_UV_TRANSFORM
    return len(va) == len(vb) and all(x == y for x, y in zip(va, vb))


def _invert_3x3(m: Tuple[float, ...]) -> Tuple[float, ...]:
    """Inverse of a row-major 3x3 matrix, via the cofactor/adjugate method."""
    a, b, c, d, e, f, g, h, i = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    inv_det = 1.0 / det
    return (
        (e * i - f * h) * inv_det, (c * h - b * i) * inv_det, (b * f - c * e) * inv_det,
        (f * g - d * i) * inv_det, (a * i - c * g) * inv_det, (c * d - a * f) * inv_det,
        (d * h - e * g) * inv_det, (b * g - a * h) * inv_det, (a * e - b * d) * inv_det,
    )


#: |Z x n| below which real SketchUp projects with the world axes instead of
#: the cross product. Measured with the SDK (SUMeshHelperGetFrontSTQCoords)
#: on faces tilted by 1e-10 .. 1e-2, looking up and looking down: the world
#: axes hold up to a tilt whose sine is 1.0000004e-3, the cross product takes
#: over from 1.0001e-3.
VERTICAL_TOLERANCE = 1e-3


def face_uv_basis(n: Tuple[float, float, float]) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """Face-plane basis vectors (xr, yr) for UV projection, from a unit
    face normal. See ``Face.uv_transform`` in model.py for the recipe this
    implements.

    ``Z x n`` is discontinuous at the vertical - for ``(e, 0, 1)`` it points
    along +Y however small ``e`` is, for ``(0, e, 1)`` along -X - and real
    SketchUp resolves that with a tolerance (`VERTICAL_TOLERANCE`, measured)
    rather than the 1e-9 used here before: a horizontal face whose stored
    normal carries a little float noise projects with the world axes. And
    the snapped basis of a face looking DOWN is ``(-X, +Y)`` - the 180-degree
    turn of the upward ``(X, Y)`` - not the ``(X, -Y)`` mirror assumed
    before; measured the same way, on pinned and default-projected faces
    alike (every underside of a real model read back upside-down)."""
    nx, ny, nz = n
    # xr = normalize(Z x n) = normalize((-ny, nx, 0))
    cx, cy = -ny, nx
    clen = (cx * cx + cy * cy) ** 0.5
    if clen < VERTICAL_TOLERANCE:
        xr = (1.0, 0.0, 0.0) if nz >= 0 else (-1.0, 0.0, 0.0)
        yr = (0.0, 1.0, 0.0)
    else:
        xr = (cx / clen, cy / clen, 0.0)
        # yr = n x xr
        yr = (
            ny * xr[2] - nz * xr[1],
            nz * xr[0] - nx * xr[2],
            nx * xr[1] - ny * xr[0],
        )
    return xr, yr


def _side_uv_basis(
    normal: Tuple[float, float, float],
    projection: Optional[Tuple[float, float, float]],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """UV basis of one side of a face. The UVs of a projected texture run in
    the plane it is projected from, not in the face's own plane (#954)."""
    if projection is None:
        return face_uv_basis(normal)
    x, y, z = projection
    length = (x * x + y * y + z * z) ** 0.5
    return face_uv_basis((x / length, y / length, z / length))


def compute_face_uv(
    p: Tuple[float, float, float],
    xr: Tuple[float, float, float],
    yr: Tuple[float, float, float],
    uv_transform: Optional[Tuple[float, ...]],
    tile_w: float,
    tile_h: float,
) -> Tuple[float, float]:
    """UV of point *p* (inches, local/object space) on a face with the
    given plane basis, per-face ``uv_transform`` (or ``None`` for the
    default projection), and material tile size (inches)."""
    px = p[0] * xr[0] + p[1] * xr[1] + p[2] * xr[2]
    py = p[0] * yr[0] + p[1] * yr[1] + p[2] * yr[2]
    if uv_transform is None:
        return px / tile_w, py / tile_h
    inv = _invert_3x3(uv_transform)
    u = px * inv[0] + py * inv[3] + inv[6]
    v = px * inv[1] + py * inv[4] + inv[7]
    q = px * inv[2] + py * inv[5] + inv[8]
    if abs(q) < 1e-12:
        q = 1.0
    return (u / q) / tile_w, (v / q) / tile_h


def reconstruct_loop_vertices(loop, edges) -> List[int]:
    loop_verts: List[int] = []
    for edge_id, orient in loop:
        if edge_id in edges:
            v1, v2 = edges[edge_id]
            v_start = v1 if orient == 1 else v2
            if not loop_verts or loop_verts[-1] != v_start:
                loop_verts.append(v_start)
    if len(loop_verts) > 1 and loop_verts[0] == loop_verts[-1]:
        loop_verts = loop_verts[:-1]
    return loop_verts


def resolve_material(
    mat_id: Optional[int],
    material_id_to_name: Dict[int, str],
    materials: Dict[str, Any],
    materials_by_folder: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if mat_id is None:
        return None
    mat_name = material_id_to_name.get(mat_id)
    if mat_name is None:
        return None
    mat = materials.get(mat_name)
    return mat if mat is not None else materials_by_folder.get(mat_name)


def resolve_color(mat: Optional[Dict[str, Any]]) -> Optional[Tuple[int, int, int]]:
    if mat is None:
        return None
    c = mat["color"]
    return (c["r"], c["g"], c["b"])


def resolve_transparency(mat: Optional[Dict[str, Any]]) -> float:
    """The material's overall opacity: ``1.0`` fully opaque, ``0.0`` fully
    invisible. Two independent SketchUp mechanisms can reduce it - the plain
    RGBA color record's alpha byte, and the newer XML material definition's
    own ``trans``/``useTrans`` attribute (already resolved into
    ``mat["transparency"]`` - see _core.py's "useTrans gating" comment). A
    real material only ever populates one of the two, but multiplying both
    is safe either way: the untouched one defaults to fully-opaque (255 or
    1.0), so it never silently darkens a material that only used the other
    mechanism.
    """
    if mat is None:
        return 1.0
    color_alpha = mat["color"].get("a", 255) / 255.0
    return color_alpha * mat.get("transparency", 1.0)


# Key: (color, double_sided, texture_index, transparency, material_name,
# unpainted_back).
FaceGroupKey = Tuple[Tuple[int, int, int], bool, Optional[int], float, Optional[str], bool]


@dataclass
class FaceGroupContext:
    """Everything ``build_local_face_groups`` needs from its caller that
    isn't the builder itself."""

    material_id_to_name: Dict[int, str]
    materials: Dict[str, Any]
    materials_by_folder: Dict[str, Any]
    # (texture, material name) -> index into the scene's textures, or None
    # when the texture is left out (a format glTF cannot carry)
    texture_index_for: Callable[..., Optional[int]]
    # Color an unpainted face side falls back to (already resolved by the
    # caller: the instance's inherited paint color, or, when nothing is
    # inherited, the model's front face color or the layer's color).
    fallback_color: Tuple[int, int, int]
    # Identifies the definition in a triangulation failure.
    definition_id: Any
    # Material painted on the enclosing group/component, inherited whole
    # (texture, transparency, name) by every unpainted face side. ``None``
    # when nothing up the instance path is painted.
    fallback_material: Optional[Dict[str, Any]] = None
    # The same as fallback_color for a face's back side, where it differs
    # (the model's back face color). ``None`` means ``fallback_color``.
    fallback_back_color: Optional[Tuple[int, int, int]] = None
    # Per-face tag colour lookup (``f_data.get("layer") -> (r, g, b) | None``),
    # set when ``unpainted_faces == "tag"`` (or the file carries no style face
    # colours) and no material is inherited from an enclosing instance (#697).
    face_tag_color: Optional[Callable[[Any], Optional[Tuple[int, int, int]]]] = None
    # Whether faces carrying SketchUp's own *Hide* flag are emitted. SketchUp
    # does not draw them, so :func:`openskp.scene.build_scene` and
    # :func:`openskp.instanced_scene.build_instanced_scene` turn this off
    # unless asked to keep them.
    include_hidden: bool = False
    # Emit each face once using its front side's material/colour/UVs with
    # ``double_sided=True`` (no separate back-side copy). Where front and
    # back have different paint, the front wins.
    single_surface: bool = False


def unpainted_style_colors(
    parsed: Dict[str, Any], unpainted_faces: str
) -> Optional[Tuple[Tuple[int, int, int], Tuple[int, int, int]]]:
    """(front, back) color of a face side with no paint on it or up its
    instance path, or ``None`` to use its layer's color: the caller asked
    for that, or the file's face colors couldn't be read."""
    if unpainted_faces not in ("style", "tag"):
        raise ValueError(f'unpainted_faces must be "style" or "tag", not {unpainted_faces!r}')
    colors = parsed.get("face_colors") if unpainted_faces == "style" else None
    return (tuple(colors[0]), tuple(colors[1])) if colors else None


def _add_face_side(
    face_groups: Dict[FaceGroupKey, Dict[str, Any]],
    builder: Any,
    triangles: List[List[int]],
    fn: Tuple[float, float, float],
    color: Tuple[int, int, int],
    double_sided: bool,
    reverse: bool,
    mat: Optional[Dict[str, Any]],
    uv_transform: Optional[Tuple[float, ...]],
    xr: Tuple[float, float, float],
    yr: Tuple[float, float, float],
    texture_index_for: Callable[..., Optional[int]],
    unpainted_back: bool = False,
) -> None:
    tex = mat.get("texture") if mat else None
    material_name = mat.get("name") if mat else None
    # faces are batched per emitted material, so the texture has to be
    # part of the key too - otherwise two differently-textured faces with
    # the same average color end up in one group with one image
    tex_index = texture_index_for(tex, material_name)
    transparency = resolve_transparency(mat)
    colorized = bool(mat.get("colorized")) if mat and tex_index is not None else False
    colorize_type = int(mat.get("colorize_type") or 0) if mat and colorized else 0
    raw_avg = tex.get("avg_color") if colorized and tex else None
    avg_rgb: Optional[Tuple[int, int, int]] = (
        (int(raw_avg[0]), int(raw_avg[1]), int(raw_avg[2]))
        if raw_avg is not None and len(raw_avg) >= 3
        else None
    )
    key = (color, double_sided, tex_index, transparency, material_name, unpainted_back)
    group = face_groups.get(key)
    if group is None:
        group = {
            "color": color,
            "transparency": transparency,
            "double_sided": double_sided,
            "texture_index": tex_index,
            "material_name": material_name,
            "colorized": colorized,
            "colorize_type": colorize_type,
            "avg_rgb": avg_rgb,
            "local_verts": [],
            "local_uvs": [],
            "normals_accum": [],
            "local_faces": [],
            "back_triangles": array("I"),
            "local_v_map": {},
        }
        face_groups[key] = group

    tile_w = tex.get("x_scale") if tex else None
    tile_h = tex.get("y_scale") if tex else None
    tile_w = tile_w if tile_w and tile_w > 1e-9 else 1.0
    tile_h = tile_h if tile_h and tile_h > 1e-9 else 1.0

    side_normal = (-fn[0], -fn[1], -fn[2]) if reverse else fn

    # Vertices are deduped per (vId, uv, side normal) rather than just vId:
    # UVs are inherently per-face, so a vertex position shared by two faces
    # that disagree on texture mapping must become two distinct output
    # vertices (glTF requires position/normal/uv aligned per index). The side
    # normal is part of the key too: two faces that meet at a hard edge can
    # project the same UV at a corner (e.g. the origin, where every face
    # projects to (0, 0)), and summing their normals would shade diagonally
    # across faces SketchUp draws flat (#850). Coplanar faces still share.
    normal_key = tuple(round(c, 6) for c in side_normal)
    face_local_map: Dict[int, int] = {}
    for tri in triangles:
        tri_ids = list(tri)
        if reverse:
            tri_ids[1], tri_ids[2] = tri_ids[2], tri_ids[1]
        face_indices = []
        for v_id in tri_ids:
            if v_id not in builder.vertices:
                continue
            idx = face_local_map.get(v_id)
            if idx is None:
                p = builder.vertices[v_id]
                u, v = compute_face_uv(p, xr, yr, uv_transform, tile_w, tile_h)
                vkey = (v_id, u, v, normal_key)
                idx = group["local_v_map"].get(vkey)
                if idx is None:
                    group["local_verts"].append(p)
                    group["local_uvs"].append((u, v))
                    group["normals_accum"].append([side_normal[0], side_normal[1], side_normal[2]])
                    idx = len(group["local_verts"]) - 1
                    group["local_v_map"][vkey] = idx
                else:
                    accum = group["normals_accum"][idx]
                    accum[0] += side_normal[0]
                    accum[1] += side_normal[1]
                    accum[2] += side_normal[2]
                face_local_map[v_id] = idx
            face_indices.append(idx)
        if len(face_indices) == 3:
            if reverse:
                group["back_triangles"].append(len(group["local_faces"]))
            group["local_faces"].append(face_indices)


def build_local_face_groups(builder: Any, ctx: FaceGroupContext) -> Dict[FaceGroupKey, Dict[str, Any]]:
    """Group a definition's faces by resolved material identity, in local
    space.

    A face whose front and back resolve to the same material, or are both
    unpainted with the same colour, is emitted once with ``double_sided`` set;
    a face whose sides differ is emitted as two single-sided triangle sets
    (one normal-wound front, one reverse-wound back) so each side keeps its
    own material and colour.
    """
    face_groups: Dict[FaceGroupKey, Dict[str, Any]] = {}
    fallback_back_color = ctx.fallback_back_color if ctx.fallback_back_color is not None else ctx.fallback_color

    for f_id, f_data in builder.faces.items():
        if not ctx.include_hidden and f_data.get("hidden"):
            continue
        front_mat = resolve_material(
            f_data.get("material_id"), ctx.material_id_to_name, ctx.materials, ctx.materials_by_folder
        ) or ctx.fallback_material
        if ctx.single_surface:
            face_fallback = (
                ctx.face_tag_color(f_data.get("layer"))
                if ctx.face_tag_color is not None and front_mat is None
                else None
            )
            front_color = resolve_color(front_mat) or face_fallback or ctx.fallback_color
            back_mat = None
            back_color = front_color
        else:
            back_mat = resolve_material(
                f_data.get("back_material_id"), ctx.material_id_to_name, ctx.materials, ctx.materials_by_folder
            ) or ctx.fallback_material
            face_fallback = (
                ctx.face_tag_color(f_data.get("layer"))
                if ctx.face_tag_color is not None and (front_mat is None or back_mat is None)
                else None
            )
            front_color = resolve_color(front_mat) or face_fallback or ctx.fallback_color
            back_color = resolve_color(back_mat) or face_fallback or fallback_back_color

        loops = []
        for loop in f_data["loops"]:
            loop_verts = reconstruct_loop_vertices(loop, builder.edges)
            if loop_verts:
                loops.append(loop_verts)
        if not loops:
            continue

        try:
            triangles = _core.triangulate_face_3d(builder.vertices, loops, f_data["normal"])
        except Exception as e:
            raise SkpParseError(
                f"Failed to triangulate face: {e}",
                stage="build_scene", definition_id=ctx.definition_id,
            ) from e

        fn = f_data["normal"]
        front_basis = _side_uv_basis(fn, f_data.get("uv_projection"))
        front_uv = f_data.get("uv_transform")

        if ctx.single_surface:
            _add_face_side(face_groups, builder, triangles, fn, front_color, True, False, front_mat,
                           front_uv, *front_basis, ctx.texture_index_for)
            continue

        back_basis = _side_uv_basis(fn, f_data.get("uv_projection_back"))
        back_uv = f_data.get("uv_transform_back")

        same_side = (
            front_color == back_color
            if front_mat is None and back_mat is None
            else front_mat is back_mat
        )
        # SketchUp positions a texture separately on each side of a face, and a
        # side that inherits its material from an enclosing instance uses that
        # material's unpositioned tile projection. A double-sided set carries
        # only the front UVs, so emit the two sides separately whenever their
        # effective placements differ.
        if (
            same_side
            and front_mat is not None
            and front_mat.get("texture")
            and not (_uv_transforms_equal(front_uv, back_uv) and front_basis == back_basis)
        ):
            same_side = False
        if same_side:
            _add_face_side(face_groups, builder, triangles, fn, front_color, True, False, front_mat,
                           front_uv, *front_basis, ctx.texture_index_for)
        else:
            _add_face_side(face_groups, builder, triangles, fn, front_color, False, False, front_mat,
                           front_uv, *front_basis, ctx.texture_index_for)
            _add_face_side(face_groups, builder, triangles, fn, back_color, False, True, back_mat,
                           back_uv, *back_basis, ctx.texture_index_for,
                           unpainted_back=front_mat is None and back_mat is None)

    return face_groups
