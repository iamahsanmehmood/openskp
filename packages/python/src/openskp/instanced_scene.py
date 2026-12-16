"""Instanced scene building: the placed scene graph with SketchUp's
component/group instancing PRESERVED rather than baked out.

Where :func:`openskp.scene.build_scene` emits one world-space vertex buffer
per placement, :func:`build_instanced_scene` triangulates each distinct
definition (in its own rendering context) ONCE, in local space, and refers
to it from every placement. Scene size therefore scales with *unique
geometry + instance transforms* instead of *definition geometry x placement
count* - the same value proposition for a furniture layout or a structural
grid with many repeated components as the TypeScript reference
(``buildInstancedScene()`` / ``toInstancedGLB()`` in
``packages/typescript/src/{instanced,instanced-glb}.ts``, openskp#200).

This is lossless: no decimation, quantisation or geometry approximation of
any kind. The triangles are the same triangles :func:`build_scene` produces
- via the SAME extracted :func:`openskp._face_groups.build_local_face_groups`
- just stored once and referenced N times instead of baked into N
world-space copies.
"""

from __future__ import annotations

import logging
import re
import time
from array import array
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import _core
from ._curves import _prepare_definition_curves, _solve_run_arc
from ._face_groups import (
    FaceGroupContext,
    build_local_face_groups,
    resolve_color,
    resolve_material,
    resolve_transparency,
    unpainted_style_colors,
)
from .errors import SkpParseError
from .model import Page, _convert_pages
from .scene import (
    MESH_ORIGIN_THRESHOLD_M,
    SceneTexture,
    _original_image_mime,
    _sniff_image_mime,
    _warn_skipped_texture,
)

logger = logging.getLogger("openskp.instanced_scene")

_PROGRESS_INTERVAL = 500
INCHES_TO_MM = 25.4
INCHES_TO_M = 0.0254

IDENTITY_GLTF: Tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

# SketchUp's own auto-generated placeholder pattern for an unnamed
# component/group definition ("Group#1", "Component#12", "Group86#2" for a
# nested one) - never something a person actually typed. Used to decide
# whether a definition's own name is worth falling back to, or just as
# uninformative as the internal index it would otherwise fall back to.
_GENERIC_DEFINITION_NAME_RE = re.compile(r"^(?:Group|Component)\d*#\d+$")


def _is_generic_definition_name(name: str) -> bool:
    return bool(_GENERIC_DEFINITION_NAME_RE.match(name))


@dataclass
class LocalPrimitive:
    """One reusable, DEFINITION-LOCAL triangulated mesh: the instanced
    counterpart of :class:`openskp.scene.GlbPrimitive`, minus the world
    transform.

    Positions and normals stay in the definition's own local frame (metres,
    glTF Y-up - already converted, same as ``GlbPrimitive``), so N
    placements of the same definition share this one buffer set instead of
    getting N transformed copies of it. Normal transformation is deferred to
    the consumer/renderer's node transform (glTF's own inverse-transpose
    rule), which is what keeps mirrored/non-uniform-scale placements correct
    without a per-instance normal copy.
    """

    positions: array
    normals: array
    uvs: array
    indices: array
    # Triangle offsets for separately emitted back sides.
    back_triangles: array = field(default_factory=lambda: array("I"), kw_only=True)
    material_index: int
    # The back copies of faces with no paint on either side; see
    # openskp.scene.GlbPrimitive.unpainted_back.
    unpainted_back: bool = False


@dataclass
class InstancedMeshResource:
    """A definition's geometry, resolved for one specific rendering context
    and ready to be referenced by any number of :class:`InstancedNode`\\ s.

    One SketchUp definition can yield MORE than one resource: the same
    component painted with two different colors renders differently and
    therefore needs a separate variant - see :attr:`variant_key`.
    """

    id: str
    definition_id: Any
    definition_name: str
    variant_key: str
    primitives: List[LocalPrimitive] = field(default_factory=list)
    # Metres, Y-up, float64: the offset this resource's stored positions are
    # relative to. Nodes placing it carry the same value in
    # InstancedNode.mesh_origin, and their matrix already includes it, so
    # placement is unchanged while the float32 buffers keep their precision
    # (openskp#834).
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class LocalCurve:
    """One reusable, DEFINITION-LOCAL loose-edge run: the instanced
    counterpart of :class:`openskp.scene.CurveSetMetadata`, minus the
    world transform - same relationship :class:`LocalPrimitive` has to
    :class:`openskp.scene.GlbPrimitive`.

    Loose edges are how SketchUp stores drawing/construction geometry -
    the light-gauge-steel/structural-framing case that motivated adding
    this: a definition can be *entirely* loose edges, no faces at all, in
    which case it would otherwise contribute nothing to the instanced
    scene (see :func:`curve_resource_for`).
    """

    points_m: List[Tuple[float, float, float]] = field(default_factory=list)
    closed: bool = False
    # This run's own resolved layer - majority vote across its edges' own
    # edge_layers, falling back to the resource's own fallback layer (the
    # same rule mesh_resource_for's faces use for color). Individual runs
    # within one definition can disagree, which is why this lives per-run
    # rather than once on InstancedCurveResource.
    layer: str = ""
    # Same shape and meaning as openskp.scene.CurveSetMetadata.arc - set
    # only when this run provably is one whole circular arc; None leaves
    # it as the chords the file stores. See openskp._curves.solve_run_arc.
    arc: Optional[Dict[str, Any]] = None


@dataclass
class InstancedCurveResource:
    """A definition's loose-edge geometry, local space, ready to be
    referenced by any number of :class:`InstancedNode`\\ s - the loose-edge
    counterpart of :class:`InstancedMeshResource`.

    Unlike a mesh resource, this has no color/material variant: loose
    edges carry a LAYER (which can be inherited contextually, the same way
    an unpainted face's color is), not a paint color, so the cache key is
    (definition, effective layer) - see :func:`curve_resource_for`.
    """

    id: str
    definition_id: Any
    definition_name: str
    curves: List[LocalCurve] = field(default_factory=list)
    # Metres, Y-up, float64: the offset the points (and arc points) are
    # relative to. Always the origin of the same definition's mesh resource,
    # because both are placed by one node matrix, which includes it.
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class InstancedNode:
    """One placed node in the instanced scene graph.

    Carries the transform that places its :attr:`mesh_resource_id` (and its
    whole subtree) into the scene, instead of that transform having been
    baked into vertex data.
    """

    name: str = ""
    # True when `name` is a fallback this project generated (no real name
    # anywhere - no attribute-dict override, no instance name, no
    # meaningfully-named definition) rather than something a person or a
    # plugin actually named. A consumer can use this to render such nodes
    # distinctly (greyed out, routed to an "Uncategorized" bucket) instead
    # of presenting a synthetic placeholder as if it were real data.
    name_is_generated: bool = False
    definition_name: str = ""
    layer: str = ""
    # This instance's own persistent GUID (a real one from the source SKP
    # file when available - modern/VFF files carry a genuine 16-byte
    # instance GUID per placement, see openskp._core's '6819' tag; legacy
    # (pre-2021) files don't currently expose one, so this is "" for them).
    # Never used for geometry/placement - purely an identity string a
    # consumer (e.g. a Fragments-format exporter) can carry through so a
    # clicked/selected element has something stable to key off of.
    guid: str = ""
    # This node's transform RELATIVE TO ITS PARENT, as a 16-element
    # column-major glTF matrix (metres, Y-up) - directly usable as a glTF
    # node `matrix`. The root node's matrix is the identity.
    matrix: Tuple[float, ...] = IDENTITY_GLTF
    position_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    properties: Dict[str, str] = field(default_factory=dict)
    # See openskp.scene.InstanceNode.attribute_dictionaries.
    attribute_dictionaries: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # See openskp.scene.InstanceNode.definition_attribute_dictionaries: the
    # dictionaries of the definition this node places, stringified like
    # `properties` and shared by every placement of that definition.
    definition_attribute_dictionaries: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # Whether this placement itself is hidden (SketchUp's "Hide" on this
    # placement, not a tag/layer visibility toggle), matching
    # Instance.hidden. False for the root; None when unset or on a scene
    # read back with from_fragments, whose format carries no per-instance
    # visibility.
    hidden: Optional[bool] = None
    mesh_resource_id: Optional[str] = None
    curve_resource_id: Optional[str] = None
    # Metres, Y-up: the per-mesh origin the referenced resource's positions
    # are relative to, for a caller that reads the raw buffers. Zero for a
    # resource near its definition origin. See InstancedMeshResource.origin.
    mesh_origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    children: List["InstancedNode"] = field(default_factory=list)


@dataclass
class SceneBounds:
    """Axis-aligned bounds of the scene as PLACED, metres and Y-up."""

    min: Tuple[float, float, float]
    max: Tuple[float, float, float]
    size: Tuple[float, float, float]
    center: Tuple[float, float, float]


@dataclass
class InstancedScene:
    """The result of :func:`build_instanced_scene`."""

    bounds: Optional[SceneBounds]
    scene_hierarchy: InstancedNode
    mesh_resources: List[InstancedMeshResource]
    # Loose-edge (construction-line/structural-framing) resources, one per
    # unique (definition, effective layer). Empty for a model whose
    # geometry is all faces - the common case. See InstancedCurveResource.
    curve_resources: List[InstancedCurveResource] = field(default_factory=list)
    # Same as Scene.gltf_materials: baseColorFactor is the SketchUp colour
    # divided by 255 (sRGB, 0 to 1), not glTF's linear values. Convert to
    # linear for a renderer; GLB files written by the exporters already
    # are.
    gltf_materials: List[Dict[str, Any]] = field(default_factory=list)
    # Distinct texture images the placed materials use, deduplicated by
    # source bytes - same as Scene.textures.
    textures: List[SceneTexture] = field(default_factory=list)
    # The source file's own per-layer visibility, keyed by layer name -
    # same shape and source (parsed["layer_hidden"]) as Scene.layer_hidden;
    # this was never threaded through here even after that fix landed for
    # the baked path (openskp#272).
    layer_hidden: Dict[str, bool] = field(default_factory=dict)
    unread_root_entities: int = 0
    # Saved scenes (SketchUp's "Scenes" tabs), identical to SkpModel.pages.
    # Camera eye/target/up and ortho_height stay in SketchUp's native Z-up
    # frame and inches (unlike mesh_resources/matrix, which are Y-up metres).
    pages: List[Page] = field(default_factory=list)


def _to_gltf_matrix(m: List[float]) -> Tuple[float, ...]:
    """Convert one instance's 13-element SketchUp matrix (inches, Z-up)
    into a 16-element column-major glTF matrix (metres, Y-up).

    The axis change is the similarity transform C * M * C^-1 with
    C: (x, y, z) -> (x, z, -y), so it composes correctly through nesting:
    converting each level and multiplying gives the same result as
    converting the fully-composed SketchUp matrix. Translation is scaled to
    metres; the rotation/scale block is unitless and is not.

    The matrix's scale term (index 12, SketchUp's homogeneous ``1/w``) is
    folded into the rotation and translation first, so an instance scaled
    through it - rather than through the 3x3 - is placed and sized correctly
    (openskp#444).
    """
    m = _core._fold_scale(m)
    a, b, c = m[0], m[1], m[2]
    d, e, f = m[3], m[4], m[5]
    g, h, i = m[6], m[7], m[8]
    tx = m[9] if len(m) > 9 else 0.0
    ty = m[10] if len(m) > 10 else 0.0
    tz = m[11] if len(m) > 11 else 0.0

    r00, r01, r02 = a, c, -b
    r10, r11, r12 = g, i, -h
    r20, r21, r22 = -d, -f, e

    return (
        r00, r10, r20, 0.0,
        r01, r11, r21, 0.0,
        r02, r12, r22, 0.0,
        tx * INCHES_TO_M, tz * INCHES_TO_M, -ty * INCHES_TO_M, 1.0,
    )


def _mul4(a: Tuple[float, ...], b: Tuple[float, ...]) -> Tuple[float, ...]:
    """Multiply two 16-element column-major matrices (out = a * b)."""
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + row] * b[col * 4 + k]
            out[col * 4 + row] = s
    return tuple(out)


def _translation4(t: Tuple[float, float, float]) -> Tuple[float, ...]:
    """Return a 16-element column-major translation matrix."""
    return (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, t[0], t[1], t[2], 1.0)


def _relative_to(
    points: List[Tuple[float, float, float]], origin: Tuple[float, float, float]
) -> List[Tuple[float, float, float]]:
    """``points`` relative to ``origin``, rounded like all loose-edge points."""
    return [
        (round(x - origin[0], 6), round(y - origin[1], 6), round(z - origin[2], 6))
        for x, y, z in points
    ]


def _local_mesh_origin(verts) -> Tuple[float, float, float]:
    """Return the float64 origin a definition's local positions are stored relative to.

    The centre of the definition's local bounds, rounded to whole metres, and
    only once it is far enough out for float32 to lose precision. Otherwise
    the origin is zero and the buffers are exactly what they were before.
    """
    lo_x = lo_y = lo_z = float("inf")
    hi_x = hi_y = hi_z = float("-inf")
    seen = False
    for v in verts:
        seen = True
        x, y, z = v[0] * INCHES_TO_M, v[2] * INCHES_TO_M, -v[1] * INCHES_TO_M
        if x < lo_x:
            lo_x = x
        if x > hi_x:
            hi_x = x
        if y < lo_y:
            lo_y = y
        if y > hi_y:
            hi_y = y
        if z < lo_z:
            lo_z = z
        if z > hi_z:
            hi_z = z
    if not seen:
        return (0.0, 0.0, 0.0)
    center = ((lo_x + hi_x) / 2.0, (lo_y + hi_y) / 2.0, (lo_z + hi_z) / 2.0)
    if max(abs(c) for c in center) <= MESH_ORIGIN_THRESHOLD_M:
        return (0.0, 0.0, 0.0)
    return (float(round(center[0])), float(round(center[1])), float(round(center[2])))


def build_instanced_scene(
    parsed: Dict[str, Any],
    name_override_keys: Sequence[str] = ("name", "label", "code"),
    original_textures: bool = False,
    unpainted_faces: str = "style",
    include_curve_sets: bool = True,
    include_hidden: bool = False,
    *,
    _bake_colorized_textures: bool = True,
    _single_surface: bool = False,
) -> InstancedScene:
    """Build an instanced scene from already-parsed raw data.

    Walks the same placed scene graph as :func:`openskp.scene.build_scene`
    and resolves layers, instance materials and dynamic properties
    identically - but emits each definition's triangulated geometry ONCE
    per distinct rendering context, with the placement kept on the node.

    Args:
        parsed: Output of ``_core.full_parse()`` (same input as
            :func:`openskp.scene.build_scene`).
        name_override_keys: See :func:`openskp.scene.build_scene` - same
            meaning, same default, same generic (not tied to any one
            plugin's own dictionary name) lookup.

    Returns:
        A populated :class:`InstancedScene`.
    """
    t0 = time.monotonic()
    defs_dict = parsed["defs_dict"]
    layer_colors = parsed["layer_colors"]
    layer_id_to_name = parsed["layer_id_to_name"]
    material_id_to_name = parsed.get("material_id_to_name", {})
    materials = parsed["materials"]
    materials_by_folder = parsed.get("materials_by_folder", {})

    logger.info("Building instanced scene: %d definitions available", len(defs_dict))

    # Each definition's own dictionaries, stringified once and shared by
    # every InstancedNode that places it - the same cache as build_scene's.
    definition_dicts_cache: Dict[Any, Dict[str, Dict[str, str]]] = {}

    def _definition_dicts(ref_idx) -> Dict[str, Dict[str, str]]:
        cached = definition_dicts_cache.get(ref_idx)
        if cached is None:
            raw = (defs_dict.get(ref_idx) or {}).get("attribute_dictionaries") or {}
            cached = {
                name: {k: _core._stringify_vff_attr_value(v) for k, v in entries.items()}
                for name, entries in raw.items()
            }
            definition_dicts_cache[ref_idx] = cached
        return cached

    instance_counter = [0]
    active_definitions: set = set()

    def get_layer_color(name: str) -> Tuple[int, int, int]:
        return layer_colors.get(name, (136, 136, 136))

    style_colors = unpainted_style_colors(parsed, unpainted_faces)

    # Textures deduplicated by full content, with an object-identity fast
    # path per face, matching scene.py.
    textures: List[SceneTexture] = []
    texture_index_by_id: Dict[int, int] = {}
    texture_index_by_bytes: Dict[bytes, int] = {}
    kept_data_refs: List[Any] = []
    skipped_textures: set = set()

    def texture_index_for(tex: Optional[Dict[str, Any]], material_name: Optional[str] = None) -> Optional[int]:
        if not tex:
            return None
        data = tex.get("data")
        if not data:
            return None
        hit = texture_index_by_id.get(id(data))
        if hit is not None:
            return hit
        mime_type = _sniff_image_mime(data)
        if mime_type is None and original_textures:
            mime_type = _original_image_mime(data)
        if mime_type is None:
            # a format glTF cannot carry: leave it out, but say so
            _warn_skipped_texture(logger, skipped_textures, material_name, tex, data)
            return None
        data_bytes = data if isinstance(data, bytes) else bytes(data)
        idx = texture_index_by_bytes.get(data_bytes)
        if idx is None:
            idx = len(textures)
            textures.append(SceneTexture(data=data_bytes, mime_type=mime_type, filename=tex.get("filename", "")))
            texture_index_by_bytes[data_bytes] = idx
        kept_data_refs.append(data)
        texture_index_by_id[id(data)] = idx
        return idx

    color_to_material_index: Dict[Tuple[Any, ...], int] = {}
    gltf_materials: List[Dict[str, Any]] = []

    def get_material_index(
        color: Tuple[int, int, int],
        double_sided: bool,
        texture_index: Optional[int],
        transparency: float = 1.0,
        material_name: Optional[str] = None,
        colorized: bool = False,
        colorize_type: int = 0,
        avg_rgb: Optional[Tuple[int, int, int]] = None,
    ) -> int:
        effective_colorized = bool(colorized) and texture_index is not None
        effective_colorize_type = int(colorize_type) if effective_colorized else 0
        effective_avg_rgb = avg_rgb if effective_colorized else None
        key = (
            color,
            double_sided,
            texture_index,
            transparency,
            material_name,
            effective_colorized,
            effective_colorize_type,
            effective_avg_rgb,
        )
        if key in color_to_material_index:
            return color_to_material_index[key]
        idx = len(gltf_materials)
        r, g, b = color
        pbr: Dict[str, Any] = {
            "baseColorFactor": [r / 255, g / 255, b / 255, transparency],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.8,
        }
        if texture_index is not None:
            pbr["baseColorTexture"] = {"index": texture_index}
        mat_dict: Dict[str, Any] = {"pbrMetallicRoughness": pbr}
        if material_name:
            mat_dict["name"] = material_name
        if effective_colorized:
            # A colourized copy shares its source material's image untinted;
            # baseColorFactor is the target colour to re-tint it toward
            # (colorize_type 0 = hue shift, 1 = greyscale then tint).
            skp_extras: Dict[str, Any] = {
                "colorized": True,
                "colorize_type": effective_colorize_type,
            }
            if effective_avg_rgb is not None:
                skp_extras["avg_color"] = list(effective_avg_rgb)
            mat_dict["extras"] = {"sketchup": skp_extras}
        if double_sided:
            mat_dict["doubleSided"] = True
        # See scene.py's get_material_index for why: BLEND for genuinely
        # translucent materials, MASK (safe no-op on an opaque-alpha
        # texture) for textured ones, otherwise glTF's default OPAQUE.
        if transparency < 1.0:
            mat_dict["alphaMode"] = "BLEND"
        elif texture_index is not None:
            mat_dict["alphaMode"] = "MASK"
        gltf_materials.append(mat_dict)
        color_to_material_index[key] = idx
        return idx

    mesh_resources: List[InstancedMeshResource] = []
    resource_id_by_key: Dict[str, str] = {}
    tex_id_by_obj: Dict[int, Tuple[bytes, int]] = {}
    tex_id_by_bytes: Dict[bytes, int] = {}

    def byte_content_key(data: bytes) -> int:
        obj_id = id(data)
        cached = tex_id_by_obj.get(obj_id)
        if cached is not None and cached[0] is data:
            return cached[1]
        idx = tex_id_by_bytes.get(data)
        if idx is None:
            idx = len(tex_id_by_bytes)
            tex_id_by_bytes[data] = idx
        tex_id_by_obj[obj_id] = (data, idx)
        return idx

    def resolve_face_tag_color(layer_id: Any) -> Optional[Tuple[int, int, int]]:
        fname = layer_id_to_name.get(layer_id, "") if layer_id else ""
        if fname and fname != "Layer0":
            return get_layer_color(fname)
        return None

    face_layer_summary_cache: Dict[Any, Tuple[Optional[str], bool]] = {}

    def _face_layer_summary(def_id: Any) -> Tuple[Optional[str], bool]:
        hit = face_layer_summary_cache.get(def_id)
        if hit is not None or def_id in face_layer_summary_cache:
            return hit  # type: ignore[return-value]
        d = defs_dict.get(def_id)
        if d is None or not d["builder"].faces:
            res: Tuple[Optional[str], bool] = (None, False)
            face_layer_summary_cache[def_id] = res
            return res
        all_same = True
        has_untagged = False
        common_name: Optional[str] = None
        for f in d["builder"].faces.values():
            lid = f.get("layer")
            fname = layer_id_to_name.get(lid, "") if lid else ""
            if fname == "Layer0":
                fname = ""
            if fname:
                if common_name is None:
                    common_name = fname
                elif fname != common_name:
                    all_same = False
            else:
                all_same = False
                has_untagged = True
        res = (common_name if all_same else None, has_untagged)
        face_layer_summary_cache[def_id] = res
        return res

    resource_origin_by_id: Dict[str, Tuple[float, float, float]] = {}

    def mesh_resource_for(
        def_id: Any,
        inherited_color: Optional[Tuple[int, int, int]],
        layer: str,
        inherited_material: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        """Build (or reuse) the local-space mesh resource for a definition
        rendered in the given context. Returns ``None`` when the definition
        has no face geometry of its own.

        Identity of a mesh resource: (definition, effective fallback color,
        inherited material name, opacity, colorize state, texture bytes and
        tile scale) - every input that can change what
        ``_face_groups.build_local_face_groups`` produces for this
        definition. Caching on definition + colour + name alone would still
        collide when two materials share a name and RGB (for example, distinct
        VFF material folders with the same display name) yet differ in texture
        image, tile size, or transparency.
        """
        d = defs_dict.get(def_id)
        if d is None or not d["builder"].faces:
            return None

        face_tag_color_fn: Optional[Callable[[Any], Optional[Tuple[int, int, int]]]] = None
        color_part: str
        if inherited_color is not None:
            fallback_color = fallback_back_color = inherited_color
            color_part = f"{fallback_color[0]},{fallback_color[1]},{fallback_color[2]}"
        elif style_colors is not None:
            fallback_color, fallback_back_color = style_colors
            color_part = f"{fallback_color[0]},{fallback_color[1]},{fallback_color[2]}"
            if not _single_surface and fallback_back_color != fallback_color:
                color_part += f"/{fallback_back_color[0]},{fallback_back_color[1]},{fallback_back_color[2]}"
        else:
            uniform_layer, has_untagged = _face_layer_summary(def_id)
            color_layer = uniform_layer if uniform_layer is not None else layer
            fallback_color = fallback_back_color = get_layer_color(color_layer)
            if inherited_material is None:
                face_tag_color_fn = resolve_face_tag_color
            color_part = (
                f"{fallback_color[0]},{fallback_color[1]},{fallback_color[2]}"
                if (has_untagged or uniform_layer is not None or inherited_material is not None)
                else "tags"
            )
        key = f"{def_id}|{color_part}"
        if inherited_material is not None:
            tex = inherited_material.get("texture")
            if tex:
                raw_data = tex.get("data")
                data_key = str(byte_content_key(bytes(raw_data))) if raw_data else "-"
                tw = tex.get("x_scale")
                th = tex.get("y_scale")
                tile_w = tw if tw and tw > 1e-9 else 1.0
                tile_h = th if th and th > 1e-9 else 1.0
                raw_avg = tex.get("avg_color")
                avg_part = (
                    f"{int(raw_avg[0])},{int(raw_avg[1])},{int(raw_avg[2])}"
                    if raw_avg is not None and len(raw_avg) >= 3
                    else "-"
                )
                tex_part = f"{data_key}:{tile_w!r}x{tile_h!r}:{avg_part}"
            else:
                tex_part = "-"
            colorized_flag = 1 if inherited_material.get("colorized") else 0
            colorize_type = int(inherited_material.get("colorize_type") or 0)
            key += (
                f"|{inherited_material.get('name', '')}"
                f"|{resolve_transparency(inherited_material)!r}"
                f"|{colorized_flag}:{colorize_type}"
                f"|{tex_part}"
            )
        hit = resource_id_by_key.get(key)
        if hit is not None:
            return hit

        face_groups = build_local_face_groups(
            d["builder"],
            FaceGroupContext(
                material_id_to_name=material_id_to_name,
                materials=materials,
                materials_by_folder=materials_by_folder,
                texture_index_for=texture_index_for,
                fallback_color=fallback_color,
                definition_id=def_id,
                fallback_material=inherited_material,
                fallback_back_color=fallback_back_color,
                face_tag_color=face_tag_color_fn,
                include_hidden=include_hidden,
                single_surface=_single_surface,
            ),
        )

        # A definition's own geometry can sit far from its own origin (a
        # component made from geometry drawn kilometres away), where float32
        # positions lose millimetres. Store the resource relative to its
        # bounds centre in that case; the node matrices below carry the
        # offset, so placement is unchanged (openskp#834).
        resource_origin = _local_mesh_origin(
            vertex
            for group in face_groups.values()
            for vertex in group["local_verts"]
        )

        primitives: List[LocalPrimitive] = []
        for (
            color, double_sided, tex_index, transparency, material_name, unpainted_back
        ), group in face_groups.items():
            local_faces = group["local_faces"]
            if not local_faces:
                continue

            local_verts = group["local_verts"]
            local_uvs = group["local_uvs"]
            positions = array("f", [0.0]) * (len(local_verts) * 3)
            normals = array("f", [0.0]) * (len(local_verts) * 3)
            uvs = array("f", [0.0]) * (len(local_verts) * 2)
            vertex_normals_accum = group["normals_accum"]

            for i, v in enumerate(local_verts):
                # Local space, so no instance matrix is applied - only the
                # inches->metres scale and SketchUp Z-up -> glTF Y-up axis
                # swap, the same fixed conventions the baked path applies.
                positions[i * 3] = v[0] * INCHES_TO_M - resource_origin[0]
                positions[i * 3 + 1] = v[2] * INCHES_TO_M - resource_origin[1]
                positions[i * 3 + 2] = -v[1] * INCHES_TO_M - resource_origin[2]

                uvs[i * 2] = local_uvs[i][0]
                uvs[i * 2 + 1] = local_uvs[i][1]

                raw_n = vertex_normals_accum[i]
                norm_len = (raw_n[0] ** 2 + raw_n[1] ** 2 + raw_n[2] ** 2) ** 0.5
                if norm_len > 1e-6:
                    n = (raw_n[0] / norm_len, raw_n[1] / norm_len, raw_n[2] / norm_len)
                else:
                    n = (0.0, 0.0, 1.0)
                # Same axis swap as positions. No instance-matrix normal
                # transform here: that belongs to the node, and deferring it
                # is precisely what keeps mirrored/non-uniform scales
                # correct per placement.
                normals[i * 3] = n[0]
                normals[i * 3 + 1] = n[2]
                normals[i * 3 + 2] = -n[1]

            indices = array("I", [0]) * (len(local_faces) * 3)
            for i, tri in enumerate(local_faces):
                indices[i * 3] = tri[0]
                indices[i * 3 + 1] = tri[1]
                indices[i * 3 + 2] = tri[2]

            primitives.append(
                LocalPrimitive(
                    positions=positions,
                    normals=normals,
                    uvs=uvs,
                    indices=indices,
                    back_triangles=group["back_triangles"],
                    material_index=get_material_index(
                        color, double_sided, tex_index, transparency,
                        material_name, group["colorized"], group["colorize_type"],
                        group.get("avg_rgb"),
                    ),
                    unpainted_back=unpainted_back,
                )
            )

        if not primitives:
            return None

        resource_id = f"mesh_{len(mesh_resources)}"
        mesh_resources.append(
            InstancedMeshResource(
                id=resource_id,
                definition_id=def_id,
                definition_name=d.get("name") or "",
                variant_key=key,
                primitives=primitives,
                origin=resource_origin,
            )
        )
        resource_origin_by_id[resource_id] = resource_origin
        resource_id_by_key[key] = resource_id
        return resource_id

    curve_resources: List[InstancedCurveResource] = []
    curve_resource_id_by_key: Dict[str, Optional[str]] = {}
    prepared_local_curves_cache: Dict[Any, List[Tuple[List[Tuple[float, float, float]], bool, Optional[str], Optional[Dict[str, Any]]]]] = {}

    def curve_resource_for(
        def_id: Any, layer: str, mesh_origin: Tuple[float, float, float]
    ) -> Optional[str]:
        """Build (or reuse) the local-space loose-edge resource for a
        definition in the given inherited-layer context. Returns ``None``
        when the definition has no loose edges of its own.

        ``mesh_origin`` is the origin of the definition's mesh resource. It
        depends only on the definition, so it isn't part of the cache key.
        """
        if not include_curve_sets:
            return None
        d = defs_dict.get(def_id)
        if d is None:
            return None

        uniform_layer, _ = _face_layer_summary(def_id)
        effective_layer = (
            (uniform_layer if uniform_layer is not None else layer)
            if layer == "Layer0"
            else layer
        )

        key = f"{def_id}|{effective_layer}"
        if key in curve_resource_id_by_key:
            return curve_resource_id_by_key[key]

        local_runs = prepared_local_curves_cache.get(def_id)
        if local_runs is None:
            builder = d["builder"]
            prepared_runs, curve_counts = _prepare_definition_curves(
                builder, layer_id_to_name, include_hidden=include_hidden
            )
            local_runs = []
            for eids, local_verts, closed, explicit_layer in prepared_runs:
                pts = [
                    (round(v[0] * INCHES_TO_M, 6),
                     round(v[2] * INCHES_TO_M, 6),
                     round(-v[1] * INCHES_TO_M, 6))
                    for v in local_verts
                ]
                arc = _solve_run_arc(builder, eids, None, pts, closed, curve_counts)
                if any(mesh_origin):
                    pts = _relative_to(pts, mesh_origin)
                    if arc is not None:
                        arc = {**arc, "points": _relative_to(arc["points"], mesh_origin)}
                local_runs.append((pts, closed, explicit_layer, arc))
            prepared_local_curves_cache[def_id] = local_runs

        if not local_runs:
            curve_resource_id_by_key[key] = None
            return None

        curves = [
            LocalCurve(
                points_m=pts,
                closed=closed,
                layer=explicit_layer if explicit_layer is not None else effective_layer,
                arc=arc,
            )
            for pts, closed, explicit_layer, arc in local_runs
        ]

        resource_id = f"curve_{len(curve_resources)}"
        curve_resources.append(
            InstancedCurveResource(
                id=resource_id,
                definition_id=def_id,
                definition_name=d.get("name") or "",
                curves=curves,
                origin=mesh_origin,
            )
        )
        curve_resource_id_by_key[key] = resource_id
        return resource_id

    def walk(
        def_id: Any,
        current_matrix: List[float],
        parent_layer: str,
        inherited_color: Optional[Tuple[int, int, int]],
        inherited_material: Optional[Dict[str, Any]] = None,
    ) -> List[InstancedNode]:
        """Walk a definition's placed instances, emitting one node each.

        ``current_matrix`` is the accumulated SketchUp-space matrix and is
        used ONLY to report each node's absolute ``position_mm`` (matching
        the baked path's metadata); the geometry itself never sees it.
        """
        d = defs_dict.get(def_id)
        if d is None:
            return []

        nodes: List[InstancedNode] = []
        for inst in d["builder"].instances:
            ref_idx = inst["ref_idx"]
            new_matrix = _core.multiply_matrices(current_matrix, inst["matrix"])

            l_name = parent_layer
            inst_color = inherited_color
            inst_material = inherited_material
            properties: Dict[str, str] = dict(inst.get("properties") or {})
            raw_attr_dicts = inst.get("attribute_dictionaries")
            attribute_dicts: Dict[str, Dict[str, str]] = {}
            name_override: Optional[str] = None

            # A classic (pre-2021) instance has no D007: its own tag and paint
            # were read with it.
            l_name = layer_id_to_name.get(inst.get("layer_id"), l_name)
            painted = resolve_material(
                inst.get("material_id"), material_id_to_name, materials, materials_by_folder
            )
            if painted:
                inst_color = resolve_color(painted)
                inst_material = painted

            d007 = next((c for c in inst["children"] if c["tag"] == "D007"), None)
            if d007:
                d207 = next((c for c in d007["children"] if c["tag"] == "D207"), None)
                if d207 and d207["payload"]:
                    p = d207["payload"]
                    l_id = p[0] if len(p) == 1 else _core.parse_var_int(p, 0, len(p))
                    l_name = layer_id_to_name.get(l_id, parent_layer)

                d107 = next((c for c in d007["children"] if c["tag"] == "D107"), None)
                if d107:
                    inst_mat_id = _core.parse_var_int(d107["payload"], 0, len(d107["payload"]))
                    mat = resolve_material(
                        inst_mat_id, material_id_to_name, materials, materials_by_folder
                    )
                    if mat is not None:
                        c = mat["color"]
                        inst_color = (c["r"], c["g"], c["b"])
                        inst_material = mat

                try:
                    raw_attr_dicts = _core.extract_attribute_dictionaries(d007)
                    dynamic = raw_attr_dicts.get("dynamic_attributes", {})
                    properties = {k: _core._stringify_vff_attr_value(v) for k, v in dynamic.items()}
                except Exception:
                    raw_attr_dicts = None
                    logger.debug(
                        "Failed to extract attribute dictionaries for instance %r (ref_idx=%r)",
                        inst.get("name"), ref_idx, exc_info=True,
                    )

            # See openskp.scene.build_scene's identical loop for why
            # SU_InstanceSet is skipped and name/label/code take priority as
            # the display-name override.
            if raw_attr_dicts:
                for dict_name, entries in raw_attr_dicts.items():
                    if dict_name in ("dynamic_attributes", "SU_InstanceSet"):
                        continue
                    attribute_dicts[dict_name] = {
                        k: _core._stringify_vff_attr_value(v) for k, v in entries.items()
                    }
                    if name_override is None:
                        for key in name_override_keys:
                            if key in entries and entries[key] is not None:
                                s = _core._stringify_vff_attr_value(entries[key])
                                if s:
                                    name_override = s
                                    break

            def_name = (defs_dict.get(ref_idx) or {}).get("name") or ""
            # Fallback order: an attribute-dict name/label/code override,
            # then the instance's own explicit name, then the definition's
            # own name IF it's not itself just SketchUp's auto-generated
            # "Group#1"/"Component#12" placeholder (no more meaningful than
            # the internal index below), then finally the internal index -
            # the only case with no real name anywhere in the source file.
            inst_name = inst["name"] or (
                def_name if def_name and not _is_generic_definition_name(def_name) else ""
            ) or f"Component_{ref_idx}"
            display_name = name_override or inst_name
            name_is_generated = not (name_override or inst["name"] or (
                def_name and not _is_generic_definition_name(def_name)
            ))
            instance_counter[0] += 1
            if instance_counter[0] % _PROGRESS_INTERVAL == 0:
                logger.debug("Processed %d placed instances", instance_counter[0])

            if ref_idx in active_definitions:
                raise SkpParseError(
                    "Recursive component definition",
                    stage="build_scene", definition_id=ref_idx,
                )
            active_definitions.add(ref_idx)
            children = walk(ref_idx, new_matrix, l_name, inst_color, inst_material)
            active_definitions.discard(ref_idx)

            node_layer = l_name
            if l_name == "Layer0" and not children and ref_idx in defs_dict:
                child_uniform, _ = _face_layer_summary(ref_idx)
                if child_uniform is not None:
                    node_layer = child_uniform

            tx = new_matrix[9] * INCHES_TO_MM if len(new_matrix) > 9 else 0.0
            ty = new_matrix[10] * INCHES_TO_MM if len(new_matrix) > 10 else 0.0
            tz = new_matrix[11] * INCHES_TO_MM if len(new_matrix) > 11 else 0.0

            mesh_rid = mesh_resource_for(ref_idx, inst_color, l_name, inst_material)
            mesh_origin = resource_origin_by_id.get(mesh_rid, (0.0, 0.0, 0.0)) if mesh_rid else (0.0, 0.0, 0.0)
            node_matrix = _to_gltf_matrix(inst["matrix"])
            if any(mesh_origin):
                # The resource's positions are relative to mesh_origin, so the
                # node translates by it before its own placement transform.
                # Children inherit node_matrix, so undo that shift on each
                # direct child first so nested components stay in place
                # (openskp#903).
                node_matrix = _mul4(node_matrix, _translation4(mesh_origin))
                if children:
                    undo = _translation4((-mesh_origin[0], -mesh_origin[1], -mesh_origin[2]))
                    for child in children:
                        child.matrix = _mul4(undo, child.matrix)

            nodes.append(
                InstancedNode(
                    name=display_name,
                    name_is_generated=name_is_generated,
                    definition_name=def_name,
                    layer=node_layer,
                    matrix=node_matrix,
                    position_mm=(round(tx, 2), round(ty, 2), round(tz, 2)),
                    properties=properties,
                    attribute_dictionaries=attribute_dicts,
                    definition_attribute_dictionaries=_definition_dicts(ref_idx),
                    guid=inst.get("ref_guid") or "",
                    hidden=bool(inst.get("hidden", False)),
                    mesh_resource_id=mesh_rid,
                    curve_resource_id=curve_resource_for(ref_idx, l_name, mesh_origin),
                    mesh_origin=mesh_origin,
                    children=children,
                )
            )

        return nodes

    identity_mat = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1.0]
    root_children = walk("ROOT", identity_mat, "Layer0", None)

    # Loose geometry drawn straight into the model (not inside any
    # component/group) is kept, as the baked path keeps it: it becomes the
    # root node's own mesh/curve resource.
    root_mesh_resource_id = mesh_resource_for("ROOT", None, "Layer0")
    root_mesh_origin = (
        resource_origin_by_id.get(root_mesh_resource_id, (0.0, 0.0, 0.0))
        if root_mesh_resource_id
        else (0.0, 0.0, 0.0)
    )
    root_curve_resource_id = curve_resource_for("ROOT", "Layer0", root_mesh_origin)

    if any(root_mesh_origin) and root_children:
        undo = _translation4((-root_mesh_origin[0], -root_mesh_origin[1], -root_mesh_origin[2]))
        for child in root_children:
            child.matrix = _mul4(undo, child.matrix)

    scene_hierarchy = InstancedNode(
        name="ROOT",
        definition_name="ROOT_MODEL",
        layer="Layer0",
        matrix=_translation4(root_mesh_origin) if any(root_mesh_origin) else IDENTITY_GLTF,
        position_mm=(0.0, 0.0, 0.0),
        properties={},
        hidden=False,
        mesh_resource_id=root_mesh_resource_id,
        curve_resource_id=root_curve_resource_id,
        mesh_origin=root_mesh_origin,
        children=root_children,
    )

    # Bounds of the scene AS PLACED: walk the tree, transform each
    # resource's local corners by the accumulated node matrix. Only the 8
    # corners of each resource's local box are transformed rather than every
    # vertex - an affine transform maps a box's corners to the corners of
    # the transformed box, so the result is exact for the axis-aligned
    # bounds, at a fraction of the cost.
    resource_by_id = {r.id: r for r in mesh_resources}
    local_box_cache: Dict[str, Optional[Tuple[List[float], List[float]]]] = {}

    def local_box(resource_id: str) -> Optional[Tuple[List[float], List[float]]]:
        if resource_id in local_box_cache:
            return local_box_cache[resource_id]
        res = resource_by_id.get(resource_id)
        box = None
        if res:
            lo = [float("inf")] * 3
            hi = [float("-inf")] * 3
            # Stored positions are already in the placing node's shifted
            # local frame (world = parent @ node.matrix includes res.origin).
            for prim in res.primitives:
                for i in range(0, len(prim.positions), 3):
                    for k in range(3):
                        v = prim.positions[i + k]
                        if v < lo[k]:
                            lo[k] = v
                        if v > hi[k]:
                            hi[k] = v
            if lo[0] != float("inf"):
                box = (lo, hi)
        local_box_cache[resource_id] = box
        return box

    b_min = [float("inf")] * 3
    b_max = [float("-inf")] * 3

    def accumulate(node: InstancedNode, parent: Tuple[float, ...]) -> None:
        world = _mul4(parent, node.matrix)
        if node.mesh_resource_id is not None:
            box = local_box(node.mesh_resource_id)
            if box:
                lo, hi = box
                for c in range(8):
                    x = hi[0] if c & 1 else lo[0]
                    y = hi[1] if c & 2 else lo[1]
                    z = hi[2] if c & 4 else lo[2]
                    wx = world[0] * x + world[4] * y + world[8] * z + world[12]
                    wy = world[1] * x + world[5] * y + world[9] * z + world[13]
                    wz = world[2] * x + world[6] * y + world[10] * z + world[14]
                    if wx < b_min[0]:
                        b_min[0] = wx
                    if wy < b_min[1]:
                        b_min[1] = wy
                    if wz < b_min[2]:
                        b_min[2] = wz
                    if wx > b_max[0]:
                        b_max[0] = wx
                    if wy > b_max[1]:
                        b_max[1] = wy
                    if wz > b_max[2]:
                        b_max[2] = wz
        for child in node.children:
            accumulate(child, world)

    accumulate(scene_hierarchy, IDENTITY_GLTF)

    bounds: Optional[SceneBounds] = None
    if b_min[0] != float("inf"):
        bounds = SceneBounds(
            min=(b_min[0], b_min[1], b_min[2]),
            max=(b_max[0], b_max[1], b_max[2]),
            size=(b_max[0] - b_min[0], b_max[1] - b_min[1], b_max[2] - b_min[2]),
            center=((b_min[0] + b_max[0]) / 2, (b_min[1] + b_max[1]) / 2, (b_min[2] + b_max[2]) / 2),
        )

    if _bake_colorized_textures and textures:
        from .export import glb as _glb_mod

        textures, gltf_materials = _glb_mod._bake_scene_textures(
            textures, gltf_materials, log=logger
        )

    logger.info(
        "Instanced scene build complete: %d instances, %d mesh resources, "
        "%d curve resources (%.2fs)",
        instance_counter[0], len(mesh_resources), len(curve_resources),
        time.monotonic() - t0,
    )

    return InstancedScene(
        bounds=bounds,
        scene_hierarchy=scene_hierarchy,
        mesh_resources=mesh_resources,
        curve_resources=curve_resources,
        gltf_materials=gltf_materials,
        textures=textures,
        layer_hidden=dict(parsed.get("layer_hidden") or {}),
        unread_root_entities=int(parsed.get("unread_root_entities", 0)),
        pages=_convert_pages(parsed),
    )
