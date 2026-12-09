"""Semantic diff between two SketchUp (``.skp``) models (``openskp diff``).

Compares two models by content rather than internal numeric entity, slot, or
definition IDs, so two saves of the same design — even across classic
(SketchUp 3–2020) and 2021+ (VFF) formats, or re-authored with reordered
definitions and materials — report zero spurious differences.

What is compared:

* **Component and group definitions**: added, removed, or changed (face count,
  edge count, local bounding box, geometry/material/layer content, or rename).
* **Root loose geometry**: face count, edge count, bounding box, and geometry
  changes directly at the model root.
* **Component and group instances** (per matched parent scope, root and inside
  matched definitions): added, removed, or moved/changed (transform matrix,
  translation delta, rotation/scale change, tag/layer, inherited paint
  material, visibility, or instance name).
* **Materials**: added, removed, or changed (RGB colour, opacity, embedded
  texture bytes/dimensions/filename, or colourisation settings).
* **Tags (layers)**: added, removed, or changed (RGB colour, visibility, or
  line style).

All coordinates, bounding boxes, matrices, and translation deltas are reported
in SketchUp's native **inches** (Z-up) coordinate space.
"""

from __future__ import annotations

import hashlib
import json
import math
import pathlib
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import _core
from .model import Definition, Instance, Layer, Material, SkpFile, SkpModel

SkpInput = Union[str, pathlib.Path, SkpFile, SkpModel]

_IDENTITY_4X4: Tuple[float, ...] = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)


# ── Helpers ───────────────────────────────────────────────────────────────


def _clean_float(val: float) -> float:
    f = float(val)
    if not math.isfinite(f):
        return 0.0
    return 0.0 if f == 0.0 else f


def _quantize(val: float, grid: float) -> int:
    f = _clean_float(val)
    return int(round(f / grid))


def _normalize_matrix(raw: Sequence[float]) -> Tuple[float, ...]:
    """Return a canonical 16-element row-major 4×4 affine matrix in inches.

    SketchUp stores 13-element matrices ``[a, b, c, d, e, f, g, h, i, tx, ty,
    tz, s]`` (3×3 row-major + translation + uniform reciprocal scale ``s``).
    Empty matrices represent the identity.
    """
    if not raw:
        return _IDENTITY_4X4
    if len(raw) == 16:
        # 16-element column-major fallback (used by some synthetic tests)
        m = [float(v) for v in raw]
        return tuple(
            _clean_float(v)
            for v in (
                m[0], m[4], m[8], m[12],
                m[1], m[5], m[9], m[13],
                m[2], m[6], m[10], m[14],
                0.0, 0.0, 0.0, 1.0,
            )
        )
    folded = _core._fold_scale(list(raw))
    a = folded[0] if len(folded) > 0 else 1.0
    b = folded[1] if len(folded) > 1 else 0.0
    c = folded[2] if len(folded) > 2 else 0.0
    d = folded[3] if len(folded) > 3 else 0.0
    e = folded[4] if len(folded) > 4 else 1.0
    f = folded[5] if len(folded) > 5 else 0.0
    g = folded[6] if len(folded) > 6 else 0.0
    h = folded[7] if len(folded) > 7 else 0.0
    i = folded[8] if len(folded) > 8 else 1.0
    tx = folded[9] if len(folded) > 9 else 0.0
    ty = folded[10] if len(folded) > 10 else 0.0
    tz = folded[11] if len(folded) > 11 else 0.0
    return tuple(
        _clean_float(v)
        for v in (
            a, b, c, tx,
            d, e, f, ty,
            g, h, i, tz,
            0.0, 0.0, 0.0, 1.0,
        )
    )


def _matrix_translation(m16: Tuple[float, ...]) -> Tuple[float, float, float]:
    return (m16[3], m16[7], m16[11])


def _apply_matrix(
    m16: Tuple[float, ...], pt: Tuple[float, float, float]
) -> Tuple[float, float, float]:
    x, y, z = pt
    return (
        m16[0] * x + m16[1] * y + m16[2] * z + m16[3],
        m16[4] * x + m16[5] * y + m16[6] * z + m16[7],
        m16[8] * x + m16[9] * y + m16[10] * z + m16[11],
    )


def _matrices_close(
    a: Tuple[float, ...], b: Tuple[float, ...], tol: float
) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _linear3x3_close(
    a: Tuple[float, ...], b: Tuple[float, ...], tol: float
) -> bool:
    for idx in (0, 1, 2, 4, 5, 6, 8, 9, 10):
        if abs(a[idx] - b[idx]) > tol:
            return False
    return True


def _matrix_distance(a: Tuple[float, ...], b: Tuple[float, ...]) -> float:
    """Metric combining translation distance (inches) and 3×3 matrix delta."""
    dx = a[3] - b[3]
    dy = a[7] - b[7]
    dz = a[11] - b[11]
    t_dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    r_sq = sum((a[idx] - b[idx]) ** 2 for idx in (0, 1, 2, 4, 5, 6, 8, 9, 10))
    return t_dist + math.sqrt(r_sq)


def _fmt_vec3(v: Tuple[float, float, float]) -> str:
    return f"({v[0]:.4g}, {v[1]:.4g}, {v[2]:.4g})"


def _fmt_rgb(c: Sequence[int]) -> str:
    return f"rgb({c[0]}, {c[1]}, {c[2]})"


def _fmt_rgba(c: Sequence[int]) -> str:
    return f"rgba({c[0]}, {c[1]}, {c[2]}, {c[3]})"


def _escape_control_chars(text: str) -> str:
    """Escape control and line-breaking characters as ``repr`` does, without quotes."""
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or unicodedata.category(ch) in ("Cc", "Zl", "Zp"):
            out.append(repr(ch)[1:-1])
        else:
            out.append(ch)
    return "".join(out)


def _fmt_name(name: str) -> str:
    """Format an entity name for single-line text output.

    Escapes control/line-breaking characters (``\\n``, ``\\r``, ``\\t``, etc.)
    without outer quotes, and quotes names with leading or trailing spaces
    (including all-space names) so edge whitespace remains visible.
    """
    escaped = _escape_control_chars(name)
    if escaped and (escaped[0].isspace() or escaped[-1].isspace()):
        return repr(name)
    return escaped


# ── Public dataclasses ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Bounds:
    """Axis-aligned bounding box in SketchUp inches (Z-up)."""

    min: Tuple[float, float, float]
    max: Tuple[float, float, float]

    def to_dict(self) -> Dict[str, List[float]]:
        return {
            "min": [_clean_float(v) for v in self.min],
            "max": [_clean_float(v) for v in self.max],
        }

    def close_to(self, other: Optional["Bounds"], tol: float) -> bool:
        if other is None:
            return False
        return all(abs(a - b) <= tol for a, b in zip(self.min, other.min)) and all(
            abs(a - b) <= tol for a, b in zip(self.max, other.max)
        )

    def format_short(self) -> str:
        return f"{_fmt_vec3(self.min)}..{_fmt_vec3(self.max)}"


@dataclass(frozen=True)
class DefinitionSummary:
    """Content summary of a component definition, group definition, or root."""

    name: str
    is_group: bool
    is_image: bool
    face_count: int
    edge_count: int
    vertex_count: int
    instance_count: int
    bounds: Optional[Bounds]
    content_hash: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "is_group": self.is_group,
            "is_image": self.is_image,
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "vertex_count": self.vertex_count,
            "instance_count": self.instance_count,
            "bounds": self.bounds.to_dict() if self.bounds is not None else None,
            "content_hash": self.content_hash,
        }


@dataclass(frozen=True)
class DefinitionChange:
    """Changes to a matched component/group definition (or model root)."""

    name: str
    matched_by: str
    before: DefinitionSummary
    after: DefinitionSummary
    face_count_delta: int
    edge_count_delta: int
    bounds_changed: bool
    geometry_changed: bool
    name_changed: bool
    changed_fields: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "matched_by": self.matched_by,
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
            "face_count_delta": self.face_count_delta,
            "edge_count_delta": self.edge_count_delta,
            "bounds_changed": self.bounds_changed,
            "geometry_changed": self.geometry_changed,
            "name_changed": self.name_changed,
            "changed_fields": list(self.changed_fields),
        }


@dataclass(frozen=True)
class InstanceSummary:
    """Summary of one component/group placement within its parent scope."""

    parent_definition: str
    definition_name: str
    instance_name: str
    is_group: bool
    layer: str
    material: Optional[str]
    hidden: bool
    matrix: Tuple[float, ...]
    translation: Tuple[float, float, float]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "parent_definition": self.parent_definition,
            "definition_name": self.definition_name,
            "instance_name": self.instance_name,
            "is_group": self.is_group,
            "layer": self.layer,
            "material": self.material,
            "hidden": self.hidden,
            "matrix": [_clean_float(v) for v in self.matrix],
            "translation": [_clean_float(v) for v in self.translation],
        }


@dataclass(frozen=True)
class InstanceChange:
    """Changes to a matched instance placement (move/transform or metadata)."""

    parent_definition: str
    definition_name: str
    before_name: str
    after_name: str
    before_matrix: Tuple[float, ...]
    after_matrix: Tuple[float, ...]
    before_translation: Tuple[float, float, float]
    after_translation: Tuple[float, float, float]
    translation_delta: Tuple[float, float, float]
    transform_changed: bool
    rotation_or_scale_changed: bool
    before_layer: str
    after_layer: str
    layer_changed: bool
    before_material: Optional[str]
    after_material: Optional[str]
    material_changed: bool
    before_hidden: bool
    after_hidden: bool
    hidden_changed: bool
    changed_fields: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "parent_definition": self.parent_definition,
            "definition_name": self.definition_name,
            "before_name": self.before_name,
            "after_name": self.after_name,
            "before_matrix": [_clean_float(v) for v in self.before_matrix],
            "after_matrix": [_clean_float(v) for v in self.after_matrix],
            "before_translation": [_clean_float(v) for v in self.before_translation],
            "after_translation": [_clean_float(v) for v in self.after_translation],
            "translation_delta": [_clean_float(v) for v in self.translation_delta],
            "transform_changed": self.transform_changed,
            "rotation_or_scale_changed": self.rotation_or_scale_changed,
            "before_layer": self.before_layer,
            "after_layer": self.after_layer,
            "layer_changed": self.layer_changed,
            "before_material": self.before_material,
            "after_material": self.after_material,
            "material_changed": self.material_changed,
            "before_hidden": self.before_hidden,
            "after_hidden": self.after_hidden,
            "hidden_changed": self.hidden_changed,
            "changed_fields": list(self.changed_fields),
        }


@dataclass(frozen=True)
class MaterialSummary:
    """Content summary of one surface material."""

    name: str
    color: Tuple[int, int, int, int]
    transparency: float
    has_texture: bool
    texture_filename: str
    texture_width: float
    texture_height: float
    texture_sha256: Optional[str]
    colorized: bool
    colorize_type: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "color": list(self.color),
            "transparency": _clean_float(self.transparency),
            "has_texture": self.has_texture,
            "texture_filename": self.texture_filename,
            "texture_width": _clean_float(self.texture_width),
            "texture_height": _clean_float(self.texture_height),
            "texture_sha256": self.texture_sha256,
            "colorized": self.colorized,
            "colorize_type": self.colorize_type,
        }


@dataclass(frozen=True)
class MaterialChange:
    """Changes to a material matched by name."""

    name: str
    before: MaterialSummary
    after: MaterialSummary
    recoloured: bool
    opacity_changed: bool
    texture_changed: bool
    changed_fields: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
            "recoloured": self.recoloured,
            "opacity_changed": self.opacity_changed,
            "texture_changed": self.texture_changed,
            "changed_fields": list(self.changed_fields),
        }


@dataclass(frozen=True)
class TagSummary:
    """Content summary of one tag (layer)."""

    name: str
    color: Tuple[int, int, int]
    hidden: bool
    line_style: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "color": list(self.color),
            "hidden": self.hidden,
            "line_style": self.line_style,
        }


@dataclass(frozen=True)
class TagChange:
    """Changes to a tag (layer) matched by name."""

    name: str
    before: TagSummary
    after: TagSummary
    recoloured: bool
    visibility_changed: bool
    line_style_changed: bool
    changed_fields: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
            "recoloured": self.recoloured,
            "visibility_changed": self.visibility_changed,
            "line_style_changed": self.line_style_changed,
            "changed_fields": list(self.changed_fields),
        }


@dataclass
class DiffReport:
    """Semantic diff between two SketchUp models."""

    before_path: Optional[str] = None
    after_path: Optional[str] = None
    before_version: str = ""
    after_version: str = ""
    tolerance: float = 1e-6
    root_changed: Optional[DefinitionChange] = None
    definitions_added: List[DefinitionSummary] = field(default_factory=list)
    definitions_removed: List[DefinitionSummary] = field(default_factory=list)
    definitions_changed: List[DefinitionChange] = field(default_factory=list)
    instances_added: List[InstanceSummary] = field(default_factory=list)
    instances_removed: List[InstanceSummary] = field(default_factory=list)
    instances_moved: List[InstanceChange] = field(default_factory=list)
    instances_changed: List[InstanceChange] = field(default_factory=list)
    materials_added: List[MaterialSummary] = field(default_factory=list)
    materials_removed: List[MaterialSummary] = field(default_factory=list)
    materials_changed: List[MaterialChange] = field(default_factory=list)
    tags_added: List[TagSummary] = field(default_factory=list)
    tags_removed: List[TagSummary] = field(default_factory=list)
    tags_changed: List[TagChange] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(
            self.root_changed is not None
            or self.definitions_added
            or self.definitions_removed
            or self.definitions_changed
            or self.instances_added
            or self.instances_removed
            or self.instances_moved
            or self.instances_changed
            or self.materials_added
            or self.materials_removed
            or self.materials_changed
            or self.tags_added
            or self.tags_removed
            or self.tags_changed
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "before_path": self.before_path,
            "after_path": self.after_path,
            "before_version": self.before_version,
            "after_version": self.after_version,
            "tolerance": self.tolerance,
            "has_changes": self.has_changes,
            "summary": {
                "root_changed": self.root_changed is not None,
                "definitions_added": len(self.definitions_added),
                "definitions_removed": len(self.definitions_removed),
                "definitions_changed": len(self.definitions_changed),
                "instances_added": len(self.instances_added),
                "instances_removed": len(self.instances_removed),
                "instances_moved": len(self.instances_moved),
                "instances_changed": len(self.instances_changed),
                "materials_added": len(self.materials_added),
                "materials_removed": len(self.materials_removed),
                "materials_changed": len(self.materials_changed),
                "tags_added": len(self.tags_added),
                "tags_removed": len(self.tags_removed),
                "tags_changed": len(self.tags_changed),
            },
            "root_changed": self.root_changed.to_dict() if self.root_changed is not None else None,
            "definitions": {
                "added": [d.to_dict() for d in self.definitions_added],
                "removed": [d.to_dict() for d in self.definitions_removed],
                "changed": [d.to_dict() for d in self.definitions_changed],
            },
            "instances": {
                "added": [i.to_dict() for i in self.instances_added],
                "removed": [i.to_dict() for i in self.instances_removed],
                "moved": [i.to_dict() for i in self.instances_moved],
                "changed": [i.to_dict() for i in self.instances_changed],
            },
            "materials": {
                "added": [m.to_dict() for m in self.materials_added],
                "removed": [m.to_dict() for m in self.materials_removed],
                "changed": [m.to_dict() for m in self.materials_changed],
            },
            "tags": {
                "added": [t.to_dict() for t in self.tags_added],
                "removed": [t.to_dict() for t in self.tags_removed],
                "changed": [t.to_dict() for t in self.tags_changed],
            },
        }

    def format_text(self) -> str:
        lines: List[str] = []
        if self.before_path or self.after_path:
            before_label = (
                _escape_control_chars(self.before_path) if self.before_path else "(in-memory)"
            )
            after_label = (
                _escape_control_chars(self.after_path) if self.after_path else "(in-memory)"
            )
            lines.append(f"Before: {before_label}")
            lines.append(f"After:  {after_label}")
        if not self.has_changes:
            lines.append("No differences found.")
            return "\n".join(lines)

        if self.root_changed is not None:
            rc = self.root_changed
            details: List[str] = []
            if rc.face_count_delta != 0:
                details.append(f"faces {rc.before.face_count} -> {rc.after.face_count}")
            if rc.edge_count_delta != 0:
                details.append(f"edges {rc.before.edge_count} -> {rc.after.edge_count}")
            if rc.bounds_changed:
                b0 = rc.before.bounds.format_short() if rc.before.bounds else "(empty)"
                b1 = rc.after.bounds.format_short() if rc.after.bounds else "(empty)"
                details.append(f"bounds {b0} -> {b1}")
            if not details and rc.geometry_changed:
                details.append("geometry modified")
            lines.append("Root geometry:")
            lines.append(f"  ~ ROOT ({', '.join(details)})")

        if self.definitions_added or self.definitions_removed or self.definitions_changed:
            lines.append("Definitions:")
            for d in self.definitions_added:
                label = _fmt_name(d.name) if d.name else "(unnamed group)"
                b_str = f", bounds {d.bounds.format_short()}" if d.bounds else ""
                lines.append(f"  + {label} (faces={d.face_count}{b_str})")
            for d in self.definitions_removed:
                label = _fmt_name(d.name) if d.name else "(unnamed group)"
                b_str = f", bounds {d.bounds.format_short()}" if d.bounds else ""
                lines.append(f"  - {label} (faces={d.face_count}{b_str})")
            for dc in self.definitions_changed:
                label = _fmt_name(dc.name) if dc.name else "(unnamed group)"
                parts: List[str] = []
                if dc.name_changed:
                    parts.append(f"renamed {dc.before.name!r} -> {dc.after.name!r}")
                if dc.face_count_delta != 0:
                    parts.append(f"faces {dc.before.face_count} -> {dc.after.face_count}")
                if dc.edge_count_delta != 0:
                    parts.append(f"edges {dc.before.edge_count} -> {dc.after.edge_count}")
                if dc.bounds_changed:
                    b0 = dc.before.bounds.format_short() if dc.before.bounds else "(empty)"
                    b1 = dc.after.bounds.format_short() if dc.after.bounds else "(empty)"
                    parts.append(f"bounds {b0} -> {b1}")
                if not parts and dc.geometry_changed:
                    parts.append("geometry modified")
                lines.append(f"  ~ {label} ({', '.join(parts)})")

        if (
            self.instances_added
            or self.instances_removed
            or self.instances_moved
            or self.instances_changed
        ):
            lines.append("Instances:")
            for inst in self.instances_added:
                name_part = (
                    f" '{_escape_control_chars(inst.instance_name)}'" if inst.instance_name else ""
                )
                scope = (
                    f"[{_fmt_name(inst.parent_definition)}] "
                    if inst.parent_definition != "ROOT"
                    else ""
                )
                defn_label = _fmt_name(inst.definition_name) if inst.definition_name else "(group)"
                lines.append(
                    f"  + {scope}{defn_label}{name_part} "
                    f"at {_fmt_vec3(inst.translation)}"
                )
            for inst in self.instances_removed:
                name_part = (
                    f" '{_escape_control_chars(inst.instance_name)}'" if inst.instance_name else ""
                )
                scope = (
                    f"[{_fmt_name(inst.parent_definition)}] "
                    if inst.parent_definition != "ROOT"
                    else ""
                )
                defn_label = _fmt_name(inst.definition_name) if inst.definition_name else "(group)"
                lines.append(
                    f"  - {scope}{defn_label}{name_part} "
                    f"at {_fmt_vec3(inst.translation)}"
                )
            for mv in self.instances_moved:
                name_part = f" '{_escape_control_chars(mv.after_name)}'" if mv.after_name else ""
                scope = (
                    f"[{_fmt_name(mv.parent_definition)}] "
                    if mv.parent_definition != "ROOT"
                    else ""
                )
                defn_label = _fmt_name(mv.definition_name) if mv.definition_name else "(group)"
                parts = [
                    f"delta {_fmt_vec3(mv.translation_delta)} "
                    f"({_fmt_vec3(mv.before_translation)} -> {_fmt_vec3(mv.after_translation)})"
                ]
                if mv.rotation_or_scale_changed:
                    parts.append("rotation/scale changed")
                if mv.layer_changed:
                    parts.append(f"tag {mv.before_layer!r} -> {mv.after_layer!r}")
                if mv.material_changed:
                    parts.append(f"material {mv.before_material!r} -> {mv.after_material!r}")
                if mv.hidden_changed:
                    parts.append(f"hidden {mv.before_hidden} -> {mv.after_hidden}")
                lines.append(f"  ~ {scope}{defn_label}{name_part}: {', '.join(parts)}")
            for ch in self.instances_changed:
                if ch.transform_changed:
                    continue
                name_part = f" '{_escape_control_chars(ch.after_name)}'" if ch.after_name else ""
                scope = (
                    f"[{_fmt_name(ch.parent_definition)}] "
                    if ch.parent_definition != "ROOT"
                    else ""
                )
                defn_label = _fmt_name(ch.definition_name) if ch.definition_name else "(group)"
                parts = []
                if ch.before_name != ch.after_name:
                    parts.append(f"renamed {ch.before_name!r} -> {ch.after_name!r}")
                if ch.layer_changed:
                    parts.append(f"tag {ch.before_layer!r} -> {ch.after_layer!r}")
                if ch.material_changed:
                    parts.append(f"material {ch.before_material!r} -> {ch.after_material!r}")
                if ch.hidden_changed:
                    parts.append(f"hidden {ch.before_hidden} -> {ch.after_hidden}")
                lines.append(f"  ~ {scope}{defn_label}{name_part}: {', '.join(parts)}")

        if self.materials_added or self.materials_removed or self.materials_changed:
            lines.append("Materials:")
            for m in self.materials_added:
                lines.append(
                    f"  + {_fmt_name(m.name)} ({_fmt_rgba(m.color)}, opacity={m.transparency:.4g})"
                )
            for m in self.materials_removed:
                lines.append(
                    f"  - {_fmt_name(m.name)} ({_fmt_rgba(m.color)}, opacity={m.transparency:.4g})"
                )
            for mc in self.materials_changed:
                parts = []
                if mc.recoloured:
                    parts.append(
                        f"colour {_fmt_rgb(mc.before.color)} -> {_fmt_rgb(mc.after.color)}"
                    )
                if mc.opacity_changed:
                    parts.append(
                        f"opacity {mc.before.transparency:.4g} -> {mc.after.transparency:.4g}"
                    )
                if mc.texture_changed:
                    parts.append("texture changed")
                lines.append(f"  ~ {_fmt_name(mc.name)} ({', '.join(parts)})")

        if self.tags_added or self.tags_removed or self.tags_changed:
            lines.append("Tags:")
            for t in self.tags_added:
                vis = ", hidden" if t.hidden else ""
                lines.append(f"  + {_fmt_name(t.name)} ({_fmt_rgb(t.color)}{vis})")
            for t in self.tags_removed:
                vis = ", hidden" if t.hidden else ""
                lines.append(f"  - {_fmt_name(t.name)} ({_fmt_rgb(t.color)}{vis})")
            for tc in self.tags_changed:
                parts = []
                if tc.recoloured:
                    parts.append(
                        f"colour {_fmt_rgb(tc.before.color)} -> {_fmt_rgb(tc.after.color)}"
                    )
                if tc.visibility_changed:
                    parts.append(f"hidden {tc.before.hidden} -> {tc.after.hidden}")
                if tc.line_style_changed:
                    parts.append(
                        f"line_style {tc.before.line_style!r} -> {tc.after.line_style!r}"
                    )
                lines.append(f"  ~ {_fmt_name(tc.name)} ({', '.join(parts)})")

        return "\n".join(lines)


# ── Internal model extraction ─────────────────────────────────────────────


@dataclass
class _CanonicalFace:
    outer: Tuple[Tuple[float, float, float], ...]
    holes: Tuple[Tuple[Tuple[float, float, float], ...], ...]
    front_material: str
    back_material: str
    layer: str
    hidden: bool


@dataclass
class _CanonicalEdge:
    p1: Tuple[float, float, float]
    p2: Tuple[float, float, float]
    soft: bool
    smooth: bool
    hidden: bool
    casts_shadows: bool
    layer: str


@dataclass
class _DefRecord:
    def_id: int
    guid: str
    summary: DefinitionSummary
    faces: List[_CanonicalFace]
    edges: List[_CanonicalEdge]
    defn: Definition


def _load_model(src: SkpInput) -> Tuple[SkpModel, Optional[str]]:
    if isinstance(src, SkpModel):
        return src, None
    if isinstance(src, SkpFile):
        return src.parse(), str(src.path)
    p = pathlib.Path(src)
    return SkpFile.open(p).parse(), str(p)


def _material_name_by_id(model: SkpModel, mat_id: Optional[int]) -> Optional[str]:
    if mat_id is None:
        return None
    mat = model.materials_by_id.get(mat_id)
    if mat is None:
        return None
    return mat.name


def _canonical_loop_points(
    loop: Sequence[Tuple[int, int]],
    defn: Definition,
    grid: float,
) -> Tuple[Tuple[float, float, float], ...]:
    pts: List[Tuple[float, float, float]] = []
    edges = defn.edges
    verts = defn.vertices
    for edge_id, orient in loop:
        edge = edges.get(edge_id)
        if edge is None:
            continue
        vid = edge.v1_id if orient == 1 else edge.v2_id
        v = verts.get(vid)
        if v is None:
            continue
        pt = (_clean_float(v.x), _clean_float(v.y), _clean_float(v.z))
        if not pts or pts[-1] != pt:
            pts.append(pt)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if not pts:
        return ()
    # Rotate cyclically so the lexicographically smallest quantized point comes first
    q_pts = [(_quantize(p[0], grid), _quantize(p[1], grid), _quantize(p[2], grid)) for p in pts]
    min_idx = min(range(len(q_pts)), key=lambda idx: q_pts[idx])
    rotated = pts[min_idx:] + pts[:min_idx]
    return tuple(rotated)


def _compute_definition_bounds(
    defn: Definition,
    model: SkpModel,
    cache: Dict[int, Optional[Bounds]],
    visiting: set[int],
    *,
    include_instances: bool = True,
) -> Optional[Bounds]:
    if include_instances and defn.id in cache and defn is not model.root:
        return cache[defn.id]

    xs: List[float] = []
    ys: List[float] = []
    zs: List[float] = []

    for v in defn.vertices.values():
        xs.append(_clean_float(v.x))
        ys.append(_clean_float(v.y))
        zs.append(_clean_float(v.z))

    if include_instances:
        for inst in defn.instances:
            if inst.ref_idx is None or inst.ref_idx in visiting:
                continue
            child_def = model.definitions.get(inst.ref_idx)
            if child_def is None:
                continue
            visiting.add(inst.ref_idx)
            child_bounds = _compute_definition_bounds(child_def, model, cache, visiting)
            visiting.discard(inst.ref_idx)
            if child_bounds is None:
                continue
            m16 = _normalize_matrix(inst.matrix)
            x0, y0, z0 = child_bounds.min
            x1, y1, z1 = child_bounds.max
            for cx in (x0, x1):
                for cy in (y0, y1):
                    for cz in (z0, z1):
                        tx, ty, tz = _apply_matrix(m16, (cx, cy, cz))
                        xs.append(_clean_float(tx))
                        ys.append(_clean_float(ty))
                        zs.append(_clean_float(tz))

    result = (
        Bounds((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
        if xs
        else None
    )
    if include_instances and defn is not model.root:
        cache[defn.id] = result
    return result


def _canonical_definition_record(
    def_id: int,
    defn: Definition,
    model: SkpModel,
    bounds_cache: Dict[int, Optional[Bounds]],
    tol: float,
    *,
    include_instances_in_bounds: bool = True,
) -> _DefRecord:
    grid = max(tol, 1e-5)

    canon_faces: List[_CanonicalFace] = []
    q_face_payloads: List[Any] = []
    for face in defn.faces.values():
        outer = _canonical_loop_points(face.loops[0], defn, grid) if face.loops else ()
        holes_list = [
            _canonical_loop_points(loop, defn, grid) for loop in face.loops[1:]
        ]
        holes_list.sort(
            key=lambda lp: tuple(
                (_quantize(p[0], grid), _quantize(p[1], grid), _quantize(p[2], grid))
                for p in lp
            )
        )
        holes = tuple(holes_list)
        f_mat = _material_name_by_id(model, face.material_id) or ""
        b_mat = _material_name_by_id(model, face.back_material_id) or ""
        cf = _CanonicalFace(
            outer=outer,
            holes=holes,
            front_material=f_mat,
            back_material=b_mat,
            layer=face.layer_name or "",
            hidden=bool(face.hidden),
        )
        canon_faces.append(cf)
        q_face_payloads.append(
            [
                [[_quantize(p[0], grid), _quantize(p[1], grid), _quantize(p[2], grid)] for p in outer],
                [
                    [[_quantize(p[0], grid), _quantize(p[1], grid), _quantize(p[2], grid)] for p in hl]
                    for hl in holes
                ],
                f_mat,
                b_mat,
                cf.layer,
                cf.hidden,
            ]
        )

    face_order = sorted(range(len(q_face_payloads)), key=lambda idx: q_face_payloads[idx])
    canon_faces = [canon_faces[i] for i in face_order]
    q_face_payloads = [q_face_payloads[i] for i in face_order]

    canon_edges: List[_CanonicalEdge] = []
    q_edge_payloads: List[Any] = []
    verts = defn.vertices
    for edge in defn.edges.values():
        v1 = verts.get(edge.v1_id)
        v2 = verts.get(edge.v2_id)
        if v1 is None or v2 is None:
            continue
        p1 = (_clean_float(v1.x), _clean_float(v1.y), _clean_float(v1.z))
        p2 = (_clean_float(v2.x), _clean_float(v2.y), _clean_float(v2.z))
        q1 = (_quantize(p1[0], grid), _quantize(p1[1], grid), _quantize(p1[2], grid))
        q2 = (_quantize(p2[0], grid), _quantize(p2[1], grid), _quantize(p2[2], grid))
        if q2 < q1:
            p1, p2 = p2, p1
            q1, q2 = q2, q1
        ce = _CanonicalEdge(
            p1=p1,
            p2=p2,
            soft=bool(edge.soft),
            smooth=bool(edge.smooth),
            hidden=bool(edge.hidden),
            casts_shadows=bool(edge.casts_shadows),
            layer=edge.layer_name or "",
        )
        canon_edges.append(ce)
        q_edge_payloads.append(
            [list(q1), list(q2), ce.soft, ce.smooth, ce.hidden, ce.casts_shadows, ce.layer]
        )

    edge_order = sorted(range(len(q_edge_payloads)), key=lambda idx: q_edge_payloads[idx])
    canon_edges = [canon_edges[i] for i in edge_order]
    q_edge_payloads = [q_edge_payloads[i] for i in edge_order]

    q_inst_payloads: List[Any] = []
    for inst in defn.instances:
        child_def = model.definitions.get(inst.ref_idx) if inst.ref_idx is not None else None
        child_name = child_def.name if child_def is not None else ""
        m16 = _normalize_matrix(inst.matrix)
        q_inst_payloads.append(
            [
                child_name,
                inst.name or "",
                bool(inst.is_group),
                inst.layer or "",
                _material_name_by_id(model, inst.material_id) or "",
                bool(inst.hidden),
                [_quantize(v, grid) for v in m16],
            ]
        )
    q_inst_payloads.sort()

    hash_blob = json.dumps(
        {
            "is_group": bool(defn.is_group),
            "is_image": bool(defn.is_image),
            "faces": q_face_payloads,
            "edges": q_edge_payloads,
            "instances": q_inst_payloads,
        },
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    content_hash = hashlib.sha256(hash_blob).hexdigest()

    visiting = {def_id} if defn is not model.root else set()
    bounds = _compute_definition_bounds(
        defn,
        model,
        bounds_cache,
        visiting,
        include_instances=include_instances_in_bounds,
    )

    summary = DefinitionSummary(
        name=defn.name or "",
        is_group=bool(defn.is_group),
        is_image=bool(defn.is_image),
        face_count=len(defn.faces),
        edge_count=len(defn.edges),
        vertex_count=len(defn.vertices),
        instance_count=len(defn.instances),
        bounds=bounds,
        content_hash=content_hash,
    )
    return _DefRecord(
        def_id=def_id,
        guid=(defn.guid or "").strip(),
        summary=summary,
        faces=canon_faces,
        edges=canon_edges,
        defn=defn,
    )


def _loop_close(
    a: Tuple[Tuple[float, float, float], ...],
    b: Tuple[Tuple[float, float, float], ...],
    tol: float,
) -> bool:
    if len(a) != len(b):
        return False
    return all(
        abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol and abs(p[2] - q[2]) <= tol
        for p, q in zip(a, b)
    )


def _faces_close(a: _CanonicalFace, b: _CanonicalFace, tol: float) -> bool:
    if (
        a.front_material != b.front_material
        or a.back_material != b.back_material
        or a.layer != b.layer
        or a.hidden != b.hidden
        or len(a.holes) != len(b.holes)
    ):
        return False
    if not _loop_close(a.outer, b.outer, tol):
        return False
    return all(_loop_close(ha, hb, tol) for ha, hb in zip(a.holes, b.holes))


def _edges_close(a: _CanonicalEdge, b: _CanonicalEdge, tol: float) -> bool:
    if (
        a.soft != b.soft
        or a.smooth != b.smooth
        or a.hidden != b.hidden
        or a.casts_shadows != b.casts_shadows
        or a.layer != b.layer
    ):
        return False
    return (
        abs(a.p1[0] - b.p1[0]) <= tol
        and abs(a.p1[1] - b.p1[1]) <= tol
        and abs(a.p1[2] - b.p1[2]) <= tol
        and abs(a.p2[0] - b.p2[0]) <= tol
        and abs(a.p2[1] - b.p2[1]) <= tol
        and abs(a.p2[2] - b.p2[2]) <= tol
    )


def _geometry_equal(a: _DefRecord, b: _DefRecord, tol: float) -> bool:
    """Compare direct face/edge geometry of two definitions within *tol*."""
    if (
        a.summary.face_count != b.summary.face_count
        or a.summary.edge_count != b.summary.edge_count
        or len(a.faces) != len(b.faces)
        or len(a.edges) != len(b.edges)
    ):
        return False
    if a.summary.content_hash == b.summary.content_hash:
        return True
    if not all(_faces_close(fa, fb, tol) for fa, fb in zip(a.faces, b.faces)):
        return False
    return all(_edges_close(ea, eb, tol) for ea, eb in zip(a.edges, b.edges))


# ── Optimal minimum-cost bipartite pairing ────────────────────────────────


def _min_cost_pairing(
    n_rows: int, n_cols: int, cost_fn: Any
) -> List[Tuple[int, int]]:
    """Pair ``min(n_rows, n_cols)`` items minimizing total cost deterministically.

    Uses exact Jonker-Volgenant / Hungarian algorithm for ``max(n_rows, n_cols)
    <= 64``, falling back to deterministic greedy smallest-edge matching for
    very large groups so runtime stays bounded.
    """
    if n_rows == 0 or n_cols == 0:
        return []

    n_max = max(n_rows, n_cols)
    if n_max > 64:
        pairs_with_cost: List[Tuple[float, int, int]] = []
        for i in range(n_rows):
            for j in range(n_cols):
                pairs_with_cost.append((float(cost_fn(i, j)), i, j))
        pairs_with_cost.sort()
        used_r: set[int] = set()
        used_c: set[int] = set()
        matched: List[Tuple[int, int]] = []
        for _, i, j in pairs_with_cost:
            if i not in used_r and j not in used_c:
                used_r.add(i)
                used_c.add(j)
                matched.append((i, j))
        return matched

    # Pad to square matrix (transposing if n_rows > n_cols so rows <= cols)
    transposed = n_rows > n_cols
    rows, cols = (n_cols, n_rows) if transposed else (n_rows, n_cols)
    # 1-indexed Hungarian algorithm (rows <= cols)
    u = [0.0] * (rows + 1)
    v = [0.0] * (cols + 1)
    p = [0] * (cols + 1)
    way = [0] * (cols + 1)

    for i in range(1, rows + 1):
        p[0] = i
        j0 = 0
        minv = [math.inf] * (cols + 1)
        used = [False] * (cols + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = math.inf
            j1 = 0
            for j in range(1, cols + 1):
                if not used[j]:
                    c = float(cost_fn(j - 1, i0 - 1) if transposed else cost_fn(i0 - 1, j - 1))
                    cur = c - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(cols + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    result: List[Tuple[int, int]] = []
    for j in range(1, cols + 1):
        if p[j] != 0:
            r_idx = p[j] - 1
            c_idx = j - 1
            result.append((c_idx, r_idx) if transposed else (r_idx, c_idx))
    result.sort()
    return result


# ── Section comparators ───────────────────────────────────────────────────


def _match_definitions(
    before_recs: List[_DefRecord],
    after_recs: List[_DefRecord],
) -> Tuple[List[Tuple[_DefRecord, _DefRecord, str]], List[_DefRecord], List[_DefRecord]]:
    """Match definitions by content, name, and GUID — never by internal ID."""
    rem_b = set(range(len(before_recs)))
    rem_a = set(range(len(after_recs)))
    matched: List[Tuple[_DefRecord, _DefRecord, str]] = []

    def _pair(bi: int, ai: int, reason: str) -> None:
        rem_b.remove(bi)
        rem_a.remove(ai)
        matched.append((before_recs[bi], after_recs[ai], reason))

    # Pass 1: exact (name, content_hash) — handles unchanged defs cleanly
    b_by_nh: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    a_by_nh: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    for bi in sorted(rem_b):
        r = before_recs[bi]
        b_by_nh[(r.summary.name, r.summary.content_hash)].append(bi)
    for ai in sorted(rem_a):
        r = after_recs[ai]
        a_by_nh[(r.summary.name, r.summary.content_hash)].append(ai)
    for key in sorted(b_by_nh.keys() & a_by_nh.keys()):
        b_list = b_by_nh[key]
        a_list = a_by_nh[key]
        # Prefer matching GUIDs within identical content buckets
        b_by_g = {before_recs[i].guid: i for i in b_list if before_recs[i].guid}
        used_b: set[int] = set()
        used_a: set[int] = set()
        for ai in a_list:
            g = after_recs[ai].guid
            if g and g in b_by_g and b_by_g[g] not in used_b:
                bi = b_by_g[g]
                used_b.add(bi)
                used_a.add(ai)
                _pair(bi, ai, "content")
        left_b = [i for i in b_list if i not in used_b]
        left_a = [i for i in a_list if i not in used_a]
        for bi, ai in zip(left_b, left_a):
            _pair(bi, ai, "content")

    # Pass 2: exact non-empty name match (detects edited definitions)
    b_by_name: Dict[str, List[int]] = defaultdict(list)
    a_by_name: Dict[str, List[int]] = defaultdict(list)
    for bi in sorted(rem_b):
        nm = before_recs[bi].summary.name
        if nm:
            b_by_name[nm].append(bi)
    for ai in sorted(rem_a):
        nm = after_recs[ai].summary.name
        if nm:
            a_by_name[nm].append(ai)
    for nm in sorted(b_by_name.keys() & a_by_name.keys()):
        b_list = b_by_name[nm]
        a_list = a_by_name[nm]
        if len(b_list) == 1 and len(a_list) == 1:
            _pair(b_list[0], a_list[0], "name")
        else:
            # Pair by GUID first, then by face_count/bounds similarity
            b_by_g = {before_recs[i].guid: i for i in b_list if before_recs[i].guid}
            left_b = list(b_list)
            left_a = list(a_list)
            for ai in list(left_a):
                g = after_recs[ai].guid
                if g and g in b_by_g and b_by_g[g] in left_b:
                    bi = b_by_g[g]
                    left_b.remove(bi)
                    left_a.remove(ai)
                    _pair(bi, ai, "guid")
            if left_b and left_a:
                def _def_cost(i: int, j: int, lb: List[int] = left_b, la: List[int] = left_a) -> float:
                    rb = before_recs[lb[i]].summary
                    ra = after_recs[la[j]].summary
                    c = float(abs(rb.face_count - ra.face_count) + abs(rb.edge_count - ra.edge_count))
                    if rb.bounds and ra.bounds:
                        c += sum(abs(x - y) for x, y in zip(rb.bounds.min, ra.bounds.min))
                        c += sum(abs(x - y) for x, y in zip(rb.bounds.max, ra.bounds.max))
                    return c

                for ri, ci in _min_cost_pairing(len(left_b), len(left_a), _def_cost):
                    _pair(left_b[ri], left_a[ci], "name")

    # Pass 3: exact non-empty GUID match (detects renamed definitions)
    b_by_guid: Dict[str, List[int]] = defaultdict(list)
    a_by_guid: Dict[str, List[int]] = defaultdict(list)
    for bi in sorted(rem_b):
        g = before_recs[bi].guid
        if g:
            b_by_guid[g].append(bi)
    for ai in sorted(rem_a):
        g = after_recs[ai].guid
        if g:
            a_by_guid[g].append(ai)
    for g in sorted(b_by_guid.keys() & a_by_guid.keys()):
        if len(b_by_guid[g]) == 1 and len(a_by_guid[g]) == 1:
            _pair(b_by_guid[g][0], a_by_guid[g][0], "guid")

    # Pass 4: exact content_hash match (renamed with new GUID, or unnamed groups)
    b_by_hash: Dict[str, List[int]] = defaultdict(list)
    a_by_hash: Dict[str, List[int]] = defaultdict(list)
    for bi in sorted(rem_b):
        b_by_hash[before_recs[bi].summary.content_hash].append(bi)
    for ai in sorted(rem_a):
        a_by_hash[after_recs[ai].summary.content_hash].append(ai)
    for h in sorted(b_by_hash.keys() & a_by_hash.keys()):
        for bi, ai in zip(b_by_hash[h], a_by_hash[h]):
            _pair(bi, ai, "content")

    removed = [before_recs[i] for i in sorted(rem_b)]
    added = [after_recs[i] for i in sorted(rem_a)]
    return matched, removed, added


def _compare_definition_pair(
    before: _DefRecord,
    after: _DefRecord,
    matched_by: str,
    tol: float,
) -> Optional[DefinitionChange]:
    sb = before.summary
    sa = after.summary
    face_delta = sa.face_count - sb.face_count
    edge_delta = sa.edge_count - sb.edge_count
    if sb.bounds is None and sa.bounds is None:
        bounds_changed = False
    elif sb.bounds is None or sa.bounds is None:
        bounds_changed = True
    else:
        bounds_changed = not sb.bounds.close_to(sa.bounds, tol)
    geom_changed = not _geometry_equal(before, after, tol)
    name_changed = sb.name != sa.name

    fields: List[str] = []
    if name_changed:
        fields.append("name")
    if face_delta != 0:
        fields.append("face_count")
    if edge_delta != 0:
        fields.append("edge_count")
    if bounds_changed:
        fields.append("bounds")
    if geom_changed:
        fields.append("geometry")

    if not fields:
        return None
    return DefinitionChange(
        name=sa.name or sb.name,
        matched_by=matched_by,
        before=sb,
        after=sa,
        face_count_delta=face_delta,
        edge_count_delta=edge_delta,
        bounds_changed=bounds_changed,
        geometry_changed=geom_changed,
        name_changed=name_changed,
        changed_fields=tuple(fields),
    )


def _instance_summary(
    parent_name: str,
    inst: Instance,
    model: SkpModel,
) -> InstanceSummary:
    defn = model.definitions.get(inst.ref_idx) if inst.ref_idx is not None else None
    def_name = defn.name if defn is not None else ""
    m16 = _normalize_matrix(inst.matrix)
    return InstanceSummary(
        parent_definition=parent_name,
        definition_name=def_name,
        instance_name=inst.name or "",
        is_group=bool(inst.is_group),
        layer=inst.layer or "",
        material=_material_name_by_id(model, inst.material_id),
        hidden=bool(inst.hidden),
        matrix=m16,
        translation=_matrix_translation(m16),
    )


def _compare_scope_instances(
    parent_name: str,
    before_insts: List[Instance],
    after_insts: List[Instance],
    before_model: SkpModel,
    after_model: SkpModel,
    before_def_to_key: Dict[int, int],
    after_def_to_key: Dict[int, int],
    tol: float,
) -> Tuple[List[InstanceSummary], List[InstanceSummary], List[InstanceChange]]:
    """Diff instances inside one matched parent scope (ROOT or a matched definition)."""
    added: List[InstanceSummary] = []
    removed: List[InstanceSummary] = []
    changed: List[InstanceChange] = []

    b_by_key: Dict[int, List[InstanceSummary]] = defaultdict(list)
    a_by_key: Dict[int, List[InstanceSummary]] = defaultdict(list)

    for inst in before_insts:
        summ = _instance_summary(parent_name, inst, before_model)
        key = before_def_to_key.get(inst.ref_idx) if inst.ref_idx is not None else None
        if key is None:
            removed.append(summ)
        else:
            b_by_key[key].append(summ)

    for inst in after_insts:
        summ = _instance_summary(parent_name, inst, after_model)
        key = after_def_to_key.get(inst.ref_idx) if inst.ref_idx is not None else None
        if key is None:
            added.append(summ)
        else:
            a_by_key[key].append(summ)

    def _inst_sort_key(s: InstanceSummary) -> Tuple[Any, ...]:
        return (
            s.definition_name,
            s.instance_name,
            s.layer,
            s.material or "",
            s.hidden,
            tuple(round(v, 5) for v in s.translation),
            tuple(round(v, 5) for v in s.matrix),
        )

    for key in sorted(b_by_key.keys() | a_by_key.keys()):
        b_list = sorted(b_by_key.get(key, ()), key=_inst_sort_key)
        a_list = sorted(a_by_key.get(key, ()), key=_inst_sort_key)
        rem_b = set(range(len(b_list)))
        rem_a = set(range(len(a_list)))
        pairs: List[Tuple[int, int]] = []

        # Pass 1: exact unchanged match (transform within tol + identical metadata)
        for bi in sorted(list(rem_b)):
            sb = b_list[bi]
            for ai in sorted(rem_a):
                sa = a_list[ai]
                if (
                    sb.instance_name == sa.instance_name
                    and sb.layer == sa.layer
                    and sb.material == sa.material
                    and sb.hidden == sa.hidden
                    and _matrices_close(sb.matrix, sa.matrix, tol)
                ):
                    rem_b.remove(bi)
                    rem_a.remove(ai)
                    break

        # Pass 2: same transform + same instance_name (metadata-only edit)
        for bi in sorted(list(rem_b)):
            sb = b_list[bi]
            for ai in sorted(rem_a):
                sa = a_list[ai]
                if sb.instance_name == sa.instance_name and _matrices_close(sb.matrix, sa.matrix, tol):
                    rem_b.remove(bi)
                    rem_a.remove(ai)
                    pairs.append((bi, ai))
                    break

        # Pass 3: same non-empty instance_name (moved named instance)
        b_named: Dict[str, List[int]] = defaultdict(list)
        a_named: Dict[str, List[int]] = defaultdict(list)
        for bi in sorted(rem_b):
            if b_list[bi].instance_name:
                b_named[b_list[bi].instance_name].append(bi)
        for ai in sorted(rem_a):
            if a_list[ai].instance_name:
                a_named[a_list[ai].instance_name].append(ai)
        for nm in sorted(b_named.keys() & a_named.keys()):
            bl = b_named[nm]
            al = a_named[nm]
            for ri, ci in _min_cost_pairing(
                len(bl),
                len(al),
                lambda i, j, _bl=bl, _al=al: _matrix_distance(
                    b_list[_bl[i]].matrix, a_list[_al[j]].matrix
                ),
            ):
                bi, ai = bl[ri], al[ci]
                rem_b.remove(bi)
                rem_a.remove(ai)
                pairs.append((bi, ai))

        # Pass 4: remaining instances of the same definition — optimal pairing
        # preferring matching metadata, then smallest transform distance
        if rem_b and rem_a:
            bl = sorted(rem_b)
            al = sorted(rem_a)

            def _pair_cost(i: int, j: int, _bl: List[int] = bl, _al: List[int] = al) -> float:
                sb = b_list[_bl[i]]
                sa = a_list[_al[j]]
                dist = _matrix_distance(sb.matrix, sa.matrix)
                # Small tie-break penalty when metadata differs
                meta_pen = 0.0
                if sb.layer != sa.layer:
                    meta_pen += 1e-3
                if sb.material != sa.material:
                    meta_pen += 1e-3
                if sb.hidden != sa.hidden:
                    meta_pen += 1e-3
                return dist + meta_pen

            for ri, ci in _min_cost_pairing(len(bl), len(al), _pair_cost):
                bi, ai = bl[ri], al[ci]
                rem_b.remove(bi)
                rem_a.remove(ai)
                pairs.append((bi, ai))

        for bi in sorted(rem_b):
            removed.append(b_list[bi])
        for ai in sorted(rem_a):
            added.append(a_list[ai])

        for bi, ai in pairs:
            sb = b_list[bi]
            sa = a_list[ai]
            tf_changed = not _matrices_close(sb.matrix, sa.matrix, tol)
            rs_changed = not _linear3x3_close(sb.matrix, sa.matrix, tol)
            layer_changed = sb.layer != sa.layer
            mat_changed = sb.material != sa.material
            hidden_changed = sb.hidden != sa.hidden
            name_changed = sb.instance_name != sa.instance_name
            fields: List[str] = []
            if tf_changed:
                fields.append("transform")
            if name_changed:
                fields.append("name")
            if layer_changed:
                fields.append("layer")
            if mat_changed:
                fields.append("material")
            if hidden_changed:
                fields.append("hidden")
            if not fields:
                continue
            dx = _clean_float(sa.translation[0] - sb.translation[0])
            dy = _clean_float(sa.translation[1] - sb.translation[1])
            dz = _clean_float(sa.translation[2] - sb.translation[2])
            changed.append(
                InstanceChange(
                    parent_definition=parent_name,
                    definition_name=sa.definition_name or sb.definition_name,
                    before_name=sb.instance_name,
                    after_name=sa.instance_name,
                    before_matrix=sb.matrix,
                    after_matrix=sa.matrix,
                    before_translation=sb.translation,
                    after_translation=sa.translation,
                    translation_delta=(dx, dy, dz),
                    transform_changed=tf_changed,
                    rotation_or_scale_changed=rs_changed,
                    before_layer=sb.layer,
                    after_layer=sa.layer,
                    layer_changed=layer_changed,
                    before_material=sb.material,
                    after_material=sa.material,
                    material_changed=mat_changed,
                    before_hidden=sb.hidden,
                    after_hidden=sa.hidden,
                    hidden_changed=hidden_changed,
                    changed_fields=tuple(fields),
                )
            )

    return added, removed, changed


def _material_summary(mat: Material) -> MaterialSummary:
    tex = mat.texture
    tex_sha = hashlib.sha256(tex.data).hexdigest() if (tex is not None and tex.data) else None
    tex_name = ""
    if tex is not None and tex.filename:
        tex_name = tex.filename.replace("\\", "/").rsplit("/", 1)[-1]
    return MaterialSummary(
        name=mat.name,
        color=(int(mat.color[0]), int(mat.color[1]), int(mat.color[2]), int(mat.color[3])),
        transparency=_clean_float(mat.transparency),
        has_texture=tex is not None,
        texture_filename=tex_name,
        texture_width=_clean_float(tex.width) if tex is not None else 0.0,
        texture_height=_clean_float(tex.height) if tex is not None else 0.0,
        texture_sha256=tex_sha,
        colorized=bool(mat.colorized),
        colorize_type=int(mat.colorize_type),
    )


def _compare_materials(
    before_mats: Sequence[Material],
    after_mats: Sequence[Material],
    tol: float,
) -> Tuple[List[MaterialSummary], List[MaterialSummary], List[MaterialChange]]:
    b_map = {m.name: _material_summary(m) for m in before_mats}
    a_map = {m.name: _material_summary(m) for m in after_mats}

    added = [a_map[n] for n in sorted(a_map.keys() - b_map.keys())]
    removed = [b_map[n] for n in sorted(b_map.keys() - a_map.keys())]
    changed: List[MaterialChange] = []

    for name in sorted(b_map.keys() & a_map.keys()):
        mb = b_map[name]
        ma = a_map[name]
        recoloured = mb.color[:3] != ma.color[:3]
        opacity_changed = abs(mb.transparency - ma.transparency) > tol
        texture_changed = (
            mb.has_texture != ma.has_texture
            or mb.texture_sha256 != ma.texture_sha256
            or mb.colorized != ma.colorized
            or mb.colorize_type != ma.colorize_type
            or abs(mb.texture_width - ma.texture_width) > tol
            or abs(mb.texture_height - ma.texture_height) > tol
        )
        fields: List[str] = []
        if recoloured:
            fields.append("color")
        if opacity_changed:
            fields.append("opacity")
        if texture_changed:
            fields.append("texture")
        if fields:
            changed.append(
                MaterialChange(
                    name=name,
                    before=mb,
                    after=ma,
                    recoloured=recoloured,
                    opacity_changed=opacity_changed,
                    texture_changed=texture_changed,
                    changed_fields=tuple(fields),
                )
            )
    return added, removed, changed


def _tag_summary(layer: Layer) -> TagSummary:
    return TagSummary(
        name=layer.name,
        color=(int(layer.color_r), int(layer.color_g), int(layer.color_b)),
        hidden=bool(layer.hidden),
        line_style=layer.line_style or "",
    )


def _compare_tags(
    before_layers: Sequence[Layer],
    after_layers: Sequence[Layer],
) -> Tuple[List[TagSummary], List[TagSummary], List[TagChange]]:
    b_map = {lyr.name: _tag_summary(lyr) for lyr in before_layers}
    a_map = {lyr.name: _tag_summary(lyr) for lyr in after_layers}

    added = [a_map[n] for n in sorted(a_map.keys() - b_map.keys())]
    removed = [b_map[n] for n in sorted(b_map.keys() - a_map.keys())]
    changed: List[TagChange] = []

    for name in sorted(b_map.keys() & a_map.keys()):
        tb = b_map[name]
        ta = a_map[name]
        recoloured = tb.color != ta.color
        vis_changed = tb.hidden != ta.hidden
        style_changed = tb.line_style != ta.line_style
        fields: List[str] = []
        if recoloured:
            fields.append("color")
        if vis_changed:
            fields.append("hidden")
        if style_changed:
            fields.append("line_style")
        if fields:
            changed.append(
                TagChange(
                    name=name,
                    before=tb,
                    after=ta,
                    recoloured=recoloured,
                    visibility_changed=vis_changed,
                    line_style_changed=style_changed,
                    changed_fields=tuple(fields),
                )
            )
    return added, removed, changed


# ── Public entry point ────────────────────────────────────────────────────


def diff(
    before: SkpInput,
    after: SkpInput,
    *,
    tolerance: float = 1e-6,
) -> DiffReport:
    """Compute a content-based semantic diff between two SketchUp models.

    Args:
        before: Baseline ``.skp`` file path, :class:`SkpFile`, or :class:`SkpModel`.
        after: Updated ``.skp`` file path, :class:`SkpFile`, or :class:`SkpModel`.
        tolerance: Numeric comparison tolerance in SketchUp inches for vertex
            positions, bounding boxes, transform entries, and material opacity
            (must be ``>= 0``; defaults to ``1e-6``).

    Returns:
        A :class:`DiffReport` with deterministic JSON (``to_dict()``) and
        human-readable text (``format_text()``) representations.
    """
    if not math.isfinite(tolerance) or tolerance < 0.0:
        raise ValueError(f"tolerance must be a finite non-negative number, got {tolerance!r}")

    before_model, before_path = _load_model(before)
    after_model, after_path = _load_model(after)

    b_bounds_cache: Dict[int, Optional[Bounds]] = {}
    a_bounds_cache: Dict[int, Optional[Bounds]] = {}

    b_def_recs = [
        _canonical_definition_record(did, defn, before_model, b_bounds_cache, tolerance)
        for did, defn in sorted(before_model.definitions.items())
    ]
    a_def_recs = [
        _canonical_definition_record(did, defn, after_model, a_bounds_cache, tolerance)
        for did, defn in sorted(after_model.definitions.items())
    ]

    matched_defs, removed_defs, added_defs = _match_definitions(b_def_recs, a_def_recs)

    # Map internal def IDs to matched semantic pair keys (never compared raw)
    before_def_to_key: Dict[int, int] = {}
    after_def_to_key: Dict[int, int] = {}
    for pair_key, (b_rec, a_rec, _) in enumerate(matched_defs):
        before_def_to_key[b_rec.def_id] = pair_key
        after_def_to_key[a_rec.def_id] = pair_key

    # Compare root loose geometry (excluding root instances, which are diffed below)
    b_root_rec = _canonical_definition_record(
        0,
        before_model.root,
        before_model,
        b_bounds_cache,
        tolerance,
        include_instances_in_bounds=False,
    )
    a_root_rec = _canonical_definition_record(
        0,
        after_model.root,
        after_model,
        a_bounds_cache,
        tolerance,
        include_instances_in_bounds=False,
    )
    root_change = _compare_definition_pair(b_root_rec, a_root_rec, "root", tolerance)

    defs_changed: List[DefinitionChange] = []
    for b_rec, a_rec, reason in matched_defs:
        dc = _compare_definition_pair(b_rec, a_rec, reason, tolerance)
        if dc is not None:
            defs_changed.append(dc)

    defs_added = sorted(
        (r.summary for r in added_defs),
        key=lambda s: (s.name, s.content_hash),
    )
    defs_removed = sorted(
        (r.summary for r in removed_defs),
        key=lambda s: (s.name, s.content_hash),
    )
    defs_changed.sort(key=lambda dc: (dc.name, dc.before.content_hash, dc.after.content_hash))

    # Compare instances in ROOT and inside every matched definition
    all_inst_added: List[InstanceSummary] = []
    all_inst_removed: List[InstanceSummary] = []
    all_inst_changed: List[InstanceChange] = []

    scopes: List[Tuple[str, List[Instance], List[Instance]]] = [
        ("ROOT", before_model.root.instances, after_model.root.instances)
    ]
    for b_rec, a_rec, _ in matched_defs:
        if b_rec.defn.instances or a_rec.defn.instances:
            scope_name = a_rec.summary.name or b_rec.summary.name or "(unnamed group)"
            scopes.append((scope_name, b_rec.defn.instances, a_rec.defn.instances))

    for scope_name, b_insts, a_insts in scopes:
        ia, ir, ic = _compare_scope_instances(
            scope_name,
            b_insts,
            a_insts,
            before_model,
            after_model,
            before_def_to_key,
            after_def_to_key,
            tolerance,
        )
        all_inst_added.extend(ia)
        all_inst_removed.extend(ir)
        all_inst_changed.extend(ic)

    all_inst_added.sort(
        key=lambda s: (s.parent_definition, s.definition_name, s.instance_name, s.translation)
    )
    all_inst_removed.sort(
        key=lambda s: (s.parent_definition, s.definition_name, s.instance_name, s.translation)
    )
    all_inst_changed.sort(
        key=lambda c: (
            c.parent_definition,
            c.definition_name,
            c.after_name,
            c.before_translation,
            c.after_translation,
        )
    )
    all_inst_moved = [c for c in all_inst_changed if c.transform_changed]

    mats_added, mats_removed, mats_changed = _compare_materials(
        before_model.materials, after_model.materials, tolerance
    )
    tags_added, tags_removed, tags_changed = _compare_tags(
        before_model.layers, after_model.layers
    )

    return DiffReport(
        before_path=before_path,
        after_path=after_path,
        before_version=before_model.version.strip("{}"),
        after_version=after_model.version.strip("{}"),
        tolerance=tolerance,
        root_changed=root_change,
        definitions_added=defs_added,
        definitions_removed=defs_removed,
        definitions_changed=defs_changed,
        instances_added=all_inst_added,
        instances_removed=all_inst_removed,
        instances_moved=all_inst_moved,
        instances_changed=all_inst_changed,
        materials_added=mats_added,
        materials_removed=mats_removed,
        materials_changed=mats_changed,
        tags_added=tags_added,
        tags_removed=tags_removed,
        tags_changed=tags_changed,
    )
