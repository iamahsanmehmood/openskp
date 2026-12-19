"""GLB/glTF 2.0 export for parsed SketchUp models, PRESERVING SketchUp's
component/group instancing rather than baking it out.

Builds on :func:`openskp.instanced_scene.build_instanced_scene` (openskp#200,
mirroring TypeScript's ``toInstancedGLB``) the same way :mod:`openskp.export.
glb` builds on :func:`openskp.scene.build_scene`: each distinct mesh
resource is added to a ``trimesh.Scene`` ONCE, then referenced by every
placement through the scene's transform graph (``trimesh.Scene.graph``)
instead of being duplicated per placement. trimesh's own GLB exporter
writes one glTF mesh per unique geometry and one glTF node per graph
reference to it, so the file it produces is genuinely instanced too - a
component placed 1,000 times contributes one copy of its vertex/index
buffers plus 1,000 node transforms, the same value proposition as the
TypeScript reference's hand-rolled binary writer, reached here by leaning on
trimesh the same way :func:`openskp.export.glb.export` already does rather
than duplicating a binary GLB writer in Python.

Example::

    from openskp import SkpFile
    from openskp.export import instanced_glb

    skp = SkpFile.open("model.skp")
    model = skp.parse()
    instanced_glb.export(skp, "output.glb")
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict

from .glb import _M_TO_MM, _GltfMaterialCache, _primitive_to_trimesh, _unit_scale

logger = logging.getLogger(__name__)


def _gltf_matrix_to_numpy(m, scale: float = _M_TO_MM):
    """Convert a 16-element column-major, METRE-space glTF matrix
    (:attr:`openskp.instanced_scene.InstancedNode.matrix`) into a 4x4
    row-major numpy matrix with its translation multiplied by *scale*, the
    same scale the vertex positions get (1000 for millimetres, 1 for
    metres). The rotation/scale block is unitless and is not rescaled,
    the same reasoning :func:`openskp.instanced_scene._to_gltf_matrix`
    already applies once (inches -> metres) when building the matrix."""
    import numpy as np

    return np.array(
        [
            [m[0], m[4], m[8], m[12] * scale],
            [m[1], m[5], m[9], m[13] * scale],
            [m[2], m[6], m[10], m[14] * scale],
            [m[3], m[7], m[11], m[15]],
        ],
        dtype=float,
    )


def _has_hidden_node(node) -> bool:
    if node.hidden:
        return True
    return any(_has_hidden_node(child) for child in node.children)


def _collect_visible_resource_ids(root) -> set:
    used: set = set()

    def walk(node) -> None:
        if node.hidden:
            return
        if node.mesh_resource_id is not None:
            used.add(node.mesh_resource_id)
        for child in node.children:
            walk(child)

    walk(root)
    return used


def _mul4_col(a, b):
    out = [0.0] * 16
    for col in range(4):
        c4 = col * 4
        b0, b1, b2, b3 = b[c4], b[c4 + 1], b[c4 + 2], b[c4 + 3]
        out[c4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3
        out[c4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3
        out[c4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3
        out[c4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3
    return tuple(out)


def _compute_visible_bounds(root, kept_resources):
    from ..instanced_scene import IDENTITY_GLTF, SceneBounds

    resource_by_id = {r.id: r for r in kept_resources}
    local_box_cache: Dict[str, Any] = {}

    def local_box(resource_id: str):
        if resource_id in local_box_cache:
            return local_box_cache[resource_id]
        res = resource_by_id.get(resource_id)
        box = None
        if res:
            lo = [float("inf")] * 3
            hi = [float("-inf")] * 3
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

    def accumulate(node, parent) -> None:
        if node.hidden:
            return
        world = _mul4_col(parent, node.matrix)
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

    accumulate(root, IDENTITY_GLTF)
    if b_min[0] == float("inf"):
        return None
    return SceneBounds(
        min=(b_min[0], b_min[1], b_min[2]),
        max=(b_max[0], b_max[1], b_max[2]),
        size=(b_max[0] - b_min[0], b_max[1] - b_min[1], b_max[2] - b_min[2]),
        center=((b_min[0] + b_max[0]) / 2, (b_min[1] + b_max[1]) / 2, (b_min[2] + b_max[2]) / 2),
    )


def _write_empty_glb(output_path: str, root_name: str) -> None:
    import struct

    doc = {
        "asset": {"version": "2.0", "generator": "OpenSKP Instanced Exporter"},
        "scene": 0,
        "scenes": [{"name": "OpenSKP Instanced Scene", "nodes": [0]}],
        "nodes": [{"name": root_name or "ROOT"}],
    }
    json_bytes = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    pad = (-len(json_bytes)) % 4
    if pad:
        json_bytes += b" " * pad
    total_len = 12 + 8 + len(json_bytes)
    with open(output_path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)


def _instanced_node_to_dict(node, *, include_hidden: bool = True, is_root: bool = True) -> Dict[str, Any]:
    if not include_hidden and node.hidden:
        return {
            "name": node.name,
            "definition_name": node.definition_name,
            "layer": node.layer,
            "position_mm": list(node.position_mm),
            "properties": dict(node.properties),
            "attribute_dictionaries": {k: dict(v) for k, v in node.attribute_dictionaries.items()},
            "mesh_resource_id": None,
            "children": [],
        }
    return {
        "name": node.name,
        "definition_name": node.definition_name,
        "layer": node.layer,
        "position_mm": list(node.position_mm),
        "properties": dict(node.properties),
        # Every OTHER attribute dictionary this instance carries (e.g. a
        # third-party plugin's own named dictionary) - already correctly
        # resolved by build_instanced_scene(), but previously never
        # reached this export at all.
        "attribute_dictionaries": {k: dict(v) for k, v in node.attribute_dictionaries.items()},
        "mesh_resource_id": node.mesh_resource_id,
        "children": [
            _instanced_node_to_dict(c, include_hidden=include_hidden, is_root=False)
            for c in node.children
            if include_hidden or not c.hidden
        ],
    }


def export(
    skp_file,
    output_path: str,
    *,
    coordinate_system: str = "y-up",
    units: str = "mm",
    textures: bool = False,
    unpainted_faces: str = "style",
    single_surface: bool = False,
    include_hidden: bool = False,
) -> str:
    """Export a parsed SkpFile to GLB (binary glTF 2.0), preserving
    SketchUp's component/group instancing instead of baking it out.

    Use this instead of :func:`openskp.export.glb.export` when the model
    reuses components: that function bakes each placement into its own
    world-space vertex buffers, so its output grows with `definition
    geometry x placement count`, while this grows with `unique geometry +
    instance transforms`. A component placed 1,000 times costs one copy of
    its geometry here.

    Args:
        skp_file: An :class:`~openskp.model.SkpFile` instance that has
            already been parsed (i.e., ``skp_file.parse()`` has been called).
        output_path: Filesystem path for the output ``.glb`` file.
        coordinate_system: Target coordinate system. Currently only
            ``"y-up"`` (glTF standard) is supported.
        units: ``"m"`` writes metres, glTF's own unit. ``"mm"`` (the
            default for now) writes millimetres; it changes to ``"m"`` in a
            later release. See :func:`openskp.export.glb.export`.
        textures: Embed the scene's texture images in the GLB. Off by
            default - see :func:`openskp.export.glb.export`'s own
            ``textures`` parameter for the full explanation; the same
            trade-off and lazy Pillow dependency apply here.
        unpainted_faces: ``"style"`` (the default) shows faces with no paint
            in the model's front and back face colours, as SketchUp does;
            ``"tag"`` gives them the colour of their tag. See
            :meth:`openskp.SkpFile.build_scene`.
        single_surface: Write each SketchUp face once with its front side's
            paint/colour and ``doubleSided=True``, instead of emitting a
            separate single-sided back copy for unpainted or one-side-painted
            faces. Avoids coplanar overlapping faces that render black in
            path tracers such as Blender Cycles. Where front and back have
            different paint (or different texture placement), the front side
            wins. ``False`` by default, leaving the default output unchanged.
        include_hidden: Include hidden faces and hidden group/component
            placements (and everything under them). ``False`` by default,
            matching :func:`openskp.export.glb.export`: hidden nodes and any
            meshes, materials, or textures used only by them are left out.

    Returns:
        Absolute path to the written GLB file.

    Raises:
        RuntimeError: If *skp_file* has not been parsed yet.
        NotImplementedError: If *coordinate_system* is not ``"y-up"`` or
            *units* is not ``"m"`` or ``"mm"``.
    """
    import trimesh

    from .. import instanced_scene as _instanced_scene_mod

    if skp_file._parsed is None:
        raise RuntimeError(
            "SkpFile must be parsed before exporting. Call skp_file.parse() first."
        )

    if coordinate_system != "y-up":
        raise NotImplementedError(
            f"coordinate_system={coordinate_system!r} is not implemented; "
            "only 'y-up' (glTF standard) is currently supported."
        )
    scale = _unit_scale(units)

    parsed = skp_file._parsed
    # Embedding textures decodes them with Pillow, which reads a TIFF, TGA or GIF
    # texture as well as a PNG or JPEG one, so keep those in the scene (it would
    # otherwise drop them) and let the GLB carry them re-encoded.
    scene_obj = _instanced_scene_mod.build_instanced_scene(
        parsed,
        original_textures=textures,
        unpainted_faces=unpainted_faces,
        include_hidden=include_hidden,
        _bake_colorized_textures=textures,
        _single_surface=bool(single_surface),
    )

    filter_hidden = (not include_hidden) and _has_hidden_node(scene_obj.scene_hierarchy)
    if filter_hidden:
        visible_ids = _collect_visible_resource_ids(scene_obj.scene_hierarchy)
        kept_resources = [r for r in scene_obj.mesh_resources if r.id in visible_ids]
    else:
        kept_resources = scene_obj.mesh_resources

    trimesh_scene = trimesh.Scene()
    material_cache = _GltfMaterialCache(
        scene_obj.gltf_materials,
        scene_obj.textures,
        textures,
        log=logger,
        bake_colorized=False,
    )

    # Each mesh resource's primitives become named trimesh geometries,
    # added directly to scene.geometry (bypassing add_geometry's own
    # auto-created identity-transform node) - only graph edges built below
    # place anything, so a resource referenced by zero nodes costs nothing.
    geometry_names: Dict[str, list] = {}
    for res in kept_resources:
        names = []
        for i, prim in enumerate(res.primitives):
            name = f"{res.id}_{i}"
            trimesh_scene.geometry[name] = _primitive_to_trimesh(
                prim, scene_obj.gltf_materials, scene_obj.textures, textures, material_cache,
                scale=scale,
            )
            names.append(name)
        geometry_names[res.id] = names

    node_counter = [0]

    def emit(node, parent_frame: str, *, is_root: bool = False) -> None:
        if filter_hidden and node.hidden:
            if is_root:
                frame = f"n{node_counter[0]}"
                node_counter[0] += 1
                trimesh_scene.graph.update(
                    frame_to=frame,
                    frame_from=parent_frame,
                    matrix=_gltf_matrix_to_numpy(node.matrix, scale),
                )
            return
        frame = f"n{node_counter[0]}"
        node_counter[0] += 1
        trimesh_scene.graph.update(
            frame_to=frame, frame_from=parent_frame, matrix=_gltf_matrix_to_numpy(node.matrix, scale)
        )
        for i, name in enumerate(geometry_names.get(node.mesh_resource_id, []) if node.mesh_resource_id else []):
            # Geometry sits at the node's own frame - an identity-transform
            # child keeps a resource with several primitives (several
            # materials) all at the same placement without ambiguity about
            # which primitive's frame a nested child instance should attach
            # under (that's always `frame` itself, set above).
            trimesh_scene.graph.update(frame_to=f"{frame}_g{i}", frame_from=frame, geometry=name)
        for child in node.children:
            emit(child, frame)

    emit(scene_obj.scene_hierarchy, "world", is_root=True)

    output_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(output_dir, exist_ok=True)
    if trimesh_scene.geometry:
        trimesh_scene.export(output_path, file_type="glb")
    else:
        _write_empty_glb(output_path, scene_obj.scene_hierarchy.name)

    stem = os.path.splitext(os.path.basename(output_path))[0]
    layer_colors = parsed["layer_colors"]
    layers_list = [
        {"name": name, "color": {"r": c[0], "g": c[1], "b": c[2]}}
        for name, c in layer_colors.items()
    ]

    export_bounds = (
        _compute_visible_bounds(scene_obj.scene_hierarchy, kept_resources)
        if filter_hidden
        else scene_obj.bounds
    )

    metadata = {
        "format_version": "1.0",
        "source_file": stem,
        "model_source": "sketchup",
        "sketchup_version": parsed["version"],
        "instanced": True,
        "total_mesh_resources": len(kept_resources),
        "total_layers": len(layers_list),
        "layers": layers_list,
        "layer_hidden": dict(scene_obj.layer_hidden),
        "bounds": (
            {
                "min": list(export_bounds.min),
                "max": list(export_bounds.max),
                "size": list(export_bounds.size),
                "center": list(export_bounds.center),
            }
            if export_bounds is not None
            else None
        ),
        "mesh_resources": [
            {
                "id": r.id,
                "definition_id": str(r.definition_id),
                "definition_name": r.definition_name,
                "variant_key": r.variant_key,
                "primitive_count": len(r.primitives),
            }
            for r in kept_resources
        ],
        "scene_hierarchy": _instanced_node_to_dict(
            scene_obj.scene_hierarchy, include_hidden=not filter_hidden
        ),
    }

    json_path = os.path.join(output_dir, f"{stem}_metadata.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    return os.path.abspath(output_path)
