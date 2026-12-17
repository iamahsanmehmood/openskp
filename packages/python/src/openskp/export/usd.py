"""OpenUSD ASCII (``.usda``) export (#731).

Writes a SketchUp model (via :meth:`SkpFile.build_instanced_scene`, or a
pre-built :class:`~openskp.instanced_scene.InstancedScene` /
:class:`~openskp.scene.Scene`) directly as standard ``#usda 1.0`` text with no
external USD dependency required:

* **Geometry**: triangulated ``Mesh`` prims in metres (``metersPerUnit = 1.0``,
  ``upAxis = "Y"``) with vertex positions, vertex normals, ``primvars:st`` UVs,
  ``doubleSided``, and tight ``extent`` bounds.
* **Materials**: ``UsdPreviewSurface`` shaders (linear sRGB ``diffuseColor``,
  ``opacity``, ``metallic``, ``roughness``) plus ``UsdUVTexture`` +
  ``UsdPrimvarReader_float2`` networks for textured materials.
* **Instances**: deduplicated ``InstancedMeshResource`` prototypes declared
  under ``class "_Prototypes"`` and placed in the scene hierarchy via internal
  USD ``prepend references`` (with ``instanceable = true``).

Example::

    from openskp import SkpFile
    from openskp.export import usd

    skp = SkpFile.open("model.skp")
    usd.export(skp, "out/model.usda")   # also writes out/textures/* if textured
"""

from __future__ import annotations

import math
import pathlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..instanced_scene import InstancedNode, InstancedScene, LocalPrimitive
from ..model import SkpFile
from ..scene import Scene, SceneTexture

UsdSource = Union[str, pathlib.Path, SkpFile, InstancedScene, Scene]

_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg"}
_IDENT_BAD = re.compile(r"[^A-Za-z0-9_]")


# ── Helpers ───────────────────────────────────────────────────────────────


def _clean_float(val: float) -> float:
    f = float(val)
    if not math.isfinite(f) or f == 0.0:
        return 0.0
    return f


def _fmt_f(val: float) -> str:
    f = _clean_float(val)
    s = f"{f:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _fmt_d(val: float) -> str:
    """Format a float64 transform component preserving sub-millimetre precision at km offsets."""
    f = _clean_float(val)
    if abs(f) < 1e-12:
        return "0"
    s = f"{f:.12g}"
    return "0" if s in ("", "-0") else s


def _srgb_to_linear(c: float) -> float:
    c = max(0.0, min(1.0, float(c)))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _usd_ident(name: str, fallback: str = "Prim") -> str:
    cleaned = _IDENT_BAD.sub("_", (name or "").strip())
    if not cleaned:
        return fallback
    if cleaned[0].isdigit():
        cleaned = f"_{cleaned}"
    return cleaned


def _unique_ident(used: set[str], desired: str, fallback: str = "Prim") -> str:
    base = _usd_ident(desired, fallback)
    if base not in used:
        used.add(base)
        return base
    i = 1
    while f"{base}_{i}" in used:
        i += 1
    cand = f"{base}_{i}"
    used.add(cand)
    return cand


def _is_identity_matrix(m: Sequence[float], tol: float = 1e-9) -> bool:
    if len(m) != 16:
        return True
    for idx in range(16):
        expected = 1.0 if (idx % 5 == 0) else 0.0
        if abs(float(m[idx]) - expected) > tol:
            return False
    return True


def _format_matrix4d(col_major: Sequence[float]) -> str:
    """Format a 16-element column-major matrix as a USD row-vector ``matrix4d``."""
    m = [_fmt_d(v) for v in col_major]
    return (
        f"( ({m[0]}, {m[1]}, {m[2]}, {m[3]}), "
        f"({m[4]}, {m[5]}, {m[6]}, {m[7]}), "
        f"({m[8]}, {m[9]}, {m[10]}, {m[11]}), "
        f"({m[12]}, {m[13]}, {m[14]}, {m[15]}) )"
    )


def _compute_extent(
    positions: Sequence[float],
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    if not positions:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    xs = positions[0::3]
    ys = positions[1::3]
    zs = positions[2::3]
    return (
        (_clean_float(min(xs)), _clean_float(min(ys)), _clean_float(min(zs))),
        (_clean_float(max(xs)), _clean_float(max(ys)), _clean_float(max(zs))),
    )


def _texture_files(
    textures: Sequence[SceneTexture],
    texture_dir: str,
) -> Tuple[List[Optional[str]], Dict[str, bytes]]:
    """Assign deterministic relative filenames to supported PNG/JPEG textures."""
    normalized = texture_dir.replace("\\", "/")
    if any(ch in normalized for ch in ("@", "\n", "\r", '"')):
        raise ValueError(f"unsupported characters in texture_dir: {texture_dir!r}")
    paths: List[Optional[str]] = []
    files: Dict[str, bytes] = {}
    prefix = normalized.strip("/")
    for idx, tex in enumerate(textures):
        ext = _EXTENSIONS.get(tex.mime_type)
        if ext is None or not tex.data:
            paths.append(None)
            continue
        rel = f"{prefix}/tex_{idx}.{ext}" if prefix else f"tex_{idx}.{ext}"
        paths.append(rel)
        files[rel] = bytes(tex.data)
    return paths, files


def _resolve_double_sided(
    gltf_materials: Sequence[Dict[str, Any]],
    material_index: int,
    *,
    dropped_unpainted_back: bool,
) -> bool:
    """Determine USD ``doubleSided`` for a primitive after skipping ``unpainted_back``."""
    if not (0 <= material_index < len(gltf_materials)):
        return True
    mat = gltf_materials[material_index]
    if mat.get("doubleSided", False):
        return True
    # Unpainted faces whose unpainted_back twin was omitted stay double-sided
    # so they remain visible from behind; distinct front/back material pairs
    # stay single-sided (doubleSided = 0) to avoid Z-fighting.
    return dropped_unpainted_back and "name" not in mat


# ── Public result type ────────────────────────────────────────────────────


@dataclass
class UsdDocument:
    """An OpenUSD ASCII (``.usda``) document and any sidecar texture images.

    Attributes:
        usda: Complete UTF-8 ``#usda 1.0`` text.
        textures: Relative path (e.g. ``"textures/tex_0.png"``) -> raw image
            bytes referenced by ``UsdUVTexture`` shaders in :attr:`usda`.
    """

    usda: str
    textures: Dict[str, bytes] = field(default_factory=dict)


# ── USDA emitters ─────────────────────────────────────────────────────────


def _emit_materials(
    lines: List[str],
    gltf_materials: Sequence[Dict[str, Any]],
    tex_paths: Sequence[Optional[str]],
    *,
    write_textures: bool,
) -> List[str]:
    """Emit ``def Scope "Materials"`` and return the USD prim path for each material index."""
    mat_paths: List[str] = []
    used_names: set[str] = set()
    lines.append('    def Scope "Materials"')
    lines.append("    {")

    for idx, mat in enumerate(gltf_materials):
        raw_name = str(mat.get("name") or f"Material_{idx}")
        prim_name = _unique_ident(used_names, raw_name, f"Material_{idx}")
        prim_path = f"/World/Materials/{prim_name}"
        mat_paths.append(prim_path)

        pbr = mat.get("pbrMetallicRoughness") or {}
        bcf = pbr.get("baseColorFactor") or [0.8, 0.8, 0.8, 1.0]
        r_lin = _srgb_to_linear(bcf[0])
        g_lin = _srgb_to_linear(bcf[1])
        b_lin = _srgb_to_linear(bcf[2])
        alpha = max(0.0, min(1.0, float(bcf[3]) if len(bcf) > 3 else 1.0))
        metallic = max(0.0, min(1.0, float(pbr.get("metallicFactor", 0.0))))
        roughness = max(0.0, min(1.0, float(pbr.get("roughnessFactor", 0.8))))

        tex_rel: Optional[str] = None
        if write_textures and "baseColorTexture" in pbr:
            t_idx = int(pbr["baseColorTexture"].get("index", -1))
            if 0 <= t_idx < len(tex_paths):
                tex_rel = tex_paths[t_idx]

        lines.append(f'        def Material "{prim_name}"')
        lines.append("        {")
        lines.append(
            f"            token outputs:surface.connect = <{prim_path}/PreviewSurface.outputs:surface>"
        )
        lines.append('            def Shader "PreviewSurface"')
        lines.append("            {")
        lines.append('                uniform token info:id = "UsdPreviewSurface"')
        if tex_rel is not None:
            lines.append(
                f"                color3f inputs:diffuseColor.connect = <{prim_path}/DiffuseTexture.outputs:rgb>"
            )
        else:
            lines.append(
                f"                color3f inputs:diffuseColor = ({_fmt_f(r_lin)}, {_fmt_f(g_lin)}, {_fmt_f(b_lin)})"
            )
        lines.append(f"                float inputs:metallic = {_fmt_f(metallic)}")
        lines.append(f"                float inputs:roughness = {_fmt_f(roughness)}")
        if alpha < 1.0 - 1e-6:
            lines.append(f"                float inputs:opacity = {_fmt_f(alpha)}")
        lines.append("                token outputs:surface")
        lines.append("            }")

        if tex_rel is not None:
            lines.append('            def Shader "PrimvarReader"')
            lines.append("            {")
            lines.append(
                '                uniform token info:id = "UsdPrimvarReader_float2"'
            )
            lines.append('                string inputs:varname = "st"')
            lines.append("                float2 outputs:result")
            lines.append("            }")
            lines.append('            def Shader "DiffuseTexture"')
            lines.append("            {")
            lines.append('                uniform token info:id = "UsdUVTexture"')
            lines.append(f"                asset inputs:file = @./{tex_rel}@")
            lines.append('                token inputs:sourceColorSpace = "sRGB"')
            lines.append('                token inputs:wrapS = "repeat"')
            lines.append('                token inputs:wrapT = "repeat"')
            lines.append(
                f"                float2 inputs:st.connect = <{prim_path}/PrimvarReader.outputs:result>"
            )
            lines.append("                float3 outputs:rgb")
            lines.append("            }")

        lines.append("        }")

    lines.append("    }")
    return mat_paths


def _emit_mesh_prim(
    lines: List[str],
    indent: str,
    prim_name: str,
    positions: Sequence[float],
    normals: Sequence[float],
    uvs: Sequence[float],
    indices: Sequence[int],
    material_path: Optional[str],
    double_sided: bool,
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> None:
    tri_count = len(indices) // 3
    if tri_count == 0 or len(positions) < 9:
        return

    bmin, bmax = _compute_extent(positions)
    if material_path is not None:
        lines.append(f'{indent}def Mesh "{prim_name}" (')
        lines.append(f'{indent}    prepend apiSchemas = ["MaterialBindingAPI"]')
        lines.append(f"{indent})")
    else:
        lines.append(f'{indent}def Mesh "{prim_name}"')
    lines.append(f"{indent}{{")
    lines.append(f"{indent}    bool doubleSided = {1 if double_sided else 0}")
    if any(origin):
        ox, oy, oz = origin
        lines.append(
            f"{indent}    double3 xformOp:translate = ({_fmt_d(ox)}, {_fmt_d(oy)}, {_fmt_d(oz)})"
        )
        lines.append(f'{indent}    uniform token[] xformOpOrder = ["xformOp:translate"]')
    lines.append(
        f"{indent}    float3[] extent = [("
        f"{_fmt_f(bmin[0])}, {_fmt_f(bmin[1])}, {_fmt_f(bmin[2])}), ("
        f"{_fmt_f(bmax[0])}, {_fmt_f(bmax[1])}, {_fmt_f(bmax[2])})]"
    )

    fvc = ", ".join(["3"] * tri_count)
    lines.append(f"{indent}    int[] faceVertexCounts = [{fvc}]")
    fvi = ", ".join(str(int(i)) for i in indices[: tri_count * 3])
    lines.append(f"{indent}    int[] faceVertexIndices = [{fvi}]")

    if material_path is not None:
        lines.append(f"{indent}    rel material:binding = <{material_path}>")

    pts_str = ", ".join(
        f"({_fmt_f(positions[i])}, {_fmt_f(positions[i + 1])}, {_fmt_f(positions[i + 2])})"
        for i in range(0, len(positions) - 2, 3)
    )
    lines.append(f"{indent}    point3f[] points = [{pts_str}]")

    if len(normals) == len(positions):
        nrm_str = ", ".join(
            f"({_fmt_f(normals[i])}, {_fmt_f(normals[i + 1])}, {_fmt_f(normals[i + 2])})"
            for i in range(0, len(normals) - 2, 3)
        )
        lines.append(f"{indent}    normal3f[] normals = [{nrm_str}] (")
        lines.append(f'{indent}        interpolation = "vertex"')
        lines.append(f"{indent}    )")

    v_count = len(positions) // 3
    if len(uvs) == v_count * 2:
        # glTF V=0 is top; USD UsdUVTexture V=0 is bottom
        uv_str = ", ".join(
            f"({_fmt_f(uvs[i])}, {_fmt_f(1.0 - float(uvs[i + 1]))})"
            for i in range(0, len(uvs) - 1, 2)
        )
        lines.append(f"{indent}    texCoord2f[] primvars:st = [{uv_str}] (")
        lines.append(f'{indent}        interpolation = "vertex"')
        lines.append(f"{indent}    )")

    lines.append(f'{indent}    uniform token subdivisionScheme = "none"')
    lines.append(f"{indent}}}")


def _has_hidden_node(node: InstancedNode) -> bool:
    if node.hidden:
        return True
    return any(_has_hidden_node(child) for child in node.children)


def _collect_visible_resource_ids(root: InstancedNode) -> set[str]:
    used: set[str] = set()

    def _walk(node: InstancedNode) -> None:
        if node.hidden:
            return
        if node.mesh_resource_id is not None:
            used.add(node.mesh_resource_id)
        for child in node.children:
            _walk(child)

    _walk(root)
    return used


def _emit_instanced_scene(
    scene: InstancedScene,
    *,
    write_textures: bool,
    texture_dir: str,
    include_hidden: bool = False,
) -> UsdDocument:
    filter_hidden = (not include_hidden) and _has_hidden_node(scene.scene_hierarchy)
    if filter_hidden:
        visible_ids = _collect_visible_resource_ids(scene.scene_hierarchy)
        kept_resources = [r for r in scene.mesh_resources if r.id in visible_ids]
        used_mat_indices = {
            p.material_index
            for res in kept_resources
            for p in res.primitives
            if not p.unpainted_back and len(p.indices) >= 3
            and 0 <= p.material_index < len(scene.gltf_materials)
        }
        mat_remap: Dict[int, int] = {}
        raw_kept_mats: List[Dict[str, Any]] = []
        for idx, mat in enumerate(scene.gltf_materials):
            if idx in used_mat_indices:
                mat_remap[idx] = len(raw_kept_mats)
                raw_kept_mats.append(mat)
        used_tex_indices: set[int] = set()
        for mat in raw_kept_mats:
            pbr = mat.get("pbrMetallicRoughness") or {}
            tex_ref = pbr.get("baseColorTexture")
            if isinstance(tex_ref, dict) and isinstance(tex_ref.get("index"), int):
                t_idx = tex_ref["index"]
                if 0 <= t_idx < len(scene.textures):
                    used_tex_indices.add(t_idx)
        tex_remap: Dict[int, int] = {}
        kept_textures: List[Any] = []
        for idx, tex in enumerate(scene.textures):
            if idx in used_tex_indices:
                tex_remap[idx] = len(kept_textures)
                kept_textures.append(tex)
        kept_materials: List[Dict[str, Any]] = []
        for mat in raw_kept_mats:
            pbr = mat.get("pbrMetallicRoughness") or {}
            tex_ref = pbr.get("baseColorTexture")
            if isinstance(tex_ref, dict) and tex_ref.get("index") in tex_remap:
                new_pbr = dict(pbr)
                new_pbr["baseColorTexture"] = {
                    **tex_ref,
                    "index": tex_remap[tex_ref["index"]],
                }
                kept_materials.append({**mat, "pbrMetallicRoughness": new_pbr})
            else:
                kept_materials.append(mat)
    else:
        kept_resources = scene.mesh_resources
        kept_materials = scene.gltf_materials
        kept_textures = scene.textures
        mat_remap = {}

    tex_paths, tex_files = (
        _texture_files(kept_textures, texture_dir) if write_textures else ([], {})
    )

    lines: List[str] = [
        "#usda 1.0",
        "(",
        '    defaultPrim = "World"',
        "    metersPerUnit = 1",
        '    upAxis = "Y"',
        ")",
        "",
        'def Xform "World"',
        "{",
    ]

    mat_paths = _emit_materials(
        lines,
        kept_materials,
        tex_paths,
        write_textures=write_textures,
    )

    # Emit deduplicated mesh-resource prototypes under a non-rendered class prim
    proto_paths: Dict[str, str] = {}
    if kept_resources:
        lines.append('    class "_Prototypes"')
        lines.append("    {")
        used_protos: set[str] = set()
        for res_idx, res in enumerate(kept_resources):
            dropped_unpainted_back = any(p.unpainted_back for p in res.primitives)
            prims: Sequence[LocalPrimitive] = [
                p
                for p in res.primitives
                if not p.unpainted_back and len(p.indices) >= 3
            ]
            if not prims:
                continue
            p_name = _unique_ident(
                used_protos,
                res.definition_name or res.id or f"Mesh_{res_idx}",
                f"Mesh_{res_idx}",
            )
            proto_path = f"/World/_Prototypes/{p_name}"
            proto_paths[res.id] = proto_path
            lines.append(f'        def Xform "{p_name}"')
            lines.append("        {")
            for p_idx, prim in enumerate(prims):
                m_idx = (
                    mat_remap.get(prim.material_index, -1)
                    if filter_hidden
                    else prim.material_index
                )
                mat_path = mat_paths[m_idx] if 0 <= m_idx < len(mat_paths) else None
                double_sided = _resolve_double_sided(
                    kept_materials,
                    m_idx,
                    dropped_unpainted_back=dropped_unpainted_back,
                )
                _emit_mesh_prim(
                    lines,
                    "            ",
                    f"Prim_{p_idx}",
                    prim.positions,
                    prim.normals,
                    prim.uvs,
                    prim.indices,
                    mat_path,
                    double_sided,
                )
            lines.append("        }")
        lines.append("    }")

    # Emit scene hierarchy; each node referencing a mesh resource uses an internal USD reference
    root_node = scene.scene_hierarchy
    lines.append('    def Xform "Scene"')
    lines.append("    {")
    if not _is_identity_matrix(root_node.matrix):
        lines.append(
            f"        matrix4d xformOp:transform = {_format_matrix4d(root_node.matrix)}"
        )
        lines.append('        uniform token[] xformOpOrder = ["xformOp:transform"]')

    def _has_emittable(node: InstancedNode) -> bool:
        if node.hidden:
            return False
        if node.mesh_resource_id is not None and node.mesh_resource_id in proto_paths:
            return True
        return any(_has_emittable(c) for c in node.children)

    def _emit_node(node: InstancedNode, indent: str, sibling_names: set[str]) -> None:
        if filter_hidden and node.hidden:
            return
        proto_path = (
            proto_paths.get(node.mesh_resource_id)
            if node.mesh_resource_id is not None
            else None
        )
        visible_children = (
            [c for c in node.children if _has_emittable(c)]
            if filter_hidden
            else list(node.children)
        )
        if proto_path is None and not visible_children:
            return

        node_name = _unique_ident(
            sibling_names,
            node.name or node.definition_name or "Node",
            "Node",
        )
        has_xform = not _is_identity_matrix(node.matrix)

        # If a node has both its own mesh AND children, place the instanced
        # reference on a dedicated child Xform so USD instanceable prims stay
        # leaf-clean (OpenUSD forbids editing children inside an instanceable prim).
        if proto_path is not None and not visible_children:
            lines.append(f'{indent}def Xform "{node_name}" (')
            lines.append(f"{indent}    instanceable = true")
            lines.append(f"{indent}    prepend references = <{proto_path}>")
            lines.append(f"{indent})")
            lines.append(f"{indent}{{")
            if has_xform:
                lines.append(
                    f"{indent}    matrix4d xformOp:transform = {_format_matrix4d(node.matrix)}"
                )
                lines.append(
                    f'{indent}    uniform token[] xformOpOrder = ["xformOp:transform"]'
                )
            lines.append(f"{indent}}}")
            return

        lines.append(f'{indent}def Xform "{node_name}"')
        lines.append(f"{indent}{{")
        if has_xform:
            lines.append(
                f"{indent}    matrix4d xformOp:transform = {_format_matrix4d(node.matrix)}"
            )
            lines.append(
                f'{indent}    uniform token[] xformOpOrder = ["xformOp:transform"]'
            )
        child_names: set[str] = set()
        if proto_path is not None:
            geo_name = _unique_ident(child_names, "Geometry", "Geometry")
            lines.append(f'{indent}    def Xform "{geo_name}" (')
            lines.append(f"{indent}        instanceable = true")
            lines.append(f"{indent}        prepend references = <{proto_path}>")
            lines.append(f"{indent}    )")
            lines.append(f"{indent}    {{")
            lines.append(f"{indent}    }}")
        for child in visible_children:
            _emit_node(child, indent + "    ", child_names)
        lines.append(f"{indent}}}")

    root_names: set[str] = set()
    if include_hidden or not root_node.hidden:
        if (
            root_node.mesh_resource_id is not None
            and root_node.mesh_resource_id in proto_paths
        ):
            geo_name = _unique_ident(root_names, "RootGeometry", "RootGeometry")
            lines.append(f'        def Xform "{geo_name}" (')
            lines.append("            instanceable = true")
            lines.append(
                f"            prepend references = <{proto_paths[root_node.mesh_resource_id]}>"
            )
            lines.append("        )")
            lines.append("        {")
            lines.append("        }")
        for child in root_node.children:
            _emit_node(child, "        ", root_names)

    lines.append("    }")
    lines.append("}")
    lines.append("")
    return UsdDocument(usda="\n".join(lines), textures=tex_files)


def _emit_baked_scene(
    scene: Scene,
    *,
    write_textures: bool,
    texture_dir: str,
) -> UsdDocument:
    tex_paths, tex_files = (
        _texture_files(scene.textures, texture_dir) if write_textures else ([], {})
    )
    lines: List[str] = [
        "#usda 1.0",
        "(",
        '    defaultPrim = "World"',
        "    metersPerUnit = 1",
        '    upAxis = "Y"',
        ")",
        "",
        'def Xform "World"',
        "{",
    ]
    mat_paths = _emit_materials(
        lines,
        scene.gltf_materials,
        tex_paths,
        write_textures=write_textures,
    )
    lines.append('    def Xform "Scene"')
    lines.append("    {")
    used_names: set[str] = set()
    dropped_unpainted_back = any(p.unpainted_back for p in scene.glb_primitives)
    for idx, prim in enumerate(scene.glb_primitives):
        if prim.unpainted_back or len(prim.indices) < 3:
            continue
        p_name = _unique_ident(
            used_names, prim.geom_name or f"Mesh_{idx}", f"Mesh_{idx}"
        )
        m_idx = prim.material_index
        mat_path = mat_paths[m_idx] if 0 <= m_idx < len(mat_paths) else None
        double_sided = _resolve_double_sided(
            scene.gltf_materials,
            m_idx,
            dropped_unpainted_back=dropped_unpainted_back,
        )
        _emit_mesh_prim(
            lines,
            "        ",
            p_name,
            prim.positions,
            prim.normals,
            prim.uvs,
            prim.indices,
            mat_path,
            double_sided,
            origin=prim.origin,
        )
    lines.append("    }")
    lines.append("}")
    lines.append("")
    return UsdDocument(usda="\n".join(lines), textures=tex_files)


# ── Public entry points ───────────────────────────────────────────────────


def to_usda(
    src: UsdSource,
    *,
    textures: bool = True,
    texture_dir: str = "textures",
    include_hidden: bool = False,
) -> UsdDocument:
    """Serialize a SketchUp model or scene to an OpenUSD ASCII (``.usda``) document.

    When *src* is a path, :class:`SkpFile`, or :class:`InstancedScene`, shared
    component definitions are emitted once under ``class "_Prototypes"`` and
    placed via internal USD ``prepend references`` (``instanceable = true``).
    When *src* is a baked :class:`Scene`, each primitive is emitted directly as
    a ``Mesh`` prim.

    Args:
        src: Input ``.skp`` path, :class:`SkpFile`, :class:`InstancedScene`, or
            baked :class:`Scene`.
        textures: When ``True`` (default), emit ``UsdUVTexture`` networks and
            collect sidecar texture images in :attr:`UsdDocument.textures`.
        texture_dir: Relative folder name for sidecar textures (default
            ``"textures"``).
        include_hidden: Passed to ``build_instanced_scene()`` when *src* is a
            path or :class:`SkpFile`.

    Returns:
        A :class:`UsdDocument` holding the ``#usda 1.0`` text and any texture
        image bytes.
    """
    if isinstance(src, InstancedScene):
        return _emit_instanced_scene(
            src,
            write_textures=textures,
            texture_dir=texture_dir,
            include_hidden=include_hidden,
        )
    if isinstance(src, Scene):
        return _emit_baked_scene(src, write_textures=textures, texture_dir=texture_dir)
    if isinstance(src, SkpFile):
        inst_scene = src.build_instanced_scene(include_hidden=include_hidden)
        return _emit_instanced_scene(
            inst_scene,
            write_textures=textures,
            texture_dir=texture_dir,
            include_hidden=include_hidden,
        )
    skp = SkpFile.open(pathlib.Path(src))
    inst_scene = skp.build_instanced_scene(include_hidden=include_hidden)
    return _emit_instanced_scene(
        inst_scene,
        write_textures=textures,
        texture_dir=texture_dir,
        include_hidden=include_hidden,
    )


def export(
    src: UsdSource,
    output_path: Union[str, pathlib.Path],
    *,
    textures: bool = True,
    texture_dir: str = "textures",
    include_hidden: bool = False,
) -> pathlib.Path:
    """Export a SketchUp model or scene to a ``.usda`` file (plus sidecar textures).

    Args:
        src: Input ``.skp`` path, :class:`SkpFile`, :class:`InstancedScene`, or
            baked :class:`Scene`.
        output_path: Destination ``.usda`` file path.
        textures: When ``True`` (default), write referenced texture images next
            to the ``.usda`` file under *texture_dir*.
        texture_dir: Relative folder for sidecar textures (default ``"textures"``).
        include_hidden: Include hidden faces/placements when building from a
            path or :class:`SkpFile`.

    Returns:
        The written ``.usda`` :class:`pathlib.Path`.
    """
    doc = to_usda(
        src,
        textures=textures,
        texture_dir=texture_dir,
        include_hidden=include_hidden,
    )
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc.usda, encoding="utf-8", newline="\n")
    for rel, data in doc.textures.items():
        tex_path = out.parent / rel
        tex_path.parent.mkdir(parents=True, exist_ok=True)
        tex_path.write_bytes(data)
    return out
