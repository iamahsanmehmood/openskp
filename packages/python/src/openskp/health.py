"""Model health report for SketchUp ``.skp`` files (#731).

Inspects a ``.skp`` file (2021+ VFF or classic SketchUp 3–2020 MFC) or an
already-parsed :class:`~openskp.model.SkpModel` using OpenSKP's reader and
reports plain structural facts — never guesses — each paired with where in the
file it was found:

- Per definition (and for the top-level ``ROOT`` model): solid status (every
  edge used by exactly two face loops, plus manifold status with no nested
  placements), open edges (1 face use), stray edges (0 face uses),
  non-manifold edges (3+ face uses), zero-length edges, instance counts, and
  reachability from ``ROOT``;
- Unused definitions (``instance_count == 0`` anywhere in the file),
  unreachable definitions (instantiated only inside unplaced definitions), and
  empty definitions;
- Duplicate materials (identical RGB colour, embedded texture bytes, opacity,
  and colourization mode under different names), unused materials, and
  materials with missing texture image bytes;
- Unused tags (non-``Layer0`` tags assigned to no entity);
- Classic partial-read count (:attr:`SkpModel.unread_root_entities`) when
  non-zero.
"""

from __future__ import annotations

import collections
import hashlib
import pathlib
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .model import Definition, Material, SkpFile, SkpModel

__all__ = [
    "HealthSource",
    "DefinitionHealth",
    "DuplicateMaterialGroup",
    "MaterialHealthItem",
    "TagHealthItem",
    "ModelHealthReport",
    "health_report",
]


@dataclass(frozen=True)
class HealthSource:
    """Where in the ``.skp`` file (or :class:`SkpModel`) a reported fact lives.

    Attributes:
        record: Binary record, TLV tag path, ZIP entry, or model slot where the
            entity is stored (for example
            ``"model.dat > F901 > 7017 > 7117 > 7C15 (id=45)"``,
            ``"materials/Brick/material.xml"``, or ``"CComponentDefinition#26"``).
        entity_type: ``"model"``, ``"definition"``, ``"group_definition"``,
            ``"image_definition"``, ``"material"``, or ``"layer"``.
        entity_name: Declared entity name (``"ROOT"`` for the root model).
        entity_id: Numeric entity ID or classic archive slot when present.
    """

    record: str
    entity_type: str
    entity_name: str = ""
    entity_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "record": self.record,
            "entity_type": self.entity_type,
            "entity_name": self.entity_name,
        }
        if self.entity_id is not None:
            out["entity_id"] = self.entity_id
        return out

    def format_short(self) -> str:
        owner = (
            f"{self.entity_type} {self.entity_name!r}"
            if self.entity_name
            else self.entity_type
        )
        return f"{self.record} ({owner})"


@dataclass(frozen=True)
class DefinitionHealth:
    """Health facts for one :class:`Definition` (or ``model.root``).

    Edge counts follow SketchUp's ``SUEdgeGetNumFaces`` rule: each co-edge
    entry in a face's outer or inner loop increments that edge's face-use count.

    Attributes:
        definition_id: Numeric definition ID/slot, or ``None`` for ``ROOT``.
        name: Definition name (``"ROOT"`` for ``model.root``).
        guid: Stored definition GUID (``""`` for ``ROOT``).
        kind: ``"root"``, ``"component"``, ``"group"``, or ``"image"``.
        source: Exact file record where this definition was read from.
        vertex_count: Number of vertices in this definition.
        edge_count: Number of edges in this definition.
        face_count: Number of faces in this definition.
        child_instance_count: Number of component/group/image placements
            directly inside this definition.
        instance_count: Number of placements anywhere in the file referencing
            this definition (matches ``SUComponentDefinitionGetNumInstances``;
            ``0`` on ``ROOT``).
        reachable_from_root: ``True`` for ``ROOT`` and for definitions reached
            from ``ROOT`` through one or more placements (matches
            ``SUComponentDefinitionGetNumUsedInstances > 0``).
        unused: ``True`` when ``kind != "root"`` and ``instance_count == 0``.
        is_empty: ``True`` when the definition holds zero faces, edges, child
            placements, texts, dimensions, section planes, and guides.
        manifold_edge_count: Edges used by exactly 2 face loops.
        open_edge_count: Edges used by 1 face loop (boundary / leak edges).
        stray_edge_count: Edges used by 0 face loops (loose / stray edges).
        non_manifold_edge_count: Edges used by 3 or more face loops.
        zero_length_edge_count: Edges whose start and end vertices coincide.
        is_solid: ``True`` when ``face_count > 0``, ``edge_count > 0``, and
            every edge in this definition is used by exactly two faces
            (``manifold_edge_count == edge_count``).
        is_manifold: ``True`` when ``is_solid and child_instance_count == 0``
            (matches ``SUComponentDefinitionIsManifold`` on component and group
            definitions).
        open_edge_ids: Sorted IDs of open edges in this definition.
        stray_edge_ids: Sorted IDs of stray edges in this definition.
        non_manifold_edge_ids: Sorted IDs of non-manifold edges (3+ face uses).
        zero_length_edge_ids: Sorted IDs of zero-length edges.
    """

    definition_id: Optional[int]
    name: str
    guid: str
    kind: str
    source: HealthSource
    vertex_count: int
    edge_count: int
    face_count: int
    child_instance_count: int
    instance_count: int
    reachable_from_root: bool
    unused: bool
    is_empty: bool
    manifold_edge_count: int
    open_edge_count: int
    stray_edge_count: int
    non_manifold_edge_count: int
    zero_length_edge_count: int
    is_solid: bool
    is_manifold: bool
    open_edge_ids: Tuple[int, ...] = ()
    stray_edge_ids: Tuple[int, ...] = ()
    non_manifold_edge_ids: Tuple[int, ...] = ()
    zero_length_edge_ids: Tuple[int, ...] = ()

    def to_dict(self, *, include_edge_ids: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "definition_id": self.definition_id,
            "name": self.name,
            "guid": self.guid,
            "kind": self.kind,
            "source": self.source.to_dict(),
            "vertex_count": self.vertex_count,
            "edge_count": self.edge_count,
            "face_count": self.face_count,
            "child_instance_count": self.child_instance_count,
            "instance_count": self.instance_count,
            "reachable_from_root": self.reachable_from_root,
            "unused": self.unused,
            "is_empty": self.is_empty,
            "manifold_edge_count": self.manifold_edge_count,
            "open_edge_count": self.open_edge_count,
            "stray_edge_count": self.stray_edge_count,
            "non_manifold_edge_count": self.non_manifold_edge_count,
            "zero_length_edge_count": self.zero_length_edge_count,
            "is_solid": self.is_solid,
            "is_manifold": self.is_manifold,
        }
        if include_edge_ids:
            out["open_edge_ids"] = list(self.open_edge_ids)
            out["stray_edge_ids"] = list(self.stray_edge_ids)
            out["non_manifold_edge_ids"] = list(self.non_manifold_edge_ids)
            out["zero_length_edge_ids"] = list(self.zero_length_edge_ids)
        return out


@dataclass(frozen=True)
class DuplicateMaterialGroup:
    """Two or more user materials sharing colour, texture bytes, and opacity."""

    names: Tuple[str, ...]
    sources: Tuple[HealthSource, ...]
    color_rgb: Tuple[int, int, int]
    opacity: float
    has_texture: bool
    colorized: bool
    colorize_type: int
    texture_byte_length: int
    texture_sha256: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "names": list(self.names),
            "sources": [s.to_dict() for s in self.sources],
            "color_rgb": list(self.color_rgb),
            "opacity": self.opacity,
            "has_texture": self.has_texture,
            "colorized": self.colorized,
            "colorize_type": self.colorize_type,
            "texture_byte_length": self.texture_byte_length,
            "texture_sha256": self.texture_sha256,
        }


@dataclass(frozen=True)
class MaterialHealthItem:
    """A material flagged as unused or missing its embedded texture data."""

    name: str
    source: HealthSource
    has_texture: bool = False
    texture_filename: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "name": self.name,
            "source": self.source.to_dict(),
            "has_texture": self.has_texture,
        }
        if self.texture_filename:
            out["texture_filename"] = self.texture_filename
        return out


@dataclass(frozen=True)
class TagHealthItem:
    """A non-``Layer0`` tag assigned to no entity in the model."""

    name: str
    source: HealthSource
    hidden: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "source": self.source.to_dict(),
            "hidden": self.hidden,
        }


@dataclass(frozen=True)
class ModelHealthReport:
    """Complete model and per-definition health report for a ``.skp`` file."""

    format: str
    sketchup_version: str
    partial_read: bool
    unread_root_entities: int
    unread_root_source: Optional[HealthSource]
    root: DefinitionHealth
    definitions: Tuple[DefinitionHealth, ...]
    total_definitions: int
    component_definition_count: int
    group_definition_count: int
    image_definition_count: int
    total_vertices: int
    total_edges: int
    total_faces: int
    root_is_solid: bool
    solid_definition_count: int
    solid_count: int
    manifold_definition_count: int
    manifold_edge_count: int
    open_edge_count: int
    stray_edge_count: int
    non_manifold_edge_count: int
    zero_length_edge_count: int
    unused_definition_count: int
    unreachable_definition_count: int
    empty_definition_count: int
    material_count: int
    image_material_count: int
    duplicate_material_group_count: int
    duplicate_material_count: int
    unused_material_count: int
    missing_texture_material_count: int
    tag_count: int
    unused_tag_count: int
    solid_definitions: Tuple[DefinitionHealth, ...]
    unused_definitions: Tuple[DefinitionHealth, ...]
    unreachable_definitions: Tuple[DefinitionHealth, ...]
    empty_definitions: Tuple[DefinitionHealth, ...]
    duplicate_materials: Tuple[DuplicateMaterialGroup, ...]
    unused_materials: Tuple[MaterialHealthItem, ...]
    missing_texture_materials: Tuple[MaterialHealthItem, ...]
    unused_tags: Tuple[TagHealthItem, ...]

    def to_dict(self, *, include_edge_ids: bool = False) -> Dict[str, Any]:
        return {
            "format": self.format,
            "sketchup_version": self.sketchup_version,
            "partial_read": self.partial_read,
            "unread_root_entities": self.unread_root_entities,
            "unread_root_source": (
                self.unread_root_source.to_dict()
                if self.unread_root_source is not None
                else None
            ),
            "summary": {
                "total_definitions": self.total_definitions,
                "component_definition_count": self.component_definition_count,
                "group_definition_count": self.group_definition_count,
                "image_definition_count": self.image_definition_count,
                "total_vertices": self.total_vertices,
                "total_edges": self.total_edges,
                "total_faces": self.total_faces,
                "root_is_solid": self.root_is_solid,
                "solid_definition_count": self.solid_definition_count,
                "solid_count": self.solid_count,
                "manifold_definition_count": self.manifold_definition_count,
                "manifold_edge_count": self.manifold_edge_count,
                "open_edge_count": self.open_edge_count,
                "stray_edge_count": self.stray_edge_count,
                "non_manifold_edge_count": self.non_manifold_edge_count,
                "zero_length_edge_count": self.zero_length_edge_count,
                "unused_definition_count": self.unused_definition_count,
                "unreachable_definition_count": self.unreachable_definition_count,
                "empty_definition_count": self.empty_definition_count,
                "material_count": self.material_count,
                "image_material_count": self.image_material_count,
                "duplicate_material_group_count": self.duplicate_material_group_count,
                "duplicate_material_count": self.duplicate_material_count,
                "unused_material_count": self.unused_material_count,
                "missing_texture_material_count": self.missing_texture_material_count,
                "tag_count": self.tag_count,
                "unused_tag_count": self.unused_tag_count,
            },
            "root": self.root.to_dict(include_edge_ids=include_edge_ids),
            "definitions": [
                d.to_dict(include_edge_ids=include_edge_ids) for d in self.definitions
            ],
            "unused_definitions": [
                {"name": d.name, "kind": d.kind, "source": d.source.to_dict()}
                for d in self.unused_definitions
            ],
            "unreachable_definitions": [
                {
                    "name": d.name,
                    "kind": d.kind,
                    "instance_count": d.instance_count,
                    "source": d.source.to_dict(),
                }
                for d in self.unreachable_definitions
            ],
            "empty_definitions": [
                {"name": d.name, "kind": d.kind, "source": d.source.to_dict()}
                for d in self.empty_definitions
            ],
            "duplicate_materials": [g.to_dict() for g in self.duplicate_materials],
            "unused_materials": [m.to_dict() for m in self.unused_materials],
            "missing_texture_materials": [
                m.to_dict() for m in self.missing_texture_materials
            ],
            "unused_tags": [t.to_dict() for t in self.unused_tags],
        }

    def format_text(self) -> str:
        lines: List[str] = [
            f"Format:                 {self.format}",
            f"SketchUp version:       {self.sketchup_version}",
            (
                f"Definitions:            {self.total_definitions} "
                f"({self.component_definition_count} component, "
                f"{self.group_definition_count} group, "
                f"{self.image_definition_count} image)"
            ),
            (
                f"Geometry totals:        {self.total_faces} faces, "
                f"{self.total_edges} edges, {self.total_vertices} vertices"
            ),
            (
                f"Solids (2 faces/edge):  {self.solid_count} "
                f"(root: {'yes' if self.root_is_solid else 'no'}, "
                f"definitions: {self.solid_definition_count}/{self.total_definitions}; "
                f"no-subinstance manifold: {self.manifold_definition_count}/{self.total_definitions})"
            ),
            (
                f"Edges by face count:    {self.manifold_edge_count} manifold (2), "
                f"{self.open_edge_count} open (1), "
                f"{self.stray_edge_count} stray (0), "
                f"{self.non_manifold_edge_count} non-manifold (3+)"
            ),
            f"Zero-length edges:      {self.zero_length_edge_count}",
            (
                f"Unused definitions:     {self.unused_definition_count} "
                f"(0 instances anywhere)"
            ),
            (
                f"Unreachable defs:       {self.unreachable_definition_count} "
                f"(only inside unplaced definitions)"
            ),
            f"Empty definitions:      {self.empty_definition_count}",
            (
                f"Duplicate materials:    {self.duplicate_material_group_count} groups "
                f"({self.duplicate_material_count} extra of {self.material_count} materials)"
            ),
            f"Unused materials:       {self.unused_material_count}",
            f"Missing textures:       {self.missing_texture_material_count}",
            f"Unused tags:            {self.unused_tag_count} (of {self.tag_count} tags)",
        ]
        if self.partial_read and self.unread_root_source is not None:
            lines.append(
                f"Partial root read:      {self.unread_root_entities} unread root entities "
                f"[{self.unread_root_source.record}]"
            )

        lines.append("")
        lines.append("Per-definition health:")
        for d in (self.root, *self.definitions):
            status_parts: List[str] = []
            if d.is_solid:
                status_parts.append("solid" if d.is_manifold else "solid (has child instances)")
            elif d.face_count == 0 and d.edge_count == 0:
                status_parts.append("no own mesh")
            else:
                status_parts.append("not solid")
            if d.unused:
                status_parts.append("unused")
            elif not d.reachable_from_root:
                status_parts.append("unreachable from ROOT")
            if d.is_empty and d.kind != "root":
                status_parts.append("empty")
            extra_zero = (
                f", {d.zero_length_edge_count} zero-len"
                if d.zero_length_edge_count
                else ""
            )
            inst_note = (
                ""
                if d.kind == "root"
                else f", instances={d.instance_count}"
            )
            lines.append(
                f"  - {d.name} [{d.kind}; {d.source.record}]: "
                f"{', '.join(status_parts)} — "
                f"faces={d.face_count}, edges={d.edge_count} "
                f"(2f={d.manifold_edge_count}, open={d.open_edge_count}, "
                f"stray={d.stray_edge_count}, 3+f={d.non_manifold_edge_count}"
                f"{extra_zero}){inst_note}"
            )

        if self.unused_definitions:
            lines.append("")
            lines.append("Unused definitions (0 instances anywhere):")
            for d in self.unused_definitions:
                lines.append(f"  - {d.name!r} ({d.kind}) <- {d.source.record}")

        if self.unreachable_definitions:
            lines.append("")
            lines.append("Unreachable definitions (placed only inside unused definitions):")
            for d in self.unreachable_definitions:
                lines.append(
                    f"  - {d.name!r} ({d.kind}, {d.instance_count} instance(s)) "
                    f"<- {d.source.record}"
                )

        if self.empty_definitions:
            lines.append("")
            lines.append("Empty definitions:")
            for d in self.empty_definitions:
                lines.append(f"  - {d.name!r} ({d.kind}) <- {d.source.record}")

        if self.duplicate_materials:
            lines.append("")
            lines.append("Duplicate material groups:")
            for grp in self.duplicate_materials:
                tex_desc = (
                    f"texture {grp.texture_byte_length} B sha256:{grp.texture_sha256[:12]}"
                    if grp.has_texture and grp.texture_sha256
                    else "no texture"
                )
                if grp.colorized:
                    tex_desc += f" (colorized mode={grp.colorize_type})"
                members = ", ".join(
                    f"{nm!r} [{src.record}]"
                    for nm, src in zip(grp.names, grp.sources)
                )
                lines.append(
                    f"  - rgb={grp.color_rgb}, opacity={grp.opacity:g}, {tex_desc}: "
                    f"{members}"
                )

        if self.unused_materials:
            lines.append("")
            lines.append("Unused materials:")
            for m in self.unused_materials:
                lines.append(f"  - {m.name!r} <- {m.source.record}")

        if self.missing_texture_materials:
            lines.append("")
            lines.append("Materials with missing embedded texture bytes:")
            for m in self.missing_texture_materials:
                lines.append(
                    f"  - {m.name!r} (filename={m.texture_filename!r}) <- {m.source.record}"
                )

        if self.unused_tags:
            lines.append("")
            lines.append("Unused tags:")
            for t in self.unused_tags:
                lines.append(f"  - {t.name!r} <- {t.source.record}")

        return "\n".join(lines)


def _definition_kind_and_entity_type(defn: Definition, *, is_root: bool) -> Tuple[str, str]:
    if is_root:
        return "root", "model"
    if defn.is_image:
        return "image", "image_definition"
    if defn.is_group:
        return "group", "group_definition"
    return "component", "definition"


def _definition_source(
    defn: Definition,
    *,
    is_root: bool,
    fmt: str,
) -> HealthSource:
    _kind, entity_type = _definition_kind_and_entity_type(defn, is_root=is_root)
    if is_root:
        if fmt == "vff":
            rec = "model.dat > F601"
        elif fmt == "classic":
            rec = "classic root entity list"
        else:
            rec = "SkpModel.root"
        return HealthSource(record=rec, entity_type=entity_type, entity_name="ROOT")

    did = defn.id
    if fmt == "vff":
        rec = f"model.dat > F901 > 7017 > 7117 > 7C15 (id={did})"
    elif fmt == "classic":
        rec = f"CComponentDefinition#{did}"
    else:
        rec = f"SkpModel.definitions[{did}]"
    return HealthSource(
        record=rec,
        entity_type=entity_type,
        entity_name=defn.name,
        entity_id=did,
    )


def _material_source(
    mat: Material,
    idx: int,
    *,
    fmt: str,
    mat_sources: Dict[int, Any],
) -> HealthSource:
    raw = mat_sources.get(id(mat))
    if fmt == "vff":
        folder = raw if isinstance(raw, str) and raw else mat.name
        id_suffix = f" (id={mat.id})" if mat.id is not None else ""
        rec = f"materials/{folder}/material.xml{id_suffix}"
        eid = mat.id
    elif fmt == "classic":
        slot = raw if isinstance(raw, int) else mat.id
        rec = f"CMaterial#{slot}" if slot is not None else f"CMaterial[{idx}]"
        eid = slot
    else:
        rec = f"SkpModel.materials[{idx}]"
        eid = mat.id
    return HealthSource(
        record=rec,
        entity_type="material",
        entity_name=mat.name,
        entity_id=eid,
    )


def _layer_source(
    layer_name: str,
    idx: int,
    *,
    fmt: str,
    name_to_layer_id: Dict[str, int],
) -> HealthSource:
    lid = name_to_layer_id.get(layer_name)
    if fmt == "vff":
        if lid is not None:
            rec = f"model.dat > F801 > 983A > 993A > 8C3C (id={lid})"
        elif layer_name == "Layer0":
            rec = "built-in default Layer0"
        else:
            rec = f"materials/Layer_{layer_name}/material.xml"
    elif fmt == "classic":
        if lid is not None:
            rec = f"CLayer#{lid}"
        elif layer_name == "Layer0":
            rec = "built-in default Layer0"
        else:
            rec = f"CLayer[{idx}]"
    else:
        rec = f"SkpModel.layers[{idx}]"
    return HealthSource(
        record=rec,
        entity_type="layer",
        entity_name=layer_name,
        entity_id=lid,
    )


def _analyze_definition(
    defn: Definition,
    *,
    is_root: bool,
    fmt: str,
    instance_count: int,
    reachable_from_root: bool,
) -> DefinitionHealth:
    kind, _entity_type = _definition_kind_and_entity_type(defn, is_root=is_root)
    source = _definition_source(defn, is_root=is_root, fmt=fmt)

    edges = defn.edges
    vertices = defn.vertices
    faces = defn.faces

    coedge_counts: Dict[int, int] = {eid: 0 for eid in edges}
    for face in faces.values():
        for loop in face.loops:
            for eid, _orient in loop:
                if eid in coedge_counts:
                    coedge_counts[eid] += 1

    manifold_count = 0
    open_ids: List[int] = []
    stray_ids: List[int] = []
    non_manifold_ids: List[int] = []
    zero_len_ids: List[int] = []

    for eid in sorted(edges):
        edge = edges[eid]
        uses = coedge_counts[eid]
        if uses == 2:
            manifold_count += 1
        elif uses == 1:
            open_ids.append(eid)
        elif uses == 0:
            stray_ids.append(eid)
        else:
            non_manifold_ids.append(eid)

        if edge.v1_id == edge.v2_id:
            zero_len_ids.append(eid)
        else:
            v1 = vertices.get(edge.v1_id)
            v2 = vertices.get(edge.v2_id)
            if v1 is not None and v2 is not None:
                if v1.x == v2.x and v1.y == v2.y and v1.z == v2.z:
                    zero_len_ids.append(eid)

    face_count = len(faces)
    edge_count = len(edges)
    child_instance_count = len(defn.instances)
    is_solid = (
        face_count > 0
        and edge_count > 0
        and manifold_count == edge_count
    )
    is_manifold = is_solid and child_instance_count == 0
    is_empty = (
        face_count == 0
        and edge_count == 0
        and child_instance_count == 0
        and len(defn.texts) == 0
        and len(defn.dimensions) == 0
        and len(defn.section_planes) == 0
        and len(defn.construction_lines) == 0
        and len(defn.construction_points) == 0
    )

    return DefinitionHealth(
        definition_id=None if is_root else defn.id,
        name="ROOT" if is_root else defn.name,
        guid="" if is_root else defn.guid,
        kind=kind,
        source=source,
        vertex_count=len(vertices),
        edge_count=edge_count,
        face_count=face_count,
        child_instance_count=child_instance_count,
        instance_count=0 if is_root else instance_count,
        reachable_from_root=True if is_root else reachable_from_root,
        unused=False if is_root else (instance_count == 0),
        is_empty=is_empty,
        manifold_edge_count=manifold_count,
        open_edge_count=len(open_ids),
        stray_edge_count=len(stray_ids),
        non_manifold_edge_count=len(non_manifold_ids),
        zero_length_edge_count=len(zero_len_ids),
        is_solid=is_solid,
        is_manifold=is_manifold,
        open_edge_ids=tuple(open_ids),
        stray_edge_ids=tuple(stray_ids),
        non_manifold_edge_ids=tuple(non_manifold_ids),
        zero_length_edge_ids=tuple(zero_len_ids),
    )


def health_report(
    source: str | pathlib.Path | SkpFile | SkpModel,
) -> ModelHealthReport:
    """Compute a :class:`ModelHealthReport` from a ``.skp`` file or :class:`SkpModel`.

    Args:
        source: Path to a ``.skp`` file, an open :class:`SkpFile`, or an
            already-parsed :class:`SkpModel`.

    Returns:
        A populated :class:`ModelHealthReport` containing whole-model and
        per-definition health facts, each paired with its :class:`HealthSource`.
    """
    if isinstance(source, (str, pathlib.Path)):
        model = SkpFile.open(source).parse()
    elif isinstance(source, SkpFile):
        model = source.parse()
    elif isinstance(source, SkpModel):
        model = source
    else:
        raise TypeError(
            f"Expected a .skp path, SkpFile, or SkpModel, got {type(source).__name__}"
        )

    ctx: Dict[str, Any] = getattr(model, "_parse_context", None) or {}
    fmt: str = ctx.get("format", "model")
    layer_id_to_name: Dict[int, str] = ctx.get("layer_id_to_name") or {}
    mat_sources: Dict[int, Any] = ctx.get("material_sources") or {}
    extra_used_mat_ids: set[int] = set(ctx.get("extra_used_material_ids") or ())
    extra_used_layer_ids: set[int] = set(ctx.get("extra_used_layer_ids") or ())
    image_owned_mat_ids: set[int] = set(ctx.get("image_owned_material_ids") or ())

    # Invert layer_id_to_name (keeping the lowest numeric ID if aliased).
    name_to_layer_id: Dict[str, int] = {}
    for lid, lname in sorted(layer_id_to_name.items(), key=lambda kv: kv[0]):
        name_to_layer_id.setdefault(lname, lid)

    # 1. Count direct Instance references per definition and compute O(|D| + |I|)
    #    BFS reachability from ROOT (safe on cyclic or exponential doubling graphs).
    instance_counts: collections.Counter[int] = collections.Counter()
    for owner in (model.root, *model.definitions.values()):
        for inst in owner.instances:
            if inst.ref_idx in model.definitions:
                instance_counts[inst.ref_idx] += 1

    reachable_ids: set[int] = set()
    queue: collections.deque[int] = collections.deque()
    for inst in model.root.instances:
        rid = inst.ref_idx
        if rid in model.definitions and rid not in reachable_ids:
            reachable_ids.add(rid)
            queue.append(rid)
    while queue:
        cur_id = queue.popleft()
        cur_def = model.definitions.get(cur_id)
        if cur_def is None:
            continue
        for inst in cur_def.instances:
            rid = inst.ref_idx
            if rid in model.definitions and rid not in reachable_ids:
                reachable_ids.add(rid)
                queue.append(rid)

    # 2. Per-definition and root health.
    root_health = _analyze_definition(
        model.root,
        is_root=True,
        fmt=fmt,
        instance_count=0,
        reachable_from_root=True,
    )

    ordered_defs = sorted(
        model.definitions.values(),
        key=lambda d: (d.name, d.id),
    )
    def_health_list: List[DefinitionHealth] = [
        _analyze_definition(
            defn,
            is_root=False,
            fmt=fmt,
            instance_count=int(instance_counts.get(defn.id, 0)),
            reachable_from_root=(defn.id in reachable_ids),
        )
        for defn in ordered_defs
    ]

    all_def_health = (root_health, *def_health_list)

    comp_def_count = sum(1 for d in def_health_list if d.kind == "component")
    grp_def_count = sum(1 for d in def_health_list if d.kind == "group")
    img_def_count = sum(1 for d in def_health_list if d.kind == "image")

    solid_defs = tuple(d for d in def_health_list if d.is_solid)
    manifold_def_count = sum(1 for d in def_health_list if d.is_manifold)
    unused_defs = tuple(d for d in def_health_list if d.unused)
    unreachable_defs = tuple(
        d for d in def_health_list if not d.unused and not d.reachable_from_root
    )
    empty_defs = tuple(d for d in def_health_list if d.is_empty)

    # 3. Materials: duplicate groups, unused materials, and missing texture bytes.
    #    SketchUp's SUModelGetMaterials returns MaterialManager materials
    #    (including imported '<auto>1', '<auto>2', ... user materials) and
    #    excludes internal Image-backing materials (SUMaterialOwnerType_Image,
    #    referenced exclusively on Definition.is_image quad faces).
    image_face_mat_ids: set[int] = set()
    non_image_used_mat_ids: set[int] = set(extra_used_mat_ids)
    used_mat_ids: set[int] = set(extra_used_mat_ids)
    used_tag_names: set[str] = {"Layer0"}

    def _mark_layer(raw_layer: Any) -> None:
        if raw_layer is None or raw_layer == "":
            return
        if isinstance(raw_layer, int):
            if raw_layer in layer_id_to_name:
                used_tag_names.add(layer_id_to_name[raw_layer])
        elif isinstance(raw_layer, str):
            used_tag_names.add(raw_layer)

    for extra_lid in extra_used_layer_ids:
        _mark_layer(extra_lid)

    for owner in (model.root, *model.definitions.values()):
        owner_is_image = bool(owner is not model.root and owner.is_image)
        for face in owner.faces.values():
            if face.material_id is not None:
                used_mat_ids.add(face.material_id)
                if owner_is_image:
                    image_face_mat_ids.add(face.material_id)
                else:
                    non_image_used_mat_ids.add(face.material_id)
            if face.back_material_id is not None:
                used_mat_ids.add(face.back_material_id)
                if owner_is_image:
                    image_face_mat_ids.add(face.back_material_id)
                else:
                    non_image_used_mat_ids.add(face.back_material_id)
            _mark_layer(face.layer)
            _mark_layer(face.layer_name)
        for edge in owner.edges.values():
            _mark_layer(edge.layer)
            _mark_layer(edge.layer_name)
        for inst in owner.instances:
            if inst.material_id is not None:
                used_mat_ids.add(inst.material_id)
                non_image_used_mat_ids.add(inst.material_id)
            _mark_layer(inst.layer)
        for txt in owner.texts:
            if txt.material_id is not None:
                used_mat_ids.add(txt.material_id)
                non_image_used_mat_ids.add(txt.material_id)
            _mark_layer(txt.layer)
        for dim in owner.dimensions:
            if dim.material_id is not None:
                used_mat_ids.add(dim.material_id)
                non_image_used_mat_ids.add(dim.material_id)
            _mark_layer(dim.layer)
        for sp in owner.section_planes:
            _mark_layer(sp.layer)
        for cl in owner.construction_lines:
            _mark_layer(cl.layer)
        for cp in owner.construction_points:
            _mark_layer(cp.layer)

    for dim in model.dimensions:
        if dim.material_id is not None:
            used_mat_ids.add(dim.material_id)
            non_image_used_mat_ids.add(dim.material_id)
        _mark_layer(dim.layer)

    used_mat_obj_ids: set[int] = {
        id(model.materials_by_id[mid])
        for mid in used_mat_ids
        if mid in model.materials_by_id
    }
    image_only_mat_obj_ids: set[int] = {
        id(model.materials_by_id[mid])
        for mid in image_face_mat_ids
        if mid in model.materials_by_id
    } - {
        id(model.materials_by_id[mid])
        for mid in non_image_used_mat_ids
        if mid in model.materials_by_id
    }
    for mat in model.materials:
        if mat.id is not None and mat.id in used_mat_ids:
            used_mat_obj_ids.add(id(mat))

    user_materials: List[Tuple[Material, HealthSource]] = []
    image_material_count = 0
    missing_texture_items: List[MaterialHealthItem] = []

    for idx, mat in enumerate(model.materials):
        msrc = _material_source(mat, idx, fmt=fmt, mat_sources=mat_sources)
        if mat.texture is not None and not mat.texture.data:
            missing_texture_items.append(
                MaterialHealthItem(
                    name=mat.name,
                    source=msrc,
                    has_texture=True,
                    texture_filename=mat.texture.filename,
                )
            )
        is_image_owned = (
            id(mat) in image_owned_mat_ids
            if fmt in ("vff", "classic")
            else (mat.name == "<auto>" and id(mat) in image_only_mat_obj_ids)
        )
        if is_image_owned:
            image_material_count += 1
            continue
        user_materials.append((mat, msrc))

    missing_texture_items.sort(key=lambda m: (m.name, m.source.record))

    unused_material_items: List[MaterialHealthItem] = []
    dup_buckets: Dict[
        Tuple[Any, ...],
        List[Tuple[str, HealthSource]],
    ] = collections.defaultdict(list)
    dup_meta: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    for u_idx, (mat, msrc) in enumerate(user_materials):
        if id(mat) not in used_mat_obj_ids:
            unused_material_items.append(
                MaterialHealthItem(
                    name=mat.name,
                    source=msrc,
                    has_texture=mat.texture is not None,
                    texture_filename=mat.texture.filename if mat.texture is not None else "",
                )
            )

        rgb = (int(mat.color[0]), int(mat.color[1]), int(mat.color[2]))
        opacity = round(float(mat.transparency), 6) + 0.0
        colorized = bool(mat.colorized)
        ctype = int(mat.colorize_type) if colorized else 0

        if mat.texture is None:
            tex_kind = "none"
            tex_sha: Optional[str] = None
            tex_len = 0
            sig: Tuple[Any, ...] = (rgb, opacity, colorized, ctype, tex_kind, None, 0)
        elif mat.texture.data:
            tb = mat.texture.data
            tex_kind = "bytes"
            tex_len = len(tb)
            tex_sha = hashlib.sha256(tb).hexdigest()
            sig = (rgb, opacity, colorized, ctype, tex_kind, tex_sha, tex_len)
        else:
            # Missing embedded texture bytes: never merge two broken textures as equal.
            tex_kind = "missing"
            tex_sha = None
            tex_len = 0
            sig = (rgb, opacity, colorized, ctype, tex_kind, u_idx, 0)

        dup_buckets[sig].append((mat.name, msrc))
        if sig not in dup_meta:
            dup_meta[sig] = {
                "color_rgb": rgb,
                "opacity": opacity,
                "has_texture": mat.texture is not None,
                "colorized": colorized,
                "colorize_type": ctype,
                "texture_byte_length": tex_len,
                "texture_sha256": tex_sha,
            }

    unused_material_items.sort(key=lambda m: (m.name, m.source.record))

    dup_groups: List[DuplicateMaterialGroup] = []
    for sig, members in dup_buckets.items():
        distinct_names = {nm for nm, _s in members}
        if len(distinct_names) < 2:
            continue
        sorted_members = sorted(members, key=lambda pair: (pair[0], pair[1].record))
        meta = dup_meta[sig]
        dup_groups.append(
            DuplicateMaterialGroup(
                names=tuple(nm for nm, _s in sorted_members),
                sources=tuple(s for _nm, s in sorted_members),
                color_rgb=meta["color_rgb"],
                opacity=meta["opacity"],
                has_texture=meta["has_texture"],
                colorized=meta["colorized"],
                colorize_type=meta["colorize_type"],
                texture_byte_length=meta["texture_byte_length"],
                texture_sha256=meta["texture_sha256"],
            )
        )
    dup_groups.sort(key=lambda g: g.names)
    dup_extra_count = sum(len(g.names) - 1 for g in dup_groups)

    # 4. Unused tags (non-Layer0 tags assigned to no entity).
    unused_tag_items: List[TagHealthItem] = []
    for l_idx, layer in enumerate(model.layers):
        if layer.name not in used_tag_names:
            unused_tag_items.append(
                TagHealthItem(
                    name=layer.name,
                    source=_layer_source(
                        layer.name,
                        l_idx,
                        fmt=fmt,
                        name_to_layer_id=name_to_layer_id,
                    ),
                    hidden=bool(layer.hidden),
                )
            )
    unused_tag_items.sort(key=lambda t: (t.name, t.source.record))

    unread_root = int(model.unread_root_entities or 0)
    unread_src = (
        HealthSource(
            record="classic root entity list",
            entity_type="model",
            entity_name="ROOT",
        )
        if unread_root > 0
        else None
    )

    version_clean = (model.version or "unknown").strip("{}")
    solid_def_count = len(solid_defs)
    solid_total = solid_def_count + (1 if root_health.is_solid else 0)

    return ModelHealthReport(
        format=fmt,
        sketchup_version=version_clean,
        partial_read=unread_root > 0,
        unread_root_entities=unread_root,
        unread_root_source=unread_src,
        root=root_health,
        definitions=tuple(def_health_list),
        total_definitions=len(def_health_list),
        component_definition_count=comp_def_count,
        group_definition_count=grp_def_count,
        image_definition_count=img_def_count,
        total_vertices=sum(d.vertex_count for d in all_def_health),
        total_edges=sum(d.edge_count for d in all_def_health),
        total_faces=sum(d.face_count for d in all_def_health),
        root_is_solid=root_health.is_solid,
        solid_definition_count=solid_def_count,
        solid_count=solid_total,
        manifold_definition_count=manifold_def_count,
        manifold_edge_count=sum(d.manifold_edge_count for d in all_def_health),
        open_edge_count=sum(d.open_edge_count for d in all_def_health),
        stray_edge_count=sum(d.stray_edge_count for d in all_def_health),
        non_manifold_edge_count=sum(d.non_manifold_edge_count for d in all_def_health),
        zero_length_edge_count=sum(d.zero_length_edge_count for d in all_def_health),
        unused_definition_count=len(unused_defs),
        unreachable_definition_count=len(unreachable_defs),
        empty_definition_count=len(empty_defs),
        material_count=len(user_materials),
        image_material_count=image_material_count,
        duplicate_material_group_count=len(dup_groups),
        duplicate_material_count=dup_extra_count,
        unused_material_count=len(unused_material_items),
        missing_texture_material_count=len(missing_texture_items),
        tag_count=len(model.layers),
        unused_tag_count=len(unused_tag_items),
        solid_definitions=solid_defs,
        unused_definitions=unused_defs,
        unreachable_definitions=unreachable_defs,
        empty_definitions=empty_defs,
        duplicate_materials=tuple(dup_groups),
        unused_materials=tuple(unused_material_items),
        missing_texture_materials=tuple(missing_texture_items),
        unused_tags=tuple(unused_tag_items),
    )
