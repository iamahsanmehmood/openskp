"""Load an existing legacy-format ``.skp`` file and rebuild it as a new,
independent :class:`~openskp.create.SkpBuilder`.

:mod:`openskp.create` only ever builds a brand-new file by splicing new
geometry into an empty document it builds in code (see that module's docstring)
- there is no way to append to or patch an arbitrary existing file's bytes
in place, because real SketchUp itself doesn't do that either: it fully
re-serializes the whole document on every save, so there is no stable
"original bytes + appended bytes" structure to target for a file this
project didn't create.

This module takes the other viable approach instead: fully parse the
existing file with this project's own reader (:mod:`openskp.legacy`,
already comprehensive), then *replay* everything it understood back
through the writer's own public API (materials, layers, every component
definition, every face/instance, construction points and lines) to produce a
brand-new file - not a
byte-patched copy of the original, but a freshly-built one with equivalent
content, to which the caller can add more geometry before saving.

**Adding more geometry after the fact.** The returned builder can take
more ``add_face``/``add_circle``/``add_instance``/etc. calls, and every
material/layer the source had is already reachable via
``builder.materials_by_name``/``builder.layers_by_name`` (no separate
lookup needed - `open_existing` also returns a ``definitions`` dict
mapping each component definition's name to its builder, for placing
more instances of something the source already defined). What the
returned builder can no longer do is register a genuinely NEW material,
layer, or component definition/group - :mod:`openskp.create`'s own
file-format ordering requirement (materials/layers/definitions must all
be finalized before any geometry is written) is already satisfied by the
time replay finishes writing the source's own root-level geometry
(which happens for any source file with root-level content - in
practice, almost always), so all four of `add_material`/`add_layer`/
`add_component_definition`/`add_group` raise on the returned builder.
Build anything new into a separate `create()` call instead.

**Scope and known fidelity gaps** (this reads long because every gap here
is a genuine, deliberately-scoped limitation, not an oversight - see each
module's own docstring for why):

* Only a **legacy-format** (SketchUp 2013-2020) source file is accepted -
  :mod:`openskp.create` never writes any other format, so a modern VFF
  (2021+) source can't be faithfully round-tripped through it.
* Per-edge ``hidden``/``soft``/``smooth`` flags are applied per-FACE, not
  per-edge (an "any edge in this boundary has the flag" approximation) -
  `add_face` can only set these uniformly for every edge it newly
  declares in one call, the same limitation any user of that API has.
* A positioned texture is replayed via 3 sample-point correspondences
  fitted to an affine map (see `add_face`'s own ``front_uv``/``back_uv``)
  - exact at those 3 points, but a genuinely projective (4-pin/distorted)
  source mapping won't interpolate identically between them. A *projected*
  (draped) texture has no equivalent at all and falls back to the default
  projection.
* A colorized (tinted) material variant is replayed as its plain source
  texture, losing the tint.
* Per-face material/layer painting: only a face's front/back *material*
  is replayed - this project's reader doesn't expose a per-face layer
  assignment at all (only instances carry an explicit layer).
* Section planes, text entities, and dimensions aren't carried over on
  replay - `_replay_body` replays faces, instances, groups, and construction guides
  (`ConstructionPoint` and bounded or unbounded `ConstructionLine` records;
  half-bounded or zero-length guide lines are skipped). The writer itself can
  *create* new section planes (`add_section_plane`), text (`add_text`), and
  dimension (`add_dimension`) entities from scratch, but this function doesn't
  call them to reproduce ones the source file already had.
* A circle/arc/polyline's original ``CArcCurve``/``CCurve`` grouping is
  lost - this project's reader doesn't preserve that grouping in its
  public :class:`~openskp.model.Face`/:class:`~openskp.model.Edge` model,
  so a round-tripped circle becomes an ordinary straight-edged face.
* Standalone per-edge custom attribute dictionaries aren't replayed -
  :mod:`openskp.create` builds edges implicitly via polygon ``add_face``
  calls rather than standalone ``add_edge`` records. Custom attribute
  dictionaries on the model, component definitions, instances, groups,
  faces, materials, and layers are preserved with their typed values.
"""
from __future__ import annotations

import math
import os
import pathlib
import struct
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple

from . import legacy
from ._blank_document import build_blank_v17, extract_classic_defaults
from ._face_groups import compute_face_uv, face_uv_basis, reconstruct_loop_vertices
from .create import ComponentDefinitionBuilder, Point3, SkpBuilder, SkpWriteError
from .model import Definition, Face, Instance, SkpFile, SkpModel


def open_existing(
    path: "str | pathlib.Path",
) -> Tuple[SkpBuilder, List[str], Dict[str, ComponentDefinitionBuilder]]:
    """Parse ``path`` (a legacy-format ``.skp`` file) and rebuild it as a
    new :class:`SkpBuilder`, replaying materials, layers, every component
    definition, and all root-level geometry/instances.

    Returns ``(builder, warnings, definitions)``:

    * ``builder`` is ready for more ``add_face``/``add_circle``/
      ``add_instance``/etc. calls before :meth:`SkpBuilder.save`. Every
      material and layer the source file had is already reachable via
      ``builder.materials_by_name``/``builder.layers_by_name`` - reuse
      one as e.g. ``add_face(points, material=builder.materials_by_name
      ["Walnut"])``. A file format ordering requirement this writer has
      always had (materials/layers/definitions must be finalized before
      any geometry is written) means a genuinely NEW material/layer/
      definition/group can no longer be added to ``builder`` at this
      point, since replaying the source's own root-level geometry
      already finalized all of those sections - build anything new into
      a SEPARATE `create()` builder instead.
    * ``warnings`` lists anything from the source file that couldn't be
      faithfully reproduced (see this module's own docstring for the
      exact, deliberately-scoped gaps this draws from).
    * ``definitions`` maps each replayed component definition's own name
      to its (already-closed) :class:`~openskp.create.
      ComponentDefinitionBuilder`, so the caller can place additional
      instances of something the source file already defined via
      ``builder.add_instance(definitions["Wheel"], translation=...)``.
      If two source definitions share a name, the later one wins - real
      SketchUp allows duplicate component names, this project's writer
      doesn't need them to be unique, only this convenience lookup does.

    Raises:
        SkpWriteError: if ``path`` isn't a legacy-format file.
    """
    path = str(path)
    with open(path, "rb") as f:
        raw = f.read()
    if not legacy.is_legacy(raw[:0x200]):
        raise SkpWriteError(
            f"{path!r} is not a legacy-format (SketchUp 2013-2020) .skp file - "
            "openskp.create only ever writes that format, so only a legacy-format "
            "source file can be rebuilt through it (see openskp.edit's module "
            "docstring for why an arbitrary existing file can't simply be patched)"
        )
    model = SkpFile.open(path).parse()
    warnings: List[str] = []
    defaults = extract_classic_defaults(raw, model)
    builder = SkpBuilder(
        _doc=build_blank_v17(defaults),
        _preserve_doc_guid=defaults.has_model_guid,
    )

    material_slots = _replay_materials(builder, model, warnings)
    material_shift = builder._material_writer.next_slot - builder._base
    layer0_slot = (
        struct.unpack_from("<H", builder._data, builder._doc.active_layer_ref_pos)[0]
        + material_shift
    )
    builder.layers_by_name["Layer0"] = layer0_slot
    layer_slots: Dict[str, int] = {"Layer0": layer0_slot}
    for layer in model.layers:
        if layer.name == "Layer0":
            continue
        layer_slots[layer.name] = builder.add_layer(
            layer.name,
            color=(layer.color_r, layer.color_g, layer.color_b),
            hidden=layer.hidden,
            attribute_dicts=list(layer.attribute_dictionaries.items()),
        )

    def_builders: Dict[int, ComponentDefinitionBuilder] = {}
    for def_id in _definition_order(model):
        defn = model.definitions[def_id]
        context = f"definition {defn.name or def_id!r}"
        if not _definition_has_content(defn, def_builders):
            warnings.append(f"{context}: skipped (no replayable geometry)")
            continue
        # defn.name unconditionally, not `defn.name or f"Definition{def_id}"`
        # - an explicit empty string is a real, valid definition name.
        # SketchUp Groups are internally just unnamed component
        # definitions (unlike Components, which SketchUp auto-names), so
        # an empty name is common in real files - the same reasoning as
        # _replay_instance's own name handling below.
        with builder.add_component_definition(
                defn.name,
                attribute_dicts=list(defn.attribute_dictionaries.items()),
                always_faces_camera=getattr(defn, "always_faces_camera", False),
                shadows_face_sun=getattr(defn, "shadows_face_sun", False),
                is_group=getattr(defn, "is_group", False)) as db:
            _replay_body(db, defn, model, material_slots, layer_slots, warnings, context, def_builders)
        def_builders[def_id] = db

    _replay_body(builder, model.root, model, material_slots, layer_slots, warnings, "root", def_builders)

    definitions_by_name = {
        model.definitions[def_id].name: db
        for def_id, db in def_builders.items()
        if model.definitions[def_id].name
    }
    return builder, warnings, definitions_by_name


def _replay_materials(builder: SkpBuilder, model: SkpModel, warnings: List[str]) -> Dict[int, int]:
    slots: Dict[int, int] = {}
    for mat in model.materials:
        if mat.texture is not None and mat.texture.data:
            suffix = pathlib.Path(mat.texture.filename or "texture").suffix or ".png"
            fd, tmp_path = tempfile.mkstemp(suffix=suffix)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(mat.texture.data)
                # The source's real applied size travels with the material
                # (a brick stays 8 x 16 in in the material browser), and the
                # replayed pins - in tiles, from compute_face_uv - are scaled
                # by it inside add_face, so the read-side division by the
                # applied size lands back on the same UV. (This used to
                # force applied_height=1.0 to dodge a double division; the
                # writer scales the pins itself now.)
                slot = builder.add_texture_material(
                    mat.name, tmp_path,
                    applied_width=mat.texture.width or 1.0,
                    applied_height=mat.texture.height or 1.0,
                    filename=mat.texture.filename or "",
                    attribute_dicts=list(mat.attribute_dictionaries.items()),
                )
            finally:
                os.unlink(tmp_path)
            if mat.colorized:
                warnings.append(f"material {mat.name!r}: colorized tint not reproduced (base texture only)")
        else:
            if mat.texture is not None:
                warnings.append(f"material {mat.name!r}: texture image data missing - replayed as solid color")
            slot = builder.add_material(
                mat.name,
                mat.color,
                attribute_dicts=list(mat.attribute_dictionaries.items()),
            )
        slots[id(mat)] = slot
    return slots


def _material_slot(material_id: Optional[int], model: SkpModel, slots: Dict[int, int]) -> Optional[int]:
    if material_id is None:
        return None
    mat = model.materials_by_id.get(material_id)
    if mat is None:
        return None
    return slots.get(id(mat))


def _definition_order(model: SkpModel) -> List[int]:
    """Topological order (dependencies before dependents) so a definition
    nesting instances of other definitions is only replayed after those
    are already built - the same ordering constraint
    `ComponentDefinitionBuilder.add_instance` documents."""
    visited: set = set()
    temp: set = set()
    order: List[int] = []

    def visit(def_id: int) -> None:
        if def_id in visited:
            return
        if def_id in temp:
            raise SkpWriteError(f"circular component-definition reference involving definition {def_id}")
        temp.add(def_id)
        defn = model.definitions.get(def_id)
        if defn is not None:
            for inst in defn.instances:
                if inst.ref_idx in model.definitions:
                    visit(inst.ref_idx)
        temp.discard(def_id)
        visited.add(def_id)
        order.append(def_id)

    for def_id in model.definitions:
        visit(def_id)
    return order


def _edge_map(defn: Definition) -> Dict[int, Tuple[int, int]]:
    return {eid: (e.v1_id, e.v2_id) for eid, e in defn.edges.items()}


def _is_replayable_construction_line(cl) -> bool:
    if cl.start is not None and cl.end is not None:
        dx = float(cl.end[0]) - float(cl.start[0])
        dy = float(cl.end[1]) - float(cl.start[1])
        dz = float(cl.end[2]) - float(cl.start[2])
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        return math.isfinite(length) and length > 0.0
    if cl.start is None and cl.end is None:
        if not all(math.isfinite(float(v)) for v in cl.point):
            return False
        dx, dy, dz = float(cl.direction[0]), float(cl.direction[1]), float(cl.direction[2])
        dlen = math.sqrt(dx * dx + dy * dy + dz * dz)
        return math.isfinite(dlen) and dlen > 0.0
    return False


def _definition_has_content(defn: Definition, def_builders: Dict[int, ComponentDefinitionBuilder]) -> bool:
    edges = _edge_map(defn)
    for face in defn.faces.values():
        if not face.loops:
            continue
        if len(reconstruct_loop_vertices(face.loops[0], edges)) >= 3:
            return True
    for inst in defn.instances:
        if inst.ref_idx in def_builders:
            return True
    if defn.construction_points:
        return True
    if any(_is_replayable_construction_line(cl) for cl in defn.construction_lines):
        return True
    return False


def _replay_body(
    target,
    defn: Definition,
    model: SkpModel,
    material_slots: Dict[int, int],
    layer_slots: Dict[str, int],
    warnings: List[str],
    context: str,
    def_builders: Dict[int, ComponentDefinitionBuilder],
) -> None:
    """Replay one definition's (or the root's) own faces, instances, and
    construction geometry onto ``target`` - a :class:`SkpBuilder` for the
    root, or a :class:`ComponentDefinitionBuilder` for a nested definition;
    both expose the same ``add_face``/``add_instance``/``add_construction_*``
    shape this calls generically."""
    edges = _edge_map(defn)
    for face in defn.faces.values():
        _replay_face(target, face, defn, edges, model, material_slots, warnings, context)
    for inst in defn.instances:
        _replay_instance(target, inst, def_builders, material_slots, layer_slots, model, warnings, context)
    for cp in defn.construction_points:
        cp_layer = layer_slots.get(cp.layer) if cp.layer else None
        try:
            target.add_construction_point(cp.position, layer=cp_layer, hidden=cp.hidden)
        except SkpWriteError as exc:
            warnings.append(f"{context}: construction point skipped ({exc})")
    for cl in defn.construction_lines:
        cl_layer = layer_slots.get(cl.layer) if cl.layer else None
        try:
            if cl.start is not None and cl.end is not None:
                target.add_construction_line(cl.start, point2=cl.end, layer=cl_layer, hidden=cl.hidden)
            elif cl.start is None and cl.end is None:
                target.add_construction_line(cl.point, direction=cl.direction, layer=cl_layer, hidden=cl.hidden)
            else:
                warnings.append(f"{context}: half-bounded construction line skipped")
        except SkpWriteError as exc:
            warnings.append(f"{context}: construction line skipped ({exc})")


def _replay_face(
    target,
    face: Face,
    defn: Definition,
    edges: Dict[int, Tuple[int, int]],
    model: SkpModel,
    material_slots: Dict[int, int],
    warnings: List[str],
    context: str,
) -> None:
    if len(face.loops) < 1:
        warnings.append(f"{context}: face {face.id} has no loops - skipped")
        return
    vert_ids = reconstruct_loop_vertices(face.loops[0], edges)
    if len(vert_ids) < 3:
        warnings.append(f"{context}: face {face.id} has fewer than 3 usable points - skipped")
        return
    points = [(defn.vertices[v].x, defn.vertices[v].y, defn.vertices[v].z) for v in vert_ids]

    holes: List[List[Point3]] = []
    for hole_loop in face.loops[1:]:
        hole_vert_ids = reconstruct_loop_vertices(hole_loop, edges)
        if len(hole_vert_ids) < 3:
            warnings.append(f"{context}: face {face.id} has a hole with fewer than 3 usable points - skipped")
            return
        holes.append([(defn.vertices[v].x, defn.vertices[v].y, defn.vertices[v].z) for v in hole_vert_ids])

    loop_edges = [defn.edges[eid] for eid, _ in face.loops[0] if eid in defn.edges]
    hidden_edges = any(e.hidden for e in loop_edges)
    soft_edges = any(e.soft for e in loop_edges)
    smooth_edges = any(e.smooth for e in loop_edges)

    material = _material_slot(face.material_id, model, material_slots)
    back_material = _material_slot(face.back_material_id, model, material_slots)

    front_uv = _replay_uv(face.material_id, face.uv_transform, face.uv_projected, points, face.normal, model, warnings, context, "front")
    back_uv = _replay_uv(face.back_material_id, face.uv_transform_back, face.uv_projected_back, points, face.normal, model, warnings, context, "back")

    try:
        target.add_face(
            points,
            material=material, back_material=back_material,
            hidden=face.hidden, soft_edges=soft_edges, smooth_edges=smooth_edges, hidden_edges=hidden_edges,
            front_uv=front_uv, back_uv=back_uv,
            attribute_dicts=list(face.attribute_dictionaries.items()),
            holes=holes,
        )
    except SkpWriteError as exc:
        warnings.append(f"{context}: face {face.id} skipped ({exc})")


def _non_collinear_triple(points: Sequence[Point3]) -> Optional[Tuple[Point3, Point3, Point3]]:
    """The first 3 points of a real polygon aren't guaranteed to form a
    non-degenerate triangle - a real face can have a "flat" vertex (three
    consecutive vertices genuinely collinear in 3D, seen on real building
    geometry), which front_uv's exactly-3-point affine fit can't use
    (SkpWriteError: "collinear (u, v) coordinates"). Search for the first
    triple that isn't, since an affine map preserves collinearity: a
    non-collinear triple in 3D is also non-collinear in (u, v)."""
    n = len(points)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                ax, ay, az = points[i]
                bx, by, bz = points[j]
                cx, cy, cz = points[k]
                e1 = (bx - ax, by - ay, bz - az)
                e2 = (cx - ax, cy - ay, cz - az)
                cross = (
                    e1[1] * e2[2] - e1[2] * e2[1],
                    e1[2] * e2[0] - e1[0] * e2[2],
                    e1[0] * e2[1] - e1[1] * e2[0],
                )
                if cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2 > 1e-9:
                    return points[i], points[j], points[k]
    return None


def _replay_uv(
    material_id: Optional[int],
    uv_transform: Optional[Tuple[float, ...]],
    projected: bool,
    points: Sequence[Point3],
    normal: Optional[Tuple[float, float, float]],
    model: SkpModel,
    warnings: List[str],
    context: str,
    side: str,
) -> Optional[List[Tuple[Point3, Tuple[float, float]]]]:
    # Explicit front_uv/back_uv for EVERY textured face, not just
    # already-positioned ones - compute_face_uv already computes the
    # correct final UV for the untouched-projection case too
    # (uv_transform is None) using the source's real tile size, so this
    # reproduces a default-projected face's true rendering exactly without
    # needing the material's own applied width/height to match (which,
    # post-replay, is intentionally 1.0 - see _replay_materials).
    if material_id is None:
        return None
    mat = model.materials_by_id.get(material_id)
    if mat is None or mat.texture is None:
        return None  # solid color - no UV to replay
    if projected:
        warnings.append(f"{context}: {side} texture is projected/draped - falls back to default projection")
        return None
    if normal is None:
        return None
    tile_w = mat.texture.width or 1.0
    tile_h = mat.texture.height or 1.0
    xr, yr = face_uv_basis(normal)
    sample = _non_collinear_triple(points)
    if sample is None:
        return None  # every vertex triple collinear - a sliver face
    pairs = []
    for p in sample:
        u, v = compute_face_uv(p, xr, yr, uv_transform, tile_w, tile_h)
        pairs.append((p, (u, v)))
    return pairs


def _replay_instance(
    target,
    inst: Instance,
    def_builders: Dict[int, ComponentDefinitionBuilder],
    material_slots: Dict[int, int],
    layer_slots: Dict[str, int],
    model: SkpModel,
    warnings: List[str],
    context: str,
) -> None:
    def_builder = def_builders.get(inst.ref_idx)
    if def_builder is None:
        warnings.append(f"{context}: instance {inst.name!r} references unavailable definition - skipped")
        return
    matrix3x3 = tuple(inst.matrix[0:9]) if len(inst.matrix) >= 9 else None
    translation = tuple(inst.matrix[9:12]) if len(inst.matrix) >= 12 else (0.0, 0.0, 0.0)
    material = _material_slot(inst.material_id, model, material_slots)
    layer = layer_slots.get(inst.layer) if inst.layer else None
    inst_attr_dicts = (
        list(inst.attribute_dictionaries.items())
        if inst.attribute_dictionaries
        else ([("dynamic_attributes", dict(inst.properties))] if inst.properties else [])
    )
    ref_defn = model.definitions.get(inst.ref_idx)
    place = (
        target.add_group_instance
        if (getattr(inst, "is_group", False) or (ref_defn is not None and getattr(ref_defn, "is_group", False)))
        else target.add_instance
    )
    try:
        # name=inst.name, not `inst.name or None` - an explicit empty
        # string is a real, valid instance name (SketchUp itself stores it
        # that way when a placement was never renamed, showing the
        # definition's name in the Outliner only as a UI-level fallback);
        # `or None` would let add_instance's own `name if name is not None
        # else definition.name` fallback silently replace it with the
        # definition's name instead.
        place(
            def_builder, name=inst.name, translation=translation, matrix3x3=matrix3x3,
            material=material, layer=layer, hidden=inst.hidden,
            attribute_dicts=inst_attr_dicts,
        )
    except SkpWriteError as exc:
        warnings.append(f"{context}: instance {inst.name!r} skipped ({exc})")
