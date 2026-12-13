"""COLLADA 1.4.1 (``.dae``) export.

Writes a baked :class:`~openskp.scene.Scene` (see :meth:`SkpFile.build_scene`)
as a COLLADA 1.4.1 document: one ``<geometry>`` per material, Z-up, in metres,
with per-vertex normals and, for textured materials, texture coordinates and
the texture images written next to the document.

COLLADA is what Google Earth, SketchUp's own *Export > 3D Model > COLLADA*,
Blender, and most DCC tools exchange; :mod:`openskp.export.kmz` wraps this
output for Google Earth.

Example::

    from openskp import SkpFile
    from openskp.export import dae

    scene = SkpFile.open("model.skp").build_scene()
    dae.export(scene, "out/model.dae")   # also writes out/textures/*
"""

from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple, Union

from ..scene import GlbPrimitive, MeshMetadata, Scene, world_positions

#: ``include(primitive, mesh_metadata) -> bool``: whether a baked primitive
#: is written. ``mesh_metadata`` is ``scene.mesh_index.get(primitive.geom_name)``.
PrimitiveFilter = Callable[[GlbPrimitive, Optional[MeshMetadata]], bool]

_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg"}
# XML 1.0 forbids most C0 control characters even when escaped.
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_FIXED_TIMESTAMP = "1970-01-01T00:00:00Z"

# XML Schema 1.0 xs:NCName safe BMP character ranges (XML 1.0 2nd/4th-ed subset
# of BaseChar | Ideographic, deterministic across all six OpenSKP languages).
_NCNAME_START = (
    (0x41, 0x5A),      # A-Z
    (0x5F, 0x5F),      # _
    (0x61, 0x7A),      # a-z
    (0xC0, 0xD6),      # Latin-1 letters
    (0xD8, 0xF6),
    (0xF8, 0xFF),
    (0x0401, 0x040C),  # Cyrillic
    (0x040E, 0x044F),
    (0x0451, 0x045C),
    (0x045E, 0x045F),
    (0x3041, 0x3094),  # Hiragana
    (0x30A1, 0x30FA),  # Katakana
    (0x4E00, 0x9FA5),  # CJK Unified Ideographs
    (0xAC00, 0xD7A3),  # Hangul Syllables
)
_NCNAME_CONT_EXTRA = (
    (0x2D, 0x2E),      # - .
    (0x30, 0x39),      # 0-9
    (0xB7, 0xB7),      # middle dot
    (0x30FC, 0x30FE),  # Katakana-Hiragana prolonged sound / iteration marks
)


def _in_ranges(cp: int, ranges: Tuple[Tuple[int, int], ...]) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def _ncname(value: object, fallback: str = "_") -> str:
    text = _INVALID_XML.sub("", str(value))
    if not text:
        return fallback
    chars = [
        ch if (_in_ranges(ord(ch), _NCNAME_START) or _in_ranges(ord(ch), _NCNAME_CONT_EXTRA)) else "_"
        for ch in text
    ]
    if not _in_ranges(ord(chars[0]), _NCNAME_START):
        chars.insert(0, "_")
    return "".join(chars)


@dataclass
class DaeDocument:
    """A COLLADA document and the texture files it references.

    Attributes:
        xml: The document text (UTF-8 when written).
        textures: Relative path (as referenced from the document) -> raw
            image bytes, for every texture the document uses.
        triangle_count: Triangles written.
        bounds: ``((min_x, min_y, min_z), (max_x, max_y, max_z))`` of the
            written geometry in the document's own Z-up metre frame, or
            ``None`` when nothing was written.
    """

    xml: str
    textures: Dict[str, bytes] = field(default_factory=dict)
    triangle_count: int = 0
    bounds: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = None


def _xml_text(value: object) -> str:
    text = _INVALID_XML.sub("", str(value))
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml_attr(value: object) -> str:
    return (
        _xml_text(value)
        .replace('"', "&quot;")
        .replace("\n", "&#10;")
        .replace("\r", "&#13;")
        .replace("\t", "&#9;")
    )


def _fmt_float(v: float) -> str:
    if not v:
        return "0"
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _floats(values: List[float]) -> str:
    return " ".join(_fmt_float(v) for v in values)


def _effect(mid: str, mat: dict, image_id: Optional[str]) -> str:
    pbr = mat.get("pbrMetallicRoughness", {})
    r, g, b, a = (list(pbr.get("baseColorFactor") or [0.8, 0.8, 0.8, 1.0]) + [1.0])[:4]
    if image_id is not None:
        params = (
            f'<newparam sid="{image_id}-surface"><surface type="2D">'
            f"<init_from>{image_id}</init_from></surface></newparam>"
            f'<newparam sid="{image_id}-sampler"><sampler2D>'
            f"<source>{image_id}-surface</source></sampler2D></newparam>"
        )
        diffuse = f'<texture texture="{image_id}-sampler" texcoord="UVSET0"/>'
    else:
        params = ""
        diffuse = f"<color>{_floats([r, g, b])} 1</color>"
    transparent = (
        f'<transparent opaque="A_ONE"><color>1 1 1 {_floats([a])}</color></transparent>'
        "<transparency><float>1</float></transparency>"
        if a < 0.999
        else ""
    )
    # Google Earth (and SketchUp's own COLLADA exporter) read this flag to
    # draw both sides of a face; other readers ignore it.
    double_sided = (
        '<extra><technique profile="GOOGLEEARTH"><double_sided>1</double_sided>'
        "</technique></extra>"
        if mat.get("doubleSided")
        else ""
    )
    return (
        f'<effect id="{mid}-fx"><profile_COMMON>{params}<technique sid="COMMON"><lambert>'
        f"<diffuse>{diffuse}</diffuse>{transparent}</lambert></technique>"
        f"</profile_COMMON>{double_sided}</effect>"
    )


def to_dae(
    scene: Scene,
    *,
    texture_dir: str = "textures",
    include: Optional[PrimitiveFilter] = None,
    name: str = "SketchUp model",
) -> DaeDocument:
    """Build a COLLADA 1.4.1 document for a baked scene.

    Args:
        scene: The result of :meth:`SkpFile.build_scene`.
        texture_dir: Directory, relative to the document, the texture
            images are referenced from (``""`` for next to it).
        include: Optional filter deciding which baked primitives are
            written; all of them by default.
        name: Name of the document's visual scene.

    Returns:
        A :class:`DaeDocument`. Use :func:`export` to write it to disk.
    """
    # glTF Y-up (x, y, z) -> COLLADA Z-up (x, -z, y): a proper rotation, so
    # triangle winding (and so front/back) is preserved.
    groups: Dict[int, Dict[str, list]] = {}
    for prim in scene.glb_primitives:
        positions = world_positions(prim)
        if include is not None and not include(prim, scene.mesh_index.get(prim.geom_name)):
            continue
        count = len(positions) // 3
        if not prim.indices or not count:
            continue
        group = groups.setdefault(prim.material_index, {"pos": [], "nor": [], "uv": [], "idx": []})
        base = len(group["pos"]) // 3
        pos, nor, uv = positions, prim.normals, prim.uvs
        for i in range(count):
            x, y, z = pos[3 * i], pos[3 * i + 1], pos[3 * i + 2]
            group["pos"].extend((x, -z, y))
            if len(nor) == len(pos):
                nx, ny, nz = nor[3 * i], nor[3 * i + 1], nor[3 * i + 2]
                group["nor"].extend((nx, -nz, ny))
            else:
                group["nor"].extend((0.0, 0.0, 1.0))
            if len(uv) == 2 * count:
                group["uv"].extend((uv[2 * i], uv[2 * i + 1]))
            else:
                group["uv"].extend((0.0, 0.0))
        group["idx"].extend(base + int(i) for i in prim.indices)

    prefix = texture_dir.strip("/")
    prefix = f"{prefix}/" if prefix else ""
    images: Dict[int, str] = {}
    textures: Dict[str, bytes] = {}
    effects: List[str] = []
    materials: List[str] = []
    geometries: List[str] = []
    nodes: List[str] = []
    triangles = 0
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3

    for mi in sorted(groups):
        group = groups[mi]
        mat = scene.gltf_materials[mi] if mi < len(scene.gltf_materials) else {}
        mid = f"material{mi}"
        label = _ncname(mat.get("name") or mid, mid)
        tex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        image_id = None
        if tex is not None and 0 <= tex.get("index", -1) < len(scene.textures):
            ti = tex["index"]
            texture = scene.textures[ti]
            ext = _EXTENSIONS.get(texture.mime_type, texture.mime_type.rsplit("/", 1)[-1])
            image_id = f"image{ti}"
            if ti not in images:
                path = f"{prefix}texture{ti}.{ext}"
                textures[path] = texture.data
                images[ti] = f'<image id="{image_id}"><init_from>{_xml_text(path)}</init_from></image>'
        effects.append(_effect(mid, mat, image_id))
        materials.append(f'<material id="{mid}" name="{label}"><instance_effect url="#{mid}-fx"/></material>')

        pos, nor, uv, idx = group["pos"], group["nor"], group["uv"], group["idx"]
        for axis in range(3):
            coords = pos[axis::3]
            lo[axis] = min(lo[axis], min(coords))
            hi[axis] = max(hi[axis], max(coords))
        n_vert, n_tri = len(pos) // 3, len(idx) // 3
        triangles += n_tri
        gid = f"geometry{mi}"
        xyz = (
            '<param name="X" type="float"/><param name="Y" type="float"/>'
            '<param name="Z" type="float"/>'
        )
        uv_source = uv_input = ""
        if image_id is not None:
            uv_source = (
                f'<source id="{gid}-uv"><float_array id="{gid}-uv-array" count="{len(uv)}">'
                f"{_floats(uv)}</float_array><technique_common>"
                f'<accessor source="#{gid}-uv-array" count="{n_vert}" stride="2">'
                '<param name="S" type="float"/><param name="T" type="float"/>'
                "</accessor></technique_common></source>"
            )
            uv_input = f'<input semantic="TEXCOORD" source="#{gid}-uv" offset="0" set="0"/>'
        geometries.append(
            f'<geometry id="{gid}" name="{label}"><mesh>'
            f'<source id="{gid}-position"><float_array id="{gid}-position-array" count="{len(pos)}">'
            f"{_floats(pos)}</float_array><technique_common>"
            f'<accessor source="#{gid}-position-array" count="{n_vert}" stride="3">{xyz}'
            "</accessor></technique_common></source>"
            f'<source id="{gid}-normal"><float_array id="{gid}-normal-array" count="{len(nor)}">'
            f"{_floats(nor)}</float_array><technique_common>"
            f'<accessor source="#{gid}-normal-array" count="{n_vert}" stride="3">{xyz}'
            "</accessor></technique_common></source>"
            f"{uv_source}"
            f'<vertices id="{gid}-vertices"><input semantic="POSITION" source="#{gid}-position"/></vertices>'
            f'<triangles material="{mid}" count="{n_tri}">'
            f'<input semantic="VERTEX" source="#{gid}-vertices" offset="0"/>'
            f'<input semantic="NORMAL" source="#{gid}-normal" offset="0"/>{uv_input}'
            f"<p>{' '.join(map(str, idx))}</p></triangles></mesh></geometry>"
        )
        bind_uv = (
            '<bind_vertex_input semantic="UVSET0" input_semantic="TEXCOORD" input_set="0"/>'
            if image_id is not None
            else ""
        )
        nodes.append(
            f'<node id="node{mi}" name="{label}"><instance_geometry url="#{gid}">'
            f"<bind_material><technique_common>"
            f'<instance_material symbol="{mid}" target="#{mid}">{bind_uv}</instance_material>'
            "</technique_common></bind_material></instance_geometry></node>"
        )

    images_xml = (
        f"<library_images>{''.join(images[k] for k in sorted(images))}</library_images>"
        if images
        else ""
    )
    scene_body = (
        f"<library_effects>{''.join(effects)}</library_effects>"
        f"<library_materials>{''.join(materials)}</library_materials>"
        f"<library_geometries>{''.join(geometries)}</library_geometries>"
        f'<library_visual_scenes><visual_scene id="scene" name="{_ncname(name)}">'
        f"{''.join(nodes)}</visual_scene></library_visual_scenes>"
        '<scene><instance_visual_scene url="#scene"/></scene>'
        if nodes
        else ""
    )
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">'
        "<asset><contributor><authoring_tool>OpenSKP</authoring_tool></contributor>"
        f"<created>{_FIXED_TIMESTAMP}</created><modified>{_FIXED_TIMESTAMP}</modified>"
        '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>'
        f"{images_xml}{scene_body}</COLLADA>\n"
    )
    bounds = (tuple(lo), tuple(hi)) if triangles else None
    return DaeDocument(xml=xml, textures=textures, triangle_count=triangles, bounds=bounds)  # type: ignore[arg-type]


def export(
    scene: Scene,
    output_path: Union[str, pathlib.Path],
    *,
    texture_dir: str = "textures",
    include: Optional[PrimitiveFilter] = None,
) -> DaeDocument:
    """Write a baked scene to a COLLADA ``.dae`` file and its textures.

    Texture images are written under *texture_dir*, relative to the
    document's own directory.

    Args:
        scene: The result of :meth:`SkpFile.build_scene`.
        output_path: Destination ``.dae`` path.
        texture_dir: See :func:`to_dae`.
        include: See :func:`to_dae`.

    Returns:
        The written :class:`DaeDocument`.
    """
    out = pathlib.Path(output_path)
    doc = to_dae(scene, texture_dir=texture_dir, include=include, name=out.stem)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc.xml, encoding="utf-8")
    for rel, data in doc.textures.items():
        target = out.parent / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return doc


__all__ = ["DaeDocument", "PrimitiveFilter", "to_dae", "export"]
